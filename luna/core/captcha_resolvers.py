"""
core/captcha_resolvers.py — CAPTCHA-solving API adapters for Luna challenges.

Stdlib-only (urllib), matching the project's zero-extra-dependency HTTP style.
Primary target is Cloudflare Turnstile (managed / non-interactive widgets);
reCAPTCHA v2/v3 and hCapture-style challenges are mapped when detected.

Supported providers (see core.config.CAPTCHA_PROVIDERS):
  upgradein  — local CapSolver-compatible solver, ~$0.75/1k Turnstile (default)
  2captcha   — api.2captcha.com   (human+AI hybrid, ~$1.45/1k Turnstile)
  capsolver  — api.capsolver.com  (AI-first, ~$1.00-1.20/1k Turnstile, fastest)
  yescaptcha — api.yescaptcha.com (AI, ~$0.80/1k Turnstile, cheapest cloud)
  capmonster — api.capmonster.cloud (AI, ~$1.30/1k Turnstile)
  custom     — your own 2Captcha-compatible endpoint (set base_url)

Typical flow for a Turnstile interstitial:
  1. CrawlClient detects the challenge page (core.crawl_net.is_challenge).
  2. CaptchaSolverPlugin (core.challenge_plugins) calls solve_turnstile().
  3. The returned token is POSTed back as `cf-turnstile-response` so the
     site can set its `cf_clearance` cookie; the crawler then retries.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# Provider endpoint defaults. `task_types` maps detected challenge kind to the
# provider-specific task type string.
PROVIDER_DEFAULTS = {
    'upgradein': {
        'label': 'UpgradeIn Local',
        # Plain HTTP on a bare IP: the local solver serves no TLS, so the
        # clientKey travels unencrypted. Override base_url with an HTTPS
        # endpoint (reverse tunnel/proxy) or rotate the key if that matters.
        'base_url': 'http://149.41.200.200:8082',
        'task_types': {'turnstile': 'TurnstileTaskProxyless',
                       'recaptcha_v2': 'ReCaptchaV2TaskProxyless',
                       'recaptcha_v3': 'ReCaptchaV3TaskProxyless',
                       'hcaptcha': 'HCaptchaTaskProxyless'},
        'balance_path': '/getBalance',
        'docs': 'http://149.41.200.200:8082',
    },
    '2captcha': {
        'label': '2Captcha',
        'base_url': 'https://api.2captcha.com',
        'task_types': {'turnstile': 'TurnstileTaskProxyless',
                       'recaptcha_v2': 'NoCaptchaTaskProxyless',
                       'recaptcha_v3': 'RecaptchaV3TaskProxyless',
                       'hcaptcha': 'HCaptchaTaskProxyless'},
        'balance_path': '/getBalance',
        'docs': 'https://docs.2captcha.com',
    },
    'capsolver': {
        'label': 'CapSolver',
        'base_url': 'https://api.capsolver.com',
        'task_types': {'turnstile': 'TurnstileTaskProxyless',
                       'recaptcha_v2': 'ReCaptchaV2TaskProxyless',
                       'recaptcha_v3': 'ReCaptchaV3TaskProxyless',
                       'hcaptcha': 'HCaptchaTaskProxyless'},
        'balance_path': '/getBalance',
        'docs': 'https://docs.capsolver.com',
    },
    'yescaptcha': {
        'label': 'YesCaptcha',
        'base_url': 'https://api.yescaptcha.com',
        'task_types': {'turnstile': 'TurnstileTaskProxyless',
                       'recaptcha_v2': 'NoCaptchaTaskProxyless',
                       'recaptcha_v3': 'RecaptchaV3TaskProxyless',
                       'hcaptcha': 'HCaptchaTaskProxyless'},
        'balance_path': '/getBalance',
        'docs': 'https://docs.yescaptcha.com',
    },
    'capmonster': {
        'label': 'CapMonster Cloud',
        'base_url': 'https://api.capmonster.cloud',
        'task_types': {'turnstile': 'TurnstileTaskProxyless',
                       'recaptcha_v2': 'NoCaptchaTaskProxyless',
                       'recaptcha_v3': 'RecaptchaV3TaskProxyless',
                       'hcaptcha': 'HCaptchaTaskProxyless'},
        'balance_path': '/getBalance',
        'docs': 'https://capmonster.cloud',
    },
    'custom': {
        'label': 'Custom (2Captcha-compatible)',
        'base_url': '',  # required; set via cfg base_url or api base override
        'task_types': {'turnstile': 'TurnstileTaskProxyless',
                       'recaptcha_v2': 'NoCaptchaTaskProxyless',
                       'recaptcha_v3': 'RecaptchaV3TaskProxyless',
                       'hcaptcha': 'HCaptchaTaskProxyless'},
        'balance_path': '/getBalance',
        'docs': '',
    },
}


class CaptchaSolverError(RuntimeError):
    """Raised when a solving API rejects the task or never returns a token."""


def detect_captcha_kind(html_text):
    """Classify a challenge page as turnstile / recaptcha_v2 / recaptcha_v3 / hcaptcha."""
    low = (html_text or '')[:40000].lower()
    if 'cf-turnstile' in low or 'challenges.cloudflare.com/turnstile' in low:
        return 'turnstile'
    if 'g-recaptcha-v3' in low or 'recaptcha v3' in low or ('grecaptcha.render' in low and 'invisible' in low):
        return 'recaptcha_v3'
    if 'g-recaptcha' in low or 'recaptcha/api.js' in low:
        return 'recaptcha_v2'
    if 'h-captcha' in low or 'hcaptcha.com' in low:
        return 'hcaptcha'
    return 'turnstile'  # default: most anti-bot interstitials today are Turnstile


def _post_json(url, payload, timeout=30):
    """POST JSON and parse the JSON reply; raises CaptchaSolverError on transport failure."""
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST', headers={
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': 'Luna-CaptchaResolver/1.0',
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
    except urllib.error.HTTPError as e:
        body = ''
        try:
            body = e.read().decode('utf-8', errors='replace')[:300]
        except Exception:
            pass
        raise CaptchaSolverError(f'HTTP {e.code} from {urllib.parse.urlparse(url).hostname}: {body}')
    except (urllib.error.URLError, OSError) as e:
        raise CaptchaSolverError(f'Network error contacting solver API: {e}')
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise CaptchaSolverError(f'Non-JSON reply from solver API: {raw[:200]}')


def _extract_token(solution):
    """Pull the solved token out of whichever field the provider uses."""
    if not isinstance(solution, dict):
        return str(solution or '')
    for key in ('token', 'gRecaptchaResponse', 'text', 'value'):
        val = solution.get(key)
        if val:
            return str(val)
    return ''


class CaptchaResolver:
    """One solving provider. Subclasses only override endpoint quirks if needed."""

    name = 'custom'

    def __init__(self, api_key, base_url='', cfg=None):
        self.api_key = (api_key or '').strip()
        cfg = dict(cfg or {})
        defaults = PROVIDER_DEFAULTS.get(self.name, PROVIDER_DEFAULTS['custom'])
        self.base_url = (base_url or cfg.get('base_url') or defaults['base_url']).rstrip('/')
        self.task_types = dict(defaults['task_types'])
        self.task_types.update(cfg.get('task_types') or {})
        self.balance_path = defaults['balance_path']
        if not self.api_key:
            raise CaptchaSolverError(f'No API key configured for {defaults["label"]}.')
        if not self.base_url and self.name == 'custom':
            raise CaptchaSolverError('Custom provider requires a base_url.')

    # ---- provider API surface -------------------------------------------------
    def create_task(self, sitekey, pageurl, kind='turnstile', **extra):
        task = {
            'type': self.task_types.get(kind, self.task_types['turnstile']),
            'websiteURL': pageurl,
            'websiteKey': sitekey,
        }
        task.update(extra)
        reply = _post_json(self.base_url + '/createTask',
                           {'clientKey': self.api_key, 'task': task})
        err = reply.get('errorId', 0)
        if err:
            raise CaptchaSolverError(f'createTask error {err}: {reply.get("errorDescription", "")}')
        task_id = reply.get('taskId') or reply.get('task_id')
        if not task_id:
            raise CaptchaSolverError(f'createTask returned no taskId: {str(reply)[:200]}')
        return task_id

    def get_result(self, task_id):
        reply = _post_json(self.base_url + '/getTaskResult',
                           {'clientKey': self.api_key, 'taskId': task_id})
        err = reply.get('errorId', 0)
        if err:
            raise CaptchaSolverError(f'getTaskResult error {err}: {reply.get("errorDescription", "")}')
        status = str(reply.get('status', '')).lower()
        if status in ('ready', 'completed', 'solved'):
            return _extract_token(reply.get('solution') or {})
        if status in ('processing', 'pending', 'in_progress'):
            return ''
        raise CaptchaSolverError(f'Unexpected solver status "{status}".')

    def solve(self, sitekey, pageurl, kind='turnstile', timeout=120, poll_interval=4.0, **extra):
        """Create a task and poll until a token arrives (or timeout). Returns the token."""
        task_id = self.create_task(sitekey, pageurl, kind=kind, **extra)
        deadline = time.time() + max(20, int(timeout or 120))
        while time.time() < deadline:
            token = self.get_result(task_id)
            if token:
                return token
            time.sleep(min(poll_interval, max(0.5, deadline - time.time())))
        raise CaptchaSolverError(f'Solver timed out after {timeout}s (taskId {task_id}).')

    def check_balance(self):
        """Return {'ok', 'balance', 'currency', 'message'} — used by the UI Test button."""
        try:
            reply = _post_json(self.base_url + self.balance_path, {'clientKey': self.api_key})
        except CaptchaSolverError as e:
            return {'ok': False, 'message': str(e)}
        err = reply.get('errorId', 0)
        if err:
            return {'ok': False, 'message': f'API error {err}: {reply.get("errorDescription", "")}'}
        bal = reply.get('balance', reply.get('balanceAmount'))
        cur = reply.get('currency', reply.get('currencyName') or 'USD')
        return {'ok': True, 'balance': bal, 'currency': cur,
                'message': f'Connected to {PROVIDER_DEFAULTS[self.name]["label"]}'
                           + (f' — balance {bal} {cur}' if bal is not None else '')}


class UpgradeInResolver(CaptchaResolver):
    name = 'upgradein'
    # Local CapSolver-compatible solver: POST /createTask, /getTaskResult and
    # /getBalance with clientKey in the JSON body. Its REST extras
    # (/api/v1/quota, /api/v1/proxy, /api/v1/captcha/status, ...) are optional
    # and not needed for the solving flow.


class TwoCaptchaResolver(CaptchaResolver):
    name = '2captcha'


class CapSolverResolver(CaptchaResolver):
    name = 'capsolver'
    # CapSolver capitalises "Ready" — handled by the generic status check.


class YesCaptchaResolver(CaptchaResolver):
    name = 'yescaptcha'


class CapMonsterResolver(CaptchaResolver):
    name = 'capmonster'


class CustomResolver(CaptchaResolver):
    name = 'custom'


RESOLVER_CLASSES = {
    'upgradein': UpgradeInResolver,
    '2captcha': TwoCaptchaResolver,
    'capsolver': CapSolverResolver,
    'yescaptcha': YesCaptchaResolver,
    'capmonster': CapMonsterResolver,
    'custom': CustomResolver,
}


def get_resolver(provider=None, api_key=None, cfg=None):
    """Build a resolver from an explicit provider/key or from Luna's captcha config."""
    if cfg is None:
        from core.config import load_config
        cfg = dict(load_config().get('captcha') or {})
    provider = (provider or cfg.get('provider') or 'upgradein').strip().lower()
    cls = RESOLVER_CLASSES.get(provider)
    if cls is None:
        raise CaptchaSolverError(f'Unknown captcha provider "{provider}". '
                                 f'Choose one of: {", ".join(RESOLVER_CLASSES)}.')
    key = api_key if api_key is not None else cfg.get('api_key')
    return cls(key, base_url=cfg.get('base_url', ''), cfg=cfg)


