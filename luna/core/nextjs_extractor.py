"""
core/nextjs_extractor.py — Pure-Python Next.js RSC Flight & __NEXT_DATA__ extractor.

Decodes Next.js App Router (`self.__next_f.push([1, "..."])`) Flight streams using exact
UTF-8 byte-offset slicing and Pages Router (`__NEXT_DATA__`) JSON payloads, resolving `$ref`
references into structured courses, lessons, exercises, quizzes, and internal href routes.
"""
import html as html_mod
import json
import re

from core.config import slugify

_NEXT_F_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', re.S)
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.S | re.I
)
_CHUNK_HDR_RE = re.compile(rb'([0-9a-fA-F]+):')
_HTML_BLOCK_RE = re.compile(r'<\s*(?:p|div|ol|ul|li|h[1-6]|pre|blockquote|table|br)\b', re.I)


def parse_flight_chunks(html_text):
    """Parse Next.js RSC Flight chunks + __NEXT_DATA__ JSON into a dict of chunks."""
    chunks = {}
    pushes = _NEXT_F_RE.findall(html_text or '')
    if pushes:
        parts = []
        for lit in pushes:
            try:
                parts.append(json.loads(lit))
            except Exception:
                pass
        stream = ''.join(parts)
        raw_b = stream.encode('utf-8')
        i, n = 0, len(raw_b)
        while i < n:
            m = _CHUNK_HDR_RE.match(raw_b[i:i + 18])
            if not m:
                nl = raw_b.find(b'\n', i)
                i = n if nl < 0 else nl + 1
                continue
            cid = m.group(1).decode('ascii')
            i += len(m.group(0))
            if i < n and raw_b[i:i + 1] == b'T':
                comma = raw_b.find(b',', i)
                if comma < 0:
                    break
                try:
                    tlen = int(raw_b[i + 1:comma].decode('ascii'), 16)
                except ValueError:
                    nl = raw_b.find(b'\n', i)
                    i = n if nl < 0 else nl + 1
                    continue
                i = comma + 1
                chunks[cid] = raw_b[i:i + tlen].decode('utf-8', errors='replace')
                i += tlen
            else:
                nl = raw_b.find(b'\n', i)
                raw = raw_b[i:] if nl < 0 else raw_b[i:nl]
                i = n if nl < 0 else nl + 1
                s = raw.decode('utf-8', errors='replace')
                try:
                    chunks[cid] = json.loads(s)
                except Exception:
                    chunks[cid] = s

    m_nd = _NEXT_DATA_RE.search(html_text or '')
    if m_nd:
        try:
            chunks['__NEXT_DATA__'] = json.loads(m_nd.group(1).strip())
        except Exception:
            pass

    return chunks


def resolve_ref(val, chunks, depth=0):
    """Resolve Next.js Flight `$hex` reference strings recursively up to depth 3."""
    if depth >= 3 or not isinstance(val, str):
        return val
    if val.startswith('$') and len(val) > 1 and val[1:] in chunks:
        return resolve_ref(chunks[val[1:]], chunks, depth + 1)
    return val


def _format_mixed_html(text):
    """Format mixed prose/HTML lesson text into clean HTML paragraphs without breaking existing tags."""
    s = (text or '').replace('\r\n', '\n').strip()
    if not s:
        return ''
    # Convert fenced code blocks first if present
    s = re.sub(
        r'```(?:[a-zA-Z0-9_-]*)\n([\s\S]*?)```',
        lambda m: f'<pre><code>{html_mod.escape(m.group(1).strip())}</code></pre>',
        s,
    )
    # Inline backticks outside existing tags
    s = re.sub(r'`([^`\n]+)`', lambda m: f'<code>{html_mod.escape(m.group(1))}</code>', s)

    blocks = [b.strip() for b in re.split(r'\n{2,}', s) if b.strip()]
    out = []
    for blk in blocks:
        if _HTML_BLOCK_RE.search(blk):
            out.append(blk)
        else:
            out.append('<p>' + blk.replace('\n', '<br>\n') + '</p>')
    return '\n'.join(out)


def _build_lesson_fragment(title, content_html, exercise_html, quiz_q, quiz_a, img_rel=''):
    """Build clean HTML fragment for an extracted curriculum lesson."""
    parts = []
    if img_rel:
        parts.append(
            f'<div class="luna-chap-img" style="margin-bottom:14px">'
            f'<img src="{html_mod.escape(img_rel)}" alt="{html_mod.escape(title)}" style="max-height:140px">'
            f'</div>'
        )
    if content_html:
        parts.append(f'<div class="luna-lesson-body">{content_html}</div>')
    if exercise_html:
        parts.append(
            f'<section class="luna-exercise" style="margin-top:20px;padding:14px 16px;'
            f'border-left:4px solid #4ecdc4;background:rgba(78,205,196,0.09);border-radius:8px">'
            f'<h3 style="margin:0 0 8px">Exercise</h3>{exercise_html}</section>'
        )
    if quiz_q or quiz_a:
        q_html = _format_mixed_html(quiz_q) if quiz_q else ''
        a_html = _format_mixed_html(quiz_a) if quiz_a else ''
        parts.append(
            f'<details class="luna-quiz" style="margin-top:16px;padding:12px 16px;'
            f'border:1px solid rgba(124,108,246,0.4);border-radius:8px;background:rgba(124,108,246,0.08)">'
            f'<summary style="cursor:pointer;font-weight:700">Quiz &amp; Reveal Answer</summary>'
            f'<div style="margin-top:10px">{q_html}'
            + (f'<p style="margin-top:8px"><strong>Answer:</strong></p>{a_html}' if a_html else '')
            + '</div></details>'
        )
    return '\n'.join(parts)


