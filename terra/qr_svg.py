"""
qr_svg.py — Pure-Python zero-dependency ISO/IEC 18004 QR Code SVG generator (Byte mode, ECC Level M, V1–V6).
100% offline — zero external JS CDN, zero third-party packages required.
"""
import html as html_mod

# (total_codewords, ec_codewords_per_block, num_blocks, data_capacity_bytes) for ECC Level M, Versions 1..6
_VER_SPEC = {
    1: (26,  10, 1, 14),
    2: (44,  16, 1, 26),
    3: (70,  26, 1, 42),
    4: (100, 18, 2, 62),
    5: (134, 24, 2, 84),
    6: (172, 16, 4, 106),
}
_ALIGN_POS = {
    1: [],
    2: [6, 18],
    3: [6, 22],
    4: [6, 26],
    5: [6, 30],
    6: [6, 34],
}

# GF(256) with primitive polynomial 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a, b):
    return 0 if (a == 0 or b == 0) else _EXP[_LOG[a] + _LOG[b]]


def _rs_gen_poly(degree):
    poly = [1]
    for i in range(degree):
        factor = [1, _EXP[i]]
        nxt = [0] * (len(poly) + 1)
        for j, a in enumerate(poly):
            for k, b in enumerate(factor):
                nxt[j + k] ^= _gf_mul(a, b)
        poly = nxt
    return poly


def _rs_encode(data_cw, ec_len):
    gen = _rs_gen_poly(ec_len)
    rem = list(data_cw) + [0] * ec_len
    for i in range(len(data_cw)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data_cw):]


def _format_bits(mask_id):
    # ECC Level M = 00 (2 bits), mask_id = 3 bits
    data = (0b00 << 3) | (mask_id & 7)
    rem = data << 10
    for i in range(14, 9, -1):
        if rem & (1 << i):
            rem ^= (0b10100110111 << (i - 10))
    return ((data << 10) | rem) ^ 0b101010000010010


