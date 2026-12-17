from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any, Dict, Optional

from PIL import Image, ImageDraw, ImageFilter, ImageOps

from studio.constants.thumbnail_constants import CATEGORY_THEMES
from studio.helpers.thumbnail_helpers import build_procedural_backdrop, load_font, sanitize_thumb_filename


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
        canvas = build_procedural_backdrop((w, h), theme)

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
    title_font = load_font(font_size, bold=True)
    sub_font = load_font(30, bold=False)
    tag_font = load_font(30, bold=True)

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
    safe_name = sanitize_thumb_filename(filename, fallback_stem=f"{hook_text[:24]}_thumb")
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
