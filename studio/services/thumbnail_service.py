from __future__ import annotations

import math
import re
import textwrap
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

CATEGORY_THEMES: Dict[str, Dict[str, Any]] = {
    "gym": {
        "bg_top": (18, 10, 14),
        "bg_bottom": (8, 10, 18),
        "accent": (255, 84, 32),
        "glow": (0, 212, 255),
        "default_sub": "HEAVY WORKOUT MOTIVATION",
        "default_tag": "BASS BOOSTED",
    },
    "relax": {
        "bg_top": (12, 24, 38),
        "bg_bottom": (8, 14, 24),
        "accent": (88, 214, 198),
        "glow": (124, 156, 255),
        "default_sub": "CALM AMBIENT & STRESS RELIEF",
        "default_tag": "DEEP RELAX",
    },
    "focus": {
        "bg_top": (10, 16, 30),
        "bg_bottom": (6, 10, 18),
        "accent": (56, 189, 248),
        "glow": (129, 140, 248),
        "default_sub": "DEEP FLOW STATE MUSIC",
        "default_tag": "STUDY & CODING",
    },
    "spiritual_mantra": {
        "bg_top": (28, 14, 10),
        "bg_bottom": (10, 8, 18),
        "accent": (255, 174, 52),
        "glow": (224, 88, 255),
        "default_sub": "SHAMANIC PSYTRANCE MANTRA",
        "default_tag": "TRANCE CHANT",
    },
    "club_party": {
        "bg_top": (24, 10, 34),
        "bg_bottom": (8, 10, 20),
        "accent": (244, 63, 94),
        "glow": (56, 189, 248),
        "default_sub": "HIGH ENERGY CLUB MIX",
        "default_tag": "BASS BOOSTED",
    },
    "cinematic_motivation": {
        "bg_top": (14, 16, 32),
        "bg_bottom": (8, 10, 18),
        "accent": (251, 146, 60),
        "glow": (96, 165, 250),
        "default_sub": "UPLIFTING ANTHEM MIX",
        "default_tag": "EPIC SOUND",
    },
}

_FONT_CANDIDATES_BOLD = [
    "/System/Library/Fonts/Supplemental/Impact.ttf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

_FONT_CANDIDATES_REG = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _load_font(size: int, bold: bool = True) -> ImageFont.ImageFont:
    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REG
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _sanitize_thumb_filename(raw_name: str, fallback_stem: str = "youtube_thumb") -> str:
    raw = Path(str(raw_name or "").strip()).name
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(raw).stem).strip("_") if raw else ""
    if not stem:
        stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", fallback_stem).strip("_") or "youtube_thumb"
    ext = Path(raw).suffix.lower() if raw else ".png"
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        ext = ".png"
    return f"{stem}{ext}"


def _build_procedural_backdrop(size: Tuple[int, int], theme: Dict[str, Any]) -> Image.Image:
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


