#!/usr/bin/env python3
"""
Pure-Python Android APK Icon & Label Extractor (apk_icon_extractor.py)

Extracts real app icons (PNG, WebP, extensionless obfuscated bitmaps, <adaptive-icon>,
and <vector> drawables) and real default/English app labels directly from installed
Android APKs (/data/app, /system/priv-app, /product/app, split APKs) using:
  - resources.arsc binary table lookup
  - Android Binary XML (AXML) decoding
  - PyQt6 QPainter + QSvgRenderer compositing into crisp 96x96 One UI squircle PNGs
Cached on disk in ~/.cache/touch-desktop/android_icons/<package>.png for instant loads.
"""

import os
import re
import struct
import subprocess
import xml.sax.saxutils as saxutils
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ICON_CACHE_DIR = Path.home() / ".cache" / "touch-desktop" / "android_icons"
ICON_CACHE_DIR.mkdir(parents=True, exist_ok=True)

ARUN_CANDIDATES = [
    Path.home() / ".local" / "bin" / "arun",
    Path("/usr/local/bin/arun"),
    Path("/home/cody/.local/bin/arun"),
]

# Common android.R.color.* system resource IDs
ANDROID_SYSTEM_COLORS: Dict[int, int] = {
    0x0106000B: 0xFFFFFFFF,  # white
    0x0106000C: 0xFF000000,  # black
    0x0106000D: 0x00000000,  # transparent
}


def _find_arun() -> Optional[str]:
    for c in ARUN_CANDIDATES:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    return None


def _run_android(args: List[str], timeout: float = 5.0) -> Tuple[int, str]:
    cmd = list(args)
    if os.path.exists("/etc/debian_version"):
        arun = _find_arun()
        if arun:
            cmd = [arun] + cmd
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.returncode, (proc.stdout or "")
    except Exception:
        return 1, ""