def _build_matrix(text):
    raw = (text or '').encode('utf-8')
    ver = None
    for v in range(1, 7):
        if len(raw) <= _VER_SPEC[v][3]:
            ver = v
            break
    if ver is None:
        raw = raw[:_VER_SPEC[6][3]]
        ver = 6

    total_cw, ec_per_blk, n_blocks, _ = _VER_SPEC[ver]
    data_cw_total = total_cw - ec_per_blk * n_blocks

    # Encode bit stream: Mode 0100 (Byte), 8-bit length, payload bytes, terminator, pad bytes
    bits = []
    def _push(val, nbits):
        for i in range(nbits - 1, -1, -1):
            bits.append((val >> i) & 1)

    _push(0b0100, 4)
    _push(len(raw), 8)
    for b in raw:
        _push(b, 8)
    cap_bits = data_cw_total * 8
    _push(0, min(4, cap_bits - len(bits)))
    while len(bits) % 8 != 0:
        bits.append(0)
    data_cw = [sum(bits[i + k] << (7 - k) for k in range(8)) for i in range(0, len(bits), 8)]
    pad_cycle = (0xEC, 0x11)
    pidx = 0
    while len(data_cw) < data_cw_total:
        data_cw.append(pad_cycle[pidx & 1])
        pidx += 1

    # Split into blocks and interleave data + Reed-Solomon EC codewords
    blk_len = data_cw_total // n_blocks
    data_blocks, ec_blocks = [], []
    off = 0
    for _ in range(n_blocks):
        blk = data_cw[off:off + blk_len]
        off += blk_len
        data_blocks.append(blk)
        ec_blocks.append(_rs_encode(blk, ec_per_blk))

    codewords = []
    for i in range(blk_len):
        for blk in data_blocks:
            codewords.append(blk[i])
    for i in range(ec_per_blk):
        for eb in ec_blocks:
            codewords.append(eb[i])

    # Place function patterns
    size = 17 + 4 * ver
    grid = [[None] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def _set_func(r, c, val):
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = bool(val)
            is_func[r][c] = True

    def _finder(r0, c0):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    _set_func(r, c, False)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    _set_func(r, c, True)
                else:
                    _set_func(r, c, False)

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)

    # Alignment patterns
    apos = _ALIGN_POS[ver]
    for r0 in apos:
        for c0 in apos:
            if (r0 == 6 and c0 == 6) or (r0 == 6 and c0 == size - 7) or (r0 == size - 7 and c0 == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = (max(abs(dr), abs(dc)) != 1)
                    _set_func(r0 + dr, c0 + dc, val)

    # Timing patterns & dark module
    for i in range(8, size - 8):
        _set_func(6, i, (i % 2 == 0))
        _set_func(i, 6, (i % 2 == 0))
    _set_func(4 * ver + 9, 8, True)

    # Reserve format info areas
    for i in range(9):
        if not is_func[8][i]:
            _set_func(8, i, False)
        if not is_func[i][8]:
            _set_func(i, 8, False)
    for i in range(8):
        _set_func(8, size - 1 - i, False)
        if i < 7:
            _set_func(size - 1 - i, 8, False)

    # Zigzag data bit placement
    stream = []
    for cw in codewords:
        for i in range(7, -1, -1):
            stream.append((cw >> i) & 1)

    bidx = 0
    up = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    bit = stream[bidx] if bidx < len(stream) else 0
                    bidx += 1
                    grid[r][c] = bool(bit)
        col -= 2
        up = not up

    # Evaluate masks 0..7 (choose lowest penalty)
    masks = [
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: (r // 2 + c // 3) % 2 == 0,
        lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
        lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
        lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
    ]

    def _apply(mid):
        m = [row[:] for row in grid]
        fn = masks[mid]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and fn(r, c):
                    m[r][c] = not m[r][c]
        fb = _format_bits(mid)
        # Format bits placement per ISO 18004
        for i in range(6):
            bit = bool((fb >> i) & 1)
            m[i][8] = bit
            m[8][size - 1 - i] = bit
        m[7][8] = bool((fb >> 6) & 1)
        m[8][size - 7] = bool((fb >> 6) & 1)
        m[8][8] = bool((fb >> 7) & 1)
        m[8][size - 8] = bool((fb >> 7) & 1)
        m[8][7] = bool((fb >> 8) & 1)
        m[size - 7][8] = bool((fb >> 8) & 1)
        for i in range(9, 15):
            bit = bool((fb >> i) & 1)
            m[8][14 - i] = bit
            m[size - 15 + i][8] = bit
        return m

    def _penalty(m):
        pen = 0
        # Row & col runs
        for r in range(size):
            run_c = 1
            for c in range(1, size):
                if m[r][c] == m[r][c - 1]:
                    run_c += 1
                    if run_c == 5:
                        pen += 3
                    elif run_c > 5:
                        pen += 1
                else:
                    run_c = 1
        for c in range(size):
            run_r = 1
            for r in range(1, size):
                if m[r][c] == m[r - 1][c]:
                    run_r += 1
                    if run_r == 5:
                        pen += 3
                    elif run_r > 5:
                        pen += 1
                else:
                    run_r = 1
        # 2x2 blocks
        for r in range(size - 1):
            for c in range(size - 1):
                v = m[r][c]
                if m[r][c + 1] == v and m[r + 1][c] == v and m[r + 1][c + 1] == v:
                    pen += 3
        dark = sum(1 for r in range(size) for c in range(size) if m[r][c])
        pen += abs(int(dark * 100 / (size * size)) - 50) // 5 * 10
        return pen

    best_m = min((_apply(mid) for mid in range(8)), key=_penalty)
    return best_m


def make_qr_svg(text, box_px=6, border=3):
    mat = _build_matrix(text)
    n = len(mat)
    dim = (n + border * 2) * box_px
    rects = []
    for r, row in enumerate(mat):
        for c, val in enumerate(row):
            if val:
                x = (c + border) * box_px
                y = (r + border) * box_px
                rects.append(f'M{x} {y}h{box_px}v{box_px}h-{box_px}z')
    path_d = ''.join(rects)
    title = html_mod.escape((text or '')[:120])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" role="img" aria-label="QR: {title}">'
        f'<rect width="100%" height="100%" fill="#ffffff" rx="8"/>'
        f'<path d="{path_d}" fill="#0b1220"/>'
        f'</svg>'
    ).encode('utf-8')
