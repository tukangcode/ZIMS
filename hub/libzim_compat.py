"""Cross-platform 64-bit ZIM writer compatibility shim for libzim.

Background
----------
On 64-bit Linux, macOS, and Termux ARM64 (LP64), C ``long`` is 64 bits so
``ftell()`` / ``fseek()`` inside libzim's ``zim::writer::BinaryFile`` handle
archives far larger than 2 GiB natively.

On 64-bit Windows (LLP64), C ``long`` is 32 bits. In ``libzim`` 9.6-9.8.x
(``python-libzim`` 3.12-4.1.0), ``BinaryFile::tellFilePos()``,
``BinaryFile::seek()``, and ``BinaryFile::seekEnd()`` call 32-bit ``ftell()``
and ``fseek()``. As soon as a ZIM archive being written crosses 2 GiB
(2,147,483,647 bytes), ``ftell()`` overflows and returns ``-1``, writing
``0xFFFFFFFFFFFFFFFF`` into the ZIM header offsets (``clusterPtrPos``,
``checksumPos``, etc.) and causing ``Archive()`` to reject the finished file
with ``"Zim file(s) is of bad size or corrupted."``.

This module dynamically inspects the loaded Windows x64 libzim PE image in
memory (with zero hardcoded RVAs):
- On non-Windows 64-bit platforms, it is a fast no-op (``native_64bit``).
- If a future upstream ``libzim`` release already imports ``_ftelli64`` /
  ``_fseeki64`` instead of ``ftell`` / ``fseek``, it is also a no-op.
- If ``zim-*.dll`` / ``libzim*.pyd`` imports 32-bit ``ftell`` / ``fseek`` for
  ``BinaryFile``, it verifies the exact call sites, NOPs the 32->64 sign
  extension (``cdqe`` / ``movsxd rax, eax``) after ``ftell``, and redirects
  the module's ``ftell`` / ``fseek`` IAT entries to ``_ftelli64`` /
  ``_fseeki64`` in memory.
"""
import ctypes
import os
import struct
import sys
import threading

_LOCK = threading.Lock()
_RESULT = None

_IMAGE_SCN_MEM_EXECUTE = 0x20000000
_PAGE_READWRITE = 0x04
_PAGE_EXECUTE_READWRITE = 0x40
_CRT_PREFIXES = ('api-ms-win-crt-stdio-', 'ucrtbase', 'msvcrt', 'msvcr')
_SAFE_FSEEK_CONTEXTS = (
    b'\x33\xd2',                  # xor edx, edx (BinaryFile::seekEnd)
    b'\x45\x33\xc0',              # xor r8d, r8d (SEEK_SET in BinaryFile::seek)
    b'\x41\xb8\x02\x00\x00\x00',  # mov r8d, 2   (SEEK_END in BinaryFile::seekEnd)
)


def _read_mem(addr, size):
    return bytes((ctypes.c_ubyte * size).from_address(addr))


def _read_cstr(addr, limit=256):
    raw = _read_mem(addr, limit)
    nul = raw.find(b'\x00')
    return (raw[:nul] if nul >= 0 else raw).decode('ascii', errors='replace')