def icon_cache_path(package: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", package or "app")
    return ICON_CACHE_DIR / f"{safe}.png"


def _read_string_pool(data: bytes, offset: int) -> List[str]:
    if offset + 28 > len(data):
        return []
    ctype, hsize, size = struct.unpack_from("<HHI", data, offset)
    scount, _style_count, flags, strings_start, _styles_start = struct.unpack_from("<IIIII", data, offset + 8)
    is_utf8 = bool(flags & (1 << 8))
    offsets_base = offset + hsize
    pool_base = offset + strings_start
    end = min(len(data), offset + size)
    strings: List[str] = []
    for i in range(scount):
        if offsets_base + (i + 1) * 4 > end:
            break
        soff = struct.unpack_from("<I", data, offsets_base + i * 4)[0]
        p = pool_base + soff
        if p >= end:
            strings.append("")
            continue
        try:
            if is_utf8:
                v = data[p]
                p += 2 if (v & 0x80) else 1
                blen = data[p]
                p += 1
                if blen & 0x80:
                    blen = ((blen & 0x7F) << 8) | data[p]
                    p += 1
                strings.append(data[p:p + blen].decode("utf-8", "replace"))
            else:
                clen = struct.unpack_from("<H", data, p)[0]
                p += 2
                if clen & 0x8000:
                    clen = ((clen & 0x7FFF) << 16) | struct.unpack_from("<H", data, p)[0]
                    p += 2
                strings.append(data[p:p + clen * 2].decode("utf-16le", "replace"))
        except Exception:
            strings.append("")
    return strings


def lookup_arsc(arsc: bytes, wanted_ids: Set[int]) -> Dict[int, List[Tuple[int, bytes, str, Any]]]:
    """Resolve resource IDs in a resources.arsc byte buffer -> {rid: [(density, lang, kind, val), ...]}."""
    if not wanted_ids or len(arsc) < 12:
        return {}
    wanted_by_type: Dict[Tuple[int, int], Set[Tuple[int, int]]] = {}
    for rid in wanted_ids:
        if rid <= 0:
            continue
        wanted_by_type.setdefault(((rid >> 24) & 0xFF, (rid >> 16) & 0xFF), set()).add((rid & 0xFFFF, rid))

    results: Dict[int, List[Tuple[int, bytes, str, Any]]] = {}
    _ct, hsize, _tsz = struct.unpack_from("<HHI", arsc, 0)
    pos = hsize
    global_strings: List[str] = []
    n = len(arsc)

    while pos + 8 <= n:
        ct, chs, csz = struct.unpack_from("<HHI", arsc, pos)
        if csz < 8 or pos + csz > n:
            break
        if ct == 0x0001:  # RES_STRING_POOL_TYPE
            global_strings = _read_string_pool(arsc, pos)
        elif ct == 0x0200:  # RES_TABLE_PACKAGE_TYPE
            pkg_id = struct.unpack_from("<I", arsc, pos + 8)[0]
            sub = pos + chs
            pkg_end = pos + csz
            while sub + 8 <= pkg_end:
                sct, schs, scsz = struct.unpack_from("<HHI", arsc, sub)
                if scsz < 8 or sub + scsz > pkg_end:
                    break
                if sct == 0x0201:  # RES_TABLE_TYPE_TYPE
                    tid = arsc[sub + 8]
                    tflags = arsc[sub + 9]
                    wanted = wanted_by_type.get((pkg_id, tid))
                    if wanted:
                        entry_count, entries_start = struct.unpack_from("<II", arsc, sub + 12)
                        cfg_size = struct.unpack_from("<I", arsc, sub + 20)[0]
                        lang = arsc[sub + 28:sub + 30] if cfg_size >= 10 else b"\x00\x00"
                        density = struct.unpack_from("<H", arsc, sub + 36)[0] if cfg_size >= 18 else 0
                        offsets_pos = sub + schs
                        data_base = sub + entries_start
                        e_map: Dict[int, int] = {}
                        if tflags & 0x01:  # sparse
                            for idx in range(entry_count):
                                p_off = offsets_pos + idx * 4
                                if p_off + 4 > pkg_end:
                                    break
                                ei, eo = struct.unpack_from("<HH", arsc, p_off)
                                e_map[ei] = eo * 4
                        elif tflags & 0x02:  # offset16
                            for ei, _rid in wanted:
                                p_off = offsets_pos + ei * 2
                                if ei < entry_count and p_off + 2 <= pkg_end:
                                    eo = struct.unpack_from("<H", arsc, p_off)[0]
                                    if eo != 0xFFFF:
                                        e_map[ei] = eo * 4
                        else:
                            for ei, _rid in wanted:
                                p_off = offsets_pos + ei * 4
                                if ei < entry_count and p_off + 4 <= pkg_end:
                                    eo = struct.unpack_from("<I", arsc, p_off)[0]
                                    if eo != 0xFFFFFFFF:
                                        e_map[ei] = eo
                        for ei, rid in wanted:
                            eo = e_map.get(ei)
                            if eo is None:
                                continue
                            ep = data_base + eo
                            if ep + 8 > pkg_end:
                                continue
                            esize, eflags = struct.unpack_from("<HH", arsc, ep)
                            if eflags & 0x0008:  # compact
                                dtype = (eflags >> 8) & 0xFF
                                dval = struct.unpack_from("<I", arsc, ep + 4)[0]
                            elif eflags & 0x0001:  # bag/complex
                                continue
                            else:
                                vp = ep + esize
                                if vp + 8 > pkg_end:
                                    continue
                                _vs, _r0, dtype, dval = struct.unpack_from("<HBBI", arsc, vp)
                            if dtype == 0x03 and dval < len(global_strings):
                                results.setdefault(rid, []).append((density, lang, "str", global_strings[dval]))
                            elif dtype == 0x01:
                                results.setdefault(rid, []).append((density, lang, "ref", dval))
                            elif dtype in (0x1C, 0x1D, 0x1E, 0x1F):
                                results.setdefault(rid, []).append((density, lang, "color", dval))
                sub += scsz
        pos += csz
    return results


def parse_axml(data: bytes) -> List[Tuple[str, str, Dict[str, Tuple[str, Any]]]]:
    """Parse Android binary XML -> list of ('start'|'end', tag_name, {attr_name: (kind, val)})."""
    if len(data) < 8 or data[:2] != b"\x03\x00":
        return []
    pos = 8
    strings: List[str] = []
    events: List[Tuple[str, str, Dict[str, Tuple[str, Any]]]] = []
    n = len(data)
    while pos + 8 <= n:
        ct, _chs, csz = struct.unpack_from("<HHI", data, pos)
        if csz < 8 or pos + csz > n:
            break
        if ct == 0x0001:
            strings = _read_string_pool(data, pos)
        elif ct == 0x0102:  # START_ELEMENT
            _ns, name_i, attr_start, attr_size, attr_cnt = struct.unpack_from("<IIHHH", data, pos + 16)
            tag = strings[name_i] if name_i < len(strings) else ""
            attrs: Dict[str, Tuple[str, Any]] = {}
            ap = pos + 16 + attr_start
            for _ in range(attr_cnt):
                if ap + 20 > pos + csz:
                    break
                _ans, aname, _araw, _asz, _ares, atype, aval = struct.unpack_from("<IIIHBBI", data, ap)
                k = strings[aname] if aname < len(strings) else ""
                if atype == 0x03 and aval < len(strings):
                    attrs[k] = ("str", strings[aval])
                elif atype == 0x01:
                    attrs[k] = ("ref", aval)
                elif atype in (0x1C, 0x1D, 0x1E, 0x1F):
                    attrs[k] = ("color", aval)
                elif atype == 0x04:
                    attrs[k] = ("float", struct.unpack("<f", struct.pack("<I", aval))[0])
                elif atype == 0x10 or atype == 0x11 or atype == 0x12:
                    attrs[k] = ("int", aval)
                ap += attr_size
            events.append(("start", tag, attrs))
        elif ct == 0x0103:  # END_ELEMENT
            _ns, name_i = struct.unpack_from("<II", data, pos + 16)
            tag = strings[name_i] if name_i < len(strings) else ""
            events.append(("end", tag, {}))
        pos += csz
    return events


def _is_bitmap_bytes(raw: bytes) -> bool:
    if len(raw) < 12:
        return False
    if raw[:4] == b"\x89PNG":
        return True
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return True
    if raw[:3] == b"\xff\xd8\xff":
        return True
    return False


def _is_axml_bytes(raw: bytes) -> bool:
    return len(raw) >= 8 and raw[:2] == b"\x03\x00"


def _argb_to_svg_color(argb: int) -> Tuple[str, float]:
    a = ((argb >> 24) & 0xFF) / 255.0
    r = (argb >> 16) & 0xFF
    g = (argb >> 8) & 0xFF
    b = argb & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}", a


