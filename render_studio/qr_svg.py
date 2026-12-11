from __future__ import annotations

from html import escape
from typing import List


# ISO/IEC 18004 Byte-mode QR code tables (Versions 1..6, ECC Level L)
# Capacity in bytes: V1=17, V2=32, V3=53, V4=78, V5=106, V6=134
_VERSIONS = [
    # (ver, size, data_codewords, ec_codewords_per_block, align_coords)
    (1, 21, 19, 7, []),
    (2, 25, 34, 10, [6, 18]),
    (3, 29, 55, 15, [6, 22]),
    (4, 33, 80, 20, [6, 26]),
    (5, 37, 108, 26, [6, 30]),
    (6, 41, 136, 18, [6, 34]),  # Note: V6 has 2 blocks of (68 data, 18 ec)
]
_V6_TWO_BLOCKS = {6}

_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(ec_len: int) -> List[int]:
    poly = [1]
    for i in range(ec_len):
        nxt = [0] * (len(poly) + 1)
        g = _GF_EXP[i]
        for j, c in enumerate(poly):
            nxt[j] ^= c
            nxt[j + 1] ^= _gf_mul(c, g)
        poly = nxt
    return poly


def _rs_encode(data: List[int], ec_len: int) -> List[int]:
    gen = _rs_generator(ec_len)
    buf = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = buf[i]
        if coef != 0:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], coef)
    return buf[len(data) :]


