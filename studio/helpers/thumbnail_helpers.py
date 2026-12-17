"""Helper functions used by studio.services.thumbnail_service."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from studio.constants.thumbnail_constants import FONT_CANDIDATES_BOLD, FONT_CANDIDATES_REG


def load_font(size: int, bold: bool = True) -> ImageFont.ImageFont:
    candidates = FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REG
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def sanitize_thumb_filename(raw_name: str, fallback_stem: str = "youtube_thumb") -> str:
    raw = Path(str(raw_name or "").strip()).name
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw).stem).strip("_") if raw else ""
    if not stem:
        stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", fallback_stem).strip("_") or "youtube_thumb"
    ext = Path(raw).suffix.lower() if raw else ".png"
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        ext = ".png"
    return f"{stem}{ext}"


def build_procedural_backdrop(size: Tuple[int, int], theme: Dict[str, Any]) -> Image.Image:
    w, h = size
    base = Image.new("RGB", (w, h), theme["bg_bottom"])
    draw = ImageDraw.Draw(base)
    top, bot = theme["bg_top"], theme["bg_bottom"]
    for y in range(h):
        ratio = y / max(1, h - 1)
        color = tuple(int(top[c] * (1 - ratio) + bot[c] * ratio) for c in range(3))
        draw.line([(0, y), (w, y)], fill=color)

    # Subtle glowing bass shockwave rings on the right third
    glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)
    cx, cy = int(w * 0.74), int(h * 0.50)
    ac = theme["accent"]
    gl = theme["glow"]
    for r, alpha, col in (
        (320, 55, ac),
        (250, 90, gl),
        (190, 115, ac),
        (130, 140, gl),
        (75, 160, ac),
    ):
        gdraw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*col, alpha), width=6)

    # Radial glow core
    gdraw.ellipse((cx - 110, cy - 110, cx + 110, cy + 110), fill=(*ac, 65))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=10))
    return Image.alpha_composite(base.convert("RGBA"), glow_layer).convert("RGB")