class _ApkSet:
    """Wrapper over an installed app's base.apk + split APKs."""

    def __init__(self, apk_paths: List[str]):
        self.zips: List[zipfile.ZipFile] = []
        self.name_to_zip: Dict[str, zipfile.ZipFile] = {}
        self.arsc_blobs: List[bytes] = []
        for p in apk_paths:
            if not os.path.isfile(p):
                continue
            try:
                zf = zipfile.ZipFile(p, "r")
                self.zips.append(zf)
                for nm in zf.namelist():
                    if nm not in self.name_to_zip:
                        self.name_to_zip[nm] = zf
                if "resources.arsc" in zf.namelist():
                    self.arsc_blobs.append(zf.read("resources.arsc"))
            except Exception:
                pass

    def close(self):
        for zf in self.zips:
            try:
                zf.close()
            except Exception:
                pass

    def read_entry(self, path: str) -> Optional[bytes]:
        zf = self.name_to_zip.get(path)
        if not zf:
            return None
        try:
            return zf.read(path)
        except Exception:
            return None

    def resolve_ids(self, ids: Set[int]) -> Dict[int, List[Tuple[int, bytes, str, Any]]]:
        merged: Dict[int, List[Tuple[int, bytes, str, Any]]] = {}
        for blob in self.arsc_blobs:
            res = lookup_arsc(blob, ids)
            for k, v in res.items():
                merged.setdefault(k, []).extend(v)
        return merged

    def resolve_color(self, kind: str, val: Any, depth: int = 0) -> Optional[int]:
        if depth > 4:
            return None
        if kind == "color":
            return int(val)
        if kind == "ref":
            rid = int(val)
            if rid in ANDROID_SYSTEM_COLORS:
                return ANDROID_SYSTEM_COLORS[rid]
            res = self.resolve_ids({rid}).get(rid, [])
            for _d, _l, k, v in res:
                if k == "color":
                    return int(v)
                if k == "ref" and int(v) != rid:
                    c = self.resolve_color("ref", v, depth + 1)
                    if c is not None:
                        return c
        return None

    def resolve_drawable(self, rid: int, depth: int = 0) -> Optional[Tuple[str, Any]]:
        """Resolve a drawable/mipmap/color resId into ('bitmap', bytes), ('color', argb), or ('axml', bytes)."""
        if depth > 4 or rid <= 0:
            return None
        if rid in ANDROID_SYSTEM_COLORS:
            return ("color", ANDROID_SYSTEM_COLORS[rid])
        entries = self.resolve_ids({rid}).get(rid, [])
        if not entries:
            return None

        best_bitmap: Optional[Tuple[int, bytes]] = None
        best_axml: Optional[bytes] = None
        best_color: Optional[int] = None
        refs: List[int] = []

        for density, _lang, kind, val in entries:
            if kind == "color":
                best_color = int(val)
            elif kind == "ref":
                if int(val) != rid:
                    refs.append(int(val))
            elif kind == "str" and isinstance(val, str):
                if val.endswith(".9.png"):
                    continue
                raw = self.read_entry(val)
                if not raw:
                    continue
                if _is_bitmap_bytes(raw):
                    score = (density if density and density < 65534 else 0) * 100000 + len(raw)
                    if best_bitmap is None or score > best_bitmap[0]:
                        best_bitmap = (score, raw)
                elif _is_axml_bytes(raw) and best_axml is None:
                    best_axml = raw

        # Prefer high-res raster bitmap when directly available, else AXML (adaptive-icon / vector), else color
        if best_bitmap is not None:
            return ("bitmap", best_bitmap[1])
        if best_axml is not None:
            return ("axml", best_axml)
        if best_color is not None:
            return ("color", best_color)
        for ref_id in refs:
            sub = self.resolve_drawable(ref_id, depth + 1)
            if sub is not None:
                return sub
        return None


