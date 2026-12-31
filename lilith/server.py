"""
server.py — Lilith local & server studio for YouTube -> Offline ZIM (Windows + Linux).

Run (dev):          python server.py
Run (Windows exe):  Lilith.exe
Run (Linux VPS):    python3 server.py --host 0.0.0.0 --port 8788 --no-browser
Set VPS Login:      python3 server.py --init-auth admin YourStrongPassword
"""
import argparse
import base64
import gc
import hmac
import http.cookies
import json
import os
import random
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zims_ui import render_ui


from hub import zim_project
from lilith import pipeline as P, recovery, updates

if getattr(sys, 'frozen', False) and hasattr(os, 'add_dll_directory'):
    _meipass = getattr(sys, '_MEIPASS', None)
    if _meipass and os.path.isdir(_meipass):
        os.add_dll_directory(_meipass)

APP_NAME = 'Lilith'
APP_VERSION = P.APP_VERSION
DEFAULT_HOST = os.environ.get('LILITH_HOST', '127.0.0.1')
DEFAULT_PORT = int(os.environ.get('LILITH_PORT', '8788'))
OUT_DIR = P.OUT_DIR
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(P.WORKSPACES, exist_ok=True)


def _ui_path():
    for cand in (
        os.path.join(P.ROOT, 'ui.html'),
        os.path.join(P.ASSET_ROOT, 'ui.html'),
        os.path.join(getattr(sys, '_MEIPASS', '') or '', 'lilith', 'ui.html'),
        os.path.join(getattr(sys, '_MEIPASS', '') or '', 'ui.html'),
    ):
        if cand and os.path.isfile(cand):
            return cand
    return os.path.join(P.ROOT, 'ui.html')


# ---------------- Session Auth & Brute-Force Protection ----------------
SESSION_COOKIE = 'lilith_session'
AUTH_LOCK = threading.Lock()
SESSIONS = {}       # token -> {'user': str, 'expires': float}
LOGIN_FAILS = {}    # ip -> [unix_timestamps]
MAX_LOGIN_FAILS = 8
LOCKOUT_SEC = 300


def _auth_cfg():
    return P.load_config()['auth']


def _auth_required():
    a = _auth_cfg()
    return bool(a.get('enabled') and a.get('password_hash') and a.get('password_salt'))


def _extract_session_token(headers):
    raw = headers.get('Cookie') or ''
    if not raw:
        return None
    try:
        ck = http.cookies.SimpleCookie()
        ck.load(raw)
        if SESSION_COOKIE in ck:
            return ck[SESSION_COOKIE].value
    except Exception:
        pass
    return None


def _is_authenticated(handler):
    if not _auth_required():
        return True
    tok = _extract_session_token(handler.headers)
    if not tok:
        return False
    now = time.time()
    with AUTH_LOCK:
        sess = SESSIONS.get(tok)
        if not sess:
            return False
        if sess['expires'] < now:
            SESSIONS.pop(tok, None)
            return False
        return True


def _create_session(username, hours=24):
    tok = secrets.token_urlsafe(32)
    ttl = max(3600, int(hours) * 3600)
    with AUTH_LOCK:
        # Prune expired sessions
        now = time.time()
        for k in [k for k, v in SESSIONS.items() if v['expires'] < now]:
            SESSIONS.pop(k, None)
        SESSIONS[tok] = {'user': username, 'expires': now + ttl}
    return tok, ttl


def _delete_session(tok):
    if not tok:
        return
    with AUTH_LOCK:
        SESSIONS.pop(tok, None)


def _revoke_other_sessions(keep_tok=None):
    with AUTH_LOCK:
        for k in list(SESSIONS.keys()):
            if k != keep_tok:
                SESSIONS.pop(k, None)


def _check_rate_limit(ip):
    now = time.time()
    with AUTH_LOCK:
        hits = [t for t in LOGIN_FAILS.get(ip, []) if now - t < LOCKOUT_SEC]
        LOGIN_FAILS[ip] = hits
        if len(hits) >= MAX_LOGIN_FAILS:
            retry_in = int(LOCKOUT_SEC - (now - hits[0]))
            return False, max(1, retry_in)
    return True, 0


def _record_login_fail(ip):
    with AUTH_LOCK:
        LOGIN_FAILS.setdefault(ip, []).append(time.time())


def _clear_login_fails(ip):
    with AUTH_LOCK:
        LOGIN_FAILS.pop(ip, None)


