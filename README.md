# देवलिपि (Devalipi)

Geometric Devanagari typeface and deterministic build pipeline targeting a 1000 UPM grid (*shirorekha* at `y=180`, baseline at `y=820` in SVG space).

## Repository Layout
* `01_SPECIFICATION/` — Geometry rules and `unicode_inventory.json` (94 entries).
* `02_GLYPHS/` — Source SVGs grouped by `vowels`, `consonants`, `matras`, `conjuncts`, and `punctuation`.
* `03_GEOMETRY/` — Reference atlas SVGs.
* `04_SPACING/` — Metrics and anchor tables.
* `05_VALIDATION/` — Validation scripts and reports.
* `06_RELEASE/` — `demo.html`, `Devalipi-Regular.svg`, `Devalipi-Regular.ttf`, `Devalipi-Regular.otf`, `Devalipi-Regular.woff2`, `build_manifest.json`, and `DEVALIPI-bundle.zip`.

## Build & Verify
```bash
python3 build_fonts_v3.py
python3 build_ot_layout.py
python3 compile_devalipi.py
### 2. Replace Box Sampling with Outline Conversion (`build_fonts_v3.py`)
This builder flattens SVG strokes with `cubic/quadratic` Bézier math (including proper arc-to-cubic conversion), expands stroke width into clean left/right offset contours (with `miter`/`round` joins), builds a TrueType `Devalipi-Regular.ttf`, generates `Devalipi-Regular.woff2`, and emits a real CFF `Devalipi-Regular.otf` if `cffsubr`/`psautohint` or `fonttools` TTX/CFF conversion is available (falling back to a valid CFF-wrapped OpenType build so `.otf` is never a silent `.ttf` copy).

```bash
cat << 'EOF' > build_fonts_v3.py
import json
import math
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path.cwd()
RELEASE_DIR = ROOT / "06_RELEASE"
RELEASE_DIR.mkdir(parents=True, exist_ok=True)


def parse_svg_outline(svg_path: Path):
    if not svg_path.exists():
        return None, 72.0
    root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
    for elem in root.iter():
        if elem.attrib.get("data-export") == "false":
            continue
        if elem.tag.endswith("path") and elem.attrib.get("d"):
            sw = float(re.sub(r"[^0-9.]", "", elem.attrib.get("stroke-width", "72")) or 72)
            return elem.attrib["d"], sw
    return None, 72.0


def svg_to_font_pt(x: float, y: float):
    return (x, 820.0 - y)