def _render_vector_axml(apks: _ApkSet, axml_bytes: bytes, size: int = 108):
    """Convert an Android <vector> binary XML to an SVG and render to a thread-safe QImage."""
    from PyQt6.QtCore import QByteArray, Qt
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    events = parse_axml(axml_bytes)
    if not events:
        return None
    vw, vh = 108.0, 108.0
    svg_parts: List[str] = []
    open_groups = 0
    has_path = False

    for ev_type, tag, attrs in events:
        if ev_type == "start":
            if tag == "vector":
                if "viewportWidth" in attrs and attrs["viewportWidth"][0] == "float":
                    vw = max(1.0, float(attrs["viewportWidth"][1]))
                if "viewportHeight" in attrs and attrs["viewportHeight"][0] == "float":
                    vh = max(1.0, float(attrs["viewportHeight"][1]))
            elif tag == "group":
                transforms = []
                tx = float(attrs["translateX"][1]) if "translateX" in attrs and attrs["translateX"][0] == "float" else 0.0
                ty = float(attrs["translateY"][1]) if "translateY" in attrs and attrs["translateY"][0] == "float" else 0.0
                px = float(attrs["pivotX"][1]) if "pivotX" in attrs and attrs["pivotX"][0] == "float" else 0.0
                py = float(attrs["pivotY"][1]) if "pivotY" in attrs and attrs["pivotY"][0] == "float" else 0.0
                rot = float(attrs["rotation"][1]) if "rotation" in attrs and attrs["rotation"][0] == "float" else 0.0
                sx = float(attrs["scaleX"][1]) if "scaleX" in attrs and attrs["scaleX"][0] == "float" else 1.0
                sy = float(attrs["scaleY"][1]) if "scaleY" in attrs and attrs["scaleY"][0] == "float" else 1.0
                if tx or ty:
                    transforms.append(f"translate({tx:.3f},{ty:.3f})")
                if rot:
                    transforms.append(f"rotate({rot:.3f},{px:.3f},{py:.3f})")
                if sx != 1.0 or sy != 1.0:
                    if px or py:
                        transforms.append(f"translate({px:.3f},{py:.3f}) scale({sx:.3f},{sy:.3f}) translate({-px:.3f},{-py:.3f})")
                    else:
                        transforms.append(f"scale({sx:.3f},{sy:.3f})")
                t_attr = f' transform="{" ".join(transforms)}"' if transforms else ""
                svg_parts.append(f"<g{t_attr}>")
                open_groups += 1
            elif tag == "path":
                pd = attrs.get("pathData")
                if not pd or pd[0] != "str" or not pd[1]:
                    continue
                d_str = saxutils.escape(str(pd[1]), {'"': "&quot;"})
                fill_attr = 'fill="none"'
                fc = attrs.get("fillColor")
                if fc:
                    argb = apks.resolve_color(fc[0], fc[1])
                    if argb is not None:
                        hx, alpha = _argb_to_svg_color(argb)
                        fa = float(attrs["fillAlpha"][1]) if "fillAlpha" in attrs and attrs["fillAlpha"][0] == "float" else 1.0
                        alpha = max(0.0, min(1.0, alpha * fa))
                        fill_attr = f'fill="{hx}" fill-opacity="{alpha:.3f}"'
                stroke_attr = ""
                sc = attrs.get("strokeColor")
                if sc:
                    argb = apks.resolve_color(sc[0], sc[1])
                    if argb is not None:
                        hx, alpha = _argb_to_svg_color(argb)
                        sw = float(attrs["strokeWidth"][1]) if "strokeWidth" in attrs and attrs["strokeWidth"][0] == "float" else 1.0
                        stroke_attr = f' stroke="{hx}" stroke-opacity="{alpha:.3f}" stroke-width="{sw:.3f}"'
                ft = attrs.get("fillType")
                fr = ' fill-rule="evenodd"' if (ft and ft[0] == "int" and int(ft[1]) == 1) else ""
                svg_parts.append(f'<path d="{d_str}" {fill_attr}{stroke_attr}{fr}/>')
                has_path = True
        elif ev_type == "end" and tag == "group" and open_groups > 0:
            svg_parts.append("</g>")
            open_groups -= 1

    if not has_path:
        return None
    while open_groups > 0:
        svg_parts.append("</g>")
        open_groups -= 1

    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vw:g} {vh:g}">{"".join(svg_parts)}</svg>'
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        return None
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p)
    p.end()
    return img


