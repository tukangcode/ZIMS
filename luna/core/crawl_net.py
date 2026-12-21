"""
core/crawl_net.py — Resilient HTTP client shared by Luna crawlers (2B, 2C, 4B).
Provides: retry/backoff on transient errors & 5xx, charset-aware decoding,
proxy chain rotation, cookie jar, stealth browser headers, and anti-bot /
CAPTCHA challenge detection + retry.
"""
import gzip
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.cookiejar import CookieJar

from core.config import as_bool, clamp_float
from core.challenge_plugins import get_challenge_plugin
from core.zim_builder import JobCancelled

RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524}
TRACKING_PARAMS = {
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content', 'utm_id',
    'fbclid', 'gclid', 'yclid', 'mc_cid', 'mc_eid', '_ga', '_gl', 'share', 'replytocom',
}

CHALLENGE_HINTS = (
    'cf-turnstile', 'cf-chl', 'challenge-platform', 'just a moment...', 'just a moment',
    'checking your browser', 'verify you are human', 'attention required! | cloudflare',
    'attention required', 'ddos-guard', 'px-captcha', 'perimeterx', 'incapsula',
    'enable javascript and cookies to continue', 'access denied |', 'captcha-delivery.com',
    'h-captcha', 'g-recaptcha',
)
STRONG_CHALLENGE_HINTS = (
    'cf-chl', 'challenge-platform', 'just a moment', 'checking your browser',
    'verify you are human', 'attention required', 'ddos-guard', 'px-captcha',
    'incapsula', 'enable javascript and cookies to continue', 'captcha-delivery.com',
)

_PROFILES = (
    {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9,id;q=0.8',
        'Sec-Fetch-Dest': 'document', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1', 'Upgrade-Insecure-Requests': '1',
        'sec-ch-ua': '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
        'sec-ch-ua-mobile': '?0', 'sec-ch-ua-platform': '"Windows"',
    },
    {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Sec-Fetch-Dest': 'document', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1', 'Upgrade-Insecure-Requests': '1',
    },
    {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Sec-Fetch-Dest': 'document', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1', 'Upgrade-Insecure-Requests': '1',
    },
)


class ChallengeError(RuntimeError):
    """Raised when an anti-bot / CAPTCHA wall could not be bypassed after retries."""
    def __init__(self, url, status=0, hint=''):
        self.url = url
        self.status = status
        self.hint = hint
        super().__init__(f'Anti-bot challenge at {url} (HTTP {status}{", " + hint if hint else ""})')


class FetchResult:
    __slots__ = ('url', 'final_url', 'status', 'headers', 'body', 'text', 'content_type')

    def __init__(self, url, final_url, status, headers, body, text, content_type):
        self.url = url
        self.final_url = final_url
        self.status = status
        self.headers = headers
        self.body = body
        self.text = text
        self.content_type = content_type


def canonical_url(url, strip_tracking=True):
    """Normalize URL for dedupe: drop fragment, default port, and tracking query params."""
    u = urllib.parse.urlparse((url or '').strip())
    scheme = (u.scheme or 'http').lower()
    host = (u.hostname or '').lower()
    port = u.port
    if (scheme == 'http' and port == 80) or (scheme == 'https' and port == 443):
        port = None
    netloc = host + (f':{port}' if port else '')
    if u.username:
        cred = u.username + (f':{u.password}' if u.password else '')
        netloc = cred + '@' + netloc
    path = u.path or '/'
    query = u.query
    if query and strip_tracking:
        pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
        clean = [(k, v) for k, v in pairs
                 if k.lower() not in TRACKING_PARAMS and not k.lower().startswith('utm_')]
        query = urllib.parse.urlencode(sorted(clean))
    return urllib.parse.urlunparse((scheme, netloc, path, u.params, query, ''))