def _find_chapter_lists(obj, found):
    if isinstance(obj, list):
        sample = [x for x in obj[:5] if isinstance(x, dict)]
        if len(sample) >= 2 and all(
            'title' in x and any(isinstance(x.get(k), list) and x.get(k) for k in ('lessons', 'items', 'articles'))
            for x in sample
        ):
            found.append(obj)
            return
        for x in obj:
            _find_chapter_lists(x, found)
    elif isinstance(obj, dict):
        for v in obj.values():
            _find_chapter_lists(v, found)


def extract_course_modules(chunks):
    """
    Detect embedded curriculum/chapter arrays in Next.js chunks and normalize them into:
    [{'module': str, 'description': str, 'image': str, 'lessons': [...]}]
    """
    found = []
    for v in chunks.values():
        _find_chapter_lists(v, found)
    if not found:
        return []

    # Pick the richest chapter list (most total lessons)
    def _lesson_list(ch):
        for k in ('lessons', 'items', 'articles'):
            val = ch.get(k)
            if isinstance(val, list) and val:
                return val
        return []

    best = max(found, key=lambda cl: sum(len(_lesson_list(c)) for c in cl if isinstance(c, dict)))
    modules = []
    for ch in best:
        if not isinstance(ch, dict):
            continue
        mod_title = str(resolve_ref(ch.get('title'), chunks) or '').strip()
        if not mod_title:
            continue
        mod_desc = str(resolve_ref(ch.get('description'), chunks) or '').strip()
        mod_img = str(resolve_ref(ch.get('image'), chunks) or '').strip()

        norm_lessons = []
        for raw_l in _lesson_list(ch):
            if not isinstance(raw_l, dict):
                continue
            ltitle = str(resolve_ref(raw_l.get('title'), chunks) or '').strip()
            if not ltitle:
                continue
            raw_content = ''
            for ck in ('lessonContent', 'content', 'body', 'html', 'markdown'):
                if raw_l.get(ck):
                    raw_content = str(resolve_ref(raw_l.get(ck), chunks) or '')
                    if raw_content:
                        break
            raw_ex = str(resolve_ref(raw_l.get('exercise'), chunks) or '').strip()
            quiz_q = str(resolve_ref(raw_l.get('quizQuestion'), chunks) or '').strip()
            quiz_a = str(resolve_ref(raw_l.get('quizAnswer'), chunks) or '').strip()
            if not (raw_content or raw_ex or quiz_q):
                continue

            lslug = str(resolve_ref(raw_l.get('slug'), chunks) or '').strip() or slugify(ltitle, 56)
            content_html = _format_mixed_html(raw_content)
            ex_html = _format_mixed_html(raw_ex)
            plain = re.sub(r'<[^>]+>', ' ', content_html + ' ' + ex_html)
            plain = re.sub(r'\s+', ' ', plain).strip()

            norm_lessons.append({
                'slug': slugify(lslug, 56),
                'title': ltitle,
                'content_html': content_html,
                'exercise_html': ex_html,
                'quiz_question': quiz_q,
                'quiz_answer': quiz_a,
                'body_html': _build_lesson_fragment(ltitle, content_html, ex_html, quiz_q, quiz_a),
                'excerpt': plain[:300],
                'plain_text': plain[:8000],
                'module_image': mod_img,
            })

        if norm_lessons:
            modules.append({
                'module': mod_title,
                'description': mod_desc,
                'image': mod_img,
                'lessons': norm_lessons,
            })

    return modules


def extract_rsc_hrefs(chunks):
    """Collect relative internal href routes embedded inside Next.js RSC payloads."""
    hrefs = []
    seen = set()

    def _walk(obj):
        if isinstance(obj, dict):
            hv = obj.get('href')
            if isinstance(hv, str) and hv.startswith('/'):
                if not hv.startswith('/_next/') and hv != '/favicon.ico' and hv not in seen:
                    seen.add(hv)
                    hrefs.append(hv)
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for x in obj:
                _walk(x)

    for v in chunks.values():
        _walk(v)
    return hrefs


def render_lesson_with_image(lesson, img_rel=''):
    """Re-render a lesson's HTML fragment with a localized module image path if available."""
    return _build_lesson_fragment(
        lesson['title'],
        lesson.get('content_html', ''),
        lesson.get('exercise_html', ''),
        lesson.get('quiz_question', ''),
        lesson.get('quiz_answer', ''),
        img_rel=img_rel,
    )


def extract_nextjs_info(html_text):
    """Inspect HTML for Next.js payloads and return extracted course modules + RSC hrefs."""
    text = html_text or ''
    is_next = ('__next_f' in text) or ('__NEXT_DATA__' in text) or ('/_next/static/' in text)
    if not is_next:
        return {'is_nextjs': False, 'course_modules': [], 'hrefs': [], 'chunks_count': 0}
    chunks = parse_flight_chunks(text)
    modules = extract_course_modules(chunks) if chunks else []
    hrefs = extract_rsc_hrefs(chunks) if chunks else []
    return {
        'is_nextjs': True,
        'course_modules': modules,
        'hrefs': hrefs,
        'chunks_count': len(chunks),
    }