def solve_turnstile(sitekey, pageurl, kind=None, provider=None, api_key=None,
                    timeout=None, base_url='', log=None):
    """Solve a Turnstile (or other detected) challenge and return the response token.

    Reads provider/API key/timeout from Luna's `captcha` config section unless
    overridden. `kind` defaults to detect_captcha_kind(pageurl-html) hints; pass
    'turnstile' explicitly when known. `base_url` overrides the provider endpoint
    (required for the 'custom' provider, or to point a built-in provider at an
    HTTPS mirror when its default is plain HTTP).
    """
    from core.config import load_config
    cfg = dict(load_config().get('captcha') or {})
    timeout = timeout or cfg.get('timeout_sec') or 120
    if base_url:
        cfg['base_url'] = base_url
    elif provider:
        # Explicit provider choice: use that provider's default endpoint even
        # if disk config carries a stale base_url saved by another provider
        # (e.g. a 'custom' endpoint left over after switching to a built-in).
        cfg['base_url'] = ''
    resolver = get_resolver(provider=provider, api_key=api_key, cfg=cfg)
    if not kind:
        kind = 'turnstile'
    if log:
        log(f'[CAPTCHA] Solving {kind} challenge at {pageurl} via {resolver.name}…')
    token = resolver.solve(sitekey, pageurl, kind=kind, timeout=timeout)
    if log:
        log(f'[CAPTCHA] Solved {kind} challenge via {resolver.name} '
            f'(token {token[:12]}…, {len(token)} chars).')
    return token


def extract_turnstile_sitekey(html_text):
    """Find the Turnstile sitekey on a challenge page (data-sitekey or JS config)."""
    text = html_text or ''
    m = re.search(r'data-sitekey\s*=\s*["\']([0-9A-Za-z_-]{20,})["\']', text)
    if m:
        return m.group(1)
    m = re.search(r'sitekey\s*[:=]\s*["\']([0-9A-Za-z_-]{20,})["\']', text)
    if m:
        return m.group(1)
    m = re.search(r'turnstile[^"\']{0,80}["\']([0-9A-Za-z_-]{20,})["\']', text, re.I)
    if m:
        return m.group(1).strip()
    return ''


def test_captcha_provider(provider=None, api_key=None, base_url=''):
    """Validate credentials with a balance/health call. Returns a JSON-safe dict."""
    cfg = {'provider': provider, 'api_key': api_key, 'base_url': base_url}
    try:
        resolver = get_resolver(cfg=cfg)
    except CaptchaSolverError as e:
        return {'ok': False, 'error': str(e)}
    result = resolver.check_balance()
    result.setdefault('provider', resolver.name)
    result['label'] = PROVIDER_DEFAULTS[resolver.name]['label']
    return result
