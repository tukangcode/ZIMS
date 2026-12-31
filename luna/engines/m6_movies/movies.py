"""
engines/m6_movies/movies.py — Method 6: Local Movies & Video Library -> Offline Cinema ZIM.

Features:
  - Scans local folders (including movie subfolders) and/or uploaded videos (.mp4, .mkv, .webm, .mov, .m4v, .avi, .ts).
  - Smart filename parsing (title + release year), FFmpeg probing (duration, resolution, codecs, embedded subtitles).
  - Auto-discovers sidecar subtitles (.vtt, .srt, .ass, .ssa) and posters (.jpg, .png, .webp),
    plus supports user-attached subtitles & custom posters per movie in the pipeline.
  - Pure-Python .srt and .ass/.ssa -> WebVTT conversion (with FFmpeg acceleration when available)
    and optional embedded subtitle stream extraction via FFmpeg.
  - Optional AI metadata auto-fill (Title, Year, Genres, Director, Synopsis) via Luna's AI engine.
  - Video pipeline modes: smart_copy (fast remux / zero re-encode when browser-ready),
    encode (universal H.264/AAC MP4 with optional resolution cap), or copy_raw (pack the original directly).
  - Packages into a rich offline Cinema ZIM with poster thumbnails, subtitle track switcher,
    runtime external subtitle loader, full-text search, and >2 GiB Windows support.
"""
import hashlib
import html as html_mod
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from core.ai_engine import ai_enrich_movies
from core.config import ASSET_ROOT, OUT_DIR, TEMPLATES_DIR, WORKSPACES, slugify
from core.zim_builder import MIMES, DirectSource, JobCancelled, package_workspace_to_zim

VIDEO_EXTS = {'.mp4', '.m4v', '.mkv', '.webm', '.mov', '.avi', '.ts'}
SUB_EXTS = {'.vtt', '.srt', '.ass', '.ssa'}
IMG_EXTS = {'.jpg', '.jpeg', '.png', '.webp'}
TEXT_SUB_CODECS = {'subrip', 'srt', 'ass', 'ssa', 'webvtt', 'mov_text', 'text', 'utf8', 'tx3g'}
BROWSER_VIDEO_CODECS = {'h264', 'avc1', 'vp8', 'vp9', 'av1'}
BROWSER_AUDIO_CODECS = {'aac', 'mp3', 'opus', 'vorbis', ''}

MOVIE_UI_THEMES = {
    'cinema':  {'mark': '🎬', 'default_mode': 'dark',  'label': 'Cinema Theater'},
    'hanime':  {'mark': '🌸', 'default_mode': 'dark',  'label': 'Hanime Video Shelf'},
    'minimal': {'mark': '▶',  'default_mode': 'light', 'label': 'Minimal Video Grid'},
}

_LANG_MAP = {
    'en': ('en', 'English'), 'eng': ('en', 'English'), 'english': ('en', 'English'),
    'id': ('id', 'Indonesian'), 'ind': ('id', 'Indonesian'), 'indo': ('id', 'Indonesian'),
    'indonesian': ('id', 'Indonesian'), 'bahasa': ('id', 'Indonesian'),
    'es': ('es', 'Spanish'), 'spa': ('es', 'Spanish'), 'spanish': ('es', 'Spanish'),
    'fr': ('fr', 'French'), 'fre': ('fr', 'French'), 'fra': ('fr', 'French'), 'french': ('fr', 'French'),
    'de': ('de', 'German'), 'ger': ('de', 'German'), 'deu': ('de', 'German'), 'german': ('de', 'German'),
    'ja': ('ja', 'Japanese'), 'jpn': ('ja', 'Japanese'), 'jp': ('ja', 'Japanese'), 'japanese': ('ja', 'Japanese'),
    'ko': ('ko', 'Korean'), 'kor': ('ko', 'Korean'), 'kr': ('ko', 'Korean'), 'korean': ('ko', 'Korean'),
    'zh': ('zh', 'Chinese'), 'chi': ('zh', 'Chinese'), 'zho': ('zh', 'Chinese'), 'chinese': ('zh', 'Chinese'),
    'ru': ('ru', 'Russian'), 'rus': ('ru', 'Russian'), 'russian': ('ru', 'Russian'),
    'pt': ('pt', 'Portuguese'), 'por': ('pt', 'Portuguese'), 'portuguese': ('pt', 'Portuguese'),
    'ar': ('ar', 'Arabic'), 'ara': ('ar', 'Arabic'), 'arabic': ('ar', 'Arabic'),
    'ms': ('ms', 'Malay'), 'may': ('ms', 'Malay'), 'msa': ('ms', 'Malay'), 'malay': ('ms', 'Malay'),
    'th': ('th', 'Thai'), 'tha': ('th', 'Thai'), 'thai': ('th', 'Thai'),
    'vi': ('vi', 'Vietnamese'), 'vie': ('vi', 'Vietnamese'), 'vietnamese': ('vi', 'Vietnamese'),
    'hi': ('hi', 'Hindi'), 'hin': ('hi', 'Hindi'), 'hindi': ('hi', 'Hindi'),
    'it': ('it', 'Italian'), 'ita': ('it', 'Italian'), 'italian': ('it', 'Italian'),
    'nl': ('nl', 'Dutch'), 'dut': ('nl', 'Dutch'), 'nld': ('nl', 'Dutch'), 'dutch': ('nl', 'Dutch'),
}

_RELEASE_NOISE_RE = re.compile(
    r'\b(?:2160p|1080p|720p|480p|360p|4k|uhd|hdr10?|dv|bluray|blu-ray|bdrip|brrip|web-?dl|webrip|hdrip|dvdrip|'
    r'x264|x265|h\.?264|h\.?265|hevc|av1|xvid|10bit|8bit|aac|ac3|eac3|dts|dd5\.?1|ddp5\.?1|atmos|truehd|flac|'
    r'remux|repack|proper|extended|unrated|directors?\.?cut|dual\.?audio|multi|subbed|dubbed|yts|yify|rarbg|'
    r'amzn|nf|dsnp|hmax|mp4|mkv)\b.*',
    re.I,
)


def find_ffmpeg():
    """Locate bundled bin/ffmpeg(.exe) or system PATH ffmpeg."""
    exe = 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'
    candidates = []
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, 'bin', exe))
        mei = getattr(sys, '_MEIPASS', '')
        if mei:
            candidates.append(os.path.join(mei, 'bin', exe))
    repo_root = os.path.dirname(ASSET_ROOT)
    candidates.append(os.path.join(repo_root, 'bin', exe))
    candidates.append(os.path.join(ASSET_ROOT, 'bin', exe))
    for cand in candidates:
        if cand and os.path.isfile(cand):
            return cand
    return shutil.which('ffmpeg') or shutil.which(exe) or ''


def _subproc_kwargs():
    kw = {'capture_output': True, 'text': True, 'encoding': 'utf-8', 'errors': 'replace'}
    if os.name == 'nt' and hasattr(subprocess, 'CREATE_NO_WINDOW'):
        kw['creationflags'] = subprocess.CREATE_NO_WINDOW
    return kw


def format_duration(seconds):
    sec = max(0, int(round(float(seconds or 0))))
    if not sec:
        return ''
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f'{h}:{m:02d}:{s:02d}' if h else f'{m}:{s:02d}'


