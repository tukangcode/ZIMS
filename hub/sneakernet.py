"""
hub/sneakernet.py — Sneakernet USB/SD Builder, USB-to-USB Sync, FAT32 Auto-Split,
and Native libzim + SHA-256 Archive Integrity Verifier.
"""
import datetime
import gc
import hashlib
import html as html_mod
import json
import os
import shutil
import tempfile
import re
import sys

FAT32_LIMIT = (4 * 1024 * 1024 * 1024) - 1   # 4,294,967,295 bytes
SPLIT_CHUNK_SIZE = 2 * 1024 * 1024 * 1024     # 2 GiB Kiwix .zimaa/.zimab standard
HASH_BUF = 1024 * 1024                        # 1 MiB


def sha256_file(path, stop_event=None):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        while True:
            if stop_event and stop_event.is_set():
                raise RuntimeError('Cancelled by user')
            chunk = fh.read(HASH_BUF)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_zim(zim_path, compute_sha256=True, stop_event=None):
    """Verify a .zim file using libzim native internal checksum check + metadata + optional SHA-256."""
    import libzim.reader as R
    ap = os.path.abspath(zim_path)
    if not os.path.isfile(ap):
        return {'ok': False, 'path': ap, 'error': 'File not found'}

    st = os.stat(ap)
    info = {
        'ok': False,
        'filename': os.path.basename(ap),
        'path': ap,
        'size': st.st_size,
        'mtime': int(st.st_mtime),
        'title': os.path.splitext(os.path.basename(ap))[0],
        'language': '',
        'date': '',
        'article_count': 0,
        'media_count': 0,
        'has_fulltext_index': False,
        'has_checksum': False,
        'checksum_valid': False,
        'zim_checksum': '',
        'sha256': '',
        'error': '',
    }
    arch = None
    try:
        arch = R.Archive(ap)
        for k, dst in (('Title', 'title'), ('Language', 'language'), ('Date', 'date')):
            try:
                raw = arch.get_metadata(k)
                if raw:
                    val = raw.decode('utf-8', errors='replace') if isinstance(raw, (bytes, bytearray)) else str(raw)
                    if val.strip():
                        info[dst] = val.strip()
            except Exception:
                pass
        info['article_count'] = int(getattr(arch, 'article_count', 0))
        info['media_count'] = int(getattr(arch, 'media_count', 0))
        info['has_fulltext_index'] = bool(getattr(arch, 'has_fulltext_index', False))
        info['has_checksum'] = bool(getattr(arch, 'has_checksum', False))
        try:
            info['zim_checksum'] = str(getattr(arch, 'checksum', '') or '')
        except Exception:
            pass
        if hasattr(arch, 'check'):
            info['checksum_valid'] = bool(arch.check())
        else:
            info['error'] = 'libzim does not support integrity checking'
        info['ok'] = info['has_checksum'] and info['checksum_valid']
        if not info['ok'] and not info['error']:
            info['error'] = 'Internal checksum missing or invalid'
    except Exception as e:
        info['error'] = str(e)
        info['ok'] = False
    finally:
        if arch is not None:
            del arch
        gc.collect()

    if info['ok'] and compute_sha256:
        try:
            info['sha256'] = sha256_file(ap, stop_event=stop_event)
        except Exception as e:
            info['error'] = str(e)
            info['ok'] = False
    return info


def list_target_drives():
    """List mounted drives/partitions with filesystem (FAT32/exFAT/NTFS) and free space."""
    drives = []
    try:
        import psutil
        for part in psutil.disk_partitions(all=False):
            mp = part.mountpoint
            if not mp or not os.path.isdir(mp):
                continue
            fstype = (part.fstype or '').upper()
            opts = (part.opts or '').lower()
            try:
                du = shutil.disk_usage(mp)
            except OSError:
                continue
            is_rem = ('removable' in opts) or (
                os.name != 'nt' and mp.startswith(('/media/', '/mnt/', '/run/media/'))
            )
            drives.append({
                'mountpoint': mp,
                'device': part.device,
                'fstype': fstype or 'UNKNOWN',
                'is_fat32': fstype in ('FAT32', 'VFAT', 'FAT', 'MSDOS'),
                'is_removable': is_rem,
                'total': du.total,
                'free': du.free,
            })
    except Exception:
        pass
    # Sort removable drives first so USB/SD cards appear at the top!
    drives.sort(key=lambda d: (not d['is_removable'], d['mountpoint']))
    return drives


