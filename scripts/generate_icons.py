#!/usr/bin/env python3
"""Generate radar/satellite-styled engineering icons (SVG, PNG, ICO, ICNS) for desktop builds.

Uses only Python stdlib + NumPy (no Pillow/ImageMagick required) so it runs identically on
macOS, Windows, and GitHub Actions runners. On macOS, uses native `sips` + `iconutil` when
available to build a full multi-resolution `.icns`, with a pure-Python ICNS fallback elsewhere.
"""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
ICONS_DIR = REPO_ROOT / "packaging" / "icons"

SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0F172A"/>
      <stop offset="55%" stop-color="#1E3A8A"/>
      <stop offset="100%" stop-color="#0369A1"/>
    </linearGradient>
    <radialGradient id="sweep" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.0"/>
    </radialGradient>
  </defs>
  <rect x="48" y="48" width="928" height="928" rx="208" fill="url(#bg)"/>
  <circle cx="512" cy="530" r="320" fill="none" stroke="#38BDF8" stroke-opacity="0.28" stroke-width="10"/>
  <circle cx="512" cy="530" r="220" fill="none" stroke="#38BDF8" stroke-opacity="0.42" stroke-width="10"/>
  <circle cx="512" cy="530" r="120" fill="none" stroke="#7DD3FC" stroke-opacity="0.65" stroke-width="10"/>
  <line x1="192" y1="530" x2="832" y2="530" stroke="#38BDF8" stroke-opacity="0.24" stroke-width="8"/>
  <line x1="512" y1="210" x2="512" y2="850" stroke="#38BDF8" stroke-opacity="0.24" stroke-width="8"/>
  <path d="M 512 530 L 738 304 A 320 320 0 0 1 832 530 Z" fill="url(#sweep)"/>
  <line x1="512" y1="530" x2="738" y2="304" stroke="#38BDF8" stroke-width="14" stroke-linecap="round"/>
  <path d="M 190 420 Q 512 120 834 380" fill="none" stroke="#F8FAFC" stroke-opacity="0.88" stroke-width="12" stroke-dasharray="22 18" stroke-linecap="round"/>
  <circle cx="670" cy="260" r="34" fill="#38BDF8"/>
  <rect x="610" y="248" width="38" height="24" rx="6" fill="#E0F2FE" transform="rotate(-18 670 260)"/>
  <rect x="692" y="248" width="38" height="24" rx="6" fill="#E0F2FE" transform="rotate(-18 670 260)"/>
  <circle cx="512" cy="530" r="28" fill="#F8FAFC"/>
  <circle cx="512" cy="530" r="14" fill="#0284C7"/>
  <circle cx="385" cy="445" r="18" fill="#34D399"/>
  <circle cx="635" cy="615" r="16" fill="#FBBF24"/>