def _find_loaded_libzim_modules(kernel32):
    """Return list of (basename, base_addr) for loaded libzim DLL/PYD modules."""
    hproc = kernel32.GetCurrentProcess()
    enum_fn = getattr(kernel32, 'K32EnumProcessModules', None)
    name_fn = getattr(kernel32, 'K32GetModuleFileNameExW', None)
    if enum_fn is None or name_fn is None:
        psapi = ctypes.WinDLL('psapi', use_last_error=True)
        enum_fn = psapi.EnumProcessModules
        name_fn = psapi.GetModuleFileNameExW

    enum_fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    enum_fn.restype = ctypes.c_bool
    name_fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
    name_fn.restype = ctypes.c_uint32

    cap = 512
    needed = ctypes.c_uint32(0)
    while True:
        arr = (ctypes.c_void_p * cap)()
        if not enum_fn(hproc, arr, ctypes.sizeof(arr), ctypes.byref(needed)):
            break
        count = needed.value // ctypes.sizeof(ctypes.c_void_p)
        if count <= cap:
            found = []
            buf = ctypes.create_unicode_buffer(1024)
            for i in range(count):
                mod = arr[i]
                if not mod:
                    continue
                n = name_fn(hproc, mod, buf, len(buf))
                if not n:
                    continue
                base_name = os.path.basename(buf.value).lower()
                if (base_name == 'zim.dll'
                        or (base_name.startswith(('zim-', 'libzim')) and base_name.endswith(('.dll', '.pyd')))):
                    found.append((os.path.basename(buf.value), int(mod)))
            if found:
                return found
            break
        cap = count + 64

    # Fallback: probe common module names directly
    kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p
    found = []
    for cand in ('zim-9.dll', 'zim-10.dll', 'zim-8.dll', 'zim.dll', 'libzim.pyd'):
        h = kernel32.GetModuleHandleW(cand)
        if h:
            found.append((cand, int(h)))
    return found


def _parse_pe64_in_memory(base):
    """Parse in-memory PE64 sections and CRT stdio imports. Returns (sections, imports) or None."""
    if _read_mem(base, 2) != b'MZ':
        return None
    pe_off = struct.unpack_from('<I', _read_mem(base + 0x3C, 4), 0)[0]
    if _read_mem(base + pe_off, 4) != b'PE\x00\x00':
        return None
    machine, num_sec = struct.unpack_from('<HH', _read_mem(base + pe_off + 4, 4), 0)
    if machine != 0x8664:
        return None
    opt_size = struct.unpack_from('<H', _read_mem(base + pe_off + 20, 2), 0)[0]
    opt_off = pe_off + 24
    magic = struct.unpack_from('<H', _read_mem(base + opt_off, 2), 0)[0]
    if magic != 0x20B:  # PE32+
        return None

    imp_rva, imp_sz = struct.unpack_from('<II', _read_mem(base + opt_off + 120, 8), 0)
    sec_off = opt_off + opt_size
    sections = []
    for i in range(num_sec):
        raw = _read_mem(base + sec_off + i * 40, 40)
        name = raw[:8].rstrip(b'\x00').decode('ascii', errors='replace')
        vsize, vaddr, rsize, raddr = struct.unpack_from('<IIII', raw, 8)
        chars = struct.unpack_from('<I', raw, 36)[0]
        sections.append((name, vaddr, max(vsize, rsize), chars))

    imports = {}
    if imp_rva and imp_sz:
        desc_addr = base + imp_rva
        while True:
            ot, _ts, _fwd, name_rva, first_thunk = struct.unpack_from('<IIIII', _read_mem(desc_addr, 20), 0)
            if ot == 0 and name_rva == 0:
                break
            dll_name = _read_cstr(base + name_rva)
            if dll_name.lower().startswith(_CRT_PREFIXES):
                thunk_rva = ot or first_thunk
                idx = 0
                while True:
                    val = struct.unpack_from('<Q', _read_mem(base + thunk_rva + idx * 8, 8), 0)[0]
                    if val == 0:
                        break
                    if not (val & (1 << 63)):
                        fn_name = _read_cstr(base + val + 2)
                        if fn_name in ('fseek', 'ftell', '_fseeki64', '_ftelli64', '_lseek', '_lseeki64'):
                            imports[fn_name] = (dll_name, first_thunk + idx * 8)
                    idx += 1
            desc_addr += 20

    return sections, imports