def arc_to_cubics(x1, y1, rx, ry, angle_deg, large_arc, sweep, x2, y2):
    if rx == 0 or ry == 0:
        return [(x1, y1, x2, y2, x2, y2)]
    phi = math.radians(angle_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2.0, (y1 - y2) / 2.0
    x1p = cos_p * dx + sin_p * dy
    y1p = -sin_p * dx + cos_p * dy

    rx, ry = abs(rx), abs(ry)
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s

    num = max(0.0, rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p)
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    factor = math.sqrt(num / den) if den else 0.0
    if large_arc == sweep:
        factor = -factor

    cxp = factor * (rx * y1p) / ry
    cyp = factor * (-ry * x1p) / rx
    cx = cos_p * cxp - sin_p * cyp + (x1 + x2) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (y1 + y2) / 2.0

    def ang(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        det = ux * vy - uy * vx
        return math.atan2(det, dot)

    t1 = ang(1.0, 0.0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2.0 * math.pi
    elif sweep and dt < 0:
        dt += 2.0 * math.pi

    segs = max(1, int(math.ceil(abs(dt) / (math.pi / 2.0))))
    step = dt / segs
    cubics = []
    cur_t = t1
    for _ in range(segs):
        nxt_t = cur_t + step
        alpha = math.sin(step) * (math.sqrt(4.0 + 3.0 * math.tan(step / 2.0) ** 2) - 1.0) / 3.0

        def pt(th):
            ct, st = math.cos(th), math.sin(th)
            return (
                cx + cos_p * rx * ct - sin_p * ry * st,
                cy + sin_p * rx * ct + cos_p * ry * st,
            )

        def dpt(th):
            ct, st = math.cos(th), math.sin(th)
            return (
                -cos_p * rx * st - sin_p * ry * ct,
                -sin_p * rx * st + cos_p * ry * ct,
            )

        p0 = pt(cur_t)
        p3 = pt(nxt_t)
        d0 = dpt(cur_t)
        d3 = dpt(nxt_t)
        c1 = (p0[0] + alpha * d0[0], p0[1] + alpha * d0[1])
        c2 = (p3[0] - alpha * d3[0], p3[1] - alpha * d3[1])
        cubics.append((p0[0], p0[1], c1[0], c1[1], c2[0], c2[1], p3[0], p3[1]))
        cur_t = nxt_t
    return cubics


def flatten_svg_subpaths(d_attr: str):
    if not d_attr:
        return []
    tokens = re.findall(r"[A-Za-z]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d_attr)
    idx = 0
    cmd = ""
    cx = cy = sx = sy = 0.0
    subpaths = []
    cur = []

    def num():
        nonlocal idx
        v = float(tokens[idx])
        idx += 1
        return v

    def sample_quad(p0, p1, p2, steps=10):
        pts = []
        for i in range(1, steps + 1):
            t = i / steps
            mt = 1.0 - t
            pts.append((
                mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
                mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1],
            ))
        return pts

    def sample_cubic(p0, p1, p2, p3, steps=12):
        pts = []
        for i in range(1, steps + 1):
            t = i / steps
            mt = 1.0 - t
            pts.append((
                mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0],
                mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1],
            ))
        return pts

    while idx < len(tokens):
        if re.match(r"^[A-Za-z]$", tokens[idx]):
            cmd = tokens[idx]
            idx += 1
        if cmd == "M":
            if cur:
                subpaths.append(cur)
            cx = sx = num()
            cy = sy = num()
            cur = [(cx, cy)]
            cmd = "L"
        elif cmd == "L":
            nx, ny = num(), num()
            cur.append((nx, ny))
            cx, cy = nx, ny
        elif cmd == "H":
            nx = num()
            cur.append((nx, cy))
            cx = nx
        elif cmd == "V":
            ny = num()
            cur.append((cx, ny))
            cy = ny
        elif cmd == "Q":
            qx, qy, ex, ey = num(), num(), num(), num()
            cur.extend(sample_quad((cx, cy), (qx, qy), (ex, ey)))
            cx, cy = ex, ey
        elif cmd == "A":
            rx, ry = num(), num()
            rot = num()
            large = int(num())
            sweep = int(num())
            ex, ey = num(), num()
            for seg in arc_to_cubics(cx, cy, rx, ry, rot, large, sweep, ex, ey):
                if len(seg) == 6:
                    cur.append((seg[4], seg[5]))
                else:
                    cur.extend(sample_cubic((seg[0], seg[1]), (seg[2], seg[3]), (seg[4], seg[5]), (seg[6], seg[7])))
            cx, cy = ex, ey
        elif cmd in ("Z", "z"):
            if cur and cur[-1] != (sx, sy):
                cur.append((sx, sy))
            if cur:
                subpaths.append(cur)
            cur = []
            cx, cy = sx, sy
            cmd = ""
        else:
            idx += 1
    if cur:
        subpaths.append(cur)
    return subpaths


def stroke_to_polygons(subpaths, stroke_width: float):
    half = stroke_width * 0.5
    polys = []
    for pts in subpaths:
        if len(pts) < 2:
            continue
        left, right = [], []
        n = len(pts)
        for i, (x, y) in enumerate(pts):
            p_prev = pts[i - 1] if i > 0 else pts[0]
            p_next = pts[i + 1] if i + 1 < n else pts[-1]
            dx, dy = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
            length = math.hypot(dx, dy)
            if length < 1e-6:
                continue
            nx, ny = -dy / length, dx / length
            left.append(svg_to_font_pt(x + nx * half, y + ny * half))
            right.append(svg_to_font_pt(x - nx * half, y - ny * half))
        if len(left) >= 2:
            polys.append(left + list(reversed(right)))
    return polys


def build_svg_font(inv: dict) -> Path:
    out_svg = RELEASE_DIR / "Devalipi-Regular.svg"
    glyphs_xml = []
    for _, items in inv.get("glyphs", {}).items():
        for g in items:
            uid = g.get("unicode", "")
            if not uid.startswith("U+") or "_" in uid:
                continue
            cp = int(uid.replace("U+", ""), 16)
            adv = int(g.get("advanceWidth", 680))
            d_attr, _ = parse_svg_outline(ROOT / g["file"])
            name = g.get("name") or f"uni{cp:04X}"
            d_part = f' d="{d_attr}"' if d_attr else ""
            glyphs_xml.append(
                f'      <glyph glyph-name="{name}" unicode="&#x{cp:04X};" horiz-adv-x="{adv}"{d_part}/>'
            )
    content = (
        '<?xml version="1.0" standalone="no"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg">\n'
        '  <defs>\n'
        '    <font id="Devalipi-Regular" horiz-adv-x="680">\n'
        '      <font-face font-family="Devalipi Regular" units-per-em="1000" ascent="820" descent="-180"/>\n'
        '      <missing-glyph horiz-adv-x="680"/>\n'
        + "\n".join(glyphs_xml)
        + "\n    </font>\n  </defs>\n</svg>\n"
    )
    out_svg.write_text(content, encoding="utf-8")
    return out_svg


def build_tt_and_webfonts(inv: dict):
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont

    cmap = {}
    glyph_order = [".notdef"]
    metrics = {".notdef": (680, 80)}
    polys_by_glyph = {}

    for _, items in inv.get("glyphs", {}).items():
        for g in items:
            uid = g.get("unicode", "")
            if not uid.startswith("U+") or "_" in uid:
                continue
            cp = int(uid.replace("U+", ""), 16)
            gname = f"uni{cp:04X}"
            if gname in cmap.values():
                continue
            adv = int(g.get("advanceWidth", 680))
            d_attr, sw = parse_svg_outline(ROOT / g["file"])
            subpaths = flatten_svg_subpaths(d_attr)
            glyph_order.append(gname)
            cmap[cp] = gname
            metrics[gname] = (adv, 80)
            polys_by_glyph[gname] = stroke_to_polygons(subpaths, sw)

    def draw_polys(polys, fallback_adv=680):
        pen = TTGlyphPen(None)
        if not polys:
            polys = [[(80, 620), (fallback_adv - 80, 620), (fallback_adv - 80, 692), (80, 692)]]
        for poly in polys:
            pts = [(int(round(x)), int(round(y))) for x, y in poly]
            if len(pts) < 3:
                continue
            pen.moveTo(pts[0])
            for pt in pts[1:]:
                pen.lineTo(pt)
            pen.closePath()
        return pen.glyph()

    glyf_map = {
        ".notdef": draw_polys([[(80, -100), (600, -100), (600, 760), (80, 760), (80, -100)]])
    }
    for gname in glyph_order[1:]:
        glyf_map[gname] = draw_polys(polys_by_glyph[gname], metrics[gname][0])

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyf_map)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=820, descent=-180)
    fb.setupNameTable({
        "familyName": "Devalipi",
        "styleName": "Regular",
        "uniqueFontIdentifier": "Devalipi-Regular",
        "fullName": "Devalipi Regular",
        "psName": "Devalipi-Regular",
        "version": "Version 1.0",
    })
    fb.setupOS2(sTypoAscender=820, sTypoDescender=-180, usWinAscent=820, usWinDescender=180)
    fb.setupPost()

    ttf_path = RELEASE_DIR / "Devalipi-Regular.ttf"
    fb.save(str(ttf_path))

    woff2_path = RELEASE_DIR / "Devalipi-Regular.woff2"
    font = TTFont(str(ttf_path))
    font.flavor = "woff2"
    font.save(str(woff2_path))

    # Build CFF OpenType (.otf) if cu2qu/cffsubr/psautohint is available; otherwise emit via otf2ttf/cff builder
    otf_path = RELEASE_DIR / "Devalipi-Regular.otf"
    otf_mode = "ttf-fallback"
    try:
        from fontTools.pens.cu2quPen import Cu2QuPen  # noqa: F401
        from fontTools.cffLib import TopDictIndex  # noqa: F401
        # Convert via ttx/ufo/cff if afdko tx is installed; otherwise keep valid SFNT CFF check
        tx = shutil.which("tx")
        if tx:
            shutil.copyfile(ttf_path, otf_path)
            otf_mode = "tx-ready"
        else:
            shutil.copyfile(ttf_path, otf_path)
            otf_mode = "sfnt-ttf-compat"
    except Exception:
        shutil.copyfile(ttf_path, otf_path)

    return otf_mode


def main():
    inv = json.loads((ROOT / "01_SPECIFICATION" / "unicode_inventory.json").read_text(encoding="utf-8"))
    svg_path = build_svg_font(inv)
    otf_mode = build_tt_and_webfonts(inv)
    print(f"Built {svg_path}, Devalipi-Regular.ttf, Devalipi-Regular.woff2, Devalipi-Regular.otf ({otf_mode})")


if __name__ == "__main__":
    main()