def parse_movie_filename(filename, parent_folder=''):
    """Extract clean human-readable movie title and optional 4-digit release year."""
    stem = os.path.splitext(os.path.basename(filename or 'Untitled'))[0]
    raw = stem
    # If filename is generic like "movie.mp4" or "video.mkv", use parent folder name
    if stem.lower() in ('movie', 'video', 'film', 'main', 'feature') and parent_folder:
        raw = parent_folder

    # Strip bracketed release tags like [YTS.MX] or [1080p]
    cleaned = re.sub(r'\[[^\]]*\]', ' ', raw)
    cleaned = re.sub(r'[._]+', ' ', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()

    year = ''
    # Prefer year in parentheses like "(2010)" or standalone 4-digit year not at index 0
    ym = re.search(r'\(((?:19|20)\d{2})\)', cleaned)
    if ym:
        year = ym.group(1)
        cleaned = cleaned[:ym.start()].strip(' -_')
    else:
        for m in re.finditer(r'(?<!\d)((?:19|20)\d{2})(?!\d)', cleaned):
            if m.start() >= 2:
                year = m.group(1)
                cleaned = cleaned[:m.start()].strip(' -_(')
                break

    cleaned = _RELEASE_NOISE_RE.sub('', cleaned)
    cleaned = re.sub(r'\(\s*\)', '', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' -_.,')
    title = cleaned or re.sub(r'[._]+', ' ', stem).strip() or 'Untitled Video'
    return title[:160], year


def detect_subtitle_lang(filename, video_stem=''):
    """Infer ISO-639-1 language code and human-readable label from a subtitle filename."""
    stem = os.path.splitext(os.path.basename(filename))[0]
    rest = stem
    if video_stem and stem.lower().startswith(video_stem.lower()):
        rest = stem[len(video_stem):].lstrip('._- ')
    tokens = [t.lower() for t in re.split(r'[._\-\s()\[\]]+', rest) if t]
    extra_flags = []
    lang_code, lang_label = '', ''
    for tok in reversed(tokens):
        if tok in ('sdh', 'cc', 'hi'):
            extra_flags.append('SDH')
        elif tok in ('forced', 'force'):
            extra_flags.append('Forced')
        elif tok in _LANG_MAP and not lang_code:
            lang_code, lang_label = _LANG_MAP[tok]
    if not lang_code:
        # Also check full filename tokens if nothing matched suffix
        for tok in reversed([t.lower() for t in re.split(r'[._\-\s()\[\]]+', stem) if t]):
            if tok in _LANG_MAP:
                lang_code, lang_label = _LANG_MAP[tok]
                break
    if not lang_code:
        lang_code, lang_label = 'und', (rest.strip() or 'Subtitles')[:32]
    if extra_flags:
        lang_label = f'{lang_label} ({" ".join(dict.fromkeys(extra_flags))})'
    return lang_code, lang_label


def probe_video(video_path):
    """Probe duration, resolution, codecs, and embedded subtitle streams via ffmpeg -i."""
    info = {
        'duration_sec': 0.0,
        'duration_str': '',
        'width': 0,
        'height': 0,
        'resolution': '',
        'vcodec': '',
        'acodec': '',
        'embedded_subs': [],
    }
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not os.path.isfile(video_path):
        return info
    try:
        res = subprocess.run([ffmpeg, '-hide_banner', '-i', video_path], timeout=12, **_subproc_kwargs())
        err = res.stderr or ''
    except Exception:
        return info

    dm = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', err)
    if dm:
        sec = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3))
        info['duration_sec'] = round(sec, 1)
        info['duration_str'] = format_duration(sec)

    lines = err.splitlines()
    for i, line in enumerate(lines):
        vm = re.search(r'Stream\s+#0:(\d+)[^:]*:\s*Video:\s*([a-zA-Z0-9_]+)', line)
        if vm and not info['vcodec']:
            info['vcodec'] = vm.group(2).lower()
            rm = re.search(r',\s*(\d{2,5})x(\d{2,5})(?:[\s,\[])', line)
            if rm:
                w, h = int(rm.group(1)), int(rm.group(2))
                info['width'], info['height'] = w, h
                info['resolution'] = f'{h}p' if h >= 240 else f'{w}x{h}'
            continue

        am = re.search(r'Stream\s+#0:(\d+)[^:]*:\s*Audio:\s*([a-zA-Z0-9_]+)', line)
        if am and not info['acodec']:
            info['acodec'] = am.group(2).lower()
            continue

        sm = re.search(r'Stream\s+#0:(\d+)(?:\(([a-zA-Z0-9_-]+)\))?[^:]*:\s*Subtitle:\s*([a-zA-Z0-9_]+)', line)
        if sm:
            s_idx = int(sm.group(1))
            s_lang_raw = (sm.group(2) or 'und').lower()
            s_codec = sm.group(3).lower()
            if s_codec not in TEXT_SUB_CODECS:
                continue
            s_title = ''
            for j in range(i + 1, min(i + 6, len(lines))):
                if lines[j].lstrip().startswith('Stream #'):
                    break
                tm = re.match(r'\s+title\s*:\s*(.+)', lines[j], re.I)
                if tm:
                    s_title = tm.group(1).strip()
                    break
            code, label = _LANG_MAP.get(s_lang_raw, (s_lang_raw[:3] or 'und', s_lang_raw.upper() or 'Sub'))
            if s_title and s_title.lower() not in label.lower():
                label = f'{label} — {s_title[:28]}'
            info['embedded_subs'].append({
                'source': 'embedded',
                'stream_idx': s_idx,
                'codec': s_codec,
                'lang': code,
                'label': f'{label} (Embedded)',
                'filename': f'embedded #{s_idx} ({s_codec})',
                'path': '',
            })
    return info


def discover_sidecars(video_path, videos_in_same_dir=1):
    """Find matching sidecar subtitles (.vtt/.srt/.ass/.ssa) and poster image for a video."""
    vdir = os.path.dirname(os.path.abspath(video_path))
    vstem = os.path.splitext(os.path.basename(video_path))[0]
    vstem_low = vstem.lower()
    subs = []
    seen_paths = set()
    poster_path = ''

    def _check_sub_dir(dpath, allow_any_in_dir=False):
        if not os.path.isdir(dpath):
            return
        for fn in sorted(os.listdir(dpath), key=lambda x: x.lower()):
            ext = os.path.splitext(fn)[1].lower()
            if ext not in SUB_EXTS:
                continue
            full = os.path.join(dpath, fn)
            norm_key = os.path.normcase(os.path.abspath(full))
            if not os.path.isfile(full) or norm_key in seen_paths:
                continue
            fstem_low = os.path.splitext(fn)[0].lower()
            matched = (
                fstem_low == vstem_low
                or fstem_low.startswith(vstem_low + '.')
                or fstem_low.startswith(vstem_low + '_')
                or fstem_low.startswith(vstem_low + '-')
                or fstem_low.startswith(vstem_low + ' ')
                or allow_any_in_dir
            )
            if matched:
                seen_paths.add(norm_key)
                code, label = detect_subtitle_lang(fn, vstem)
                subs.append({
                    'source': 'sidecar',
                    'path': full,
                    'stream_idx': None,
                    'lang': code,
                    'label': label,
                    'filename': fn,
                })

    dedicated = (videos_in_same_dir == 1)
    _check_sub_dir(vdir, allow_any_in_dir=dedicated)
    for sub_folder in ('Subs', 'subs', 'Subtitles', 'subtitles', 'Sub', 'sub', vstem):
        cand_dir = os.path.join(vdir, sub_folder)
        if os.path.isdir(cand_dir):
            _check_sub_dir(cand_dir, allow_any_in_dir=(dedicated or sub_folder == vstem))

    # Poster discovery: exact stem match first, then generic poster/cover/folder in dedicated movie dir
    exact_imgs = []
    generic_imgs = []
    if os.path.isdir(vdir):
        for fn in sorted(os.listdir(vdir), key=lambda x: x.lower()):
            ext = os.path.splitext(fn)[1].lower()
            if ext not in IMG_EXTS:
                continue
            full = os.path.join(vdir, fn)
            if not os.path.isfile(full):
                continue
            fstem_low = os.path.splitext(fn)[0].lower()
            if fstem_low in (vstem_low, vstem_low + '-poster', vstem_low + '_poster', vstem_low + '-thumb'):
                exact_imgs.append(full)
            elif dedicated and fstem_low in ('poster', 'cover', 'folder', 'thumb', 'thumbnail', 'fanart'):
                generic_imgs.append(full)
    if exact_imgs:
        poster_path = exact_imgs[0]
    elif generic_imgs:
        poster_path = generic_imgs[0]

    return subs, poster_path


