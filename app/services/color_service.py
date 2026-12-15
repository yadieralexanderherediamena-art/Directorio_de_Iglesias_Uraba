import colorsys
import io
import math
from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

from PIL import Image

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_PRIMARY_COLOR = "#f59e0b"
DEFAULT_SECONDARY_COLOR = "#1e293b"
UPLOADS_ROOT = Path("app/static/uploads").resolve()


def normalize_hex_color(value: Optional[str], fallback: str = DEFAULT_PRIMARY_COLOR) -> str:
    cleaned = (value or "").strip()
    if HEX_COLOR_RE.match(cleaned):
        return cleaned.lower()
    return fallback.lower()


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    cleaned = normalize_hex_color(hex_color, DEFAULT_PRIMARY_COLOR).lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def rgb_to_hex(r: int, g: int, b: int) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, int(r))),
        max(0, min(255, int(g))),
        max(0, min(255, int(b))),
    )


def _relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def _linearize(channel: int) -> float:
        c = channel / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _linearize(r) + 0.7152 * _linearize(g) + 0.0722 * _linearize(b)


def compute_contrast_color(hex_color: str) -> str:
    """Devuelve #FFFFFF o #111827 según el mejor contraste WCAG respecto al color dado."""
    lum = _relative_luminance(hex_to_rgb(hex_color))
    dark_lum = _relative_luminance((17, 24, 39))  # #111827
    contrast_white = 1.05 / (lum + 0.05)
    contrast_dark = (lum + 0.05) / (dark_lum + 0.05)
    return "#FFFFFF" if contrast_white >= contrast_dark else "#111827"


def generate_harmonic_secondary(primary_hex: str) -> str:
    """Genera un tono secundario armónico más profundo o complementario si el logo es monocromático."""
    r, g, b = hex_to_rgb(primary_hex)
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v >= 0.35:
        sec_h = (h + 0.065) % 1.0
        sec_s = min(0.85, max(0.30, s * 0.85))
        sec_v = max(0.18, min(0.42, v * 0.52))
    else:
        sec_h = (h + 0.08) % 1.0
        sec_s = min(0.85, max(0.35, s * 0.90))
        sec_v = min(0.75, max(0.52, v + 0.30))
    sr, sg, sb = colorsys.hsv_to_rgb(sec_h, sec_s, sec_v)
    return rgb_to_hex(round(sr * 255), round(sg * 255), round(sb * 255))


def _rgb_distance(c1: Tuple[int, int, int], c2: Tuple[int, int, int]) -> float:
    return math.sqrt(
        (c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2
    )


def _hue_distance(h1: float, h2: float) -> float:
    diff = abs(h1 - h2)
    return min(diff, 1.0 - diff)


def extract_logo_palette(image_bytes: bytes, max_colors: int = 5) -> Dict[str, object]:
    """
    Extrae hasta 5 colores distintos de un logo usando Pillow quantize, filtrando
    blancos, negros y grises. Devuelve primary, secondary, contrast y palette.
    """
    fallback = {
        "primary": DEFAULT_PRIMARY_COLOR,
        "secondary": DEFAULT_SECONDARY_COLOR,
        "contrast": compute_contrast_color(DEFAULT_PRIMARY_COLOR),
        "palette": [],
    }
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        img.thumbnail((150, 150))

        opaque_pixels = [
            (r, g, b)
            for r, g, b, a in img.getdata()
            if a >= 128
        ]
        if not opaque_pixels:
            return fallback

        rgb_strip = Image.new("RGB", (len(opaque_pixels), 1))
        rgb_strip.putdata(opaque_pixels)
        quantized = rgb_strip.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
        raw_palette = quantized.getpalette() or []
        color_counts = quantized.getcolors(maxcolors=32) or []

        candidates = []
        for count, idx in color_counts:
            base = idx * 3
            if base + 2 >= len(raw_palette):
                continue
            r, g, b = raw_palette[base], raw_palette[base + 1], raw_palette[base + 2]
            if (r > 240 and g > 240 and b > 240) or (r < 28 and g < 28 and b < 28):
                continue

            h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            if v < 0.14 or (v > 0.92 and s < 0.15) or s < 0.18:
                continue

            vibrancy = (s ** 1.15) * (0.40 + 0.60 * min(v, 0.92)) * math.log1p(count)
            candidates.append(
                {
                    "rgb": (r, g, b),
                    "hex": rgb_to_hex(r, g, b),
                    "hsv": (h, s, v),
                    "lum": _relative_luminance((r, g, b)),
                    "count": count,
                    "vibrancy": vibrancy,
                }
            )

        if not candidates:
            return fallback

        candidates.sort(key=lambda item: item["vibrancy"], reverse=True)

        distinct = []
        for item in candidates:
            if all(_rgb_distance(item["rgb"], kept["rgb"]) >= 42.0 for kept in distinct):
                distinct.append(item)
            if len(distinct) >= max_colors:
                break

        primary_item = distinct[0]
        primary_hex = primary_item["hex"]

        secondary_hex: Optional[str] = None
        if len(distinct) > 1:
            best_secondary = None
            best_score = -1.0
            for cand in distinct[1:]:
                h_diff = _hue_distance(primary_item["hsv"][0], cand["hsv"][0])
                lum_diff = abs(primary_item["lum"] - cand["lum"])
                harmony_bonus = 1.35 if 0.08 <= h_diff <= 0.45 else (1.1 if lum_diff >= 0.16 else 0.75)
                score = cand["vibrancy"] * harmony_bonus * (0.6 + h_diff + lum_diff)
                if score > best_score:
                    best_score = score
                    best_secondary = cand
            if best_secondary:
                secondary_hex = best_secondary["hex"]

        if not secondary_hex:
            secondary_hex = generate_harmonic_secondary(primary_hex)

        palette_hex = [item["hex"] for item in distinct]
        if secondary_hex not in palette_hex and len(palette_hex) < max_colors:
            palette_hex.append(secondary_hex)

        return {
            "primary": primary_hex,
            "secondary": secondary_hex,
            "contrast": compute_contrast_color(primary_hex),
            "palette": palette_hex,
        }
    except Exception:
        return fallback


def extract_palette_from_logo_url(logo_url: Optional[str], max_colors: int = 5) -> List[str]:
    """Lee un logo local guardado en /static/uploads y devuelve hasta 5 colores detectados."""
    if not logo_url or not logo_url.startswith("/static/uploads/"):
        return []
    try:
        target = (Path("app") / logo_url.lstrip("/")).resolve()
        target.relative_to(UPLOADS_ROOT)
        if not target.is_file():
            return []
        result = extract_logo_palette(target.read_bytes(), max_colors=max_colors)
        return list(result.get("palette", []))
    except Exception:
        return []