def _scan_iat_calls(base, sections, iat_rva):
    """Find all RIP-relative FF 15 (call) / FF 25 (jmp) instructions targeting iat_rva."""
    hits = []
    for _name, vaddr, size, chars in sections:
        if not (chars & _IMAGE_SCN_MEM_EXECUTE) or size < 6:
            continue
        code = _read_mem(base + vaddr, size)
        limit = len(code) - 6
        i = 0
        while i <= limit:
            if code[i] == 0xFF and code[i + 1] in (0x15, 0x25):
                disp = struct.unpack_from('<i', code, i + 2)[0]
                if vaddr + i + 6 + disp == iat_rva:
                    hits.append((vaddr + i, code[i + 1], code[max(0, i - 16):i], code[i + 6:i + 12]))
            i += 1
    return hits


def _patch_memory(kernel32, addr, data, prot):
    old = ctypes.c_uint32(0)
    if not kernel32.VirtualProtect(ctypes.c_void_p(addr), len(data), prot, ctypes.byref(old)):
        raise OSError(f'VirtualProtect failed at 0x{addr:x}: err={ctypes.get_last_error()}')
    try:
        ctypes.memmove(ctypes.c_void_p(addr), data, len(data))
    finally:
        kernel32.VirtualProtect(ctypes.c_void_p(addr), len(data), old.value, ctypes.byref(old))
    if prot == _PAGE_EXECUTE_READWRITE:
        kernel32.FlushInstructionCache(kernel32.GetCurrentProcess(), ctypes.c_void_p(addr), len(data))


