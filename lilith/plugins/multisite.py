"""yt-dlp multi-site source adapter; encoding and packaging stay in Lilith.

No provider-specific dependencies or downloaded Python plugins.
"""
import hashlib
from urllib.parse import urlsplit

ID = 'multisite'
LIST_ARGS = ('--no-flat-playlist', '--match-filter', '!is_live & !has_drm')
DOWNLOAD_ARGS = ('--ignore-config', '--match-filter', '!is_live & !has_drm',
                 '--playlist-end', '1')


def http_url(value):
    if not isinstance(value, str):
        return ''
    value = value.strip()
    try:
        u = urlsplit(value)
        if (u.scheme in ('http', 'https') and u.hostname and
                not u.username and not u.password and
                not any(c.isspace() or ord(c) < 32 for c in value)):
            return value
    except ValueError:
        pass
    return ''


def cache_id(url):
    url = http_url(url)
    return 'g_' + hashlib.sha1(url.encode('utf-8')).hexdigest()[:10] if url else None


def item_source(entry):
    """Full extraction supplies a stable webpage URL, not the ephemeral media URL."""
    if (entry.get('_type') in ('playlist', 'multi_video', 'url', 'url_transparent') or
            entry.get('is_live') or entry.get('live_status') in ('is_live', 'is_upcoming') or
            entry.get('has_drm') or entry.get('availability') in
            ('private', 'premium_only', 'subscriber_only', 'needs_auth')):
        return None
    link = http_url(entry.get('webpage_url'))
    if not link:
        return None
    return cache_id(link), link