def _detect_fs_for_path(target_dir):
    ap = os.path.abspath(target_dir)
    best = None
    best_len = -1
    for d in list_target_drives():
        mp = os.path.abspath(d['mountpoint'])
        try:
            matches = os.path.commonpath((os.path.normcase(mp), os.path.normcase(ap))) == os.path.normcase(mp)
        except ValueError:
            continue
        if matches and len(mp) > best_len:
            best = d
            best_len = len(mp)
    return best


def discover_all_zims(roots):
    """Collect deduplicated .zim inventory across Lilith, Luna, Terra, and extra folders."""
    out = []
    seen = set()
    for label, folder in roots:
        if not folder or not os.path.isdir(folder):
            continue
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for fn in names:
            if not fn.lower().endswith('.zim'):
                continue
            fp = os.path.abspath(os.path.join(folder, fn))
            nc = os.path.normcase(fp)
            if nc in seen or not os.path.isfile(fp):
                continue
            seen.add(nc)
            st = os.stat(fp)
            out.append({
                'filename': fn,
                'path': fp,
                'source': label,
                'size': st.st_size,
                'mtime': int(st.st_mtime),
                'needs_fat32_split': st.st_size > FAT32_LIMIT,
            })
    out.sort(key=lambda x: (-x['mtime'], x['filename'].lower()))
    return out


def _copy_file_cancellable(src, dst, expected, stop_event=None):
    with tempfile.TemporaryDirectory(dir=os.path.dirname(dst), prefix='.sync-') as tmp:
        staged = os.path.join(tmp, 'content')
        with open(src, 'rb') as fin, open(staged, 'xb') as fout:
            while True:
                if stop_event and stop_event.is_set():
                    raise RuntimeError('Cancelled by user')
                buf = fin.read(HASH_BUF)
                if not buf:
                    break
                fout.write(buf)
        if sha256_file(staged, stop_event) != expected:
            raise IOError('Copy failed SHA-256 verification')
        os.replace(staged, dst)