</svg>
"""


def _encode_png(rgba: np.ndarray) -> bytes:
    """Encode an (H, W, 4) uint8 RGBA array as a valid PNG byte buffer."""
    h, w, c = rgba.shape
    assert c == 4 and rgba.dtype == np.uint8

    # Prefix each scanline with filter type 0 (None)
    raw = np.concatenate([np.zeros((h, 1), dtype=np.uint8), rgba.reshape(h, w * 4)], axis=1)
    compressed = zlib.compress(raw.tobytes(), level=9)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", compressed)
        + _chunk(b"IEND", b"")
    )


def _render_icon_rgba(size: int) -> np.ndarray:
    """Render an anti-aliased radar & LEO satellite maritime icon at `size x size`."""
    coords = (np.arange(size, dtype=np.float32) + 0.5) / float(size)
    xx, yy = np.meshgrid(coords, coords)

    # Rounded square mask (squircle-like macOS/Windows app icon)
    margin = 0.048
    radius = 0.205
    dx = np.maximum(np.abs(xx - 0.5) - (0.5 - margin - radius), 0.0)
    dy = np.maximum(np.abs(yy - 0.5) - (0.5 - margin - radius), 0.0)
    sdf_box = np.sqrt(dx * dx + dy * dy) - radius
    px = 1.5 / float(size)
    alpha_bg = np.clip(0.5 - sdf_box / px, 0.0, 1.0)

    # Deep maritime navy -> cobalt -> cyan-blue diagonal gradient
    t = np.clip(0.55 * xx + 0.45 * yy, 0.0, 1.0)
    r = 15.0 + t * (3.0 - 15.0) + np.sin(t * math.pi) * 20.0
    g = 23.0 + t * (105.0 - 23.0) + np.sin(t * math.pi) * 22.0
    b = 42.0 + t * (161.0 - 42.0) + np.sin(t * math.pi) * 48.0

    img = np.zeros((size, size, 4), dtype=np.float32)
    img[..., 0] = r / 255.0
    img[..., 1] = g / 255.0
    img[..., 2] = b / 255.0
    img[..., 3] = alpha_bg

    def _blend(mask: np.ndarray, col: tuple[float, float, float], opacity: float) -> None:
        a = np.clip(mask, 0.0, 1.0) * opacity * alpha_bg
        inv = 1.0 - a
        img[..., 0] = img[..., 0] * inv + (col[0] / 255.0) * a
        img[..., 1] = img[..., 1] * inv + (col[1] / 255.0) * a
        img[..., 2] = img[..., 2] * inv + (col[2] / 255.0) * a

    # Radar center slightly below midpoint to give room for LEO orbital arc above
    cx, cy = 0.50, 0.525
    rx = xx - cx
    ry = yy - cy
    dist = np.sqrt(rx * rx + ry * ry)
    angle = np.arctan2(ry, rx)  # -pi..pi

    # Concentric radar range rings
    for ring_r, op in ((0.315, 0.32), (0.215, 0.48), (0.118, 0.68)):
        ring_mask = np.clip(1.0 - np.abs(dist - ring_r) / (0.0065 + px), 0.0, 1.0)
        _blend(ring_mask, (125, 211, 252), op)

    # Crosshair axes inside outer ring
    in_outer = np.clip((0.315 - dist) / px + 0.5, 0.0, 1.0)
    h_axis = np.clip(1.0 - np.abs(ry) / (0.004 + px), 0.0, 1.0) * in_outer
    v_axis = np.clip(1.0 - np.abs(rx) / (0.004 + px), 0.0, 1.0) * in_outer
    _blend(np.maximum(h_axis, v_axis), (56, 189, 248), 0.28)

    # Radar sweep sector (-45 deg to 0 deg)
    sweep_sector = (angle >= -math.pi * 0.28) & (angle <= 0.0) & (dist <= 0.315)
    sweep_fade = np.where(sweep_sector, np.clip(1.0 + angle / (math.pi * 0.28), 0.0, 1.0), 0.0)
    _blend(sweep_fade * in_outer, (56, 189, 248), 0.38)

    # Sweep leading ray at -45 deg
    ang_ray = -math.pi * 0.25
    ux, uy = math.cos(ang_ray), math.sin(ang_ray)
    proj = rx * ux + ry * uy
    perp = np.abs(-rx * uy + ry * ux)
    ray_mask = (
        np.clip(1.0 - perp / (0.0075 + px), 0.0, 1.0)
        * np.clip((proj + px) / px, 0.0, 1.0)
        * np.clip((0.315 - proj) / px, 0.0, 1.0)
    )
    _blend(ray_mask, (56, 189, 248), 0.95)

    # LEO orbital arc curving across upper half
    orbit_y = 0.23 + 0.58 * (xx - 0.52) ** 2
    orbit_dist = np.abs(yy - orbit_y)
    orbit_span = np.clip((xx - 0.16) / (0.03 + px), 0.0, 1.0) * np.clip(
        (0.84 - xx) / (0.03 + px), 0.0, 1.0
    )
    orbit_mask = np.clip(1.0 - orbit_dist / (0.0065 + px), 0.0, 1.0) * orbit_span
    _blend(orbit_mask, (248, 250, 252), 0.82)

    # LEO satellite node & solar wings on the orbital arc
    sx, sy = 0.67, 0.23 + 0.58 * (0.67 - 0.52) ** 2
    sat_core = np.clip((0.033 - np.sqrt((xx - sx) ** 2 + (yy - sy) ** 2)) / px + 0.5, 0.0, 1.0)
    sat_glow = np.exp(-(((xx - sx) ** 2 + (yy - sy) ** 2) / (0.065**2)))
    _blend(sat_glow, (56, 189, 248), 0.45)

    # Tilted solar wings
    theta = math.radians(-16.0)
    lx = (xx - sx) * math.cos(theta) - (yy - sy) * math.sin(theta)
    ly = (xx - sx) * math.sin(theta) + (yy - sy) * math.cos(theta)
    wing_l = (np.abs(lx + 0.056) <= 0.022) & (np.abs(ly) <= 0.013)
    wing_r = (np.abs(lx - 0.056) <= 0.022) & (np.abs(ly) <= 0.013)
    _blend((wing_l | wing_r).astype(np.float32), (224, 242, 254), 0.95)
    _blend(sat_core, (56, 189, 248), 1.0)
    sat_inner = np.clip((0.016 - np.sqrt((xx - sx) ** 2 + (yy - sy) ** 2)) / px + 0.5, 0.0, 1.0)
    _blend(sat_inner, (248, 250, 252), 1.0)

    # Maritime vessel target blips
    for bx, by, br, col in (
        (0.375, 0.44, 0.019, (52, 211, 153)),
        (0.625, 0.61, 0.017, (251, 191, 36)),
        (0.455, 0.695, 0.014, (52, 211, 153)),
    ):
        bdist = np.sqrt((xx - bx) ** 2 + (yy - by) ** 2)
        _blend(np.exp(-((bdist / (br * 2.4)) ** 2)), col, 0.45)
        _blend(np.clip((br - bdist) / px + 0.5, 0.0, 1.0), col, 0.98)

    # Center radar hub
    _blend(np.clip((0.030 - dist) / px + 0.5, 0.0, 1.0), (248, 250, 252), 1.0)
    _blend(np.clip((0.015 - dist) / px + 0.5, 0.0, 1.0), (2, 132, 199), 1.0)

    # Subtle glossy border highlight
    border_mask = np.clip(1.0 - np.abs(sdf_box + 0.004) / (0.004 + px), 0.0, 1.0)
    _blend(border_mask, (186, 230, 253), 0.35)

    out = np.clip(np.round(img * 255.0), 0, 255).astype(np.uint8)
    return out


def _write_ico(target: Path, png_by_size: dict[int, bytes]) -> None:
    """Write a multi-resolution Windows .ico file containing PNG frames."""
    sizes = sorted(png_by_size.keys())
    header = struct.pack("<HHH", 0, 1, len(sizes))
    entries = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(sizes)
    for sz in sizes:
        data = png_by_size[sz]
        dim = 0 if sz >= 256 else sz
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)
    target.write_bytes(header + bytes(entries) + bytes(payload))


def _write_icns_pure_python(target: Path, png_by_size: dict[int, bytes]) -> None:
    """Write a valid macOS .icns container using standard PNG-backed icon types."""
    type_map = {
        16: b"icp4",
        32: b"icp5",
        64: b"icp6",
        128: b"ic07",
        256: b"ic08",
        512: b"ic09",
        1024: b"ic10",
    }
    chunks = bytearray()
    for sz, icon_type in type_map.items():
        if sz in png_by_size:
            data = png_by_size[sz]
            chunks += icon_type + struct.pack(">I", len(data) + 8) + data
    total_len = 8 + len(chunks)
    target.write_bytes(b"icns" + struct.pack(">I", total_len) + bytes(chunks))


def _write_icns(target: Path, png_1024: Path, png_by_size: dict[int, bytes]) -> None:
    """Use macOS iconutil when available, falling back to pure-Python ICNS writer."""
    if sys.platform == "darwin" and shutil.which("iconutil"):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                iconset = Path(tmp) / "icon.iconset"
                iconset.mkdir()
                specs = [
                    ("icon_16x16.png", 16),
                    ("icon_16x16@2x.png", 32),
                    ("icon_32x32.png", 32),
                    ("icon_32x32@2x.png", 64),
                    ("icon_128x128.png", 128),
                    ("icon_128x128@2x.png", 256),
                    ("icon_256x256.png", 256),
                    ("icon_256x256@2x.png", 512),
                    ("icon_512x512.png", 512),
                    ("icon_512x512@2x.png", 1024),
                ]
                for filename, sz in specs:
                    (iconset / filename).write_bytes(png_by_size[sz])
                subprocess.run(
                    ["iconutil", "-c", "icns", str(iconset), "-o", str(target)],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
        except (subprocess.CalledProcessError, OSError):
            pass

    _write_icns_pure_python(target, png_by_size)


def main() -> int:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = ICONS_DIR / "icon.svg"
    png_path = ICONS_DIR / "icon.png"
    ico_path = ICONS_DIR / "icon.ico"
    icns_path = ICONS_DIR / "icon.icns"

    svg_path.write_text(SVG_CONTENT, encoding="utf-8")

    ico_sizes = (16, 32, 48, 64, 128, 256)
    all_sizes = (16, 32, 48, 64, 128, 256, 512, 1024)
    png_by_size: dict[int, bytes] = {}
    for sz in all_sizes:
        png_by_size[sz] = _encode_png(_render_icon_rgba(sz))

    png_path.write_bytes(png_by_size[1024])
    _write_ico(ico_path, {sz: png_by_size[sz] for sz in ico_sizes})
    _write_icns(icns_path, png_path, png_by_size)

    print(
        f"Generated desktop icons in {ICONS_DIR}: "
        f"icon.svg, icon.png ({png_path.stat().st_size} B), "
        f"icon.ico ({ico_path.stat().st_size} B), "
        f"icon.icns ({icns_path.stat().st_size} B)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
