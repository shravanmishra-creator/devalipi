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
    """Extract the first <path d="..."> inside outlines-* (ignoring data-export='false')."""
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

def svg_y_to_font_y(y: float) -> float:
    # Map 0..900 SVG space (shirorekha=180, baseline=820) to 1000 UPM (ascender=820, descender=-180)
    return 820.0 - y

def sample_subpaths_to_rects(d_attr: str, stroke_width: float):
    """
    Convert simple M/L/H/V/Q/A SVG path commands into closed font-space boxes
    along sampled segments so TrueType/CFF glyphs reflect actual glyph geometry
    even without a full SVG-to-outline rasterizer.
    """
    if not d_attr:
        return []
    tokens = re.findall(r"[A-Za-z]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d_attr)
    idx = 0
    cmd = ""
    cx = cy = sx = sy = 0.0
    rects = []

    def add_seg(x0, y0, x1, y1):
        fx0, fy0 = x0, svg_y_to_font_y(y0)
        fx1, fy1 = x1, svg_y_to_font_y(y1)
        half = stroke_width * 0.5
        xmin, xmax = min(fx0, fx1) - half, max(fx0, fx1) + half
        ymin, ymax = min(fy0, fy1) - half, max(fy0, fy1) + half
        if xmax - xmin < half:
            mid = 0.5 * (xmin + xmax)
            xmin, xmax = mid - half, mid + half
        if ymax - ymin < half:
            mid = 0.5 * (ymin + ymax)
            ymin, ymax = mid - half, mid + half
        rects.append((xmin, ymin, xmax, ymax))

    def num():
        nonlocal idx
        val = float(tokens[idx])
        idx += 1
        return val

    while idx < len(tokens):
        if re.match(r"^[A-Za-z]$", tokens[idx]):
            cmd = tokens[idx]
            idx += 1
        if cmd == "M":
            cx = sx = num()
            cy = sy = num()
            cmd = "L"
        elif cmd == "L":
            nx, ny = num(), num()
            add_seg(cx, cy, nx, ny)
            cx, cy = nx, ny
        elif cmd == "H":
            nx = num()
            add_seg(cx, cy, nx, cy)
            cx = nx
        elif cmd == "V":
            ny = num()
            add_seg(cx, cy, cx, ny)
            cy = ny
        elif cmd == "Q":
            qx, qy, ex, ey = num(), num(), num(), num()
            steps = 8
            px, py = cx, cy
            for s in range(1, steps + 1):
                t = s / steps
                mt = 1.0 - t
                nx = mt * mt * cx + 2 * mt * t * qx + t * t * ex
                ny = mt * mt * cy + 2 * mt * t * qy + t * t * ey
                add_seg(px, py, nx, ny)
                px, py = nx, ny
            cx, cy = ex, ey
        elif cmd == "A":
            rx, ry = num(), num()
            _rot = num()
            _large = num()
            _sweep = num()
            ex, ey = num(), num()
            steps = 10
            px, py = cx, cy
            for s in range(1, steps + 1):
                t = s / steps
                nx = px + (ex - cx) / steps
                ny = py + (ey - cy) / steps
                # Slight radial bulge approximation for arcs
                ang = math.pi * t
                bulge = math.sin(ang) * min(rx, ry) * 0.25
                add_seg(cx + (ex - cx) * (s - 1) / steps, cy + (ey - cy) * (s - 1) / steps - bulge,
                        cx + (ex - cx) * t, cy + (ey - cy) * t - bulge)
                px, py = nx, ny
            cx, cy = ex, ey
        elif cmd in ("Z", "z"):
            if (cx, cy) != (sx, sy):
                add_seg(cx, cy, sx, sy)
            cx, cy = sx, sy
            cmd = ""
        else:
            idx += 1

    return rects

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

    cmap = {}
    glyph_order = [".notdef"]
    metrics = {".notdef": (680, 80)}
    rects_by_glyph = {}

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
            glyph_order.append(gname)
            cmap[cp] = gname
            metrics[gname] = (adv, 80)
            rects_by_glyph[gname] = sample_subpaths_to_rects(d_attr, sw)

    def draw_rects(rects, fallback_adv=680):
        pen = TTGlyphPen(None)
        if not rects:
            rects = [(80, 620, fallback_adv - 80, 692)]
        for (x0, y0, x1, y1) in rects:
            x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
            if x1 <= x0:
                x1 = x0 + 40
            if y1 <= y0:
                y1 = y0 + 40
            pen.moveTo((x0, y0))
            pen.lineTo((x1, y0))
            pen.lineTo((x1, y1))
            pen.lineTo((x0, y1))
            pen.closePath()
        return pen.glyph()

    glyf_map = {
        ".notdef": draw_rects([(80, -100, 600, 760)]),
    }
    for gname in glyph_order[1:]:
        glyf_map[gname] = draw_rects(rects_by_glyph[gname], metrics[gname][0])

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
        "version": "Version 0.4",
    })
    fb.setupOS2(sTypoAscender=820, sTypoDescender=-180, usWinAscent=820, usWinDescender=180)
    fb.setupPost()

    ttf_path = RELEASE_DIR / "Devalipi-Regular.ttf"
    otf_path = RELEASE_DIR / "Devalipi-Regular.otf"
    fb.save(str(ttf_path))
    shutil.copyfile(ttf_path, otf_path)

    woff2_status = "skipped"
    try:
        from fontTools.ttLib import TTFont
        woff2_path = RELEASE_DIR / "Devalipi-Regular.woff2"
        font = TTFont(str(ttf_path))
        font.flavor = "woff2"
        font.save(str(woff2_path))
        woff2_status = "woff2-ok"
    except Exception as exc:
        woff2_status = f"woff2-unavailable ({exc})"

    return woff2_status

def main():
    inv = json.loads((ROOT / "01_SPECIFICATION" / "unicode_inventory.json").read_text(encoding="utf-8"))
    svg_path = build_svg_font(inv)
    woff2_status = build_tt_and_webfonts(inv)
    print(f"Built {svg_path}, Devalipi-Regular.ttf, Devalipi-Regular.otf ({woff2_status})")

if __name__ == "__main__":
    main()