def _patch_windows_libzim():
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
    kernel32.GetModuleHandleW.restype = ctypes.c_void_p
    kernel32.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    kernel32.GetProcAddress.restype = ctypes.c_void_p
    kernel32.VirtualProtect.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
    ]
    kernel32.VirtualProtect.restype = ctypes.c_bool
    kernel32.FlushInstructionCache.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    kernel32.FlushInstructionCache.restype = ctypes.c_bool

    try:
        import libzim  # noqa: F401
        import libzim.writer  # noqa: F401
    except Exception as exc:
        return {'ok': False, 'status': 'unavailable', 'detail': f'libzim import failed: {exc}'}

    modules = _find_loaded_libzim_modules(kernel32)
    if not modules:
        return {'ok': False, 'status': 'module_not_found', 'detail': 'Could not locate loaded libzim DLL'}

    saw_64bit = None
    saw_legacy_lseek = None

    for mod_name, base in modules:
        parsed = _parse_pe64_in_memory(base)
        if not parsed:
            continue
        sections, imports = parsed

        if 'ftell' in imports and 'fseek' in imports:
            ftell_dll, ftell_iat = imports['ftell']
            fseek_dll, fseek_iat = imports['fseek']

            crt_ftell = kernel32.GetModuleHandleW(ftell_dll) or kernel32.GetModuleHandleW('ucrtbase.dll')
            crt_fseek = kernel32.GetModuleHandleW(fseek_dll) or kernel32.GetModuleHandleW('ucrtbase.dll')
            p_ftelli64 = kernel32.GetProcAddress(crt_ftell, b'_ftelli64') if crt_ftell else None
            p_fseeki64 = kernel32.GetProcAddress(crt_fseek, b'_fseeki64') if crt_fseek else None
            if not p_ftelli64 or not p_fseeki64:
                return {'ok': False, 'status': 'crt_symbol_missing',
                        'detail': f'Could not resolve _ftelli64/_fseeki64 in {ftell_dll}'}

            ftell_sites = _scan_iat_calls(base, sections, ftell_iat)
            fseek_sites = _scan_iat_calls(base, sections, fseek_iat)
            if not (1 <= len(ftell_sites) <= 4 and 1 <= len(fseek_sites) <= 4):
                return {
                    'ok': False,
                    'status': 'unexpected_layout',
                    'module': mod_name,
                    'detail': f'Unexpected call counts in {mod_name}: ftell={len(ftell_sites)}, fseek={len(fseek_sites)}',
                }

            # Verify every ftell call site before writing any bytes
            nop_patches = []
            for rva, op, _before, after in ftell_sites:
                if op == 0x25:  # tail-call jmp [ftell]: _ftelli64 returns 64-bit rax directly
                    continue
                if after.startswith(b'\x48\x98'):  # cdqe (movsxd rax, eax)
                    nop_patches.append((base + rva + 6, b'\x90\x90'))
                elif after.startswith(b'\x48\x63\xc0'):  # movsxd rax, eax
                    nop_patches.append((base + rva + 6, b'\x90\x90\x90'))
                elif after.startswith(b'\x90\x90'):  # already patched
                    continue
                else:
                    return {
                        'ok': False,
                        'status': 'unexpected_layout',
                        'module': mod_name,
                        'detail': f'Unexpected instruction after ftell at RVA 0x{rva:x}: {after.hex()}',
                    }

            # Verify fseek call sites look like BinaryFile::seek / seekEnd
            for rva, _op, before, _after in fseek_sites:
                if not any(pat in before for pat in _SAFE_FSEEK_CONTEXTS):
                    return {
                        'ok': False,
                        'status': 'unexpected_layout',
                        'module': mod_name,
                        'detail': f'Unexpected fseek caller context at RVA 0x{rva:x}: {before.hex()}',
                    }

            # Apply code NOPs first, then IAT redirects
            for patch_addr, nops in nop_patches:
                _patch_memory(kernel32, patch_addr, nops, _PAGE_EXECUTE_READWRITE)
            _patch_memory(kernel32, base + ftell_iat, struct.pack('<Q', p_ftelli64), _PAGE_READWRITE)
            _patch_memory(kernel32, base + fseek_iat, struct.pack('<Q', p_fseeki64), _PAGE_READWRITE)

            return {
                'ok': True,
                'status': 'patched',
                'module': mod_name,
                'ftell_sites': len(ftell_sites),
                'fseek_sites': len(fseek_sites),
                'detail': f'Patched {mod_name} BinaryFile ftell/fseek -> _ftelli64/_fseeki64',
            }

        if '_ftelli64' in imports and '_fseeki64' in imports:
            saw_64bit = mod_name
        elif '_lseek' in imports:
            lseek_sites = _scan_iat_calls(base, sections, imports['_lseek'][1])
            if len(lseek_sites) > 2:
                saw_legacy_lseek = (mod_name, len(lseek_sites))

    if saw_64bit:
        return {
            'ok': True,
            'status': 'native_64bit',
            'module': saw_64bit,
            'detail': f'{saw_64bit} already uses 64-bit _ftelli64/_fseeki64',
        }
    if saw_legacy_lseek:
        mod_name, count = saw_legacy_lseek
        return {
            'ok': False,
            'status': 'legacy_32bit_lseek',
            'module': mod_name,
            'detail': f'Legacy {mod_name} uses 32-bit _lseek ({count} sites); upgrade to libzim>=4.0',
        }
    return {
        'ok': True,
        'status': 'no_32bit_stdio',
        'detail': 'No 32-bit ftell/fseek imports found in loaded libzim modules',
    }


def ensure_large_zim_support():
    """Ensure libzim.writer.Creator supports >2 GiB ZIM archives on this platform.

    Safe and idempotent to call before every ZIM build on all platforms.
    """
    global _RESULT
    if _RESULT is not None:
        return dict(_RESULT)
    with _LOCK:
        if _RESULT is not None:
            return dict(_RESULT)
        if sys.platform != 'win32':
            if ctypes.sizeof(ctypes.c_long) >= 8:
                _RESULT = {'ok': True, 'status': 'native_64bit', 'detail': '64-bit LP64 platform'}
            else:
                _RESULT = {
                    'ok': False,
                    'status': 'platform_32bit',
                    'detail': '32-bit C long may limit ZIM writer output to 2 GiB',
                }
        elif ctypes.sizeof(ctypes.c_void_p) < 8:
            _RESULT = {'ok': False, 'status': 'win32_32bit', 'detail': '32-bit Windows Python'}
        else:
            try:
                _RESULT = _patch_windows_libzim()
            except Exception as exc:
                _RESULT = {'ok': False, 'status': 'error', 'detail': str(exc)}
        return dict(_RESULT)