def _split_zim_fat32(src, dst_dir, base_filename, stop_event=None, expected=None):
    """Stage and verify the whole set before replacing any existing parts."""
    count = (os.path.getsize(src) + SPLIT_CHUNK_SIZE - 1) // SPLIT_CHUNK_SIZE
    if not 1 <= count <= 676:
        raise ValueError('Invalid number of split ZIM parts')
    names = [base_filename + chr(97+i//26) + chr(97+i%26) for i in range(count)]
    pattern = re.compile(re.escape(base_filename) + '[a-z]{2}', re.I)
    stale = [f for f in os.listdir(dst_dir) if pattern.fullmatch(f) and f not in names]
    if stale or os.path.exists(os.path.join(dst_dir, base_filename)):
        raise ValueError('Conflicting ZIM parts on target. Choose an empty folder.')
    with tempfile.TemporaryDirectory(dir=dst_dir, prefix='.split-') as tmp:
        parts = []
        with open(src,'rb') as fin:
            for name in names:
                written = 0
                with open(os.path.join(tmp,name),'xb') as fout:
                    while written < SPLIT_CHUNK_SIZE:
                        if stop_event and stop_event.is_set():
                            raise RuntimeError('Cancelled by user')
                        chunk = fin.read(min(HASH_BUF, SPLIT_CHUNK_SIZE-written))
                        if not chunk:
                            break
                        fout.write(chunk)
                        written += len(chunk)
                parts.append((name,os.path.join(dst_dir,name),written))
        h = hashlib.sha256()
        for name in names:
            with open(os.path.join(tmp,name),'rb') as f:
                while chunk := f.read(HASH_BUF):
                    if stop_event and stop_event.is_set():
                        raise RuntimeError('Cancelled by user')
                    h.update(chunk)
        if h.hexdigest() != (expected or sha256_file(src,stop_event)):
            raise IOError('Split SHA-256 verification failed')
        if all(os.path.isfile(path) and sha256_file(path,stop_event) ==
               sha256_file(os.path.join(tmp,name),stop_event) for name,path,_ in parts):
            return parts
        if any(os.path.lexists(path) for _,path,_ in parts):
            raise ValueError('Different split archives on target. Choose a new folder.')
        installed = []
        try:
            for name,path,_ in reversed(parts):
                os.replace(os.path.join(tmp,name),path)
                installed.append(path)
        except OSError:
            for path in installed:
                os.remove(path)
            raise
        return parts


def _write_start_here_html(target_dir, bundle_title, manifest_items, has_reader):
    esc = html_mod.escape
    now_s = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    rows = ''.join(
        f'<tr><td><b>{esc(it["filename"])}</b></td>'
        f'<td>{it["size"] / 1048576:.2f} MB</td>'
        f'<td>{"Split (" + str(len(it.get("parts") or [])) + " parts)" if it.get("split") else "Single .zim"}</td>'
        f'<td><code>{esc((it.get("sha256") or "")[:16])}…</code></td></tr>'
        for it in manifest_items
    )
    win_box = (
        '<div class="card"><h3>💻 Windows (1-Klik Tanpa Install / Offline)</h3>'
        '<p>Klik ganda <b><code>Start_Offline_Library.bat</code></b> di folder utama flashdisk ini. '
        'Browser akan terbuka otomatis di <code>http://127.0.0.1:8080/</code> di komputer ini.</p></div>'
        if has_reader else
        '<div class="card"><h3>💻 Windows / macOS / Linux</h3>'
        '<p>Buka file <code>.zim</code> di dalam folder <code>library/</code> menggunakan <b>Terra Server</b> atau aplikasi gratis <b>Kiwix Desktop</b>.</p></div>'
    )
    doc = f"""<!doctype html>
<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(bundle_title)} — Offline Sneakernet Guide</title>
<style>
  body{{margin:0;background:#0b1020;color:#eef4ff;font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
  .wrap{{max-width:920px;margin:0 auto;padding:28px 20px 60px}}
  h1{{margin:0 0 6px;font-size:24px}} .sub{{color:#8fa2c4;margin-bottom:22px}}
  .grid{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:20px}} @media(max-width:720px){{.grid{{grid-template-columns:1fr}}}}
  .card{{background:#141d33;border:1px solid #263654;border-radius:12px;padding:16px 18px}}
  h3{{margin:0 0 8px;color:#38bdf8}}
  table{{width:100%;border-collapse:collapse;background:#141d33;border:1px solid #263654;border-radius:10px;overflow:hidden}}
  th,td{{padding:9px 12px;border-bottom:1px solid #263654;text-align:left;font-size:13px}}
  th{{color:#8fa2c4;font-size:11.5px;text-transform:uppercase}}
  code{{background:#090d16;padding:2px 6px;border-radius:5px;color:#4ade80}}
</style></head><body><div class="wrap">
<h1>📦 {esc(bundle_title)}</h1>
<div class="sub">Offline Sneakernet Archive Package · Built {esc(now_s)} · {len(manifest_items)} ZIM Archive(s) · Zero Internet Required</div>
<div class="grid">
  {win_box}
  <div class="card"><h3>📱 Android / iPhone (Kiwix Mobile)</h3>
    <p>Salin file <code>.zim</code> dari folder <code>library/</code> ke HP (atau buka via Wi-Fi setelah menjalankan <code>Start_Offline_Library.bat</code> di laptop lalu scan QR Code), lalu buka di aplikasi <b>Kiwix</b>.</p>
  </div>
</div>
<h2 style="font-size:17px">Daftar Arsip (.zim) &amp; Checksum SHA-256</h2>
<table><thead><tr><th>Archive</th><th>Size</th><th>Format</th><th>SHA-256</th></tr></thead><tbody>{rows}</tbody></table>
<p style="color:#8fa2c4;font-size:12px;margin-top:18px">Checksum lengkap tersimpan di <code>SHA256SUMS.txt</code> &amp; <code>SNEAKERNET_MANIFEST.json</code>. Dibuat dengan ZIM Maker Kit (GNU GPLv3).</p>
</div></body></html>"""
    with open(os.path.join(target_dir, 'START_HERE.html'), 'w', encoding='utf-8') as fh:
        fh.write(doc)


def _install_portable_reader(target_dir, log=print):
    """
    Copy official Kiwix Tools (kiwix-serve.exe + kiwix-manage.exe + ICU DLLs) into target_dir/reader/
    plus a 100% portable 1-click Start_Offline_Library.bat (NO custom viewer page!).
    """
    exe_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cand_dirs = [
        os.path.join(exe_dir, 'bin'),
        os.path.join(exe_dir, '_bin_cache', 'kiwix'),
        exe_dir,
    ]
    ks_dir = None
    for d in cand_dirs:
        if os.path.isfile(os.path.join(d, 'kiwix-serve.exe')):
            ks_dir = d
            break
    if not ks_dir:
        return False

    reader_dir = os.path.join(target_dir, 'reader')
    os.makedirs(reader_dir, exist_ok=True)
    for fn in os.listdir(ks_dir):
        low = fn.lower()
        if low in ('kiwix-serve.exe', 'kiwix-manage.exe') or (low.startswith('icu') and low.endswith('.dll')):
            shutil.copy2(os.path.join(ks_dir, fn), os.path.join(reader_dir, fn))

    # 100% portable official kiwix-serve launcher (regenerates library.xml on any drive letter!)
    bat = (
        '@echo off\r\n'
        'setlocal DisableDelayedExpansion\r\n'
        'title Official Kiwix Offline Library (Port 8080)\r\n'
        'cd /d "%~dp0"\r\n'
        'set "LIB=%~dp0reader\\library.xml"\r\n'
        'if exist "%LIB%" del /f /q "%LIB%" >nul 2>&1\r\n'
        'for %%F in ("%~dp0library\\*.zim" "%~dp0library\\*.zimaa") do (\r\n'
        '  if exist "%%~fF" "%~dp0reader\\kiwix-manage.exe" "%LIB%" add "%%~fF" >nul 2>&1\r\n'
        ')\r\n'
        'if not exist "%LIB%" echo ^<library version="20110515"^>^</library^>> "%LIB%"\r\n'
        'start "" "http://127.0.0.1:8080/"\r\n'
        '"%~dp0reader\\kiwix-serve.exe" --address=127.0.0.1 --port=8080 --library "%LIB%" --monitorLibrary --skipInvalid --threads=4\r\n'
    )
    with open(os.path.join(target_dir, 'Start_Offline_Library.bat'), 'w', encoding='utf-8', newline='') as fh:
        fh.write(bat)
    log('✓ Bundled official Portable Kiwix Reader (kiwix-serve.exe HTTP :8080)')
    return True


def build_sneakernet_bundle(target_dir, zim_paths, bundle_title='Offline Sneakernet Library',
                            include_portable_reader=True, auto_split_fat32=True,
                            sync_skip_existing=True, log=print, progress_cb=None, stop_event=None):
    """Build or incrementally sync a Sneakernet USB / SD / Folder package."""
    if not (target_dir or '').strip():
        raise ValueError('Target USB / folder path is required')
    ap = os.path.abspath(target_dir.strip())
    valid_zims = [os.path.abspath(p) for p in (zim_paths or []) if p and os.path.isfile(p) and p.lower().endswith('.zim')]
    if not valid_zims:
        raise ValueError('Select at least one .zim archive to copy')

    if len(valid_zims) != len(zim_paths):
        raise ValueError('Missing or unsupported ZIM source')
    names = [os.path.basename(p).casefold() for p in valid_zims]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate output filenames. Rename the archives first.')
    if any(any(c in name for c in ('\\', '\\n', '\\r')) for name in names):
        raise ValueError('Unsupported filename for a portable checksum list')
    os.makedirs(ap, exist_ok=True)
    lib_dir = os.path.join(ap, 'library')
    os.makedirs(lib_dir, exist_ok=True)

    fs_info = _detect_fs_for_path(ap)
    is_fat32 = bool(fs_info and fs_info.get('is_fat32'))
    need_bytes = sum(os.path.getsize(p) for p in valid_zims) + (80 * 1024 * 1024 if include_portable_reader else 0)
    try:
        free_bytes = shutil.disk_usage(ap).free
    except OSError:
        free_bytes = 0
    if free_bytes and need_bytes > free_bytes and not sync_skip_existing:
        raise RuntimeError(
            f'Not enough free space on target ({free_bytes / 1073741824:.2f} GB free, need {need_bytes / 1073741824:.2f} GB).'
        )

    log(f'Sneakernet Builder → {ap} (FS={fs_info["fstype"] if fs_info else "UNKNOWN"}, {len(valid_zims)} ZIMs)')

    man_path = os.path.join(ap, 'SNEAKERNET_MANIFEST.json')
    manifest_items = []
    sha_lines = []
    copied_cnt, skipped_cnt, split_cnt = 0, 0, 0

    for idx, src in enumerate(valid_zims, 1):
        if stop_event and stop_event.is_set():
            raise RuntimeError('Cancelled by user')
        fn = os.path.basename(src)
        sz = os.path.getsize(src)
        if progress_cb:
            progress_cb('hashing', round(75.0 * (idx - 0.7) / len(valid_zims), 1), f'Hashing {fn}…')
        src_sha = sha256_file(src, stop_event=stop_event)

        if is_fat32 and sz > FAT32_LIMIT:
            if not auto_split_fat32:
                raise RuntimeError(f'{fn} is {sz / 1073741824:.2f} GB which exceeds FAT32 4 GB limit. Enable FAT32 Auto-Split or format drive as exFAT.')
            log(f'✂ Splitting {fn} for FAT32 compatibility (2 GiB parts)…')
            parts = _split_zim_fat32(src, lib_dir, fn, stop_event=stop_event, expected=src_sha)
            part_recs = []
            for pname, ppath, psz in parts:
                psha = sha256_file(ppath, stop_event=stop_event)
                sha_lines.append(f'{psha}  library/{pname}')
                part_recs.append({'filename': pname, 'size': psz, 'sha256': psha})
            manifest_items.append({
                'filename': fn, 'size': sz, 'sha256': src_sha,
                'split': True, 'parts': part_recs,
            })
            split_cnt += 1
            copied_cnt += 1
        else:
            dst = os.path.join(lib_dir, fn)
            if os.path.exists(dst+'aa'):
                raise ValueError('Split archive already on target. Choose a new folder.')
            already_synced = False
            if sync_skip_existing and os.path.isfile(dst) and os.path.getsize(dst) == sz:
                if sha256_file(dst, stop_event=stop_event) == src_sha:
                    already_synced = True
            if already_synced:
                log(f'↷ Sync skip (identical SHA-256): {fn}')
                skipped_cnt += 1
            else:
                if progress_cb:
                    progress_cb('copying', round(75.0 * (idx - 0.3) / len(valid_zims), 1), f'Copying {fn} ({sz / 1048576:.1f} MB)…')
                log(f'→ Copying {fn} ({sz / 1048576:.1f} MB)…')
                _copy_file_cancellable(src, dst, src_sha, stop_event=stop_event)
                copied_cnt += 1
            sha_lines.append(f'{src_sha}  library/{fn}')
            manifest_items.append({
                'filename': fn, 'size': sz, 'sha256': src_sha, 'split': False,
            })

        if progress_cb:
            progress_cb('copying', round(75.0 * idx / len(valid_zims), 1), f'Processed {idx}/{len(valid_zims)}: {fn}')

    has_reader = False
    if include_portable_reader:
        if progress_cb:
            progress_cb('reader', 85.0, 'Bundling Portable Read-Only Offline Reader…')
        has_reader = _install_portable_reader(ap, log=log)

    if progress_cb:
        progress_cb('manifest', 95.0, 'Writing SHA256SUMS.txt & START_HERE.html…')

    with open(os.path.join(ap, 'SHA256SUMS.txt'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(sha_lines) + '\n')

    manifest = {
        'bundle_title': bundle_title,
        'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'target_fs': fs_info['fstype'] if fs_info else 'UNKNOWN',
        'portable_reader_included': has_reader,
        'total_archives': len(manifest_items),
        'total_bytes': sum(it['size'] for it in manifest_items),
        'archives': manifest_items,
    }
    with open(man_path, 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)

    _write_start_here_html(ap, bundle_title, manifest_items, has_reader=has_reader)
    log(f'✓ Sneakernet bundle ready in {ap} ({copied_cnt} copied, {skipped_cnt} synced/skipped, {split_cnt} FAT32-split)')
    return {
        'ok': True,
        'target_dir': ap,
        'copied': copied_cnt,
        'skipped': skipped_cnt,
        'split': split_cnt,
        'total': len(manifest_items),
        'portable_reader': has_reader,
    }