def parse_proxy_chain(raw):
    """Accept a single proxy or comma/newline/semicolon separated proxy chain."""
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        items = [str(x).strip() for x in raw]
    else:
        items = [x.strip() for x in re.split(r'[\r\n,;]+', str(raw))]
    out = []
    for px in items:
        if not px:
            continue
        if '://' not in px:
            px = 'http://' + px
        out.append(px)
    return out


def decode_body(body, content_type='', headers=None):
    """Decode bytes using BOM, HTTP charset, meta charset, then UTF-8/cp1252 fallbacks."""
    if not body:
        return ''
    if body.startswith(b'\xef\xbb\xbf'):
        return body.decode('utf-8-sig', errors='replace')
    if body.startswith((b'\xff\xfe', b'\xfe\xff')):
        return body.decode('utf-16', errors='replace')
    candidates = []
    ct = content_type or ''
    m = re.search(r'charset\s*=\s*["\']?([\w.:-]+)', ct, re.I)
    if m:
        candidates.append(m.group(1))
    if headers is not None:
        try:
            cs = headers.get_content_charset()
            if cs:
                candidates.append(cs)
        except Exception:
            pass
    head = body[:4096].decode('latin-1', errors='ignore')
    mm = re.search(r'<meta[^>]+charset\s*=\s*["\']?\s*([\w.:-]+)', head, re.I)
    if mm:
        candidates.append(mm.group(1))
    candidates.extend(['utf-8', 'cp1252', 'latin-1'])
    seen = set()
    for enc in candidates:
        enc = (enc or '').strip().lower()
        if not enc or enc in seen:
            continue
        seen.add(enc)
        try:
            return body.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode('utf-8', errors='replace')


def _header_get(headers, name):
    if headers is None:
        return ''
    try:
        return headers.get(name) or ''
    except Exception:
        return ''


def is_challenge(status, headers, text):
    """Detect anti-bot / CAPTCHA interstitial pages without flagging normal pages with forms."""
    low = (text or '')[:20000].lower()
    mitigated = bool(_header_get(headers, 'cf-mitigated'))
    if status in (403, 429, 503) or mitigated:
        if any(h in low for h in CHALLENGE_HINTS) or mitigated:
            return True
        if status == 403 and ('cloudflare' in low or 'captcha' in low or 'access denied' in low):
            return True
    if status == 200:
        if any(h in low for h in STRONG_CHALLENGE_HINTS):
            return True
        title = re.search(r'<title[^>]*>(.*?)</title>', low, re.S)
        if title and any(h in title.group(1) for h in ('just a moment', 'attention required', 'access denied', 'verify you are human')):
            return True
    return False


def _decompress(raw, headers):
    ce = (_header_get(headers, 'Content-Encoding') or '').lower()
    if 'gzip' in ce or (not ce and raw[:2] == b'\x1f\x8b'):
        try:
            return gzip.decompress(raw)
        except Exception:
            # max_bytes truncation cuts the stream; keep the partial plaintext.
            try:
                return zlib.decompressobj(31).decompress(raw)
            except Exception:
                return raw
    if 'deflate' in ce:
        try:
            return zlib.decompress(raw)
        except Exception:
            try:
                return zlib.decompressobj(-zlib.MAX_WBITS).decompress(raw)
            except Exception:
                return raw
    return raw


def _retry_after_seconds(headers, default):
    ra = (_header_get(headers, 'Retry-After') or '').strip()
    if not ra:
        return default
    try:
        return min(30.0, max(0.0, float(ra)))
    except ValueError:
        return default


def _sleep(seconds, stop_event=None):
    if seconds <= 0:
        return
    if stop_event is not None:
        if stop_event.wait(seconds):
            raise JobCancelled('Cancelled')
    else:
        time.sleep(seconds)


def _is_bot_ua(ua):
    low = (ua or '').lower()
    return (not low) or any(t in low for t in ('luna', 'bot', 'archive', 'crawler', 'spider', 'python', 'urllib'))