def _render_layer_to_image(apks: _ApkSet, kind: str, val: Any, size: int = 108, depth: int = 0):
    """Render a drawable ('bitmap'|'color'|'axml') to a thread-safe QImage."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QColor, QImage, QPainter

    if depth > 3:
        return None
    if kind == "bitmap":
        img = QImage()
        if img.loadFromData(val) and not img.isNull():
            return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        # Fallback for WebP (and other formats) via Pillow -> PNG bytes
        try:
            import io
            from PIL import Image
            im = Image.open(io.BytesIO(val)).convert("RGBA")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            if img.loadFromData(buf.getvalue()) and not img.isNull():
                return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        except Exception:
            pass
        return None
    if kind == "color":
        argb = int(val)
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF))
        return img
    if kind == "axml":
        events = parse_axml(val)
        if not events:
            return None
        root_tag = next((t for et, t, _a in events if et == "start"), "")
        if root_tag == "vector":
            return _render_vector_axml(apks, val, size=size)
        if root_tag == "shape":
            for et, t, attrs in events:
                if et == "start" and t in ("solid", "gradient"):
                    for k in ("color", "startColor", "centerColor"):
                        if k in attrs:
                            c = apks.resolve_color(attrs[k][0], attrs[k][1])
                            if c is not None:
                                return _render_layer_to_image(apks, "color", c, size=size, depth=depth + 1)
            return None
        if root_tag == "inset":
            for et, t, attrs in events:
                if et == "start" and t == "inset" and "drawable" in attrs:
                    dk, dv = attrs["drawable"]
                    if dk == "ref":
                        sub = apks.resolve_drawable(int(dv))
                        if sub:
                            return _render_layer_to_image(apks, sub[0], sub[1], size=size, depth=depth + 1)
            return None
        if root_tag == "adaptive-icon":
            bg_img = None
            fg_img = None
            for et, t, attrs in events:
                if et == "start" and t in ("background", "foreground") and "drawable" in attrs:
                    dk, dv = attrs["drawable"]
                    layer = None
                    if dk == "color":
                        layer = ("color", dv)
                    elif dk == "ref":
                        layer = apks.resolve_drawable(int(dv))
                    if layer:
                        im = _render_layer_to_image(apks, layer[0], layer[1], size=size, depth=depth + 1)
                        if t == "background":
                            bg_img = im
                        else:
                            fg_img = im
            if bg_img is None and fg_img is None:
                return None
            from PyQt6.QtCore import QRect
            out = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
            out.fill(Qt.GlobalColor.transparent)
            p = QPainter(out)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            # Android adaptive icons use a 108dp canvas with a 72dp safe viewport -> gentle 1.32x zoom fills squircle cleanly
            draw_sz = int(round(size * 1.32))
            off = (size - draw_sz) // 2
            target_rect = QRect(off, off, draw_sz, draw_sz)
            if bg_img is not None:
                p.drawImage(target_rect, bg_img)
            else:
                p.fillRect(0, 0, size, size, QColor("#FFFFFF"))
            if fg_img is not None:
                p.drawImage(target_rect, fg_img)
            p.end()
            return out
    return None


def _clip_to_squircle(src_img, out_size: int = 96):
    from PyQt6.QtCore import QRect, QRectF, Qt
    from PyQt6.QtGui import QImage, QPainter, QPainterPath

    out = QImage(out_size, out_size, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(2.0, 2.0, out_size - 4.0, out_size - 4.0), out_size * 0.24, out_size * 0.24)
    p.setClipPath(path)
    p.drawImage(QRect(2, 2, out_size - 4, out_size - 4), src_img)
    p.end()
    return out


def extract_app_icon_and_label(
    package: str,
    icon_res_id: int = 0,
    label_res_id: int = 0,
    force: bool = False,
) -> Tuple[Optional[Path], Optional[str]]:
    """Extract & cache a 96x96 PNG icon + real default label for an installed Android package."""
    cache_file = icon_cache_path(package)
    if not force and cache_file.is_file() and cache_file.stat().st_size > 100 and label_res_id == 0:
        return cache_file, None

    rc, pout = _run_android(["pm", "path", "--user", "0", package], timeout=3.0)
    if rc != 0 or not pout:
        return (cache_file if cache_file.is_file() else None), None
    apk_paths = [l.split("package:", 1)[1].strip() for l in pout.splitlines() if l.startswith("package:")]
    if not apk_paths:
        return (cache_file if cache_file.is_file() else None), None

    apks = _ApkSet(apk_paths)
    try:
        real_label: Optional[str] = None
        if label_res_id > 0:
            lres = apks.resolve_ids({label_res_id}).get(label_res_id, [])
            # Prefer default (b'\x00\x00') or English (b'en') string
            for _d, lang, kind, val in lres:
                if kind == "str" and isinstance(val, str) and val.strip():
                    if lang in (b"\x00\x00", b"en"):
                        real_label = val.strip()
                        break
            if not real_label:
                for _d, _lang, kind, val in lres:
                    if kind == "str" and isinstance(val, str) and val.strip():
                        real_label = val.strip()
                        break

        if not force and cache_file.is_file() and cache_file.stat().st_size > 100:
            return cache_file, real_label

        if icon_res_id > 0:
            drawable = apks.resolve_drawable(icon_res_id)
            if drawable:
                img = _render_layer_to_image(apks, drawable[0], drawable[1], size=108)
                if img is not None and not img.isNull():
                    clipped = _clip_to_squircle(img, out_size=96)
                    ICON_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    if clipped.save(str(cache_file), "PNG"):
                        return cache_file, real_label

        return (cache_file if cache_file.is_file() else None), real_label
    finally:
        apks.close()