def generate_youtube_thumbnail(
    *,
    cover_dir: Path,
    filename: str,
    title: str,
    subtitle: str = "",
    accent_tag: str = "",
    bpm: Optional[int] = None,
    category: str = "gym",
    source_cover_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Renders a 1280x720 (16:9) YouTube thumbnail into cover_dir/<filename>.
    Uses source_cover_path as full-bleed background if available, otherwise procedural art.
    """
    w, h = 1280, 720
    theme = CATEGORY_THEMES.get(str(category or "gym").lower(), CATEGORY_THEMES["gym"])
    ac = theme["accent"]
    gl = theme["glow"]

    if source_cover_path and source_cover_path.is_file():
        with Image.open(source_cover_path) as src_img:
            canvas = ImageOps.fit(
                src_img.convert("RGB"),
                (w, h),
                method=Image.Resampling.LANCZOS,
                centering=(0.65, 0.45),
            )
    else:
        canvas = _build_procedural_backdrop((w, h), theme)

    # Left-side cinematic dark scrim for high-contrast YouTube feed text readability
    scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)
    for x in range(w):
        if x < int(w * 0.62):
            alpha = int(218 * (1.0 - (x / (w * 0.68)) ** 1.35))
        else:
            alpha = 24
        sdraw.line([(x, 0), (x, h)], fill=(6, 8, 14, max(0, min(230, alpha))))

    # Subtle accent flame/energy bar on far left edge
    sdraw.rectangle((0, 0, 12, h), fill=(*ac, 235))
    composed = Image.alpha_composite(canvas.convert("RGBA"), scrim)

    # Soft glow behind main title
    glow_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow_img)
    glow_draw.ellipse((60, 110, 620, 440), fill=(*ac, 75))
    glow_img = glow_img.filter(ImageFilter.GaussianBlur(radius=48))
    composed = Image.alpha_composite(composed, glow_img)

    draw = ImageDraw.Draw(composed)

    # Wrap hook title (max 3 bold lines)
    hook_text = (title or "MFX MIX").strip().upper()
    lines = textwrap.wrap(hook_text, width=15)[:3]
    if not lines:
        lines = ["MFX"]

    font_size = 96 if len(lines) <= 2 else 78
    title_font = _load_font(font_size, bold=True)
    sub_font = _load_font(30, bold=False)
    tag_font = _load_font(30, bold=True)

    x_left = 68
    y_cursor = 115 if len(lines) <= 2 else 82
    line_step = int(font_size * 1.08)

    for line in lines:
        # Heavy shadow + crisp outline
        draw.text((x_left + 5, y_cursor + 6), line, font=title_font, fill=(0, 0, 0, 220))
        draw.text(
            (x_left, y_cursor),
            line,
            font=title_font,
            fill=(248, 250, 252, 255),
            stroke_width=3,
            stroke_fill=(15, 18, 26, 255),
        )
        y_cursor += line_step

    # Soft translucent pill badge (subtitle / soft info)
    sub_text = (subtitle or theme["default_sub"]).strip().upper()[:46]
    y_pill = min(y_cursor + 28, h - 185)
    sb = draw.textbbox((0, 0), sub_text, font=sub_font)
    pill_w = min(w - 140, (sb[2] - sb[0]) + 48)
    pill_h = (sb[3] - sb[1]) + 26
    draw.rounded_rectangle(
        (x_left, y_pill, x_left + pill_w, y_pill + pill_h),
        radius=pill_h // 2,
        fill=(12, 16, 26, 200),
        outline=(226, 232, 240, 130),
        width=2,
    )
    draw.text((x_left + 24, y_pill + 11), sub_text, font=sub_font, fill=(241, 245, 249, 255))

    # Sharp glowing accent tag (e.g., BASS BOOSTED • 150 BPM)
    tag_core = (accent_tag or theme["default_tag"]).strip().upper()
    if bpm and str(bpm) not in tag_core:
        tag_text = f"{tag_core}  •  {int(bpm)} BPM"
    else:
        tag_text = tag_core
    y_tag = min(y_pill + pill_h + 18, h - 98)
    tb = draw.textbbox((0, 0), tag_text, font=tag_font)
    tag_w = min(w - 140, (tb[2] - tb[0]) + 44)
    tag_h = (tb[3] - tb[1]) + 24
    draw.rounded_rectangle(
        (x_left, y_tag, x_left + tag_w, y_tag + tag_h),
        radius=10,
        fill=(10, 18, 28, 225),
        outline=(*gl, 245),
        width=3,
    )
    draw.text((x_left + 22, y_tag + 10), tag_text, font=tag_font, fill=(*gl, 255))

    resolved_dir = Path(cover_dir).resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    safe_name = _sanitize_thumb_filename(filename, fallback_stem=f"{hook_text[:24]}_thumb")
    out_path = (resolved_dir / safe_name).resolve()
    if not out_path.is_relative_to(resolved_dir):
        raise ValueError("Invalid thumbnail filename")

    final_img = composed.convert("RGB")
    save_kwargs = {"quality": 93} if out_path.suffix.lower() in {".jpg", ".jpeg", ".webp"} else {}
    final_img.save(out_path, **save_kwargs)

    return {
        "filename": safe_name,
        "path": f"cover_image/{safe_name}",
        "url": f"/api/covers/{safe_name}",
        "width": w,
        "height": h,
        "size_bytes": out_path.stat().st_size,
    }