class CrawlClient:
    """Retrying, stealth-capable HTTP client with optional proxy chain rotation."""

    def __init__(self, crawl_cfg=None, stop_event=None, log=print):
        from core.config import load_config, DEFAULT_CONFIG
        cfg = dict(load_config()['crawl'])
        if crawl_cfg:
            cfg.update(crawl_cfg)
        self.cfg = cfg
        self.stop_event = stop_event
        self.log = log or (lambda *_: None)
        self.user_agent = (cfg.get('user_agent') or DEFAULT_CONFIG['crawl']['user_agent']).strip()
        self.delay = clamp_float(cfg.get('delay_sec'), 0.8, 0.0, 30.0)
        self.timeout = int(clamp_float(cfg.get('timeout_sec'), 20, 5, 120))
        self.bypass = as_bool(cfg.get('bypass_antibot'), True)
        self.challenge_plugin = get_challenge_plugin(cfg.get('challenge_plugin'))
        self.retries = int(clamp_float(cfg.get('retry_max'), 3, 0, 8))
        raw_proxy = cfg.get('proxy_chain') or cfg.get('proxy') or ''
        self.proxies = parse_proxy_chain(raw_proxy)
        self._proxy_idx = 0
        self._openers = {}
        self.jar = CookieJar()

    def _check_stop(self):
        if self.stop_event is not None and self.stop_event.is_set():
            raise JobCancelled('Cancelled')

    def sleep(self, seconds=None):
        _sleep(self.delay if seconds is None else seconds, self.stop_event)

    def _opener_for(self, proxy):
        key = proxy or ''
        if key in self._openers:
            return self._openers[key]
        handlers = [urllib.request.HTTPCookieProcessor(self.jar)]
        if proxy:
            handlers.append(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
        opener = urllib.request.build_opener(*handlers)
        self._openers[key] = opener
        return opener

    def _next_proxy(self):
        if not self.proxies:
            return ''
        px = self.proxies[self._proxy_idx % len(self.proxies)]
        self._proxy_idx += 1
        return px

    def _headers(self, attempt, extra=None, referer=None, asset=False):
        hdrs = {}
        if self.bypass:
            prof = _PROFILES[(attempt + random.randrange(len(_PROFILES))) % len(_PROFILES)]
            hdrs.update(prof)
            if not _is_bot_ua(self.user_agent):
                hdrs['User-Agent'] = self.user_agent
            hdrs['Accept-Encoding'] = 'gzip, deflate'
        else:
            hdrs['User-Agent'] = self.user_agent
            hdrs['Accept'] = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
        if referer:
            # Same-origin subresource hints defeat most hotlink/WAF asset blocks.
            hdrs['Referer'] = referer
            hdrs['Sec-Fetch-Site'] = 'same-origin'
            hdrs.pop('Sec-Fetch-User', None)
            if asset:
                hdrs['Sec-Fetch-Dest'] = 'image'
                hdrs['Sec-Fetch-Mode'] = 'no-cors'
        if extra:
            hdrs.update({k: v for k, v in extra.items() if v})
        return hdrs

    def _backoff(self, attempt, headers=None):
        base = min(8.0, 0.5 * (2 ** attempt))
        wait = base + random.uniform(0, 0.35)
        if headers is not None:
            wait = _retry_after_seconds(headers, wait)
        self.log(f'↻ Retry backoff {wait:.1f}s (attempt {attempt + 1})')
        _sleep(wait, self.stop_event)

    def fetch(self, url, timeout=None, max_bytes=None, headers=None, referer=None, asset=False):
        """GET url with retries. Returns FetchResult; raises HTTPError/ChallengeError/JobCancelled."""
        timeout = timeout or self.timeout
        attempt = 0
        challenge_left = 3 if self.bypass else 0
        last_exc = None
        while True:
            self._check_stop()
            proxy = self._next_proxy() if attempt else (self.proxies[0] if self.proxies else '')
            opener = self._opener_for(proxy)
            req = urllib.request.Request(url, headers=self._headers(attempt, headers, referer, asset))
            give_up = False
            try:
                with opener.open(req, timeout=timeout) as resp:
                    status = getattr(resp, 'status', 200) or 200
                    rh = resp.headers
                    raw = resp.read(max_bytes) if max_bytes else resp.read()
                    final_url = resp.geturl() or url
                body = _decompress(raw, rh)
                ct = _header_get(rh, 'Content-Type') or 'application/octet-stream'
                text = decode_body(body, ct, rh) if any(t in ct.lower() for t in ('text', 'html', 'xml', 'json', 'javascript', 'css')) else ''
                if self.bypass and is_challenge(status, rh, text):
                    event = self.challenge_plugin.on_challenge(url, status, 'challenge page')
                    if event.action == 'session_required':
                        exc = ChallengeError(url, status, 'session handoff required')
                        exc.event = event.to_dict()
                        raise exc
                    last_exc = ChallengeError(url, status, 'challenge page')
                    if attempt < self.retries or challenge_left > 0:
                        challenge_left -= 1
                        self.log(f'[WARN] Anti-bot challenge at {url} — retrying with rotated fingerprint/proxy')
                        self._backoff(attempt, rh)
                        attempt += 1
                        continue
                    give_up = True  # raised after the except chain so it is not retried as a network error
                else:
                    return FetchResult(url, final_url, status, rh, body, text, ct)
            except urllib.error.HTTPError as e:
                status = e.code
                rh = e.headers
                try:
                    raw = e.read(64 * 1024)
                except Exception:
                    raw = b''
                body = _decompress(raw, rh)
                ct = _header_get(rh, 'Content-Type') or ''
                text = decode_body(body, ct, rh) if any(t in ct.lower() for t in ('text', 'html', 'xml', 'json')) else ''
                if self.bypass and is_challenge(status, rh, text):
                    event = self.challenge_plugin.on_challenge(url, status, 'challenge page')
                    if event.action == 'session_required':
                        exc = ChallengeError(url, status, 'session handoff required')
                        exc.event = event.to_dict()
                        raise exc
                    last_exc = ChallengeError(url, status, 'challenge page')
                    if attempt < self.retries or challenge_left > 0:
                        challenge_left -= 1
                        self.log(f'[WARN] Anti-bot HTTP {status} at {url} — retrying with rotated fingerprint/proxy')
                        self._backoff(attempt, rh)
                        attempt += 1
                        continue
                    raise last_exc
                if status in RETRY_STATUS and attempt < self.retries:
                    last_exc = e
                    self.log(f'[WARN] Transient HTTP {status} at {url} — retrying')
                    self._backoff(attempt, rh)
                    attempt += 1
                    continue
                raise
            except ChallengeError:
                raise
            except JobCancelled:
                raise
            except Exception as e:
                self._check_stop()
                last_exc = e
                if attempt < self.retries:
                    self.log(f'[WARN] Network error at {url}: {e} — retrying')
                    self._backoff(attempt)
                    attempt += 1
                    continue
                raise
            if give_up:
                raise last_exc
        raise RuntimeError(f'Fetch failed: {url}')

    def discover_robots_sitemaps(self, scheme, netloc, timeout=10):
        """Read robots.txt only for Sitemap: discovery; crawl rules are not enforced."""
        sitemaps = []
        rp_url = f'{scheme}://{netloc}/robots.txt'
        try:
            res = self.fetch(rp_url, timeout=timeout, max_bytes=256 * 1024)
            rct = (res.content_type or '').lower()
            rtxt = res.text or decode_body(res.body, rct, res.headers)
            if 'html' in rct or rtxt.lstrip().lower().startswith(('<!doctype', '<html')):
                self.log('Ignored non-plaintext robots.txt (HTML catch-all)')
                return []
            for ln in rtxt.splitlines():
                if ln.lower().startswith('sitemap:'):
                    sm = ln.split(':', 1)[1].strip()
                    if sm.startswith(('http://', 'https://')):
                        sitemaps.append(sm)
        except Exception:
            pass
        return sitemaps
