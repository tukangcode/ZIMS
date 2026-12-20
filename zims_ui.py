"""Embed the offline UI dictionary before any studio loads user content."""
from functools import lru_cache
from pathlib import Path

_assets = Path(__file__).resolve().parent / 'assets'


@lru_cache(maxsize=1)
def _script():
    messages = (_assets / 'locales.json').read_bytes().replace(b'<', b'\\u003c')
    return (_assets / 'localize.js').read_bytes().replace(b'/*MESSAGES*/{}', messages)


def render_ui(page):
    return page.replace(b'/*ZIMS_LOCALIZATION*/', _script(), 1)