def _encode_codewords(payload: bytes) -> tuple[int, int, List[int]]:
    n = len(payload)
    chosen = None
    for v_info in _VERSIONS:
        ver, size, data_cw, ec_cw, align = v_info
        # Mode(4 bits) + Count(8 bits) + Data(8*n bits) <= data_cw * 8 - 4 (worst case header)
        if 4 + 8 + 8 * n <= data_cw * 8:
            chosen = v_info
            break
    if chosen is None:
        raise ValueError(f"QR payload too long ({n} bytes, max 134 bytes for V6-L)")

    ver, size, data_cw, ec_cw, _ = chosen
    bits: List[int] = []

    def _push(val: int, width: int) -> None:
        for b in range(width - 1, -1, -1):
            bits.append((val >> b) & 1)

    _push(0b0100, 4)  # Byte mode
    _push(n, 8)
    for byte in payload:
        _push(byte, 8)

    max_bits = data_cw * 8
    term = min(4, max_bits - len(bits))
    for _ in range(term):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)

    cws = [0] * (len(bits) // 8)
    for idx in range(len(cws)):
        v = 0
        for b in range(8):
            v = (v << 1) | bits[idx * 8 + b]
        cws[idx] = v

    pad_bytes = (0xEC, 0x11)
    pidx = 0
    while len(cws) < data_cw:
        cws.append(pad_bytes[pidx & 1])
        pidx += 1

    if ver in _V6_TWO_BLOCKS:
        half = data_cw // 2
        b1, b2 = cws[:half], cws[half:]
        e1, e2 = _rs_encode(b1, ec_cw), _rs_encode(b2, ec_cw)
        interleaved: List[int] = []
        for i in range(half):
            interleaved.append(b1[i])
            interleaved.append(b2[i])
        for i in range(ec_cw):
            interleaved.append(e1[i])
            interleaved.append(e2[i])
        return ver, size, interleaved

    ec = _rs_encode(cws, ec_cw)
    return ver, size, cws + ec


def _make_matrix(ver: int, size: int, align_coords: List[int], codewords: List[int]) -> List[List[bool]]:
    mat: List[List[int | None]] = [[None] * size for _ in range(size)]
    func: List[List[bool]] = [[False] * size for _ in range(size)]

    def _set(r: int, c: int, val: int) -> None:
        if 0 <= r < size and 0 <= c < size:
            mat[r][c] = val
            func[r][c] = True

    def _finder(r0: int, c0: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    _set(r, c, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    _set(r, c, 1)
                else:
                    _set(r, c, 0)

    _finder(0, 0)
    _finder(0, size - 7)
    _finder(size - 7, 0)

    # Alignment patterns
    for ar in align_coords:
        for ac in align_coords:
            if func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    _set(ar + dr, ac + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        bit = 1 if (i % 2 == 0) else 0
        if not func[6][i]:
            _set(6, i, bit)
        if not func[i][6]:
            _set(i, 6, bit)

    # Dark module + reserve format info strips
    _set(4 * ver + 9, 8, 1)
    for i in range(9):
        if not func[8][i]:
            _set(8, i, 0)
        if not func[i][8]:
            _set(i, 8, 0)
    for i in range(size - 8, size):
        if not func[8][i]:
            _set(8, i, 0)
        if not func[i][8]:
            _set(i, 8, 0)

    # Data bits placement (zigzag upward/downward)
    bits: List[int] = []
    for cw in codewords:
        for b in range(7, -1, -1):
            bits.append((cw >> b) & 1)

    b_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                cc = col + dc
                if not func[r][cc]:
                    mat[r][cc] = bits[b_idx] if b_idx < len(bits) else 0
                    b_idx += 1
        col -= 2
        upward = not upward

    # Evaluate 8 masks
    def _apply_mask(mask_id: int) -> List[List[int]]:
        out = [[0] * size for _ in range(size)]
        for r in range(size):
            for c in range(size):
                v = int(mat[r][c] or 0)
                if not func[r][c]:
                    cond = False
                    if mask_id == 0:
                        cond = (r + c) % 2 == 0
                    elif mask_id == 1:
                        cond = r % 2 == 0
                    elif mask_id == 2:
                        cond = c % 3 == 0
                    elif mask_id == 3:
                        cond = (r + c) % 3 == 0
                    elif mask_id == 4:
                        cond = (r // 2 + c // 3) % 2 == 0
                    elif mask_id == 5:
                        cond = ((r * c) % 2) + ((r * c) % 3) == 0
                    elif mask_id == 6:
                        cond = (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
                    elif mask_id == 7:
                        cond = (((r + c) % 2) + ((r * c) % 3)) % 2 == 0
                    if cond:
                        v ^= 1
                out[r][c] = v

        # Format info: ECC L (01) + mask_id -> 15 bits BCH
        fmt_data = (0b01 << 3) | mask_id
        d = fmt_data << 10
        gen = 0b10100110111
        for shift in range(4, -1, -1):
            if d & (1 << (shift + 10)):
                d ^= gen << shift
        fmt_bits = ((fmt_data << 10) | d) ^ 0b101010000010010

        for i in range(6):
            bit = (fmt_bits >> i) & 1
            out[8][size - 1 - i] = bit
            out[i][8] = bit
        out[8][size - 7] = (fmt_bits >> 6) & 1
        out[8][size - 8] = (fmt_bits >> 7) & 1
        out[7][8] = (fmt_bits >> 7) & 1
        out[size - 7][8] = (fmt_bits >> 8) & 1
        for i in range(6):
            bit = (fmt_bits >> (9 + i)) & 1
            out[8][5 - i] = bit
            out[size - 6 + i][8] = bit
        out[8][7] = (fmt_bits >> 8) & 1
        out[8][8] = (fmt_bits >> 7) & 1
        return out

    def _penalty(g: List[List[int]]) -> int:
        pen = 0
        for r in range(size):
            run = 1
            for c in range(1, size):
                if g[r][c] == g[r][c - 1]:
                    run += 1
                else:
                    if run >= 5:
                        pen += 3 + (run - 5)
                    run = 1
            if run >= 5:
                pen += 3 + (run - 5)
        for c in range(size):
            run = 1
            for r in range(1, size):
                if g[r][c] == g[r - 1][c]:
                    run += 1
                else:
                    if run >= 5:
                        pen += 3 + (run - 5)
                    run = 1
            if run >= 5:
                pen += 3 + (run - 5)
        for r in range(size - 1):
            for c in range(size - 1):
                s = g[r][c] + g[r + 1][c] + g[r][c + 1] + g[r + 1][c + 1]
                if s in (0, 4):
                    pen += 3
        return pen

    best_grid = _apply_mask(0)
    best_pen = _penalty(best_grid)
    for m in range(1, 8):
        cand = _apply_mask(m)
        p = _penalty(cand)
        if p < best_pen:
            best_pen = p
            best_grid = cand

    return [[bool(cell) for cell in row] for row in best_grid]


def generate_qr_matrix(data: str) -> List[List[bool]]:
    """Encode string into a boolean QR matrix using ISO/IEC 18004 Byte mode (V1..V6 ECC-L)."""
    raw = (data or "").encode("utf-8")
    ver, size, codewords = _encode_codewords(raw)
    align_coords = next(v[4] for v in _VERSIONS if v[0] == ver)
    return _make_matrix(ver, size, align_coords, codewords)


def generate_qr_svg(
    data: str,
    module_size: int = 6,
    border: int = 3,
    dark: str = "#12161D",
    light: str = "#FFFFFF",
) -> str:
    """Render a crisp pure-SVG QR code with zero third-party dependencies."""
    grid = generate_qr_matrix(data)
    n = len(grid)
    ms = max(2, int(module_size))
    bd = max(1, int(border))
    dim = (n + 2 * bd) * ms
    rects: List[str] = []
    for r, row in enumerate(grid):
        for c, val in enumerate(row):
            if val:
                x = (c + bd) * ms
                y = (r + bd) * ms
                rects.append(f'<rect x="{x}" y="{y}" width="{ms}" height="{ms}"/>')
    paths = "".join(rects)
    safe_title = escape(data[:120], quote=True)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" width="{dim}" height="{dim}" '
        f'role="img" aria-label="QR Code for {safe_title}" shape-rendering="crispEdges">'
        f'<rect width="{dim}" height="{dim}" rx="{ms}" fill="{light}"/>'
        f'<g fill="{dark}">{paths}</g>'
        f"</svg>"
    )
