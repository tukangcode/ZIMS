"""Bounded site size/scope planning via sitemap discovery and a small HTML sample."""
import collections
import math
import threading
import time
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from lxml import html
from core.crawl_net import CrawlClient, canonical_url, ChallengeError
from core.zim_builder import JobCancelled
from engines.m2_warc_mirror.warc_mirror import (
    _normalize_prefix_path,_url_matches_prefix,_host_in_scope,_is_excluded_url,
    _parse_exclude_patterns,DEFAULT_EXCLUDES,
)


class _Budget:
    def __init__(self,stop,seconds=75):
        self.stop=stop or threading.Event()
        self.until=time.monotonic()+seconds
    def is_set(self):
        return self.stop.is_set() or time.monotonic()>=self.until
    def wait(self,seconds):
        return self.stop.wait(max(0,min(seconds,self.until-time.monotonic()))) or self.is_set()


def estimate_site(url,full=False,include_subdomains=False,prefix_filter='',lock_to_start_path=True,
                  exclude_patterns='',limit=24,stop_event=None):
    """No assets downloaded, no JS execution. Count discovered URLs and sample HTML bytes."""
    url=canonical_url((url or '').strip())
    p=urllib.parse.urlsplit(url)
    if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or len(url)>2048:
        raise ValueError('Enter a valid HTTP(S) website URL')
    limit=max(1,min(40,int(limit)))
    budget=_Budget(stop_event)
    # Independent request budget, with the configured polite delay and explicit stop on challenge.
    client=CrawlClient(dict(retry_max=0,challenge_plugin='disabled'),stop_event=budget,log=lambda *_:None)
    host=p.hostname
    prefix=_normalize_prefix_path(url,prefix_filter,lock_to_start_path=lock_to_start_path)
    excludes=_parse_exclude_patterns(exclude_patterns) if exclude_patterns else list(DEFAULT_EXCLUDES)
    warnings=[]

    def in_scope(raw, pages=True):
        try:
            u=urllib.parse.urlsplit(raw)
            if (u.scheme not in ('http','https') or not u.hostname or u.username or u.password
                    or not _host_in_scope(u.hostname,host,full and include_subdomains)):
                return False
            if pages:
                if _is_excluded_url(raw,excludes):return False
                if not full and not _url_matches_prefix(raw,host,prefix):return False
                if u.path.lower().endswith(('.pdf','.zip','.mp4','.mp3','.jpg','.png','.gif','.webp','.css','.js','.svg','.xml','.gz')):return False
            return True
        except ValueError:
            return False

    def request(raw,max_bytes):
        if budget.is_set():raise JobCancelled('Estimate cancelled or timed out')
        timeout=max(1,min(8,client.timeout,int(budget.until-time.monotonic())))
        res=client.fetch(raw,timeout=timeout,max_bytes=max_bytes)
        client.sleep(max(0.2,client.delay))
        return res

    found_sitemap=set(); visited_maps=set(); incomplete=False; map_queue=collections.deque()
    try:
        for hint in client.discover_robots_sitemaps(p.scheme,p.netloc):
            if in_scope(hint,pages=False):map_queue.append(hint)
        map_queue.append(f'{p.scheme}://{p.netloc}/sitemap.xml')
        while map_queue and len(visited_maps)<8 and len(found_sitemap)<5000:
            target=map_queue.popleft()
            if target in visited_maps or not in_scope(target,pages=False):continue
            visited_maps.add(target)
            try:
                r=request(target,2*1024*1024)
                if not in_scope(r.final_url,pages=False):continue
                doc=ET.fromstring(r.body)
                tag=doc.tag.rsplit('}',1)[-1]
                for elem in list(doc):
                    if elem.tag.rsplit('}',1)[-1] not in ('sitemap','url'):continue
                    loc=next((str(child.text or '').strip() for child in elem if child.tag.rsplit('}',1)[-1]=='loc'),'')
                    if not loc:continue
                    if tag=='sitemapindex':
                        if in_scope(loc,pages=False) and len(map_queue)<40:map_queue.append(loc)
                    elif tag=='urlset':
                        loc=canonical_url(loc)
                        if in_scope(loc):found_sitemap.add(loc)
                        if len(found_sitemap)>=5000:incomplete=True;break
            except urllib.error.HTTPError as e:
                if e.code!=404:incomplete=True
            except (JobCancelled,ChallengeError):
                raise
            except Exception:
                incomplete=True
        if map_queue:incomplete=True
    except JobCancelled:
        if stop_event and stop_event.is_set():raise
        incomplete=True;warnings.append('Sitemap scan timed out.')
    except ChallengeError:
        incomplete=True;warnings.append('Site challenge encountered while reading sitemaps. Scan stopped.')
        return dict(sampled_pages=0,discovered_pages=len(found_sitemap),sitemap_urls=len(found_sitemap),sitemap_incomplete=True,
                    sample_depth=0,suggested_depth=1,suggested_pages=max(1,min(10000,len(found_sitemap))),html_estimate_bytes=None,
                    suggested_mb=100,more_links=True,warnings=warnings)

    pending=collections.deque([(url,0)])
    discovered={url}; attempted=set(); html_bytes=[]; deepest=0; more_links=False
    try:
        while pending and len(attempted)<limit:
            target,depth=pending.popleft()
            if target in attempted:continue
            attempted.add(target)
            if not in_scope(target):continue
            try:
                res=request(target,512*1024)
                if not in_scope(res.final_url) or 'html' not in (res.content_type or '').lower():continue
                html_bytes.append(len(res.body))
                deepest=max(deepest,depth)
                doc=html.fromstring(res.body)
                for link in doc.xpath('//a[@href]/@href'):
                    try:next_url=canonical_url(urllib.parse.urljoin(res.final_url,link))
                    except ValueError:continue
                    if not in_scope(next_url) or next_url in discovered:continue
                    if len(discovered)>=5000:more_links=True;break
                    discovered.add(next_url)
                    if depth<4:pending.append((next_url,depth+1))
                    else:more_links=True
            except (JobCancelled,ChallengeError):raise
            except urllib.error.HTTPError:continue
            except Exception:continue
    except JobCancelled:
        if stop_event and stop_event.is_set():raise
        warnings.append('HTML sample timed out.')
        more_links=True
    except ChallengeError:
        warnings.append('Site challenge encountered. Scan stopped.')
        more_links=True
    more_links=more_links or bool(pending)
    known=len(discovered|found_sitemap)
    # Sitemap is a known set of published URLs, not necessarily the entire site.
    suggested_pages=max(1,min(10000 if full else 5000,known if not more_links and not incomplete
                             else max(40,known*2)))
    depth=max(0,min(15 if full else 8,deepest+(1 if more_links else 0)))
    if full and found_sitemap:depth=max(1,depth)
    html_estimate=round(sum(html_bytes)/len(html_bytes)*suggested_pages) if html_bytes else None
    # Starting budget, not a total-site prediction: assets, WARC and temporary ZIMs vary.
    suggested_mb=max(100,min(50000,math.ceil((html_estimate or 0)*5/1_000_000)))
    return dict(sampled_pages=len(html_bytes),discovered_pages=known,sitemap_urls=len(found_sitemap),
                sitemap_incomplete=incomplete,sample_depth=deepest,suggested_depth=depth,
                suggested_pages=suggested_pages,html_estimate_bytes=html_estimate,
                suggested_mb=suggested_mb,more_links=more_links,warnings=warnings)