LOGIN_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lilith — Secure Sign In</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;
       background:radial-gradient(900px 500px at 20% 0%,#1f1325 0%,transparent 60%),
                  radial-gradient(800px 500px at 90% 100%,#121a2e 0%,transparent 60%),#0b0c10;
       color:#eef1f7;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
  .card{width:380px;max-width:100%;background:#161923;border:1px solid #2b3146;border-radius:16px;
        padding:28px 26px;box-shadow:0 20px 50px rgba(0,0,0,.55)}
  .top{display:flex;align-items:center;gap:12px;margin-bottom:20px}
  .logo{width:42px;height:42px;border-radius:12px;background:linear-gradient(135deg,#e14d7b,#7c6cf6);
        display:grid;place-items:center;font-weight:800;font-size:20px;color:#fff;
        box-shadow:0 6px 18px rgba(225,77,123,.35)}
  h1{margin:0;font-size:19px;line-height:1.15}
  .sub{font-size:12px;color:#8e97ad}
  label{display:block;font-size:12px;font-weight:600;color:#8e97ad;margin:12px 0 5px}
  input[type=text],input[type=password]{width:100%;background:#0b0c10;color:#eef1f7;
        border:1px solid #2b3146;border-radius:9px;padding:10px 12px;font:inherit;outline:none}
  input:focus{border-color:#e14d7b;box-shadow:0 0 0 3px rgba(225,77,123,.16)}
  .rem{display:flex;align-items:center;gap:7px;margin:14px 0 18px;font-size:12.5px;color:#b8c0d4;cursor:pointer}
  button{width:100%;padding:11px;border:0;border-radius:9px;cursor:pointer;font:700 14px inherit;
         background:linear-gradient(135deg,#e14d7b,#c73869);color:#fff}
  button:hover{filter:brightness(1.08)}
  button:disabled{opacity:.5;cursor:not-allowed}
  .err{margin-top:12px;padding:9px 11px;border-radius:8px;font-size:12.5px;
       background:rgba(239,83,80,.15);border:1px solid rgba(239,83,80,.5);color:#ff8a80;display:none}
  .foot{margin-top:18px;text-align:center;font-size:11.5px;color:#626b82}
</style>
</head>
<body>
  <form class="card" id="f">
    <div class="top">
      <div class="logo">L</div>
      <div>
        <h1>Lilith Studio</h1>
        <div class="sub">Sign in to access YouTube → Offline ZIM</div>
      </div>
    </div>
    <label for="u">Username</label>
    <input id="u" type="text" autocomplete="username" required autofocus placeholder="admin">
    <label for="p">Password</label>
    <input id="p" type="password" autocomplete="current-password" required placeholder="••••••••">
    <label class="rem"><input id="rem" type="checkbox" checked> Keep me signed in for 7 days</label>
    <button id="btn" type="submit">Sign In</button>
    <div class="err" id="err"></div>
    <div class="foot">Protected by PBKDF2-SHA256 &amp; HttpOnly Session</div>
  </form>
<script>
const f=document.getElementById('f'), err=document.getElementById('err'), btn=document.getElementById('btn');
f.onsubmit=async e=>{
  e.preventDefault();
  err.style.display='none'; btn.disabled=true; btn.textContent='Signing in…';
  try{
    const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json','X-ZMK-Requested-With':'1'},
      body:JSON.stringify({username:document.getElementById('u').value.trim(),
                           password:document.getElementById('p').value,
                           remember:document.getElementById('rem').checked})});
    const d=await r.json();
    if(!r.ok||!d.ok) throw new Error(d.error||'Login failed');
    location.href='/';
  }catch(ex){
    err.textContent=ex.message; err.style.display='block';
    btn.disabled=false; btn.textContent='Sign In';
  }
};
</script>
</body>
</html>"""


# ---------------- Global Job & Archive State ----------------
def _fresh_job():
    return {
        'state': 'idle',
        'phase': '',
        'done': 0,
        'total': 0,
        'ok': 0,
        'skipped': 0,
        'failed': 0,
        'failed_ids': [],
        'current': {'id': '', 'title': '', 'stage': '', 'pct': 0.0, 'detail': ''},
        'overall_pct': 0.0,
        'started_at': None,
        'elapsed': 0.0,
        'eta_sec': None,
        'log': [],
        'result': None,
        'error': None,
        'cleanup': None,
    }


JOB = _fresh_job()
JOB_LOCK = threading.Lock()
STOP_EVENT = threading.Event()
PAUSE_EVENT = threading.Event()
LAST_ZIM = {'filename': None, 'path': None}
SERVER_REF = {'httpd': None}

ARCHIVE_CACHE = {}
ARCHIVE_LOCK = threading.Lock()
LIST_LOCK = threading.Lock()
LIST_JOB = {}


def _list_page(body, estimate=False, update_path=None):
    token = str(body.get('request_id') or '')[:80]
    stop = threading.Event()
    with LIST_LOCK:
        if LIST_JOB:
            raise ValueError('Another fetch is running. Cancel it or wait for it to finish.')
        LIST_JOB.update(token=token, stop=stop, tab='', count=0, total=0, preview=[])
    def progress(tab, count, total, preview):
        with LIST_LOCK:
            LIST_JOB.update(tab=tab, count=count, total=total, preview=preview)
    try:
        if update_path is not None:
            return updates.scan(update_path, body['source'], stop).report
        if estimate:
            return P.estimate_youtube_library(body.get("url",""),mode=body.get("mode","auto"),cap=body.get("cap",100),quality=body.get("quality","720p"),stop_event=stop,progress=progress)
        return P.list_videos(body.get('url',''), mode=body.get('mode','auto'),
                             scope=body.get('scope','page'),since=body.get('since',''),from_video=body.get('from_video') is True,
                             page=body.get('page',1),limit=body.get('limit',50),
                             progress=progress,stop_event=stop,
                             source_plugin=body.get('source_plugin','auto'),
                             playlist_all=body.get('playlist_all') is True)
    finally:
        with LIST_LOCK:
            LIST_JOB.clear()



def _close_archive(zim_path):
    ap = os.path.abspath(zim_path)
    with ARCHIVE_LOCK:
        if ap in ARCHIVE_CACHE:
            del ARCHIVE_CACHE[ap]
            gc.collect()


def _close_all_archives():
    with ARCHIVE_LOCK:
        n = len(ARCHIVE_CACHE)
        ARCHIVE_CACHE.clear()
    gc.collect()
    gc.collect()
    return n


def _get_archive(zim_path):
    import libzim.reader as R
    ap = os.path.abspath(zim_path)
    mt = os.path.getmtime(ap)
    with ARCHIVE_LOCK:
        cached = ARCHIVE_CACHE.get(ap)
        if cached and cached[0] == mt:
            return cached[1]
        if cached:
            del ARCHIVE_CACHE[ap]
            gc.collect()
        arch = R.Archive(ap)
        ARCHIVE_CACHE[ap] = (mt, arch)
        return arch


def _log(msg, level='info'):
    ts = time.strftime('%H:%M:%S')
    prefix = {'err': '[ERR] ', 'warn': '[WARN] ', 'ok': '[OK] '}.get(level, '')
    line = f'[{ts}] {prefix}{msg}'
    with JOB_LOCK:
        JOB['log'].append(line)
        if len(JOB['log']) > 600:
            JOB['log'] = JOB['log'][-600:]


def _recalc_overall():
    phase = JOB['phase']
    total = max(1, JOB['total'])
    done = JOB['done']
    cur = JOB['current']
    cur_stage = cur.get('stage') or ''
    cur_pct = float(cur.get('pct') or 0.0)

    if JOB['state'] == 'done':
        JOB['overall_pct'] = 100.0
        JOB['eta_sec'] = 0
        return

    if phase == 'preparing':
        JOB['overall_pct'] = 2.0
    elif phase == 'downloading':
        if cur_stage == 'download':
            frac = (cur_pct / 100.0) * 0.55
        elif cur_stage == 'encode':
            frac = 0.55 + (cur_pct / 100.0) * 0.40
        elif cur_stage == 'subs':
            frac = 0.96
        elif cur_stage in ('done', 'cached'):
            frac = 1.0
        else:
            frac = 0.0
        vid_progress = min(float(total), done + frac) / total
        JOB['overall_pct'] = round(3.0 + vid_progress * 83.0, 1)
    elif phase == 'manifest':
        JOB['overall_pct'] = round(86.0 + (cur_pct / 100.0) * 7.0, 1)
    elif phase == 'zim':
        JOB['overall_pct'] = round(93.0 + (cur_pct / 100.0) * 7.0, 1)

    if JOB['started_at']:
        elapsed = max(0.0, time.time() - JOB['started_at'])
        JOB['elapsed'] = round(elapsed, 1)
        if phase == 'downloading' and JOB['done'] > 0:
            eff_done = done + (0.0 if cur_stage in ('', 'done', 'cached') else 0.35)
            rate = eff_done / max(0.5, elapsed)
            rem = max(0.0, total - eff_done)
            JOB['eta_sec'] = int(rem / rate) if rate > 0 else None
        elif phase in ('manifest', 'zim'):
            JOB['eta_sec'] = 5
        else:
            JOB['eta_sec'] = None


def _run_ai_on_workspace_if_enabled(ws, videos, chip_order, ai_opts):
    if not ai_opts or not ai_opts.get('enabled'):
        return videos, chip_order

    overwrite = bool(ai_opts.get('overwrite', False))
    targets = []
    for v in videos:
        if not overwrite and v.get('tags'):
            continue
        vid = v['id']
        mp = os.path.join(ws, 'meta', vid + '.json')
        md = {}
        if os.path.exists(mp):
            try:
                md = json.load(open(mp, encoding='utf-8'))
            except Exception:
                md = {}
        targets.append({
            'id': vid,
            'title': md.get('title') or v.get('title') or vid,
            'channel': md.get('uploader') or v.get('channel') or '',
            'desc': (md.get('description') or v.get('desc') or '')[:300],
            'yt_tags': (md.get('tags') or [])[:6],
        })

    if not targets:
        _log('✨ AI Auto-Categorize: all videos already categorized.')
        return videos, chip_order

    with JOB_LOCK:
        JOB['phase'] = 'manifest'
        JOB['current'] = {'id': '', 'title': f'AI categorizing {len(targets)} videos…', 'stage': 'ai', 'pct': 20.0, 'detail': 'calling AI…'}
        _recalc_overall()

    try:
        res = P.ai_categorize_videos(
            targets, existing_categories=chip_order,
            ai_cfg=ai_opts.get('config'), log=lambda m: _log(m),
        )
        assign = res.get('assignments') or {}
        for v in videos:
            if v['id'] in assign:
                v['tags'] = assign[v['id']]
        new_chips = list(chip_order or [])
        for c in (res.get('categories') or []):
            if c and not any(x.lower() == c.lower() for x in new_chips):
                new_chips.append(c)
        _log(f'✨ AI categorized {res.get("categorized_count", 0)} videos into {len(new_chips)} categories.', level='ok')
        return videos, new_chips
    except Exception as e:
        _log(f'AI Auto-Categorize skipped due to error: {e}', level='warn')
        return videos, chip_order


def _update_job(archive, body):
    def progress(done, total):
        writing = done == total
        with JOB_LOCK:
            JOB.update(total=total, done=done, ok=done, phase='zim' if writing else 'downloading',
                       overall_pct=90 if writing else 10 + 75 * done / total,
                       current=dict(id='', title='Writing new edition' if writing else 'Applying updates',
                                    stage='update', pct=100 * done / total, detail=f'{done}/{total}'))

    try:
        _log('Rechecking media against the update preview…')
        plan = updates.scan(archive, body['source'], STOP_EVENT)
        if plan.report['token'] != body['token']:
            raise ValueError('The archive or input list changed. Preview updates again.')
        with JOB_LOCK:
            JOB['skipped'] = plan.report['counts']['duplicate'] + plan.report['counts']['unchanged']
        result = updates.apply(plan, replace_changed=body.get('replace_changed') is True,
                               replace_unverified=body.get('replace_unverified') is True,
                               refresh_titles=body.get('refresh_titles') is True,
                               stop=STOP_EVENT, log=_log, progress=progress)
        if not result:
            raise ValueError('No updates selected. The original is unchanged.')
        LAST_ZIM.update(filename=result['filename'], path=result['path'])
        _log(f"Saved {result['filename']}. The original ZIM is unchanged.", 'ok')
        with JOB_LOCK:
            JOB.update(state='done', phase='done', overall_pct=100, result=result,
                       current={}, eta_sec=0, elapsed=time.time() - JOB['started_at'])
    except P.BuildCancelled:
        with JOB_LOCK:
            JOB.update(state='cancelled', phase='', error='Update cancelled')
    except Exception as exc:
        _log(f'Update failed: {exc}', 'err')
        with JOB_LOCK:
            JOB.update(state='error', phase='', error=str(exc))


def _recover_job(source, virtual=False):
    def progress(done, total):
        with JOB_LOCK:
            pct = 100.0 * done / max(total, 1)
            JOB.update(overall_pct=round(pct, 1),
                       current=dict(id='', title='Linking media' if virtual else 'Restoring media', stage='recover', pct=pct,
                                    detail=f'{done / 1048576:.1f} / {total / 1048576:.1f} MiB'))

    try:
        _log('Checking Lilith catalog and archive checksum…')
        result = recovery.restore(source, STOP_EVENT, progress, virtual=virtual)
        _log(f"Restored {result['videos']} items into {result['slug']}. Original ZIM unchanged.", 'ok')
        with JOB_LOCK:
            JOB.update(state='done', phase='done', overall_pct=100, total=result['videos'],
                       done=result['videos'], result=dict(result, recovered=True))
    except P.BuildCancelled:
        with JOB_LOCK:
            JOB.update(state='cancelled', phase='', error='Recovery cancelled')
    except Exception as exc:
        _log(f'Recovery failed: {exc}', 'err')
        with JOB_LOCK:
            JOB.update(state='error', phase='', error=str(exc))


def _clamp_delay(val):
    try:
        n = float(val or 0)
    except (TypeError, ValueError):
        return 0.0
    if n != n:  # NaN
        return 0.0
    return max(0.0, min(120.0, n))


def _wait_if_paused(vid='', vtitle=''):
    if not PAUSE_EVENT.is_set():
        return
    with JOB_LOCK:
        prev_state = JOB.get('state', 'running')
        prev_phase = JOB.get('phase', 'downloading')
        JOB.update(state='paused', phase='paused',
                   current={'id': vid, 'title': vtitle, 'stage': 'paused', 'pct': 0.0,
                            'detail': 'Paused by user'})
    _log('⏸ Build paused. Click Resume to continue or Cancel to stop.', level='warn')
    while PAUSE_EVENT.is_set():
        if STOP_EVENT.wait(0.2):
            PAUSE_EVENT.clear()
            raise P.BuildCancelled('Build cancelled by user')
    with JOB_LOCK:
        if JOB.get('state') == 'paused':
            JOB.update(state=prev_state, phase=prev_phase)
    _log('▶ Build resumed.')


def _sleep_between_downloads(delay_sec, jitter=True, vid='', vtitle=''):
    wait = float(delay_sec)
    if wait <= 0:
        return
    if jitter:
        wait += random.uniform(0.0, min(3.0, wait * 0.4))
    _log(f'⏳ Waiting {wait:.1f}s before next download…')
    end = time.monotonic() + wait
    while True:
        _wait_if_paused(vid, vtitle)
        rem = end - time.monotonic()
        if rem <= 0:
            break
        with JOB_LOCK:
            JOB['current'] = {
                'id': vid, 'title': vtitle, 'stage': 'delay',
                'pct': round(100.0 * (wait - rem) / max(wait, 0.01), 1),
                'detail': f'Waiting {rem:.0f}s before next download…',
            }
        if STOP_EVENT.wait(min(0.25, rem)):
            raise P.BuildCancelled('Build cancelled by user')


def _build_job(payload):
    STOP_EVENT.clear()
    PAUSE_EVENT.clear()
    try:
        name = (payload.get('name') or 'archive').strip()
        slug = P.slugify(name)
        title = (payload.get('title') or name or 'Offline Archive').strip()
        channel = (payload.get('channel') or '').strip()
        template_id = (payload.get('template') or 'youtube').strip().lower()
        chip_order = list(payload.get('chipOrder') or [])
        videos = [dict(v) for v in (payload.get('videos') or [])]
        enc = payload.get('encoding') or {}
        meta = payload.get('metadata') or {}
        ai_opts = payload.get('ai') or {}
        proxy_pool = P.ProxyPool(payload.get('proxy'))

        if not videos and payload.get('url'):
            _log('Listing videos from source URL…')
            listing = P.list_videos(payload['url'], proxy_pool=proxy_pool, stop_event=STOP_EVENT,
                                    source_plugin=payload.get('source_plugin','auto'))
            vids = listing['videos']
            if payload.get('ids'):
                want = set(payload['ids'])
                vids = [v for v in vids if v['id'] in want]
            videos = vids
            if not channel:
                channel = listing.get('channel', '')

        if not videos:
            raise RuntimeError('No videos selected for build.')

        preset_key = enc.get('preset', '720p')
        base_enc = dict(P.PRESETS.get(preset_key, P.PRESETS['720p']))
        audio_only = bool(enc.get('audio_only', base_enc.get('audio_only', preset_key == 'audio')))
        crf = str(enc.get('crf') or base_enc['crf'])
        ff_preset = str(enc.get('ff_preset') or base_enc['preset'])
        maxh = 0 if audio_only else int(enc.get('maxh') if enc.get('maxh') is not None else base_enc['maxh'])
        fps = int(enc.get('fps') or base_enc['fps'] or 30)
        audio = str(enc.get('audio') or base_enc['audio'])
        speed_mode = str(enc.get('speed_mode') or 'smart_copy')
        threads = int(enc.get('threads') or 0)
        subs_enabled = bool(enc.get('subs_enabled', False)) and not audio_only
        subs_langs = str(enc.get('subs_langs') or 'en.*,id.*')
        clean_ws = bool(enc.get('clean_workspace', False))
        delay_sec = _clamp_delay(enc.get('delay_sec', 0))
        delay_jitter = bool(enc.get('delay_jitter', True))

        ws = os.path.join(P.WORKSPACES, slug)
        checks = zim_project.FileChecks()
        recovered = recovery.validate_selection(ws, videos, payload, STOP_EVENT, checks=checks)
        ws = P.prepare_workspace(slug, template_id=template_id)
        if not recovered:
            P.save_workspace_plan(ws, title=title, channel=channel, videos_spec=videos,
                                  chip_order=chip_order, metadata=meta, template_id=template_id)

        px_info = f' · proxy={proxy_pool.mode}({len(proxy_pool.pool)})' if proxy_pool.active() else ''
        _log(f'Project: {title} ({slug}) · {len(videos)} videos · {maxh}p · mode={speed_mode} · template={template_id}{px_info}')
        with JOB_LOCK:
            JOB.update(phase='downloading', total=len(videos), done=0)
            _recalc_overall()

        direct_local = bool(enc.get('direct_local', False)) and not bool(recovered)
        direct_by_vid = {}
        direct_by_rel = {}
        for idx, v in enumerate(videos, 1):
            if STOP_EVENT.is_set():
                raise P.BuildCancelled('Build cancelled by user')
            vid = v['id']
            vtitle = v.get('title') or vid
            vdur = v.get('duration')
            _wait_if_paused(vid, vtitle)

            with JOB_LOCK:
                JOB['current'] = {'id': vid, 'title': vtitle, 'stage': 'download', 'pct': 0.0, 'detail': 'queued…'}
                _recalc_overall()

            def _prog(stage, pct, detail, _vid=vid, _vtitle=vtitle):
                with JOB_LOCK:
                    JOB['current'] = {'id': _vid, 'title': _vtitle, 'stage': stage, 'pct': float(pct), 'detail': detail}
                    _recalc_overall()

            did_online_download = False
            try:
                local_src = (v.get('local_path') or '').strip()
                expected_ext = '.m4a' if audio_only else '.mp4'
                can_direct = (
                    direct_local
                    and speed_mode == 'smart_copy'
                    and bool(local_src)
                    and os.path.isfile(local_src)
                    and local_src.lower().endswith(expected_ext)
                )
                if vid in recovered:
                    size = recovered[vid].get('size')
                    if size is None:  # Workspaces created before virtual recovery.
                        size = os.path.getsize(os.path.join(ws, recovered[vid]['files'][0]))
                    res = dict(skipped=True, size=size)
                elif can_direct:
                    res = P.prepare_direct_local_media(
                        vid, ws, local_src,
                        title=vtitle,
                        audio_only=audio_only,
                        duration_hint=vdur,
                        log=lambda m: _log(m),
                        progress_cb=_prog,
                        stop_event=STOP_EVENT,
                        source_checks=checks,
                    )
                    direct_by_vid[vid] = (res['rel_src'], res['direct_path'])
                    direct_by_rel[res['rel_src']] = res['direct_path']
                else:
                    res = P.fetch_video(
                        vid, ws,
                        title=vtitle,
                        subs_enabled=subs_enabled,
                        comments=bool(enc.get('comments_enabled')),
                        metadata=bool(enc.get('metadata_enabled') or ai_opts.get('enabled')),
                        subs_langs=subs_langs,
                        crf=crf, preset=ff_preset, maxh=maxh, fps=fps, audio=audio,
                        speed_mode=speed_mode, threads=threads,
                        proxy_pool=proxy_pool,
                        duration_hint=vdur,
                        source_url=v.get('url', ''),
                        local_path=local_src,
                        audio_only=audio_only,
                        log=lambda m: _log(m),
                        progress_cb=_prog,
                        stop_event=STOP_EVENT,
                        source_checks=checks,
                    )
                    did_online_download = (not res.get('skipped')) and (not local_src)
                with JOB_LOCK:
                    if res.get('skipped'):
                        JOB['skipped'] += 1
                        _log_msg = f'↷ Cached {vid} ({res["size"] / 1048576:.1f} MiB)'
                    else:
                        JOB['ok'] += 1
                        _log_msg = None
                if _log_msg:
                    _log(_log_msg)
            except P.BuildCancelled:
                raise
            except Exception as e:
                with JOB_LOCK:
                    JOB['failed'] += 1
                    JOB['failed_ids'].append(vid)
                _log(f'FAIL {vid} ({vtitle[:40]}): {e}', level='err')

            with JOB_LOCK:
                JOB['done'] = idx
                JOB['current'] = {'id': vid, 'title': vtitle, 'stage': 'done', 'pct': 100.0, 'detail': ''}
                _recalc_overall()

            _wait_if_paused(vid, vtitle)
            if idx < len(videos) and delay_sec > 0 and did_online_download:
                _sleep_between_downloads(delay_sec, delay_jitter, vid, vtitle)

        if recovered and JOB['failed']:
            raise ValueError('New media failed. Retry the full selection to keep the recovered library intact.')
        videos, chip_order = _run_ai_on_workspace_if_enabled(ws, videos, chip_order, ai_opts)
        if not recovered:
            P.save_workspace_plan(ws, title=title, channel=channel, videos_spec=videos,
                                  chip_order=chip_order, metadata=meta, template_id=template_id)

        settings = dict(preset='audio' if audio_only else preset_key, speed_mode=speed_mode,
                        crf=crf, maxh=maxh, fps=fps, audio=audio, ff_preset=ff_preset)
        _finish_manifest_and_zim(ws, slug, title, channel, videos, chip_order, meta, template_id,
                                 clean_ws=clean_ws, options=dict(enc, subs_enabled=subs_enabled),
                                 project_settings=settings, checks=checks,
                                 direct_by_vid=direct_by_vid, direct_by_rel=direct_by_rel)

    except P.BuildCancelled:
        PAUSE_EVENT.clear()
        _log('Build cancelled. Already downloaded videos remain cached in workspace.', level='warn')
        with JOB_LOCK:
            JOB.update(state='cancelled', phase='', error='Cancelled by user')
            if JOB['started_at']:
                JOB['elapsed'] = round(time.time() - JOB['started_at'], 1)
    except Exception as e:
        _log(f'Build failed: {e}', level='err')
        with JOB_LOCK:
            JOB.update(state='error', error=str(e))
            if JOB['started_at']:
                JOB['elapsed'] = round(time.time() - JOB['started_at'], 1)


def _repackage_job(payload):
    STOP_EVENT.clear()
    try:
        slug = P.slugify(payload.get('slug') or payload.get('name') or 'archive')
        ws = os.path.join(P.WORKSPACES, slug)
        if not os.path.isdir(ws):
            raise RuntimeError(f'Workspace not found: {slug}')

        plan = P.load_workspace_plan(ws) or {}
        title = (payload.get('title') or plan.get('title') or slug).strip()
        channel = (payload.get('channel') or plan.get('channel') or '').strip()
        template_id = (payload.get('template') or plan.get('template') or 'youtube').strip().lower()
        videos = payload.get('videos') if payload.get('videos') is not None else plan.get('videos')
        chip_order = payload.get('chipOrder') if payload.get('chipOrder') is not None else plan.get('chipOrder', [])
        meta = payload.get('metadata') or plan.get('metadata') or {}
        checks = zim_project.FileChecks()
        recovered = recovery.validate_selection(ws, videos or [], payload, STOP_EVENT, checks=checks)
        if recovered and not videos:
            raise ValueError('No items selected for this recovered project')
        ai_opts = payload.get('ai') or {}

        with JOB_LOCK:
            JOB.update(phase='manifest', total=len(videos or []), done=len(videos or []))
            _recalc_overall()

        if videos:
            videos, chip_order = _run_ai_on_workspace_if_enabled(ws, [dict(v) for v in videos], list(chip_order or []), ai_opts)
            if not recovered:
                P.save_workspace_plan(ws, title=title, channel=channel, videos_spec=videos,
                                      chip_order=chip_order, metadata=meta, template_id=template_id)

        _log(f'Repackaging workspace "{slug}" with template "{template_id}" (no downloads)…')
        _finish_manifest_and_zim(ws, slug, title, channel, videos, chip_order, meta, template_id,
                                 options=payload.get('encoding'), checks=checks)
    except P.BuildCancelled:
        _log('Repackage cancelled.', level='warn')
        with JOB_LOCK:
            JOB.update(state='cancelled', phase='', error='Cancelled by user')
    except Exception as e:
        _log(f'Repackage failed: {e}', level='err')
        with JOB_LOCK:
            JOB.update(state='error', error=str(e))


def _finish_manifest_and_zim(ws, slug, title, channel, videos, chip_order, meta, template_id='youtube',
                             clean_ws=False, options=None, project_settings=None, checks=None,
                             direct_by_vid=None, direct_by_rel=None):
    with JOB_LOCK:
        JOB['phase'] = 'manifest'
        JOB['current'] = {'id': '', 'title': 'Building thumbnails & manifest…', 'stage': 'manifest', 'pct': 0.0, 'detail': ''}
        _recalc_overall()
    _log(f'Generating offline thumbnails, categories, and "{template_id}" UI manifest…')

    def _man_prog(i, n):
        pct = round(100.0 * i / max(1, n), 1)
        with JOB_LOCK:
            JOB['current'] = {'id': '', 'title': f'Manifest ({i}/{n})', 'stage': 'manifest', 'pct': pct, 'detail': f'{i}/{n} videos'}
            _recalc_overall()

    recovered = P.load_recovery(ws).get('records', {})
    if recovered:
        if template_id not in P.TEMPLATES:
            raise ValueError('Unsupported Lilith template')
        saved = (P.load_workspace_plan(ws) or {}).get('metadata') or {}
        meta = {**saved, **meta}
    man_kw = {'direct_media': direct_by_vid} if direct_by_vid else {}
    man = P.build_manifest(ws, title=title, channel=channel, videos_spec=videos,
                           chip_order=chip_order, template_id=template_id, progress_cb=_man_prog,
                           options=options, **man_kw)
    if recovered and man['count'] != len(videos):
        raise ValueError('Some selected files are missing. Use Start Build ZIM to import new media.')
    if man['count'] == 0:
        raise RuntimeError('0 videos available on disk to package into ZIM.')
    _log(f'Manifest ready: {man["count"]} videos · {len(man["chipOrder"])} categories · template={template_id}')

    with JOB_LOCK:
        JOB['phase'] = 'zim'
        JOB['current'] = {'id': '', 'title': 'Packaging ZIM archive…', 'stage': 'zim', 'pct': 0.0, 'detail': ''}
        _recalc_overall()

    zim_filename = slug + '.zim'
    zim_path = os.path.join(OUT_DIR, zim_filename)
    _close_archive(zim_path)
    if recovered and os.path.lexists(zim_path):
        from hub.zim_reader import inspect_archive, open_archive
        previous = zim_project.load_state(ws)
        if os.path.islink(zim_path) or not previous or not os.path.isfile(zim_path):
            raise ValueError('Another file occupies the edited output. Move it first.')
        report, _ = inspect_archive(open_archive(zim_path))
        existing = report.get('project') or {}
        if any(previous[k] != existing.get(k) for k in ('project_id', 'revision_id')):
            raise ValueError('Output is not the last revision of this workspace. Move it first.')
    _log(f'Packaging ZIM -> {zim_filename}…')

    def _zim_prog(i, n):
        pct = round(100.0 * i / max(1, n), 1)
        with JOB_LOCK:
            JOB['current'] = {'id': '', 'title': f'Writing ZIM ({i}/{n} items)', 'stage': 'zim', 'pct': pct, 'detail': f'{pct:.0f}%'}
            _recalc_overall()

    language = (meta.get('language') or 'eng').strip()
    creator_name = (meta.get('creator') or channel or '').strip()
    publisher = (meta.get('publisher') or 'Lilith').strip()
    description = (meta.get('description') or f'Offline archive: {title} ({man["count"]} videos)').strip()

    zim_kw = {'direct_media': direct_by_rel} if direct_by_rel else {}
    res = P.build_zim(
        zim_path, ws,
        title=title, name=slug,
        language=language, description=description,
        creator_name=creator_name, publisher=publisher,
        **({'tags': meta['tags']} if recovered and 'tags' in meta else {}),
        project_videos=videos, project_settings=project_settings, checks=checks,
        progress_cb=_zim_prog, stop_event=STOP_EVENT, **zim_kw,
    )
    if recovered:
        P.save_workspace_plan(ws, title, channel, videos, chip_order, meta, template_id)
    LAST_ZIM['filename'] = zim_filename
    LAST_ZIM['path'] = zim_path

    result = {
        'filename': zim_filename, 'path': zim_path, 'size': res['size'],
        'videos': man['count'], 'items': res['items'], 'revision': res.get('revision'),
        'categories': len(man['chipOrder']), 'template': template_id,
    }
    if direct_by_rel:
        result['direct_videos'] = len(direct_by_rel)
        result['direct_bytes'] = sum(os.path.getsize(p) for p in direct_by_rel.values() if os.path.isfile(p))
    mode = (options or {}).get('cleanup_mode') or ('now' if clean_ws or (options or {}).get('clean_workspace') else 'keep')
    if mode not in ('keep','countdown','now'):
        mode = 'keep'
    online_ids = [v['id'] for v in man['videos']
                  if v['id'] not in recovered and (P._YT_ID_RE.fullmatch(v['id']) or v['id'].startswith('g_'))]
    if mode != 'keep' and online_ids:
        _log('ZIM verified. Cleanup removes packaged online media cache and metadata; rebuilding requires downloading again.', level='warn')
        deadline = time.monotonic() + (30 if mode == 'countdown' else 0)
        with JOB_LOCK:
            JOB.update(phase='cleanup', result=result, overall_pct=100.0,
                       current={'id':'','title':'ZIM ready','stage':'cleanup','pct':100.0,'detail':''},
                       cleanup={'mode':mode,'state':'waiting','seconds':max(0,round(deadline-time.monotonic()))})
        while not STOP_EVENT.is_set() and time.monotonic() < deadline:
            with JOB_LOCK:
                JOB['cleanup']['seconds'] = max(0, int(deadline-time.monotonic()+0.999))
            STOP_EVENT.wait(0.2)
        if STOP_EVENT.is_set():
            with JOB_LOCK:
                JOB['cleanup'].update(state='kept',seconds=0)
            _log('Cleanup cancelled. ZIM and cache kept.')
        else:
            with JOB_LOCK:
                JOB['cleanup'].update(state='deleting',seconds=0)
            try:
                cleaned = P.clean_archived_cache(ws,online_ids,stop_event=STOP_EVENT)
                with JOB_LOCK:
                    JOB['cleanup'].update(cleaned,state='partial' if cleaned['errors'] or cleaned['cancelled'] else 'cleaned')
                _log(f'Cleanup removed {cleaned["removed"]} files ({cleaned["freed"]/1048576:.1f} MiB).')
            except Exception as e:
                _log(f'Cache cleanup incomplete: {e}',level='warn')
                with JOB_LOCK:
                    JOB['cleanup'].update(state='partial')
    _log(f'DONE -> {zim_path} ({res["size"] / 1048576:.1f} MiB, {res["items"]} items)', level='ok')
    with JOB_LOCK:
        JOB.update(state='done',phase='done',overall_pct=100.0,eta_sec=0,
                   elapsed=round(time.time()-(JOB['started_at'] or time.time()),1),
                   current={'id':'','title':'Complete','stage':'done','pct':100.0,'detail':f'{res["size"]/1048576:.1f} MiB'},
                   result=result)


def _resolve_preview_target(path_after_preview):
    parts = path_after_preview.lstrip('/').split('/', 1)
    first = urllib.parse.unquote(parts[0]) if parts else ''
    if first.lower().endswith('.zim'):
        safe_name = os.path.basename(first)
        zp = os.path.join(OUT_DIR, safe_name)
        rel = parts[1] if len(parts) > 1 else 'index.html'
        return zp, rel or 'index.html'

    zp = LAST_ZIM.get('path')
    if not zp or not os.path.exists(zp):
        zims = P.list_zims(OUT_DIR)
        zp = zims[0]['path'] if zims else None
    return zp, path_after_preview.lstrip('/') or 'index.html'


def _serve_zim(handler, path_after_preview):
    zim_path, relpath = _resolve_preview_target(path_after_preview)
    if not zim_path or not os.path.exists(zim_path):
        handler.send_error(404, 'No ZIM file found to preview')
        return
    try:
        arch = _get_archive(zim_path)
        entry = arch.get_entry_by_path(relpath)
    except Exception:
        handler.send_error(404, 'Not found in ZIM: ' + relpath)
        return
    if entry is None or entry.is_redirect:
        handler.send_error(404, 'Not found in ZIM: ' + relpath)
        return

    item = entry.get_item()
    mv = memoryview(item.content)
    total = len(mv)
    mime = item.mimetype or P.MIMES.get(os.path.splitext(relpath)[1].lower(), 'application/octet-stream')
    start, end = 0, max(0, total - 1)
    status = 200
    rng = handler.headers.get('Range')
    if rng and rng.startswith('bytes=') and total > 0:
        try:
            s, _, e = rng[6:].partition('-')
            start = int(s) if s else 0
            end = int(e) if e else total - 1
            end = min(end, total - 1)
            if 0 <= start <= end < total:
                status = 206
        except Exception:
            start, end, status = 0, total - 1, 200

    slice_len = (end - start + 1) if total > 0 else 0
    handler.send_response(status)
    handler.send_header('Content-Type', mime)
    handler.send_header('Accept-Ranges', 'bytes')
    handler.send_header('Content-Length', str(slice_len))
    if status == 206:
        handler.send_header('Content-Range', f'bytes {start}-{end}/{total}')
    handler.end_headers()
    try:
        pos = start
        lim = end + 1
        while pos < lim:
            nxt = min(pos + 262144, lim)
            handler.wfile.write(mv[pos:nxt])
            pos = nxt
    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
        pass


def _safe_config_response(cfg):
    ai = dict(cfg['ai'])
    has_key = bool(ai.get('api_key'))
    ai['has_api_key'] = has_key
    ai['api_key'] = '__KEEP__' if has_key else ''

    pr = dict(cfg['proxy'])
    au = {
        'enabled': bool(cfg['auth'].get('enabled')),
        'username': cfg['auth'].get('username') or 'admin',
        'has_password': bool(cfg['auth'].get('password_hash')),
        'session_hours': int(cfg['auth'].get('session_hours') or 24),
    }
    ck = dict(cfg.get('cookies') or {'mode': 'none', 'file_path': '', 'browser': ''})
    ck['has_uploaded_file'] = os.path.isfile(os.path.join(P.ROOT, 'cookies.txt'))
    sn = dict(cfg.get('sound') or P.DEFAULT_CONFIG['sound'])
    sn['has_custom_done'] = bool(P.get_custom_sound_path('done'))
    sn['has_custom_error'] = bool(P.get_custom_sound_path('error'))
    return {'ai': ai, 'proxy': pr, 'auth': au, 'cookies': ck, 'sound': sn, 'providers': P.AI_PROVIDER_DEFAULTS}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _client_ip(self):
        peer = (self.client_address[0] or '').strip()
        if peer in ('127.0.0.1', '::1', '::ffff:127.0.0.1'):
            fwd = (self.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
            if fwd:
                return fwd
        return peer

    def _check_csrf(self):
        sfs = (self.headers.get('Sec-Fetch-Site') or '').strip().lower()
        if sfs == 'cross-site':
            return False
        origin = (self.headers.get('Origin') or '').strip()
        host = (self.headers.get('Host') or '').strip().lower()
        if origin == 'null':
            return False
        if origin:
            ou = urllib.parse.urlparse(origin)
            if ou.netloc.lower() != host:
                return False
        ct = (self.headers.get('Content-Type') or '').lower()
        xreq = (self.headers.get('X-ZMK-Requested-With') or '').strip()
        return bool(xreq == '1' or ct.startswith('application/json'))

    def _cookie_hdr(self, tok, ttl):
        is_https = (self.headers.get('X-Forwarded-Proto') or '').lower() == 'https'
        sec = '; Secure' if is_https else ''
        return f'{SESSION_COOKIE}={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age={ttl}{sec}'

    def _json(self, obj, code=200, extra_headers=None):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _read_body(self):
        n = int(self.headers.get('Content-Length', 0))
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        return json.loads(raw.decode('utf-8', errors='replace')) if raw else {}

    def _guard(self, is_api=False):
        if _is_authenticated(self):
            return True
        if is_api:
            self._json({'error': 'Authentication required', 'login_url': '/login'}, 401)
        else:
            self.send_response(302)
            self.send_header('Location', '/login')
            self.end_headers()
        return False

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path

        # Public auth endpoints
        if path == '/login':
            if not _auth_required() or _is_authenticated(self):
                self.send_response(302)
                self.send_header('Location', '/')
                self.end_headers()
                return
            b = LOGIN_HTML.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b)
            return

        if path == '/api/auth/status':
            a = _auth_cfg()
            self._json({
                'enabled': _auth_required(),
                'authenticated': _is_authenticated(self),
                'username': a.get('username') or 'admin',
                'has_password': bool(a.get('password_hash')),
                'session_hours': int(a.get('session_hours') or 24),
            })
            return

        # Protected routes
        if not self._guard(is_api=path.startswith('/api/')):
            return

        if path == '/':
            ui = _ui_path()
            if not os.path.exists(ui):
                self.send_error(500, 'ui.html not found')
                return
            with open(ui, 'rb') as page:
                b = render_ui(page.read())
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b)

        elif path == '/lilith_harvester.user.js':
            hp = next((c for c in (
                os.path.join(P.ROOT, 'lilith_harvester.user.js'),
                os.path.join(P.ASSET_ROOT, 'lilith_harvester.user.js'),
            ) if os.path.isfile(c)), '')
            if not hp:
                self.send_error(404, 'lilith_harvester.user.js not found')
                return
            b = open(hp, 'rb').read()
            self.send_response(200)
            self.send_header('Content-Type', 'application/javascript; charset=utf-8')
            self.send_header('Content-Length', str(len(b)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b)

        elif path == '/api/info':
            libzim_ok, libzim_err = False, ''
            try:
                import libzim  # noqa
                libzim_ok = True
            except Exception as exc:
                libzim_err = str(exc)
            try:
                disk_free = shutil.disk_usage(OUT_DIR).free
            except Exception:
                disk_free = 0
            cfg = P.load_config()
            self._json({
                'app': APP_NAME,
                'version': APP_VERSION,
                'platform': sys.platform,
                'cpu_count': os.cpu_count() or 1,
                'disk_free': disk_free,
                'frozen': bool(getattr(sys, 'frozen', False)),
                'root': P.ROOT,
                'out_dir': OUT_DIR,
                'presets': P.PRESETS,
                'templates': P.TEMPLATES,
                'ai_providers': P.AI_PROVIDER_DEFAULTS,
                'auth_enabled': _auth_required(),
                'proxy_enabled': bool(cfg['proxy'].get('enabled') and cfg['proxy'].get('pool')),
                'proxy_count': len(cfg['proxy'].get('pool') or []),
                'tools': {
                    'ytdlp': os.path.exists(P.YTDLP) or bool(shutil.which('yt-dlp')),
                    'ytdlp_version': P.get_ytdlp_version(),
                    'ffmpeg': os.path.exists(P.FFMPEG) or bool(shutil.which('ffmpeg')),
                    'libzim': libzim_ok,
                    'libzim_error': libzim_err,
                },
            })

        elif path == '/api/config':
            self._json(_safe_config_response(P.load_config()))

        elif path in ('/api/sound/done', '/api/sound/error'):
            kind = path.rsplit('/', 1)[-1]
            sp = P.get_custom_sound_path(kind)
            if not sp or not os.path.isfile(sp):
                self._json({'error': 'No custom sound set'}, 404)
                return
            ext = os.path.splitext(sp)[1].lower()
            mime = P.SOUND_MIMES.get(ext, 'application/octet-stream')
            with open(sp, 'rb') as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass

        elif path == '/api/job':
            with JOB_LOCK:
                if JOB['state'] == 'running' and JOB['started_at']:
                    JOB['elapsed'] = round(time.time() - JOB['started_at'], 1)
                self._json(dict(JOB))

        elif path == '/api/zims':
            self._json({'zims': P.list_zims(OUT_DIR), 'out_dir': OUT_DIR})

        elif path == '/api/workspaces':
            self._json({'workspaces': P.list_workspaces()})

        elif path.startswith('/api/workspaces/'):
            slug = P.slugify(urllib.parse.unquote(path[len('/api/workspaces/'):]))
            ws = os.path.join(P.WORKSPACES, slug)
            if not os.path.isdir(ws):
                self._json({'error': 'Workspace not found'}, 404)
                return
            plan = P.load_workspace_plan(ws) or {}
            try:
                state = P.load_recovery(ws)
                project = zim_project.load_state(ws)
                sources = {item['id']: item['source'] for item in project['items']} if project else {}
            except (OSError, ValueError) as exc:
                self._json({'error': str(exc)}, 400)
                return
            vids = plan.get('videos') or []
            if not vids:
                vdir = os.path.join(ws, 'videos')
                for f in sorted(os.listdir(vdir)) if os.path.isdir(vdir) else []:
                    if f.endswith('.mp4'):
                        vid = f[:-4]
                        mp = os.path.join(ws, 'meta', vid + '.json')
                        md = json.load(open(mp, encoding='utf-8')) if os.path.exists(mp) else {}
                        vids.append({
                            'id': vid, 'url': f'https://www.youtube.com/watch?v={vid}' if P._YT_ID_RE.fullmatch(vid) else '',
                            'title': md.get('title') or vid, 'duration': md.get('duration'),
                            'channel': md.get('uploader') or '', 'desc': (md.get('description') or '')[:300], 'tags': [],
                        })
            else:
                for v in vids:
                    if v['id'] in state.get('records', {}):
                        v.update(recovered=True, url='', local_path='',
                                 source_kind=sources.get(v['id'], 'unknown'))
                        continue
                    v.setdefault('url', f'https://www.youtube.com/watch?v={v["id"]}' if P._YT_ID_RE.fullmatch(v['id']) else '')
                    mp = os.path.join(ws, 'meta', v['id'] + '.json')
                    if os.path.exists(mp):
                        try:
                            md = json.load(open(mp, encoding='utf-8'))
                            if not v.get('title') and md.get('title'):
                                v['title'] = md['title']
                            if v.get('duration') is None and md.get('duration'):
                                v['duration'] = md['duration']
                            if not v.get('desc') and md.get('description'):
                                v['desc'] = md['description'][:300]
                        except Exception:
                            pass
            self._json({
                'slug': slug, 'title': plan.get('title') or slug,
                'channel': plan.get('channel') or '', 'template': plan.get('template') or 'youtube',
                'chipOrder': plan.get('chipOrder') or [], 'metadata': plan.get('metadata') or {},
                'videos': vids, 'recovered': bool(state),
                'linked_source': state['source'] if 'virtual' in state else None,
                'project': zim_project.summary(project) if project else None,
            })

        elif path.startswith('/api/download/'):
            fname = os.path.basename(urllib.parse.unquote(path[len('/api/download/'):]))
            fp = os.path.join(OUT_DIR, fname)
            if not fname.lower().endswith('.zim') or not os.path.isfile(fp):
                self.send_error(404, 'ZIM file not found')
                return
            sz = os.path.getsize(fp)
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
            self.send_header('Content-Length', str(sz))
            self.end_headers()
            try:
                with open(fp, 'rb') as fh:
                    while True:
                        chunk = fh.read(262144)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass

        elif path == '/preview':
            self.send_response(302)
            self.send_header('Location', '/preview/')
            self.end_headers()

        elif path.startswith('/preview/'):
            rest = path[len('/preview/'):]
            if rest and '/' not in rest and rest.lower().endswith('.zim'):
                self.send_response(302)
                self.send_header('Location', f'/preview/{rest}/')
                self.end_headers()
                return
            _serve_zim(self, rest)

        elif path == '/open':
            opened = _open_folder(OUT_DIR)
            self._json({
                'ok': True,
                'opened_native': opened,
                'headless': not opened,
                'path': os.path.abspath(OUT_DIR),
                'files': _list_folder_entries(OUT_DIR),
            })

        elif path == '/api/fs/list':
            qs = urllib.parse.parse_qs(u.query)
            req_path = (qs.get('path') or [''])[0]
            self._json(_browse_fs(req_path))

        else:
            self.send_error(404)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if not self._check_csrf():
            self._json({'error': 'Forbidden (CSRF / cross-origin policy)'}, 403)
            return
        try:
            body = self._read_body()
        except Exception as e:
            self._json({'error': f'Invalid JSON body: {e}'}, 400)
            return

        # Public login / logout endpoints
        if path == '/api/auth/login':
            ip = self._client_ip()
            allowed, retry_in = _check_rate_limit(ip)
            if not allowed:
                self._json({'ok': False, 'error': f'Too many failed attempts. Try again in {retry_in}s.'}, 429)
                return
            a = _auth_cfg()
            if not _auth_required():
                self._json({'ok': True})
                return
            user_in = str(body.get('username') or '').strip()
            pass_in = str(body.get('password') or '')
            user_ok = hmac.compare_digest(user_in, str(a.get('username') or 'admin'))
            pass_ok = P.verify_password(pass_in, a.get('password_hash'), a.get('password_salt'))
            if not (user_ok and pass_ok):
                _record_login_fail(ip)
                self._json({'ok': False, 'error': 'Invalid username or password.'}, 401)
                return
            _clear_login_fails(ip)
            hours = 168 if body.get('remember') else int(a.get('session_hours') or 24)
            tok, ttl = _create_session(user_in, hours=hours)
            cookie = self._cookie_hdr(tok, ttl)
            self._json({'ok': True, 'username': user_in}, extra_headers={'Set-Cookie': cookie})
            return

        if path == '/api/auth/logout':
            tok = _extract_session_token(self.headers)
            _delete_session(tok)
            cookie = self._cookie_hdr('', 0)
            self._json({'ok': True}, extra_headers={'Set-Cookie': cookie})
            return

        # Protected APIs
        if not self._guard(is_api=True):
            return

        if path == '/api/auth/revoke-all':
            cur = _extract_session_token(self.headers)
            _revoke_other_sessions(keep_tok=cur)
            self._json({'ok': True})

        elif path == '/api/list-progress':
            with LIST_LOCK:
                match = bool(body.get('request_id')) and LIST_JOB.get('token') == body.get('request_id')
                if match and body.get('cancel'):
                    LIST_JOB['stop'].set()
                state = {k: LIST_JOB[k] for k in ('tab','count','total','preview')} if match else {}
            self._json(state)

        elif path in ('/api/list','/api/estimate-library'):
            try:
                self._json(_list_page(body,estimate=True) if path=='/api/estimate-library' else _list_page(body))
            except P.BuildCancelled:
                self._json({'cancelled': True})
            except ValueError as exc:
                self._json({'error': str(exc)}, 400)
            except Exception as e:
                self._json({'error': str(e)}, 500)

        elif path == '/api/import':
            try:
                self._json(P.parse_import_data(body.get('content', ''), body.get('filename', '')))
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/fetch-meta':
            ids = body.get('ids') or []
            if not isinstance(ids, list) or not ids:
                self._json({'error': 'Provide non-empty ids array'}, 400)
                return
            try:
                self._json(P.fetch_missing_metadata(ids[:200]))
            except Exception as e:
                self._json({'error': str(e)}, 500)

        elif path == '/api/config':
            try:
                # Guard: cannot enable login without setting a password first
                if isinstance(body.get('auth'), dict) and body['auth'].get('enabled'):
                    cur_auth = P.load_config()['auth']
                    if not body['auth'].get('password') and not cur_auth.get('password_hash'):
                        self._json({'error': 'Set a password before enabling Login protection.'}, 400)
                        return
                saved = P.save_config(body)
                extra = None
                # If user just enabled auth (or changed password), keep their current browser logged in!
                if isinstance(body.get('auth'), dict) and saved['auth'].get('enabled'):
                    tok, ttl = _create_session(saved['auth'].get('username') or 'admin',
                                               hours=int(saved['auth'].get('session_hours') or 24))
                    extra = {'Set-Cookie': self._cookie_hdr(tok, ttl)}
                resp = _safe_config_response(saved)
                resp['ok'] = True
                self._json(resp, extra_headers=extra)
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/ytdlp/update':
            self._json(P.update_ytdlp())

        elif path in ('/api/sound/done', '/api/sound/error'):
            kind = path.rsplit('/', 1)[-1]
            try:
                fname = str(body.get('filename') or '').strip()
                b64 = str(body.get('data_b64') or '').strip()
                if ',' in b64 and b64.lower().startswith('data:'):
                    b64 = b64.split(',', 1)[1]
                if not fname or not b64:
                    raise ValueError('Provide filename and base64 audio data')
                raw = base64.b64decode(b64, validate=True)
                saved = P.save_custom_sound(kind, fname, raw)
                resp = _safe_config_response(saved)
                resp['ok'] = True
                self._json(resp)
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)

        elif path == '/api/cookies/upload':
            txt = str(body.get('content') or '')
            if not txt.strip():
                self._json({'ok': False, 'error': 'Empty cookies.txt content'}, 400)
                return
            dst = os.path.join(P.ROOT, 'cookies.txt')
            with open(dst, 'w', encoding='utf-8') as fh:
                fh.write(txt)
            if not P.IS_WIN:
                try:
                    os.chmod(dst, 0o600)
                except OSError:
                    pass
            saved = P.save_config({'cookies': {'mode': 'file', 'file_path': dst}})
            resp = _safe_config_response(saved)
            resp['ok'] = True
            self._json(resp)

        elif path == '/api/scan-local':
            try:
                self._json(P.scan_local_media_folder(body.get('folder_path', '')))
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/proxy/test':
            try:
                pool = body.get('pool')
                if pool is None:
                    pool = P.load_config()['proxy'].get('pool') or []
                self._json(P.test_proxy_pool(pool))
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path == '/api/ai/test':
            try:
                self._json(P.ai_test_connection(body.get('ai')))
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)

        elif path == '/api/ai/categorize':
            vids = body.get('videos') or []
            if not vids:
                self._json({'error': 'No videos provided for AI categorization'}, 400)
                return
            try:
                res = P.ai_categorize_videos(
                    vids,
                    existing_categories=body.get('existing_categories'),
                    ai_cfg=body.get('ai'),
                )
                self._json(res)
            except Exception as e:
                self._json({'error': str(e)}, 400)

        elif path in ('/api/update-preview', '/api/update'):
            try:
                archive = recovery.library_path(body.get('filename'))
                if not isinstance(body.get('source'), str) or not body['source'].strip():
                    raise ValueError('Enter a media folder, URL or @channel')
                if path == '/api/update-preview':
                    self._json(_list_page(body, update_path=archive))
                    return
                if not isinstance(body.get('token'), str) or len(body['token']) != 64:
                    raise ValueError('Preview this update before applying it.')
            except P.BuildCancelled:
                self._json({'cancelled': True})
                return
            except Exception as exc:
                self._json({'error': str(exc)}, 400)
                return
            with JOB_LOCK:
                if JOB['state'] in ('running', 'paused'):
                    self._json({'error': 'A job is already running'}, 409)
                    return
                STOP_EVENT.clear()
                PAUSE_EVENT.clear()
                JOB.clear()
                JOB.update(_fresh_job())
                JOB.update(state='running', phase='preparing', started_at=time.time(),
                           update_source=archive.name)
            threading.Thread(target=_update_job, args=(archive, body), daemon=True).start()
            self._json({'started': True})

        elif path == '/api/recover':
            try:
                source = recovery.library_path(body.get('filename'))
                virtual = body.get('virtual', False)
                if type(virtual) is not bool:
                    raise ValueError('Invalid virtual workspace option')
            except (ValueError, OSError) as exc:
                self._json({'error': str(exc)}, 400)
                return
            with JOB_LOCK:
                if JOB['state'] in ('running', 'paused'):
                    self._json({'error': 'A job is already running'}, 409)
                    return
                STOP_EVENT.clear()
                PAUSE_EVENT.clear()
                JOB.clear()
                JOB.update(_fresh_job())
                JOB.update(state='running', phase='recover', started_at=time.time())
            threading.Thread(target=_recover_job, args=(source, virtual), daemon=True).start()
            self._json({'started': True})

        elif path == '/api/build':
            with JOB_LOCK:
                if JOB['state'] in ('running', 'paused'):
                    self._json({'error': 'A build is already running'}, 409)
                    return
                PAUSE_EVENT.clear()
                JOB.clear()
                JOB.update(_fresh_job())
                JOB.update(state='running', phase='preparing', started_at=time.time())
            threading.Thread(target=_build_job, args=(body,), daemon=True).start()
            self._json({'started': True})

        elif path == '/api/repackage':
            with JOB_LOCK:
                if JOB['state'] in ('running', 'paused'):
                    self._json({'error': 'A build is already running'}, 409)
                    return
                PAUSE_EVENT.clear()
                JOB.clear()
                JOB.update(_fresh_job())
                JOB.update(state='running', phase='preparing', started_at=time.time())
            threading.Thread(target=_repackage_job, args=(body,), daemon=True).start()
            self._json({'started': True})

        elif path == '/api/pause':
            with JOB_LOCK:
                st = JOB.get('state')
            if st in ('running', 'paused'):
                PAUSE_EVENT.set()
                self._json({'paused': True})
            else:
                self._json({'error': 'No active build to pause'}, 409)

        elif path == '/api/resume':
            with JOB_LOCK:
                st = JOB.get('state')
            if PAUSE_EVENT.is_set() or st == 'paused':
                PAUSE_EVENT.clear()
                self._json({'resumed': True})
            else:
                self._json({'error': 'Build is not paused'}, 409)

        elif path == '/api/cancel':
            STOP_EVENT.set()
            PAUSE_EVENT.clear()
            self._json({'cancelling': True})

        elif path == '/api/job/clear-log':
            with JOB_LOCK:
                JOB['log'] = []
            self._json({'ok': True})

        elif path == '/api/open':
            # Security: strictly whitelist only OUT_DIR or a workspace subdirectory inside WORKSPACES
            kind = str(body.get('kind') or 'out').strip().lower()
            slug = str(body.get('slug') or '').strip()
            if kind == 'workspace' and slug:
                cand = os.path.abspath(os.path.join(P.WORKSPACES, P.slugify(slug)))
                ws_root = os.path.abspath(P.WORKSPACES)
                target = cand if (os.path.commonpath([ws_root, cand]) == ws_root and os.path.isdir(cand)) else None
            else:
                target = os.path.abspath(OUT_DIR)
            if target and os.path.isdir(target):
                opened = _open_folder(target)
                self._json({
                    'ok': True,
                    'opened_native': opened,
                    'headless': not opened,
                    'path': target,
                    'files': _list_folder_entries(target),
                })
            else:
                self._json({'error': 'Allowed directory does not exist'}, 404)

        elif path in ('/api/stop-kiwix', '/api/stop-preview'):
            self._json(_stop_served_kiwix())

        elif path == '/api/shutdown':
            self._json({'ok': True, 'message': 'Shutting down Lilith…'})
            STOP_EVENT.set()
            PAUSE_EVENT.clear()
            with LIST_LOCK:
                if LIST_JOB:
                    LIST_JOB['stop'].set()
            def _bye():
                time.sleep(0.35)
                httpd = SERVER_REF.get('httpd')
                if httpd:
                    httpd.shutdown()
            threading.Thread(target=_bye, daemon=True).start()

        else:
            self.send_error(404)

    def do_DELETE(self):
        if not self._check_csrf():
            self._json({'error': 'Forbidden (CSRF / cross-origin policy)'}, 403)
            return
        if not self._guard(is_api=True):
            return
        u = urllib.parse.urlparse(self.path)
        path = u.path
        if path in ('/api/sound/done', '/api/sound/error'):
            kind = path.rsplit('/', 1)[-1]
            try:
                saved = P.delete_custom_sound(kind)
                resp = _safe_config_response(saved)
                resp['ok'] = True
                self._json(resp)
            except Exception as e:
                self._json({'ok': False, 'error': str(e)}, 400)
        elif path.startswith('/api/zims/'):
            fname = os.path.basename(urllib.parse.unquote(path[len('/api/zims/'):]))
            fp = os.path.join(OUT_DIR, fname)
            if not fname.lower().endswith('.zim') or not os.path.isfile(fp):
                self._json({'error': 'ZIM file not found'}, 404)
                return
            try:
                with JOB_LOCK:
                    if JOB['state'] == 'running' and (JOB['phase'] == 'recover' or
                                                      JOB.get('update_source') == fname or P.linked_users(fp)):
                        self._json({'error': 'Cannot delete a linked source during a job.'}, 409)
                        return
                    _close_archive(fp)
                    os.remove(fp)
                if LAST_ZIM.get('filename') == fname:
                    LAST_ZIM['filename'] = None
                    LAST_ZIM['path'] = None
                self._json({'ok': True, 'deleted': fname})
            except Exception as e:
                self._json({'error': str(e)}, 500)
        else:
            self.send_error(404)


def _open_folder(path):
    """Open folder in native OS file manager if a GUI session exists. Returns True if opened natively."""
    try:
        if os.name == 'nt':
            os.startfile(path)
            return True
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', path])
            return True
        elif shutil.which('xdg-open') and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
            subprocess.Popen(['xdg-open', path])
            return True
    except Exception:
        pass
    return False


def _list_folder_entries(folder_path):
    entries = []
    try:
        for name in sorted(os.listdir(folder_path), key=lambda x: x.lower()):
            fp = os.path.join(folder_path, name)
            try:
                st = os.stat(fp)
                is_dir = os.path.isdir(fp)
                entries.append({
                    'name': name,
                    'is_dir': is_dir,
                    'size': 0 if is_dir else st.st_size,
                    'mtime': st.st_mtime,
                    'is_zim': (not is_dir) and name.lower().endswith('.zim'),
                })
            except OSError:
                continue
    except OSError:
        pass
    return entries


def _browse_fs(target_path):
    """Safe cross-platform directory browser for picking local media folders on Linux VPS & Windows."""
    raw = (target_path or '').strip()
    if not raw:
        if os.name == 'nt':
            import string
            drives = [f'{c}:\\' for c in string.ascii_uppercase if os.path.isdir(f'{c}:\\')]
            return {'ok': True, 'path': '', 'parent': '', 'is_root': True,
                    'dirs': [{'name': d, 'path': d} for d in drives], 'media_count': 0}
        raw = os.path.expanduser('~') or '/'
    cur = os.path.abspath(os.path.expanduser(raw))
    if not os.path.isdir(cur):
        return {'ok': False, 'error': f'Folder not found: {cur}'}
    parent = os.path.dirname(cur)
    if parent == cur:
        parent = '' if os.name == 'nt' else '/'
    dirs = []
    media_exts = {'.mp4', '.webm', '.mkv', '.mov', '.m4v', '.mp3', '.m4a', '.ogg', '.opus', '.wav', '.flac'}
    media_count = 0
    try:
        for entry in sorted(os.scandir(cur), key=lambda e: e.name.lower()):
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.startswith('.') and entry.name not in ('.', '..'):
                        continue
                    dirs.append({'name': entry.name, 'path': entry.path})
                elif entry.is_file(follow_symlinks=False):
                    if os.path.splitext(entry.name)[1].lower() in media_exts:
                        media_count += 1
            except OSError:
                continue
    except PermissionError:
        return {'ok': False, 'error': f'Permission denied: {cur}'}
    except OSError as e:
        return {'ok': False, 'error': str(e)}
    return {'ok': True, 'path': cur, 'parent': parent, 'is_root': False, 'dirs': dirs, 'media_count': media_count}


_KIWIX_PROC_NAMES = {'kiwix-serve', 'kiwix-serve.exe', 'kiwix-desktop', 'kiwix-desktop.exe', 'terra', 'terra.exe'}


def _stop_served_kiwix():
    released = _close_all_archives()
    if released:
        msg = f'Stopped {released} served preview ZIM(s) and released file lock(s).'
    else:
        msg = 'No active preview ZIMs open. Stop managed Kiwix in the Hub or close external readers manually.'
    return {'ok': True, 'released_previews': released, 'terra_unloaded': False,
            'killed': [], 'errors': [], 'message': msg}


def _has_gui():
    if os.name == 'nt' or sys.platform == 'darwin':
        return True
    return bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'))


def _launch_ui(url):
    if not _has_gui():
        return
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _find_free_port(host, preferred):
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred


def main(argv=None):
    ap = argparse.ArgumentParser(description=f'{APP_NAME} — YouTube & Video to Offline ZIM Studio')
    ap.add_argument('--host', default=DEFAULT_HOST, help='Bind host (use 0.0.0.0 on Linux VPS)')
    ap.add_argument('--port', type=int, default=DEFAULT_PORT, help='Bind port (default 8788)')
    ap.add_argument('--open', action='store_true', help='Open browser automatically')
    ap.add_argument('--no-browser', action='store_true', help='Do not auto-open browser')
    ap.add_argument('--init-auth', nargs=2, metavar=('USER', 'PASSWORD'),
                    help='Enable secure login with username & password and exit')
    args = ap.parse_args(argv)

    if args.init_auth:
        user, pwd = args.init_auth
        P.set_auth_credentials(user, pwd, enabled=True)
        print(f'Secure login enabled for user "{user}". Stored hashed in {P.CONFIG_PATH}')
        return

    # Optional env-based auth bootstrap (great for Docker / systemd!)
    env_u = (os.environ.get('LILITH_USER') or '').strip()
    env_p = os.environ.get('LILITH_PASS') or ''
    if env_u and env_p:
        P.set_auth_credentials(env_u, env_p, enabled=True)

    port = args.port if os.environ.get('ZMK_MANAGED') else _find_free_port(args.host, args.port)
    httpd = ThreadingHTTPServer((args.host, port), H)
    SERVER_REF['httpd'] = httpd

    display_host = '127.0.0.1' if args.host in ('0.0.0.0', '') else args.host
    url = f'http://{display_host}:{port}/'
    if sys.stdout is not None:
        auth_tag = 'LOCKED (Login ON)' if _auth_required() else 'OPEN (No Login)'
        print(f'{APP_NAME} v{APP_VERSION} running on http://{args.host}:{port}/ [{auth_tag}]', flush=True)
        if args.host == '0.0.0.0' and not _auth_required():
            print('[WARN] Listening on 0.0.0.0 without login! Run: python3 server.py --init-auth admin StrongPass', flush=True)

    auto_open = (getattr(sys, 'frozen', False) or args.open) and (not args.no_browser) and _has_gui()
    if auto_open:
        threading.Timer(0.5, _launch_ui, args=(url,)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if getattr(sys, 'frozen', False):
            import traceback
            with open(os.path.join(P.ROOT, 'lilith_error.log'), 'a', encoding='utf-8') as fh:
                fh.write(f'\n--- {time.strftime("%Y-%m-%d %H:%M:%S")} ---\n')
                traceback.print_exc(file=fh)
        raise