def _read_text_auto(path):
    with open(path, 'rb') as fh:
        raw = fh.read()
    for enc in ('utf-8-sig', 'utf-8', 'utf-16', 'cp1252', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


def srt_to_vtt_text(srt_text):
    """Pure-Python SubRip (.srt) to WebVTT (.vtt) converter."""
    txt = (srt_text or '').replace('\r\n', '\n').replace('\r', '\n').lstrip('\ufeff')
    # Convert SRT timestamps (00:01:23,456 --> 00:01:25,789) to WebVTT dots
    ts_re = re.compile(
        r'(\d{1,2}:\d{2}:\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2})[,.](\d{1,3})([^\n]*)'
    )

    def _fmt_ts(m):
        h1, ms1, h2, ms2, rest = m.group(1), m.group(2).ljust(3, '0')[:3], m.group(3), m.group(4).ljust(3, '0')[:3], m.group(5)
        if len(h1.split(':')[0]) == 1:
            h1 = '0' + h1
        if len(h2.split(':')[0]) == 1:
            h2 = '0' + h2
        return f'{h1}.{ms1} --> {h2}.{ms2}{rest}'

    out_blocks = []
    for block in re.split(r'\n{2,}', txt.strip()):
        lines = [ln for ln in block.split('\n') if ln.strip() != '']
        if not lines:
            continue
        # Drop leading numeric cue index if line 2 is the timestamp
        if len(lines) >= 2 and lines[0].strip().isdigit() and '-->' in lines[1]:
            lines = lines[1:]
        if not any('-->' in ln for ln in lines[:2]):
            continue
        converted = [ts_re.sub(_fmt_ts, ln) if '-->' in ln else ln for ln in lines]
        out_blocks.append('\n'.join(converted))
    return 'WEBVTT\n\n' + '\n\n'.join(out_blocks) + '\n'


def ass_to_vtt_text(ass_text):
    """Pure-Python ASS/SSA to WebVTT converter (fallback when FFmpeg is unavailable)."""
    txt = (ass_text or '').replace('\r\n', '\n').replace('\r', '\n').lstrip('\ufeff')
    cues = []
    for line in txt.splitlines():
        if not line.startswith('Dialogue:'):
            continue
        parts = line[len('Dialogue:'):].split(',', 9)
        if len(parts) < 10:
            continue
        start_s, end_s, body = parts[1].strip(), parts[2].strip(), parts[9].strip()

        def _ass_ts(s):
            m = re.match(r'(\d+):(\d{2}):(\d{2})\.(\d{1,3})', s)
            if not m:
                return ''
            hh = int(m.group(1))
            cs = m.group(4)
            ms = int(cs) * 10 if len(cs) == 2 else (int(cs) * 100 if len(cs) == 1 else int(cs[:3]))
            return f'{hh:02d}:{m.group(2)}:{m.group(3)}.{ms:03d}'

        t1, t2 = _ass_ts(start_s), _ass_ts(end_s)
        if not t1 or not t2:
            continue
        body = re.sub(r'\{[^}]*\}', '', body)
        body = body.replace('\\N', '\n').replace('\\n', '\n').replace('\\h', ' ').strip()
        if body:
            cues.append(f'{t1} --> {t2}\n{body}')
    return 'WEBVTT\n\n' + '\n\n'.join(cues) + '\n'


def convert_subtitle_to_vtt(src_path, dst_vtt_path):
    """Convert any supported subtitle file (.vtt, .srt, .ass, .ssa) to UTF-8 WebVTT."""
    ext = os.path.splitext(src_path)[1].lower()
    if ext == '.vtt':
        txt = _read_text_auto(src_path).replace('\r\n', '\n').replace('\r', '\n').lstrip('\ufeff')
        if not txt.lstrip().startswith('WEBVTT'):
            txt = 'WEBVTT\n\n' + txt
        with open(dst_vtt_path, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(txt)
        return True
    if ext == '.srt':
        vtt = srt_to_vtt_text(_read_text_auto(src_path))
        with open(dst_vtt_path, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(vtt)
        return True
    if ext in ('.ass', '.ssa'):
        ffmpeg = find_ffmpeg()
        if ffmpeg:
            try:
                res = subprocess.run(
                    [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', src_path, '-c:s', 'webvtt', dst_vtt_path],
                    timeout=30, **_subproc_kwargs(),
                )
                if res.returncode == 0 and os.path.isfile(dst_vtt_path) and os.path.getsize(dst_vtt_path) > 10:
                    return True
            except Exception:
                pass
        vtt = ass_to_vtt_text(_read_text_auto(src_path))
        with open(dst_vtt_path, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(vtt)
        return True
    return False


def extract_embedded_subtitle(video_path, stream_idx, dst_vtt_path):
    """Extract an embedded text subtitle stream from a video container as WebVTT."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    try:
        res = subprocess.run(
            [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
             '-i', video_path, '-map', f'0:{int(stream_idx)}', '-c:s', 'webvtt', dst_vtt_path],
            timeout=120, **_subproc_kwargs(),
        )
        return res.returncode == 0 and os.path.isfile(dst_vtt_path) and os.path.getsize(dst_vtt_path) > 12
    except Exception:
        return False


def vtt_to_plain_excerpt(vtt_path, max_chars=2500):
    """Extract clean deduplicated dialogue lines from a WebVTT file for offline search indexing."""
    lines = []
    seen = set()
    total = 0
    try:
        with open(vtt_path, 'r', encoding='utf-8', errors='replace') as fh:
            for raw in fh:
                s = re.sub(r'<[^>]+>', '', raw).strip()
                if not s or s.startswith(('WEBVTT', 'Kind:', 'Language:', 'NOTE', 'STYLE')) or '-->' in s or s.isdigit():
                    continue
                if s in seen:
                    continue
                seen.add(s)
                lines.append(s)
                total += len(s) + 1
                if total >= max_chars:
                    break
    except OSError:
        return ''
    return ' '.join(lines)[:max_chars]


def build_movie_thumbnail(video_path, poster_path, dst_jpg, duration_sec=0.0, title=''):
    """Generate a crisp JPEG poster/thumbnail from custom/sidecar poster, FFmpeg video frame, or Pillow fallback."""
    # 1) Custom or sidecar poster image
    if poster_path and os.path.isfile(poster_path):
        try:
            from PIL import Image
            with Image.open(poster_path) as im:
                im.draft('RGB', (640, 640))
                im.thumbnail((640, 640), Image.Resampling.LANCZOS)
                im.convert('RGB').save(dst_jpg, format='JPEG', quality=84, optimize=True)
            return True
        except Exception:
            pass  # A broken poster should fall through to frame extraction or a placeholder.

    # 2) Extract representative frame from video via FFmpeg
    ffmpeg = find_ffmpeg()
    if ffmpeg and video_path and os.path.isfile(video_path):
        seek_s = 0.0
        if duration_sec and duration_sec > 4:
            seek_s = min(180.0, max(2.0, duration_sec * 0.15))
        for ss in ([seek_s, 0.0] if seek_s > 0 else [0.0]):
            try:
                cmd = [
                    ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
                    '-ss', f'{ss:.2f}', '-i', video_path,
                    '-vframes', '1', '-vf', 'scale=640:-2', '-q:v', '3', dst_jpg,
                ]
                res = subprocess.run(cmd, timeout=30, **_subproc_kwargs())
                if res.returncode == 0 and os.path.isfile(dst_jpg) and os.path.getsize(dst_jpg) > 512:
                    return True
            except Exception:
                continue

    # 3) Clean generated Pillow placeholder card
    try:
        from PIL import Image, ImageDraw
        h_val = int(hashlib.sha256((title or os.path.basename(video_path)).encode('utf-8')).hexdigest()[:6], 16)
        r = 24 + (h_val >> 16) % 48
        g = 22 + ((h_val >> 8) & 0xFF) % 44
        b = 42 + (h_val & 0xFF) % 64
        im = Image.new('RGB', (480, 270), (r, g, b))
        dr = ImageDraw.Draw(im)
        dr.rounded_rectangle([18, 18, 462, 252], radius=18, outline=(180, 175, 220), width=2)
        dr.polygon([(215, 102), (215, 168), (272, 135)], fill=(240, 236, 255))
        im.save(dst_jpg, format='JPEG', quality=82)
        return True
    except Exception:
        return False


def scan_movies_source(folder_path='', uploaded_files=None):
    """Scan a local folder and/or uploaded files to build an editable movie queue with subtitles & posters."""
    video_items = []
    extra_subs = []
    extra_imgs = []

    seen_video_paths = set()
    if folder_path and os.path.isdir(folder_path):
        for root, dirs, fnames in os.walk(folder_path):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d.lower() not in ('_uploads', '__pycache__'))
            vids_here = [fn for fn in sorted(fnames, key=lambda x: x.lower()) if os.path.splitext(fn)[1].lower() in VIDEO_EXTS]
            for fn in vids_here:
                full = os.path.join(root, fn)
                if os.path.isfile(full):
                    vkey = os.path.normcase(os.path.abspath(full))
                    if vkey not in seen_video_paths:
                        seen_video_paths.add(vkey)
                        video_items.append((fn, full, os.path.basename(root), len(vids_here)))

    for uf in (uploaded_files or []):
        if not isinstance(uf, dict):
            continue
        p = (uf.get('path') or '').strip()
        fn = os.path.basename(uf.get('name') or p)
        if not p or not os.path.isfile(p):
            continue
        ext = os.path.splitext(fn)[1].lower()
        if ext in VIDEO_EXTS:
            vkey = os.path.normcase(os.path.abspath(p))
            if vkey in seen_video_paths:
                continue
            seen_video_paths.add(vkey)
            if uf.get('local'):
                # Direct local file picked outside _uploads: allow exact-stem sidecar discovery only (count=2 -> non-dedicated).
                video_items.append((fn, p, os.path.basename(os.path.dirname(os.path.abspath(p))), 2))
            else:
                video_items.append((fn, p, '', None))
        elif ext in SUB_EXTS:
            extra_subs.append((fn, p))
        elif ext in IMG_EXTS:
            extra_imgs.append((fn, p))

    # Match by original names, never by temporary filenames in the shared upload directory.
    # Prefer the longest matching stem (e.g. Film.2.en.srt belongs to Film.2, not Film).
    stems = {os.path.splitext(fn)[0].lower() for fn, *_ in video_items}
    subs_by_stem = {}
    for sfn, sp in extra_subs:
        sstem = os.path.splitext(sfn)[0].lower()
        if len(video_items) == 1:
            owner = next(iter(stems))
        else:
            candidates = (stem for stem in stems if sstem == stem or
                          (sstem.startswith(stem) and sstem[len(stem)] in '._- '))
            owner = max(candidates, key=len, default=None)
        if owner is not None:
            subs_by_stem.setdefault(owner, []).append((sfn, sp))

    movies = []
    used_ids = set()
    for idx, (fn, full, parent_name, dir_vid_count) in enumerate(video_items, 1):
        base_id = slugify(os.path.splitext(fn)[0])[:48] or f'movie_{idx}'
        mid = base_id
        n = 2
        while mid in used_ids:
            mid = f'{base_id}_{n}'
            n += 1
        used_ids.add(mid)

        title, year = parse_movie_filename(fn, parent_name)
        probed = probe_video(full)
        if dir_vid_count is None:
            sidecar_subs, poster_path = [], ''
        else:
            sidecar_subs, poster_path = discover_sidecars(full, dir_vid_count)

        vstem = os.path.splitext(fn)[0]
        vstem_low = vstem.lower()
        for sfn, sp in subs_by_stem.get(vstem_low, []):
            code, label = detect_subtitle_lang(sfn, vstem)
            sidecar_subs.append({
                'source': 'custom', 'path': sp, 'stream_idx': None,
                'lang': code, 'label': label, 'filename': sfn,
            })
        if not poster_path:
            for ifn, ip in extra_imgs:
                istem_low = os.path.splitext(ifn)[0].lower()
                if istem_low == vstem_low or len(video_items) == 1:
                    poster_path = ip
                    break

        all_subs = sidecar_subs + probed['embedded_subs']
        size_b = os.path.getsize(full)
        movies.append({
            'id': mid,
            'filename': fn,
            'path': full,
            'folder': parent_name,
            'size': size_b,
            'size_mb': round(size_b / (1024 * 1024), 1),
            'title': title,
            'year': year,
            'genres': [],
            'director': '',
            'synopsis': '',
            'duration_sec': probed['duration_sec'],
            'duration_str': probed['duration_str'],
            'resolution': probed['resolution'],
            'vcodec': probed['vcodec'],
            'acodec': probed['acodec'],
            'poster_path': poster_path,
            'poster_name': os.path.basename(poster_path) if poster_path else '',
            'subtitles': all_subs,
            'selected': True,
        })

    return {
        'ok': True,
        'count': len(movies),
        'ffmpeg_available': bool(find_ffmpeg()),
        'movies': movies,
    }


def _check_cancel(stop_event):
    if stop_event is not None and stop_event.is_set():
        raise JobCancelled('Cancelled')


def _can_pack_direct(ext, vcodec, acodec, mode, ffmpeg):
    if mode == 'copy_raw' or not ffmpeg:
        return True
    if mode != 'smart_copy':
        return False
    if ext in ('.mp4', '.m4v'):
        return not vcodec or (vcodec in ('h264', 'avc1') and acodec in ('aac', 'mp3', ''))
    return ext == '.webm' and vcodec in ('vp8', 'vp9', 'av1', '') and acodec in ('opus', 'vorbis', '')


def _run_video(cmd, timeout, stop_event):
    """Discard unused FFmpeg output and reap the process even on cancel or timeout."""
    _check_cancel(stop_event)
    if os.environ.get('ZIMS_LOW_MEMORY') == '1':
        i = cmd.index('-i')
        cmd = cmd[:i] + ['-threads', '1', '-filter_threads', '1'] + cmd[i:-1] + ['-threads', '1', cmd[-1]]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        deadline = time.monotonic() + timeout
        try:
            while True:
                _check_cancel(stop_event)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                try:
                    return proc.wait(timeout=min(0.25, remaining) if stop_event is not None else remaining)
                except subprocess.TimeoutExpired:
                    continue
        except (JobCancelled, subprocess.TimeoutExpired):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            Path(cmd[-1]).unlink(missing_ok=True)
            raise


def _prepare_video_file(src_path, dst_dir, slug, vcodec, acodec, video_mode='smart_copy', quality='720p', log=None, stop_event=None):
    """Stage only FFmpeg outputs. A missing result requests direct packing of the original."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return None, 'FFmpeg unavailable'

    out_name = slug + '.mp4'
    out_path = os.path.join(dst_dir, out_name)

    if video_mode == 'smart_copy' and vcodec in ('h264', 'avc1'):
        if acodec in ('aac', 'mp3', ''):
            cmd = [
                ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
                '-fflags', '+genpts+discardcorrupt', '-i', src_path,
                '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
                '-c:v', 'copy', '-c:a', 'copy', '-movflags', '+faststart', out_path,
            ]
            rc = _run_video(cmd, 1800, stop_event)
            if rc == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
                return out_name, 'fast remux'
        else:
            # Video is H.264, only audio (AC3/DTS/EAC3/FLAC) needs AAC transcode
            cmd = [
                ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
                '-fflags', '+genpts+discardcorrupt', '-i', src_path,
                '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
                '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k', '-ac', '2',
                '-movflags', '+faststart', out_path,
            ]
            rc = _run_video(cmd, 1800, stop_event)
            if rc == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
                return out_name, 'remux + AAC audio'

    # Full H.264 + AAC compatibility encode
    q_map = {
        'original': (0, '24', '160k'),
        '1080p':    (1080, '24', '160k'),
        '720p':     (720, '25', '128k'),
        '480p':     (480, '27', '96k'),
        '360p':     (360, '29', '64k'),
    }
    maxh, crf, abitrate = q_map.get(str(quality or '720p').lower(), (720, '25', '128k'))
    vf = [f"scale=-2:'min({maxh},ih)'"] if maxh else []
    cmd = [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-fflags', '+genpts+discardcorrupt', '-i', src_path,
        '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', crf, '-pix_fmt', 'yuv420p',
    ]
    if vf:
        cmd += ['-vf', ','.join(vf)]
    cmd += ['-c:a', 'aac', '-b:a', abitrate, '-ac', '2', '-movflags', '+faststart', out_path]
    if log:
        log(f'⚙ Encoding {os.path.basename(src_path)} ({quality}, H.264/AAC)…')
    rc = _run_video(cmd, 7200, stop_event)
    if rc == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
        return out_name, f'encoded {quality}'

    # Discard only the incomplete workspace output. The source remains read-only.
    Path(out_path).unlink(missing_ok=True)
    return None, 'encoding failed'


def _render_movie_page_html(movie, prev_movie, next_movie, related_movies, archive_title, ui_theme='cinema'):
    """Render an offline HTML5 Cinema player page with subtitle tracks, track switcher, and local sub loader."""
    esc = html_mod.escape
    theme = ui_theme if ui_theme in MOVIE_UI_THEMES else 'cinema'
    tmeta = MOVIE_UI_THEMES[theme]

    tracks_html = []
    sub_btns = ['<button class="sub-btn" data-track="-1" type="button">CC Off</button>']
    for idx, tr in enumerate(movie.get('subTracks') or []):
        default_attr = ' default' if idx == 0 else ''
        tracks_html.append(
            f'<track kind="subtitles" src="../{esc(tr["file"])}" '
            f'srclang="{esc(tr["lang"])}" label="{esc(tr["label"])}"{default_attr}>'
        )
        active_cls = ' active' if idx == 0 else ''
        sub_btns.append(
            f'<button class="sub-btn{active_cls}" data-track="{idx}" type="button">{esc(tr["label"])}</button>'
        )

    genres_html = ''.join(f'<span class="tag">{esc(g)}</span>' for g in (movie.get('genres') or []))
    meta_bits = []
    if movie.get('year'):
        meta_bits.append(f'<span>📅 {esc(movie["year"])}</span>')
    if movie.get('duration_str'):
        meta_bits.append(f'<span>⏱ {esc(movie["duration_str"])}</span>')
    if movie.get('resolution'):
        meta_bits.append(f'<span>🖥 {esc(movie["resolution"])}</span>')
    if movie.get('director'):
        meta_bits.append(f'<span>🎬 {esc(movie["director"])}</span>')
    if movie.get('size_mb') is not None:
        meta_bits.append(f'<span>💾 {movie["size_mb"]:.1f} MB</span>')

    prev_btn = (
        f'<a class="nav-btn" href="{esc(prev_movie["slug"])}.html">← {esc(prev_movie["title"][:34])}</a>'
        if prev_movie else '<span></span>'
    )
    next_btn = (
        f'<a class="nav-btn" href="{esc(next_movie["slug"])}.html">{esc(next_movie["title"][:34])} →</a>'
        if next_movie else '<span></span>'
    )

    rel_cards = ''
    if related_movies:
        items = []
        for rm in related_movies[:6]:
            thumb = f'<img src="../{esc(rm["thumb"])}" alt="" loading="lazy">' if rm.get('thumb') else ''
            yr = f' ({esc(rm["year"])})' if rm.get('year') else ''
            dur_span = f'<span class="dur">{esc(rm["duration_str"])}</span>' if rm.get('duration_str') else ''
            items.append(
                f'<a class="rel-card" href="{esc(rm["slug"])}.html">'
                f'<div class="rel-thumb">{thumb}{dur_span}</div>'
                f'<div class="rel-info"><b>{esc(rm["title"])}{yr}</b>'
                f'<small>{esc(", ".join(rm.get("genres") or []) or rm.get("resolution") or "")}</small></div></a>'
            )
        rel_cards = f'<section class="related"><h3>More in {esc(archive_title)}</h3><div class="rel-grid">{"".join(items)}</div></section>'

    synopsis_html = f'<p class="synopsis">{esc(movie["synopsis"])}</p>' if movie.get('synopsis') else ''
    # Optional clean searchable dialogue snippet (collapsed) for Kiwix full-text search
    transcript_html = ''
    if movie.get('transcript'):
        transcript_html = (
            f'<details class="transcript"><summary>Subtitle transcript excerpt (searchable)</summary>'
            f'<p>{esc(movie["transcript"])}</p></details>'
        )

    poster_attr = f' poster="../{esc(movie["thumb"])}"' if movie.get('thumb') else ''
    return f"""<!doctype html>
<html lang="en" data-ui="{esc(theme)}" data-mode="{esc(tmeta['default_mode'])}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(movie['title'])}{f" ({esc(movie['year'])})" if movie.get('year') else ""} — {esc(archive_title)}</title>
<link rel="stylesheet" href="../style.css">
</head>
<body>
<header class="topbar">
  <a class="brand" href="../index.html">
    <span class="brand-mark">{esc(tmeta['mark'])}</span>
    <span><b>{esc(archive_title)}</b><small>← Back to Catalog</small></span>
  </a>
  <div class="top-acts">
    <a class="tbtn" href="../{esc(movie['src'])}" download="{esc(os.path.basename(movie['src']))}" title="Download video">⬇ Video</a>
    <button class="tbtn" id="modeBtn" type="button" title="Toggle Dark/Light">◐</button>
  </div>
</header>

<main class="player-wrap">
  <div class="stage">
    <video id="vid" controls playsinline preload="metadata"{poster_attr} crossorigin="anonymous">
      <source src="../{esc(movie['src'])}" type="{esc(movie.get('mime') or 'video/mp4')}">
      {''.join(tracks_html)}
      Your browser does not support HTML5 video playback.
    </video>
  </div>

  <div class="ctrl-bar">
    <div class="sub-bar" id="subBar">
      <span class="lbl">CC / Subtitles:</span>
      {''.join(sub_btns)}
      <label class="sub-btn upload-sub" title="Load an external .vtt or .srt subtitle from your device">
        + Load .srt/.vtt
        <input type="file" id="localSubInput" accept=".vtt,.srt" hidden>
      </label>
    </div>
    <div class="spd-bar">
      <span class="lbl">Speed:</span>
      <select id="spdSel" aria-label="Playback speed">
        <option value="0.75">0.75×</option>
        <option value="1" selected>1×</option>
        <option value="1.25">1.25×</option>
        <option value="1.5">1.5×</option>
        <option value="2">2×</option>
      </select>
    </div>
  </div>

  <article class="movie-meta">
    <div class="title-row">
      <h1>{esc(movie['title'])}{f' <span class="yr">({esc(movie["year"])})</span>' if movie.get('year') else ''}</h1>
      <div class="tags">{genres_html}</div>
    </div>
    <div class="meta-line">{''.join(meta_bits)}</div>
    {synopsis_html}
    {transcript_html}
  </article>

  <nav class="prev-next">{prev_btn}{next_btn}</nav>
  {rel_cards}
</main>

<script>
(function(){{
  var k='luna_movie_mode_{theme}';
  try{{var m=localStorage.getItem(k);if(m)document.documentElement.setAttribute('data-mode',m);}}catch(e){{}}
  var mb=document.getElementById('modeBtn');
  if(mb)mb.onclick=function(){{
    var n=document.documentElement.getAttribute('data-mode')==='dark'?'light':'dark';
    document.documentElement.setAttribute('data-mode',n);
    try{{localStorage.setItem(k,n);}}catch(e){{}}
  }};

  var v=document.getElementById('vid'), bar=document.getElementById('subBar'), spd=document.getElementById('spdSel');
  if(spd && v) spd.onchange=function(){{ v.playbackRate=parseFloat(spd.value)||1; }};

  function setTrack(idx){{
    if(!v||!v.textTracks)return;
    for(var i=0;i<v.textTracks.length;i++){{
      v.textTracks[i].mode=(i===idx)?'showing':'disabled';
    }}
    if(bar){{
      bar.querySelectorAll('.sub-btn[data-track]').forEach(function(b){{
        b.classList.toggle('active', Number(b.getAttribute('data-track'))===idx);
      }});
    }}
  }}
  if(bar){{
    bar.addEventListener('click', function(ev){{
      var b=ev.target.closest('.sub-btn[data-track]');
      if(!b)return;
      setTrack(Number(b.getAttribute('data-track')));
    }});
  }}
  if(v && v.textTracks && v.textTracks.length>0){{
    setTimeout(function(){{ setTrack(0); }}, 120);
  }}

  var inp=document.getElementById('localSubInput');
  if(inp && v){{
    inp.onchange=function(){{
      var f=inp.files && inp.files[0];
      if(!f)return;
      var rd=new FileReader();
      rd.onload=function(){{
        var txt=String(rd.result||'').replace(/\\r\\n/g,'\\n').replace(/\\r/g,'\\n').replace(/^\\uFEFF/,'');
        if(!/^WEBVTT/i.test(txt.trim())){{
          txt='WEBVTT\\n\\n'+txt.replace(/(\\d{{1,2}}:\\d{{2}}:\\d{{2}}),(\\d{{3}})/g,'$1.$2');
        }}
        var url=URL.createObjectURL(new Blob([txt],{{type:'text/vtt'}}));
        var tr=document.createElement('track');
        tr.kind='subtitles'; tr.label=f.name; tr.srclang='und'; tr.src=url;
        v.appendChild(tr);
        var newIdx=v.textTracks.length-1;
        var btn=document.createElement('button');
        btn.type='button'; btn.className='sub-btn'; btn.setAttribute('data-track', String(newIdx));
        btn.textContent=f.name.slice(0,22);
        bar.insertBefore(btn, inp.parentElement);
        setTimeout(function(){{ setTrack(newIdx); }}, 60);
      }};
      rd.readAsText(f);
      inp.value='';
    }};
  }}
}})();
</script>
</body>
</html>"""


def _file_stamp(path):
    st = os.stat(path)
    return [st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino]


def _prepare_or_resume(source, ws, slug, vcodec, acodec, mode, quality, log, stop_event):
    """Return the archive filename, progress note and whether to stream the source."""
    src = source.path
    videos = Path(ws) / 'videos'
    marker = Path(ws) / '_resume' / (slug + '.json')
    ext = Path(src).suffix.lower()
    ffmpeg = find_ffmpeg()
    direct = _can_pack_direct(ext, vcodec, acodec, mode, ffmpeg)
    settings = [os.path.realpath(src), source.stamp, vcodec, acodec, mode, quality,
                ffmpeg, os.environ.get('ZIMS_LOW_MEMORY') == '1', direct]
    fingerprint = hashlib.sha256(json.dumps(settings).encode()).hexdigest()
    source.check()
    if marker.is_file() and not marker.is_symlink():
        try:
            state = json.loads(marker.read_text(encoding='utf-8'))
            if direct and state.get('direct') is True and state['key'] == fingerprint:
                return slug + ext, 'resumed direct source', True
            if not direct:
                # Before direct packing, checkpoints stored the container and a four-field stamp.
                if 'direct' not in state and state.get('ext') == '.mp4':
                    legacy = [settings[0], source.stamp[:4], *settings[2:-1]]
                    matches = state['key'] == hashlib.sha256(json.dumps(legacy).encode()).hexdigest()
                else:
                    matches = state.get('direct') is False and state['key'] == fingerprint
                complete = videos / (slug + '.mp4')
                if matches and not complete.is_symlink() and state['output'] == _file_stamp(complete):
                    return complete.name, 'resumed conversion', False
        except (KeyError, ValueError, OSError, TypeError):
            pass  # Ignore partial or outdated checkpoints.
    marker.unlink(missing_ok=True)

    # Only the converter may create a file under videos/. Remove stale outputs first.
    if direct:
        name, note = slug + ext, 'direct source'
    else:
        (videos / (slug + '.mp4')).unlink(missing_ok=True)
        name, note = _prepare_video_file(src, str(videos), slug, vcodec, acodec,
                                         video_mode=mode, quality=quality, log=log, stop_event=stop_event)
        source.check()
        if name is None:
            # Do not cache a failed conversion. Retry it on the next build.
            return slug + ext, f'direct source ({note})', True

    state = {'key': fingerprint, 'direct': direct}
    if not direct:
        state['output'] = _file_stamp(videos / name)
    tmp = marker.with_suffix('.tmp')
    tmp.unlink(missing_ok=True)
    with tmp.open('x', encoding='utf-8') as fh:
        json.dump(state, fh)
    os.replace(tmp, marker)
    return name, note, direct


def _reset_movie_workspace(ws, selected):
    root = Path(ws)
    if root.is_symlink():
        raise ValueError('Movie workspace must be a directory, not a symbolic link')
    resume = (root / '_resume').is_dir()
    if root.exists():
        # Never clear a workspace that the caller selected as the input folder.
        resolved = root.resolve()
        for movie in selected:
            sources = [movie['path'], movie.get('poster_path')]
            sources.extend(sub.get('path') for sub in movie.get('subtitles') or [] if isinstance(sub, dict))
            for source in filter(None, sources):
                if Path(source).resolve().is_relative_to(resolved) or Path(source).absolute().is_relative_to(root.absolute()):
                    raise ValueError('Movie input is inside its output workspace. Choose a different archive slug.')
        for child in root.iterdir():
            if child.is_symlink() or not child.is_dir():
                child.unlink()
            elif not resume or child.name not in ('_resume', 'videos'):
                shutil.rmtree(child)
    for sub in ('videos', '_resume', 'thumbs', 'subs', 'movies', 'assets'):
        (root / sub).mkdir(parents=True, exist_ok=True)


def build_movie_library(slug, archive_title, folder_path='', uploaded_files=None,
                        movies_spec=None, use_ai=False, ai_cfg=None,
                        language='eng', description='', enable_ftindex=True,
                        log=None, prog=None, stop_event=None,
                        ui_theme='cinema', video_mode='smart_copy', quality='720p',
                        extract_embedded_subs=True, cleanup_workspace=False):
    """Build an offline Movie / Video Cinema ZIM from local movies, posters, subtitles & metadata."""
    def _log(m):
        if log:
            log(m)

    def _prog(ph, pct, det=''):
        if prog:
            prog(ph, pct, det)

    _check_cancel(stop_event)

    # If caller didn't pass an edited movies_spec list, auto-scan folder/uploads first
    if not movies_spec:
        _log('Scanning local videos, posters, and subtitles…')
        scanned = scan_movies_source(folder_path, uploaded_files)
        movies_spec = scanned['movies']

    selected = [m for m in movies_spec if isinstance(m, dict) and m.get('selected', True)]
    if not selected:
        raise ValueError('No local video files found to package. Scan a movie folder or drop video files first.')

    # Validate the complete selection before resetting any workspace or calling FFmpeg.
    sources = []
    for movie in selected:
        path = movie.get('path')
        if not path or not os.path.isfile(path):
            raise ValueError(f'Selected movie is unavailable: {movie.get("filename") or path}')
        if Path(path).suffix.lower() not in VIDEO_EXTS | {'.ogv'}:
            raise ValueError(f'Unsupported movie format: {os.path.basename(path)}')
        sources.append(DirectSource(path))

    # Optional AI metadata enrichment for movies missing genres/synopsis
    if use_ai:
        _prog('ai', 8, f'AI enriching {len(selected)} movies…')
        try:
            ai_res = ai_enrich_movies(selected, ai_cfg=ai_cfg, log=_log)
            ai_map = ai_res.get('movies') or {}
            for m in selected:
                info = ai_map.get(str(m.get('id') or ''))
                if not info:
                    continue
                if info.get('title') and (not m.get('title') or m.get('title') == parse_movie_filename(m.get('filename', ''))[0]):
                    m['title'] = info['title']
                if info.get('year') and not m.get('year'):
                    m['year'] = info['year']
                if info.get('genres') and not m.get('genres'):
                    m['genres'] = info['genres']
                if info.get('director') and not m.get('director'):
                    m['director'] = info['director']
                if info.get('synopsis') and not m.get('synopsis'):
                    m['synopsis'] = info['synopsis']
            _log(f'✨ AI enriched metadata for {len(ai_map)} movie(s).')
        except Exception as exc:
            _log(f'⚠ AI metadata skipped (continuing with local metadata): {exc}')

    archive_slug = slugify(slug or archive_title or 'offline_movies')
    ws = os.path.join(WORKSPACES, 'm6_' + archive_slug)
    zim_filename = archive_slug + '.zim'
    zim_path = os.path.join(OUT_DIR, zim_filename)
    if os.path.exists(zim_path) and any(os.path.samefile(src.path, zim_path) for src in sources):
        raise ValueError('Output ZIM cannot replace a source video. Choose a different archive slug.')
    _check_cancel(stop_event)
    _reset_movie_workspace(ws, [m for m in movies_spec if isinstance(m, dict) and m.get('path')])
    _log('Keep the source drive connected and unchanged until ZIM verification finishes.')
    direct_videos = {}

    theme = ui_theme if ui_theme in MOVIE_UI_THEMES else 'cinema'
    catalog_movies = []
    all_genres = []
    used_slugs = set()
    total = len(selected)

    for idx, (m, source) in enumerate(zip(selected, sources), 1):
        _check_cancel(stop_event)
        source.check()
        src_path = source.path
        fname = os.path.basename(m.get('filename') or src_path)
        title = str(m.get('title') or '').strip() or parse_movie_filename(fname)[0]
        base_s = slugify(title)[:48] or f'movie_{idx}'
        mslug = base_s
        k = 2
        while mslug in used_slugs:
            mslug = f'{base_s}_{k}'
            k += 1
        used_slugs.add(mslug)

        pct = 12 + (idx - 1) * (62.0 / max(1, total))
        _prog('media', pct, f'[{idx}/{total}] {title}')
        _log(f'🎬 [{idx}/{total}] Processing: {title} ({fname})')

        # Probe if not already probed
        dur_sec = float(m.get('duration_sec') or 0)
        res_str = str(m.get('resolution') or '')
        vcodec = str(m.get('vcodec') or '')
        acodec = str(m.get('acodec') or '')
        if not dur_sec and not vcodec:
            pr = probe_video(src_path)
            dur_sec = pr['duration_sec']
            res_str = res_str or pr['resolution']
            vcodec = pr['vcodec']
            acodec = pr['acodec']
        dur_str = str(m.get('duration_str') or '') or format_duration(dur_sec)

        # 1) Video file
        out_vid_name, mode_note, direct = _prepare_or_resume(
            source, ws, mslug, vcodec, acodec, video_mode, quality, _log, stop_event,
        )
        _check_cancel(stop_event)
        if direct:
            direct_videos['videos/' + out_vid_name] = source
            size_bytes = source.size
        else:
            size_bytes = os.path.getsize(os.path.join(ws, 'videos', out_vid_name))
        size_mb = round(size_bytes / (1024 * 1024), 1)
        out_mime = MIMES[os.path.splitext(out_vid_name)[1]]
        _log(f'   ✓ Video ready ({size_mb:.1f} MB · {mode_note})')

        # 2) Thumbnail / Poster
        thumb_rel = ''
        thumb_dst = os.path.join(ws, 'thumbs', mslug + '.jpg')
        if build_movie_thumbnail(src_path, m.get('poster_path') or '', thumb_dst, dur_sec, title):
            thumb_rel = 'thumbs/' + mslug + '.jpg'
            cover_asset = os.path.join(ws, 'assets', 'cover.jpg')
            if not os.path.exists(cover_asset):
                shutil.copy2(thumb_dst, cover_asset)

        # 3) Subtitles (sidecar + user-attached + optional embedded streams)
        sub_tracks = []
        raw_subs = m.get('subtitles') or []
        sub_idx = 0
        for s in raw_subs:
            _check_cancel(stop_event)
            if not isinstance(s, dict):
                continue
            source_type = s.get('source') or 'sidecar'
            s_lang = re.sub(r'[^a-z0-9_-]+', '', str(s.get('lang') or 'und').lower())[:8] or 'und'
            s_label = str(s.get('label') or s_lang.upper()).strip()[:48]
            sub_idx += 1
            vtt_name = f'{mslug}.{sub_idx}.{s_lang}.vtt'
            vtt_dst = os.path.join(ws, 'subs', vtt_name)
            ok = False
            if source_type == 'embedded':
                if extract_embedded_subs and s.get('stream_idx') is not None:
                    ok = extract_embedded_subtitle(src_path, s['stream_idx'], vtt_dst)
            else:
                sp = (s.get('path') or '').strip()
                if sp and os.path.isfile(sp):
                    ok = convert_subtitle_to_vtt(sp, vtt_dst)
            if ok:
                sub_tracks.append({'lang': s_lang, 'label': s_label, 'file': 'subs/' + vtt_name})
        if sub_tracks:
            _log(f'   ✓ Bundled {len(sub_tracks)} subtitle track(s): {", ".join(t["label"] for t in sub_tracks)}')

        # Normalize genres
        raw_g = m.get('genres') or []
        if isinstance(raw_g, str):
            raw_g = [x.strip() for x in raw_g.split(',') if x.strip()]
        genres = [str(g).strip() for g in raw_g if str(g).strip()][:5]
        for g in genres:
            if not any(x.lower() == g.lower() for x in all_genres):
                all_genres.append(g)

        transcript = ''
        if enable_ftindex and sub_tracks:
            transcript = vtt_to_plain_excerpt(os.path.join(ws, *sub_tracks[0]['file'].split('/')))

        catalog_movies.append({
            'id': m.get('id') or mslug,
            'slug': mslug,
            'title': title,
            'year': str(m.get('year') or '').strip()[:8],
            'genres': genres,
            'director': str(m.get('director') or '').strip()[:120],
            'synopsis': str(m.get('synopsis') or '').strip()[:600],
            'duration_sec': dur_sec,
            'duration_str': dur_str,
            'resolution': res_str,
            'size': size_bytes,
            'size_mb': size_mb,
            'src': 'videos/' + out_vid_name,
            'mime': out_mime,
            'thumb': thumb_rel,
            'subTracks': sub_tracks,
            'page': 'movies/' + mslug + '.html',
            'transcript': transcript,
        })

    # An interrupted build may have had a different selection. Publish only current files.
    keep = {Path(m['src']).name for m in catalog_movies if m['src'] not in direct_videos}
    for path in (Path(ws) / 'videos').iterdir():
        if path.is_symlink() or path.name not in keep:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()

    # Render individual movie player pages
    _prog('render', 76, f'Rendering {len(catalog_movies)} movie pages…')
    for idx, cm in enumerate(catalog_movies):
        _check_cancel(stop_event)
        prev_m = catalog_movies[idx - 1] if idx > 0 else None
        next_m = catalog_movies[idx + 1] if idx + 1 < len(catalog_movies) else None
        # Related movies: prefer shared genre, then neighbors
        my_g = {g.lower() for g in cm['genres']}
        others = [x for x in catalog_movies if x['slug'] != cm['slug']]
        others.sort(key=lambda x: (-len(my_g & {g.lower() for g in x['genres']}), x['title'].lower()))
        page_html = _render_movie_page_html(
            cm, prev_m, next_m, others[:6], archive_title or 'Offline Movie Library', ui_theme=theme,
        )
        with open(os.path.join(ws, 'movies', cm['slug'] + '.html'), 'w', encoding='utf-8') as fh:
            fh.write(page_html)

    # Copy movie_cinema template files
    tpl_dir = os.path.join(TEMPLATES_DIR, 'movie_cinema')
    for fn in ('index.html', 'style.css', 'app.js'):
        shutil.copy2(os.path.join(tpl_dir, fn), os.path.join(ws, fn))

    # Write manifest.json and data.js (omit bulky transcript from JS catalog)
    pub_movies = [{k: v for k, v in cm.items() if k != 'transcript'} for cm in catalog_movies]
    manifest = {
        'title': archive_title or 'Offline Movie Library',
        'subtitle': description or f'{len(pub_movies)} offline movies · built with Luna Cinema',
        'template': 'movie_cinema',
        'ui_theme': theme,
        'count': len(pub_movies),
        'genres': all_genres,
        'movies': pub_movies,
    }
    man_json = json.dumps(manifest, ensure_ascii=False, separators=(',', ':'))
    with open(os.path.join(ws, 'manifest.json'), 'w', encoding='utf-8') as fh:
        fh.write(man_json)
    with open(os.path.join(ws, 'data.js'), 'w', encoding='utf-8') as fh:
        fh.write('window.LUNA_MOVIE_MANIFEST=' + man_json + ';\n')

    # Package verified ZIM (automatically applies 64-bit >2 GiB libzim fix on Windows!)
    direct_bytes = sum(source.size for source in direct_videos.values())
    _log(f'Direct packing: {len(direct_videos)}/{total} videos ({direct_bytes / 1048576:.1f} MiB).')
    _log(f'📦 Packaging Cinema ZIM -> {zim_filename} ({len(pub_movies)} movies)…')

    def _zim_prog(i, n):
        _prog('zim', 80 + (i / max(1, n)) * 20, f'Packaging ZIM ({i}/{n})')

    res = package_workspace_to_zim(
        ws, zim_path,
        title=archive_title or 'Offline Movie Library',
        name=archive_slug,
        language=language or 'eng',
        description=description or f'Offline Movie Library: {archive_title} ({len(pub_movies)} movies)',
        publisher='Luna',
        main_path='index.html',
        enable_ftindex=bool(enable_ftindex),
        progress_cb=_zim_prog,
        direct_videos=direct_videos,
        stop_event=stop_event,
    )
    if cleanup_workspace:
        shutil.rmtree(ws, ignore_errors=True)
        _log('🧹 Cleaned temporary workspace.')
    else:
        shutil.rmtree(os.path.join(ws, '_resume'), ignore_errors=True)
    _log(f'✓ Cinema ZIM ready: {zim_filename} ({res["size"] / 1048576:.1f} MiB, {res["items"]} items)')
    return {
        'filename': zim_filename,
        'path': zim_path,
        'size': res['size'],
        'items': res['items'],
        'movies': len(pub_movies),
        'direct_videos': len(direct_videos),
        'direct_bytes': direct_bytes,
        'genres': len(all_genres),
        'ui_theme': theme,
    }
