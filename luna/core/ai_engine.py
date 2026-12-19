"""
core/ai_engine.py — Zero-dependency multi-provider AI organizer for Luna.
Supports Gemini, OpenAI, OpenRouter, Groq, DeepSeek, local Ollama, and Custom endpoints.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from core.config import AI_PROVIDER_DEFAULTS, load_config


def _extract_json_block(text):
    s = (text or '').strip()
    if s.startswith('```'):
        s = re.sub(r'^```[a-zA-Z]*\s*', '', s)
        s = re.sub(r'\s*```$', '', s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        m = re.search(r'\{[\s\S]*\}', s)
        if m:
            return json.loads(m.group(0))
        raise


def ai_call(ai_cfg, system_prompt, user_prompt, timeout=90):
    cfg = dict(load_config()['ai'])
    if ai_cfg:
        tmp = dict(ai_cfg)
        if tmp.get('api_key') == '__KEEP__':
            tmp['api_key'] = cfg.get('api_key', '')
        cfg.update(tmp)

    provider = (cfg.get('provider') or 'gemini').lower()
    pdef = AI_PROVIDER_DEFAULTS.get(provider, AI_PROVIDER_DEFAULTS['custom'])
    api_key = (cfg.get('api_key') or '').strip()
    base_url = (cfg.get('base_url') or pdef['base_url']).rstrip('/')
    model = (cfg.get('model') or pdef['model']).strip()

    if not model:
        raise ValueError('AI model name is required in AI Settings.')
    if pdef['needs_key'] and not api_key:
        raise ValueError(f'API key is required for provider "{provider}". Configure it in AI Settings.')

    if provider == 'gemini':
        url = f'{base_url}/models/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(api_key)}'
        body = {
            'systemInstruction': {'parts': [{'text': system_prompt}]},
            'contents': [{'role': 'user', 'parts': [{'text': user_prompt}]}],
            'generationConfig': {'temperature': 0.2, 'responseMimeType': 'application/json'},
        }
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'Luna-Archiver/1.0'}
        req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f'Gemini HTTP {e.code}: {e.read().decode("utf-8", errors="replace")[:350]}')
        cands = data.get('candidates') or []
        if not cands:
            raise RuntimeError('Gemini returned no candidates.')
        parts = (cands[0].get('content') or {}).get('parts') or []
        return _extract_json_block(''.join(p.get('text', '') for p in parts))

    if not base_url:
        raise ValueError('Base URL is required for custom provider.')
    url = base_url if base_url.endswith('/chat/completions') else (base_url + '/chat/completions')
    body = {
        'model': model,
        'temperature': 0.2,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_prompt},
        ],
    }
    if provider in ('openai', 'groq', 'deepseek', 'openrouter'):
        body['response_format'] = {'type': 'json_object'}
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'User-Agent': 'OpenAI/Python 1.50.0',
    }
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    if provider == 'openrouter':
        headers['HTTP-Referer'] = 'http://127.0.0.1:8789'
        headers['X-Title'] = 'Luna Web Archive Studio'

    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'), headers=headers, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f'{provider} HTTP {e.code}: {e.read().decode("utf-8", errors="replace")[:350]}')
    choices = data.get('choices') or []
    if not choices:
        raise RuntimeError(f'{provider} returned no choices.')
    return _extract_json_block((choices[0].get('message') or {}).get('content') or '')


def ai_test_connection(ai_cfg=None):
    res = ai_call(
        ai_cfg,
        'Return JSON: {"status":"ok","note":"connected"}',
        'Ping test. Reply with JSON.',
        timeout=25,
    )
    cfg = dict(load_config()['ai'])
    if ai_cfg:
        cfg.update({k: v for k, v in ai_cfg.items() if k != 'api_key'})
    return {'ok': True, 'provider': cfg.get('provider'), 'model': cfg.get('model'), 'reply': res}


def ai_stitch_and_organize(pages, ai_cfg=None, mode='wiki', log=None):
    """
    Use AI to organize pages into categories/modules, write crisp summaries,
    and discover semantic cross-links ("related") between pages.
    pages: list of {slug, title, excerpt, headings}
    Returns {categories: [...], pages: {slug: {categories: [...], summary: str, related: [slug, ...]}}}
    """
    cfg = dict(load_config()['ai'])
    if ai_cfg:
        tmp = dict(ai_cfg)
        if tmp.get('api_key') == '__KEEP__':
            tmp['api_key'] = cfg.get('api_key', '')
        cfg.update(tmp)

    batch_size = max(8, min(50, int(cfg.get('batch_size') or 25)))
    custom = (cfg.get('custom_prompt') or '').strip()
    all_slugs = [p['slug'] for p in pages]
    slug_set = set(all_slugs)
    title_index = [{'slug': p['slug'], 'title': p['title'][:90]} for p in pages[:120]]

    discovered_cats = []
    page_out = {}
    total_batches = (len(pages) + batch_size - 1) // batch_size

    for b in range(total_batches):
        chunk = pages[b * batch_size: (b + 1) * batch_size]
        if log:
            log(f'✨ AI organizing batch {b + 1}/{total_batches} ({len(chunk)} pages)…')

        compact = [
            {
                'slug': p['slug'],
                'title': p['title'][:120],
                'headings': (p.get('headings') or [])[:5],
                'excerpt': (p.get('excerpt') or '')[:260],
            }
            for p in chunk
        ]

        role_desc = (
            'You are an expert curriculum designer organizing offline study lessons. '
            'Group lessons into clear Module names, write a crisp 1-2 sentence study takeaway per lesson, '
            'and link up to 3 related lesson slugs.'
            if mode == 'lms' else
            'You are an expert archivist stitching standalone web pages into a cohesive offline wiki. '
            'Create 3 to 8 concise categories (1-3 words each), write a crisp 1-sentence summary per page, '
            'and connect each page to up to 4 semantically related page slugs from the catalog.'
        )
        prev_cats_note = (
            f' Reuse these categories where appropriate: {json.dumps(discovered_cats)}.'
            if discovered_cats else ''
        )
        sys_p = (
            role_desc + prev_cats_note + (f' User instructions: {custom}' if custom else '') +
            ' Respond ONLY with valid JSON: '
            '{"categories": ["Cat A"], "pages": {"<slug>": {"categories": ["Cat A"], "summary": "...", "related": ["other_slug"]}}}'
        )
        usr_p = (
            'Full catalog slugs & titles (use ONLY these slugs in "related"):\n'
            + json.dumps(title_index, ensure_ascii=False)
            + '\n\nPages to organize in this batch:\n'
            + json.dumps(compact, ensure_ascii=False)
        )

        res = ai_call(cfg, sys_p, usr_p)
        for c in (res.get('categories') or []):
            cs = str(c).strip()
            if cs and not any(x.lower() == cs.lower() for x in discovered_cats):
                discovered_cats.append(cs)

        canon = {c.lower(): c for c in discovered_cats}
        for slug, info in (res.get('pages') or {}).items():
            if slug not in slug_set or not isinstance(info, dict):
                continue
            cats = []
            for c in (info.get('categories') or []):
                cs = str(c).strip()
                if not cs:
                    continue
                if cs.lower() not in canon:
                    canon[cs.lower()] = cs
                    discovered_cats.append(cs)
                val = canon[cs.lower()]
                if val not in cats:
                    cats.append(val)
            rel = [r for r in (info.get('related') or []) if isinstance(r, str) and r in slug_set and r != slug][:5]
            page_out[slug] = {
                'categories': cats,
                'summary': str(info.get('summary') or '').strip()[:300],
                'related': rel,
            }

    return {'categories': discovered_cats, 'pages': page_out}
