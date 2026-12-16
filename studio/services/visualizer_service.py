from __future__ import annotations

import io
import json
import logging
import math
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import librosa
import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from studio.config.settings import VALID_VIDEO_MODES, VIDEO_SIZE_LANDSCAPE, VIDEO_SIZE_VERTICAL
from studio.models.track import TrackArtifacts, VideoOptions

logger = logging.getLogger("studio.services.visualizer")

MEDALLION_MODES = (
    "radial",
    "psy_vortex",
    "void_tunnel",
    "eclipse_halo",
    "solar_pulse",
    "mandalas_bloom",
)

try:
    _SRGB_PROFILE = ImageCms.createProfile("sRGB")
except Exception:
    _SRGB_PROFILE = None


def _to_srgb_image(img: Image.Image) -> Image.Image:
    """Converts any input image (including Display P3 / AdobeRGB ICC) to standard sRGB RGB."""
    icc = img.info.get("icc_profile")
    rgb = img.convert("RGB")
    if icc and _SRGB_PROFILE is not None:
        try:
            src_prof = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            converted = ImageCms.profileToProfile(rgb, src_prof, _SRGB_PROFILE, outputMode="RGB")
            if converted is not None:
                return converted
        except Exception as exc:
            logger.debug("ICC-to-sRGB conversion skipped: %s", exc)
    return rgb


def _sample_cover_srgb_palette(cover_rgb: Image.Image) -> Dict[str, Tuple[int, int, int]]:
    """
    Samples vivid cover-matched sRGB colors for the visualizer overlays.
    Protects against dark or monochrome covers by falling back to high-contrast sRGB accents.
    """
    thumb = _to_srgb_image(cover_rgb).resize((64, 64), Image.Resampling.BILINEAR)
    arr = np.asarray(thumb, dtype=np.float32).reshape(-1, 3)

    all_max = np.max(arr, axis=1)
    all_min = np.min(arr, axis=1)
    all_sat = all_max - all_min

    # Prefer bright, saturated pixels from the cover art
    vivid_mask = (all_max > 70.0) & (all_sat > 28.0)
    pool = arr[vivid_mask]
    if pool.shape[0] < 16:
        bright_mask = all_max > 70.0
        pool = arr[bright_mask] if int(np.sum(bright_mask)) >= 16 else arr

    pix_max = np.max(pool, axis=1)
    pix_min = np.min(pool, axis=1)
    pix_sat = pix_max - pix_min
    score = pix_max * 0.50 + pix_sat * 1.25
    top_idx = np.argsort(score)[::-1]
    candidates = pool[top_idx[:512]]

    def _finalize_srgb(
        rgb: np.ndarray,
        fallback: Tuple[int, int, int],
        min_luma: float = 165.0,
    ) -> Tuple[int, int, int]:
        c = np.clip(rgb.astype(np.float32), 0.0, 255.0)
        peak = float(np.max(c))
        sat = peak - float(np.min(c))
        if peak < 20.0 or sat < 20.0:
            return fallback
        if peak < min_luma:
            c = np.clip(c * (min_luma / peak), 0.0, 255.0)
        return (int(round(c[0])), int(round(c[1])), int(round(c[2])))

    default_primary = (255, 185, 65)
    default_secondary = (255, 130, 45)
    default_accent = (0, 225, 255)

    primary_raw = (
        candidates[0] if len(candidates) > 0 else np.array(default_primary, dtype=np.float32)
    )

    secondary_raw = np.array(default_secondary, dtype=np.float32)
    if len(candidates) > 1:
        dists1 = np.linalg.norm(candidates - primary_raw, axis=1)
        far1 = np.where(dists1 > 60.0)[0]
        if far1.size > 0:
            secondary_raw = candidates[far1[0]]

    accent_raw = np.array(default_accent, dtype=np.float32)
    if len(candidates) > 1:
        dists1 = np.linalg.norm(candidates - primary_raw, axis=1)
        dists2 = np.linalg.norm(candidates - secondary_raw, axis=1)
        far2 = np.where((dists1 > 70.0) & (dists2 > 70.0))[0]
        if far2.size > 0:
            accent_raw = candidates[far2[0]]

    primary = _finalize_srgb(primary_raw, default_primary, min_luma=180.0)
    secondary = _finalize_srgb(secondary_raw, default_secondary, min_luma=165.0)
    accent = _finalize_srgb(accent_raw, default_accent, min_luma=160.0)

    return {
        "primary": primary,
        "secondary": secondary,
        "accent": accent,
        "violet": (185, 85, 255),
        "magenta": (255, 45, 145),
        "crimson": (255, 55, 65),
        "monolith_core": (16, 17, 24),
    }


def _fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    srgb_img = _to_srgb_image(img)
    sw, sh = srgb_img.size
    scale = max(w / sw, h / sh)
    nw, nh = int(round(sw * scale)), int(round(sh * scale))
    resized = srgb_img.resize((nw, nh), Image.Resampling.LANCZOS)
    x0, y0 = (nw - w) // 2, (nh - h) // 2
    return resized.crop((x0, y0, x0 + w, y0 + h))


def _lerp_color(
    c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float
) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial.ttf",
    ):
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _make_bottom_vignette(w: int, h: int, strip_h: int) -> Image.Image:
    grad = np.zeros((strip_h, w, 4), dtype=np.uint8)
    alpha = np.linspace(0, 205, strip_h, dtype=np.float32) ** 1.05
    grad[:, :, 3] = np.clip(alpha, 0, 215).astype(np.uint8)[:, None]
    return Image.fromarray(grad, mode="RGBA")


def _make_circular_medallion(
    img: Image.Image,
    diameter: int,
    border_srgb: Tuple[int, int, int] = (255, 200, 90),
) -> Image.Image:
    sq = _fit_cover(img, diameter, diameter).convert("RGBA")
    mask = Image.new("L", (diameter, diameter), 0)
    ImageDraw.Draw(mask).ellipse((2, 2, diameter - 2, diameter - 2), fill=255)
    out = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    out.paste(sq, (0, 0), mask)
    ImageDraw.Draw(out).ellipse(
        (2, 2, diameter - 3, diameter - 3),
        outline=(*border_srgb, 220),
        width=max(3, diameter // 140),
    )
    return out


def _apply_rgb_split(frame: Image.Image, bass: float, gain: float = 26.0) -> Image.Image:
    """Applies horizontal sRGB chromatic aberration punch on heavy kick drops."""
    if bass <= 0.68:
        return frame
    shift = int(round((bass - 0.68) * gain))
    if shift < 1:
        return frame
    arr = np.asarray(frame)
    out = arr.copy()
    out[:, shift:, 0] = arr[:, :-shift, 0]
    out[:, :-shift, 2] = arr[:, shift:, 2]
    return Image.fromarray(out, mode="RGB")


def _draw_polygon_ring(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    radius: float,
    sides: int,
    angle_offset: float,
    color: Tuple[int, int, int, int],
    width: int = 3,
) -> None:
    verts = [
        (
            cx + math.cos(angle_offset + (i * 2.0 * math.pi / sides)) * radius,
            cy + math.sin(angle_offset + (i * 2.0 * math.pi / sides)) * radius,
        )
        for i in range(sides)
    ]
    verts.append(verts[0])
    draw.line(verts, fill=color, width=width, joint="curve")


def _draw_star_polygon(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r_outer: float,
    r_inner: float,
    points: int,
    angle_offset: float,
    color: Tuple[int, int, int, int],
    width: int = 3,
) -> None:
    total = points * 2
    verts = [
        (
            cx + math.cos(angle_offset + (i * math.pi / points)) * (r_outer if i % 2 == 0 else r_inner),
            cy + math.sin(angle_offset + (i * math.pi / points)) * (r_outer if i % 2 == 0 else r_inner),
        )
        for i in range(total)
    ]
    verts.append(verts[0])
    draw.line(verts, fill=color, width=width, joint="curve")


def _draw_solar_pulse_layer(
    rdraw: ImageDraw.ImageDraw,
    rcx: int,
    rcy: int,
    r_inner: float,
    max_len: float,
    bass: float,
    mid: float,
    high: float,
    onset: float,
    angle: float,
    palette: Dict[str, Tuple[int, int, int]],
) -> None:
    """Expanding solar shockwave rings and radial spokes in cover-matched sRGB."""
    c_pri = palette["primary"]
    c_sec = palette["secondary"]
    c_acc = palette["accent"]

    for ring_i in range(1, 5):
        rad = r_inner + ring_i * (max_len * 0.21) + (bass * 18.0 * ring_i * 0.45) + (onset * 14.0)
        alpha = max(30, min(225, int(205 - ring_i * 36 + onset * 45)))
        lw = max(2, int(4 - ring_i * 0.5 + bass * 2.5))
        ring_col = _lerp_color(c_pri, c_acc if ring_i == 4 else c_sec, ring_i / 4.0)
        rdraw.ellipse(
            (rcx - rad, rcy - rad, rcx + rad, rcy + rad),
            outline=(*ring_col, alpha),
            width=lw,
        )

    spokes = 64
    for i in range(spokes):
        ang = angle * 0.45 + (2.0 * math.pi * i) / spokes
        band_mod = high if i % 2 == 1 else mid
        reach = 10.0 + (0.35 * bass + 0.45 * band_mod + 0.30 * onset) * (max_len * 0.72)
        x0 = rcx + math.cos(ang) * (r_inner + 4.0)
        y0 = rcy + math.sin(ang) * (r_inner + 4.0)
        x1 = rcx + math.cos(ang) * (r_inner + 4.0 + reach)
        y1 = rcy + math.sin(ang) * (r_inner + 4.0 + reach)
        scol = _lerp_color(c_sec, c_pri, (i % 8) / 7.0)
        rdraw.line((x0, y0, x1, y1), fill=(*scol, 215), width=2)


def _draw_mandalas_bloom_layer(
    rdraw: ImageDraw.ImageDraw,
    rcx: int,
    rcy: int,
    r_inner: float,
    max_len: float,
    bass: float,
    mid: float,
    high: float,
    onset: float,
    angle: float,
    palette: Dict[str, Tuple[int, int, int]],
) -> None:
    """Counter-rotating sacred geometric petals and harmonic nodes in sRGB."""
    c_pri = palette["primary"]
    c_acc = palette["accent"]
    c_vio = palette["violet"]

    rings = [
        (16, 0.92 + bass * 0.22, angle * 1.15, (*c_acc, 195), 2),
        (16, 1.24 + mid * 0.24, -angle * 0.90, (*c_pri, 185), 2),
        (8, 1.48 + high * 0.20, angle * 0.55, (*c_vio, 155), 2),
    ]
    for petals, scale, rot, rgba, lw in rings:
        r_outer = max(r_inner + 16.0, (r_inner + max_len * 0.55) * scale + onset * 12.0)
        r_base = r_inner + (r_outer - r_inner) * 0.45
        for k in range(petals):
            a0 = rot + (2.0 * math.pi * k) / petals
            a1 = a0 + (math.pi / petals)
            a2 = a0 + (2.0 * math.pi) / petals
            pts = [
                (rcx + math.cos(a0) * r_base, rcy + math.sin(a0) * r_base),
                (rcx + math.cos(a1) * r_outer, rcy + math.sin(a1) * r_outer),
                (rcx + math.cos(a2) * r_base, rcy + math.sin(a2) * r_base),
            ]
            rdraw.line(pts + [pts[0]], fill=rgba, width=lw, joint="curve")
            if k % 2 == 0:
                nx = rcx + math.cos(a1) * (r_outer + 8.0)
                ny = rcy + math.sin(a1) * (r_outer + 8.0)
                nr = max(3.0, 4.0 + high * 6.0 + onset * 4.0)
                node_col = c_pri if petals == 16 else c_acc
                rdraw.ellipse((nx - nr, ny - nr, nx + nr, ny + nr), fill=(*node_col, 235))


def _draw_sonic_monolith_scene(
    frame: Image.Image,
    w: int,
    h: int,
    smooth_bars: np.ndarray,
    bass: float,
    mid: float,
    high: float,
    onset: float,
    palette: Dict[str, Tuple[int, int, int]],
) -> None:
    """Towering vertical frequency columns rising behind a central obelisk in sRGB."""
    c_pri = palette["primary"]
    c_sec = palette["secondary"]
    c_acc = palette["accent"]
    c_vio = palette["violet"]
    core_col = palette["monolith_core"]

    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    cx = w * 0.5
    base_y = int(h * 0.80)
    span_w = int(w * 0.72)
    start_x = int(cx - span_w * 0.5)
    n_cols = len(smooth_bars)
    slot = span_w / max(1, n_cols)
    col_w = max(4, int(slot * 0.62))
    max_h = int(h * 0.52)

    for i, val in enumerate(smooth_bars):
        norm = abs((i / max(1, n_cols - 1)) - 0.5) * 2.0
        arch = 0.55 + 0.45 * (1.0 - norm * 0.65)
        band_boost = (0.35 + 0.85 * bass + 0.45 * mid + 0.35 * high + 0.25 * onset) * arch
        bh = max(8, int(min(1.0, float(val) * band_boost) * max_h))
        x0 = int(start_x + i * slot + (slot - col_w) * 0.5)
        y0 = base_y - bh
        col = (
            _lerp_color(c_sec, c_pri, 1.0 - norm)
            if i < n_cols // 2
            else _lerp_color(c_vio, c_acc, 1.0 - norm)
        )
        ldraw.rounded_rectangle(
            [x0, y0, x0 + col_w, base_y],
            radius=max(2, col_w // 3),
            fill=(*col, 205),
        )
        ref_h = max(3, bh // 5)
        ldraw.rounded_rectangle(
            [x0, base_y + 6, x0 + col_w, base_y + 6 + ref_h],
            radius=max(2, col_w // 3),
            fill=(*col, 65),
        )

    mono_w = max(56, int(min(w, h) * 0.11 + bass * 22.0))
    mono_h = int(h * 0.46 + onset * 18.0 + bass * 12.0)
    top_y = base_y - mono_h
    peak_y = top_y - max(24, mono_w // 2)
    taper = max(6, int(mono_w * 0.12))

    obelisk_pts = [
        (cx, peak_y),
        (cx + mono_w * 0.5 - taper, top_y),
        (cx + mono_w * 0.5, base_y),
        (cx - mono_w * 0.5, base_y),
        (cx - mono_w * 0.5 + taper, top_y),
    ]
    rim_col = _lerp_color(c_pri, c_acc, min(1.0, 0.35 + 0.65 * high))
    ldraw.polygon(obelisk_pts, fill=(*core_col, 248), outline=(*rim_col, 215))

    seam_alpha = int(110 + 135 * min(1.0, bass + onset))
    ldraw.line([(cx, peak_y + 10), (cx, base_y - 8)], fill=(*c_pri, seam_alpha), width=2)

    glow = (
        layer.resize((w // 4, h // 4), Image.Resampling.BILINEAR)
        .filter(ImageFilter.GaussianBlur(4))
        .resize((w, h), Image.Resampling.BILINEAR)
    )
    frame.paste(glow, (0, 0), glow)
    frame.paste(layer, (0, 0), layer)


def _prerender_lyrics(vocal_map_path: Optional[Path], w: int) -> List[Tuple[float, float, Image.Image]]:
    if not vocal_map_path or not vocal_map_path.exists():
        return []
    try:
        data = json.loads(vocal_map_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read vocal map '%s': %s", vocal_map_path, exc)
        return []

    font = _load_font(max(32, int(w * 0.025)))
    box_w = int(w * 0.76)
    rendered: List[Tuple[float, float, Image.Image]] = []

    for line in data.get("lyrics", []):
        text = str(line.get("text", "")).strip()
        s, e = float(line.get("start", 0.0)), float(line.get("end", 0.0))
        if not text or e - s < 0.2:
            continue
        wrapped = "\n".join(textwrap.wrap(text, width=48)[:3])
        canvas = Image.new("RGBA", (box_w, 160), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        bbox = draw.multiline_textbbox((0, 0), wrapped, font=font, align="center", spacing=8)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        px, py = 28, 16
        rx0 = max(4, (box_w - tw) // 2 - px)
        ry0 = max(4, (160 - th) // 2 - py)
        rx1 = min(box_w - 4, (box_w + tw) // 2 + px)
        ry1 = min(156, (160 + th) // 2 + py)
        draw.rounded_rectangle(
            [rx0, ry0, rx1, ry1],
            radius=16,
            fill=(8, 10, 18, 150),
            outline=(255, 255, 255, 45),
            width=2,
        )
        draw.multiline_text(
            ((box_w - tw) // 2, (160 - th) // 2),
            wrapped,
            font=font,
            fill=(255, 255, 255, 248),
            align="center",
            spacing=8,
            stroke_width=2,
            stroke_fill=(0, 0, 0, 210),
        )
        rendered.append((s, e, canvas))

    logger.info("Cached %d synced lyric overlays.", len(rendered))
    return rendered


def _extract_audio_features(
    audio_path: Path, n_mels: int = 44
) -> Tuple[float, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    logger.info("Analyzing audio spectrum, bands & transients -> '%s'...", audio_path.name)
    y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
    duration = float(len(y) / sr)

    hop = 512
    mel = librosa.feature.melspectrogram(
        y=y, sr=sr, n_fft=2048, hop_length=hop, n_mels=n_mels, fmin=35, fmax=11000
    )
    mel_db = librosa.power_to_db(mel, ref=np.max)
    n_frames = mel_db.shape[1]
    times = librosa.frames_to_time(np.arange(n_frames), sr=sr, hop_length=hop)

    bars = np.clip((mel_db + 52.0) / 50.0, 0.0, 1.0) ** 1.35

    low_cut = max(2, int(round(n_mels * 0.14)))
    mid_cut = max(low_cut + 2, int(round(n_mels * 0.55)))

    bass_raw = np.mean(mel_db[:low_cut, :], axis=0)
    bass = np.clip((bass_raw + 40.0) / 38.0, 0.0, 1.0) ** 1.75

    mid_raw = np.mean(mel_db[low_cut:mid_cut, :], axis=0)
    mid = np.clip((mid_raw + 46.0) / 42.0, 0.0, 1.0) ** 1.35

    high_raw = np.mean(mel_db[mid_cut:, :], axis=0)
    high = np.clip((high_raw + 50.0) / 44.0, 0.0, 1.0) ** 1.25

    energy_raw = np.mean(mel_db, axis=0)
    energy = np.clip((energy_raw + 50.0) / 45.0, 0.0, 1.0)

    # Derived directly from mel_db so frame count is guaranteed to align with times
    onset_env = librosa.onset.onset_strength(S=mel_db, sr=sr, hop_length=hop)
    onset_max = float(np.max(onset_env)) if onset_env.size else 0.0
    onset = (
        np.clip(onset_env / max(1e-6, onset_max), 0.0, 1.0)
        if onset_max > 0
        else np.zeros(n_frames, dtype=np.float32)
    )
    if onset.shape[0] != n_frames:
        onset = np.resize(onset, n_frames)

    return duration, times, bars, bass, mid, high, energy, onset


def render_visualizer(
    audio_path: Path,
    cover_path: Path,
    out_path: Path,
    mode: str = "radial",
    vocal_map: Optional[Path] = None,
    w: int = 1920,
    h: int = 1080,
    fps: int = 30,
) -> Path:
    """Renders a hardware-accelerated sRGB beat-reactive visualizer MP4 (zero MoviePy)."""
    audio_path = Path(audio_path)
    cover_path = Path(cover_path)
    out_path = Path(out_path)

    if mode not in VALID_VIDEO_MODES:
        raise ValueError(f"Unsupported video mode {mode!r}. Expected one of: {VALID_VIDEO_MODES}")
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio not found: {audio_path}")
    if not cover_path.exists():
        raise FileNotFoundError(f"Cover not found: {cover_path}")

    n_mels = 36 if mode in MEDALLION_MODES else 44
    duration, times, bars_all, bass_all, mid_all, high_all, energy_all, onset_all = _extract_audio_features(
        audio_path, n_mels=n_mels
    )
    total_frames = int(math.ceil(duration * fps))

    cover_rgb = _to_srgb_image(Image.open(cover_path))
    palette = _sample_cover_srgb_palette(cover_rgb)
    lyrics_cache = _prerender_lyrics(vocal_map, w)

    if mode in MEDALLION_MODES:
        blur_rad = 34 if mode in ("void_tunnel", "eclipse_halo") else (32 if mode == "mandalas_bloom" else 30)
        bright = (
            0.28
            if mode == "void_tunnel"
            else (0.34 if mode in ("psy_vortex", "eclipse_halo", "mandalas_bloom") else 0.42)
        )
        bg_base = _fit_cover(cover_rgb, w, h).filter(ImageFilter.GaussianBlur(radius=blur_rad))
        bg_base = ImageEnhance.Brightness(bg_base).enhance(bright)
        med_ratio = (
            0.35
            if mode == "void_tunnel"
            else (
                0.36
                if mode in ("mandalas_bloom", "solar_pulse")
                else (0.38 if mode in ("psy_vortex", "eclipse_halo") else 0.44)
            )
        )
        med_dia = int(min(w, h) * med_ratio)
        medallion = _make_circular_medallion(cover_rgb, med_dia, border_srgb=palette["primary"])
        ring_size = int(min(w, h) * 0.94)
    else:
        oversize = 1.14 if mode in ("bass_quake", "sonic_monolith") else 1.09
        bg_oversized = _fit_cover(cover_rgb, int(w * oversize), int(h * oversize))
        if mode == "sonic_monolith":
            bg_oversized = ImageEnhance.Brightness(bg_oversized).enhance(0.45).filter(
                ImageFilter.GaussianBlur(radius=18)
            )
        strip_h = int(h * 0.42 if mode == "cyber_grid" else h * 0.36)
        vignette = _make_bottom_vignette(w, h, strip_h)

    rng = np.random.default_rng(42)
    n_parts = 72
    px = rng.uniform(0, w, n_parts)
    py = rng.uniform(0, h, n_parts)
    psize = rng.uniform(2.0, 5.5, n_parts)
    pspeed = rng.uniform(1.0, 3.1, n_parts)
    pphase = rng.uniform(0, 2 * math.pi, n_parts)
    pcolors = [
        palette["primary"] if i % 3 == 0 else (palette["accent"] if i % 3 == 1 else palette["violet"])
        for i in range(n_parts)
    ]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    vcodec = (
        ["-c:v", "h264_videotoolbox", "-b:v", "10M"]
        if sys.platform == "darwin"
        else ["-c:v", "libx264", "-preset", "fast", "-crf", "18"]
    )
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{w}x{h}", "-pix_fmt", "rgb24", "-r", str(fps),
        "-i", "-",
        "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale=in_range=full:out_color_matrix=bt709:out_range=tv",
        *vcodec,
        "-pix_fmt", "yuv420p",
        "-color_range", "tv",
        "-color_primaries", "bt709",
        "-color_trc", "iec61966-2-1",
        "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "320k",
        "-shortest",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    smooth_bars = np.zeros(n_mels, dtype=np.float32)
    smooth_bass = 0.0
    smooth_mid = 0.0
    smooth_high = 0.0
    smooth_energy = 0.0
    smooth_onset = 0.0
    prev_raw_bass = 0.0
    last_kick_frame = -999
    shockwaves: List[List[float]] = []
    vortex_angle = 0.0
    tunnel_phase = 0.0
    grid_phase = 0.0

    col_pri = palette["primary"]
    col_sec = palette["secondary"]
    col_acc = palette["accent"]
    col_violet = palette["violet"]
    col_magenta = palette["magenta"]
    col_crimson = palette["crimson"]
    wave_palette = (col_acc, col_pri, col_violet, col_magenta)

    t0 = time.time()
    last_log = t0

    try:
        assert proc.stdin is not None
        for f_idx in range(total_frames):
            t = f_idx / float(fps)
            a_idx = min(len(times) - 1, int(np.searchsorted(times, t)))

            raw_bars = bars_all[:, a_idx]
            raw_bass = float(bass_all[a_idx])
            raw_mid = float(mid_all[a_idx])
            raw_high = float(high_all[a_idx])
            raw_energy = float(energy_all[a_idx])
            raw_onset = float(onset_all[a_idx])

            attack = raw_bars > smooth_bars
            smooth_bars = np.where(
                attack,
                0.62 * raw_bars + 0.38 * smooth_bars,
                0.20 * raw_bars + 0.80 * smooth_bars,
            )
            smooth_bass = (
                (0.68 * raw_bass + 0.32 * smooth_bass)
                if raw_bass > smooth_bass
                else (0.18 * raw_bass + 0.82 * smooth_bass)
            )
            smooth_mid = 0.35 * raw_mid + 0.65 * smooth_mid
            smooth_high = 0.40 * raw_high + 0.60 * smooth_high
            smooth_energy = 0.25 * raw_energy + 0.75 * smooth_energy
            smooth_onset = 0.55 * raw_onset + 0.45 * smooth_onset

            if (
                raw_bass > 0.65
                and (raw_bass - prev_raw_bass) > 0.10
                and (f_idx - last_kick_frame) >= int(fps * 0.22)
            ):
                start_r = (min(w, h) * 0.19) if mode in MEDALLION_MODES else (min(w, h) * 0.11)
                shockwaves.append([start_r, 220.0, float(len(shockwaves) % len(wave_palette))])
                last_kick_frame = f_idx
            prev_raw_bass = raw_bass

            if mode in MEDALLION_MODES:
                frame = bg_base.copy()
            else:
                zoom = 1.0 + (0.085 if mode in ("bass_quake", "sonic_monolith") else 0.058) * smooth_bass
                cw = min(bg_oversized.width, int(round(bg_oversized.width / zoom)))
                ch = min(bg_oversized.height, int(round(bg_oversized.height / zoom)))
                cx0 = (bg_oversized.width - cw) // 2
                cy0 = (bg_oversized.height - ch) // 2

                if mode == "bass_quake" and smooth_bass > 0.58:
                    shake_mag = int((smooth_bass - 0.58) * 34.0)
                    sx = int(round(math.sin(f_idx * 1.9) * shake_mag))
                    sy = int(round(math.cos(f_idx * 2.5) * shake_mag * 0.7))
                    cx0 = max(0, min(bg_oversized.width - cw, cx0 + sx))
                    cy0 = max(0, min(bg_oversized.height - ch, cy0 + sy))

                frame = bg_oversized.crop((cx0, cy0, cx0 + cw, cy0 + ch)).resize(
                    (w, h), Image.Resampling.BILINEAR
                )
                frame.paste(vignette, (0, h - strip_h), vignette)

            draw_bg = ImageDraw.Draw(frame, "RGBA")

            if mode == "void_tunnel":
                tunnel_phase = (tunnel_phase + 0.022 + 0.068 * smooth_bass) % 1.0
                vortex_angle += 0.008 + 0.025 * smooth_bass
                max_rad = math.hypot(w, h) * 0.62
                n_rings = 9
                for k in range(n_rings):
                    depth = ((k + tunnel_phase) / n_rings) ** 1.65
                    rad = 45.0 + depth * max_rad
                    alpha = int(min(220, 35 + 195 * depth * (0.65 + 0.35 * smooth_bass)))
                    col = (
                        _lerp_color(col_violet, col_acc, depth)
                        if k % 2 == 0
                        else _lerp_color(col_crimson, col_pri, depth)
                    )
                    _draw_polygon_ring(
                        draw_bg,
                        w * 0.5,
                        h * 0.5,
                        radius=rad,
                        sides=6 if k % 2 == 0 else 8,
                        angle_offset=vortex_angle * (1.0 if k % 2 == 0 else -1.0) + k * 0.25,
                        color=(*col, alpha),
                        width=max(2, int(2 + 4 * depth)),
                    )

            elif mode == "cyber_grid":
                grid_phase = (grid_phase + 0.035 + 0.095 * smooth_bass) % 1.0
                horizon_y = int(h * 0.60)
                draw_bg.line([(0, horizon_y), (w, horizon_y)], fill=(*col_magenta, 210), width=4)
                draw_bg.line([(0, horizon_y - 3), (w, horizon_y - 3)], fill=(*col_acc, 160), width=2)
                n_rays = 18
                for i in range(-n_rays, n_rays + 1):
                    top_x = w * 0.5 + i * (w * 0.032)
                    bot_x = w * 0.5 + i * (w * 0.145)
                    alpha = max(35, int(175 - abs(i) * 6))
                    draw_bg.line([(top_x, horizon_y), (bot_x, h)], fill=(*col_acc, alpha), width=2)
                n_rows = 10
                for r_i in range(n_rows):
                    t_row = ((r_i + grid_phase) / n_rows) ** 2.1
                    ry = int(horizon_y + t_row * (h - horizon_y))
                    alpha = int(40 + 185 * t_row)
                    draw_bg.line(
                        [(0, ry), (w, ry)],
                        fill=(*col_violet, alpha),
                        width=max(1, int(1 + 3 * t_row)),
                    )

            py -= pspeed * (0.9 + 4.6 * smooth_bass + 2.2 * smooth_energy)
            px += np.sin(f_idx * 0.045 + pphase) * (0.7 + 1.8 * smooth_bass)
            reset = py < -12
            if np.any(reset):
                py[reset] = h + rng.uniform(4, 30, int(np.sum(reset)))
                px[reset] = rng.uniform(0, w, int(np.sum(reset)))

            spark_alpha = int(115 + 135 * min(1.0, smooth_bass + 0.4 * smooth_energy))
            for i in range(n_parts):
                r = psize[i] * (1.0 + 0.40 * smooth_bass)
                c = pcolors[i]
                draw_bg.ellipse(
                    (px[i] - r * 2.1, py[i] - r * 2.1, px[i] + r * 2.1, py[i] + r * 2.1),
                    fill=(*c, spark_alpha // 4),
                )
                draw_bg.ellipse((px[i] - r, py[i] - r, px[i] + r, py[i] + r), fill=(*c, spark_alpha))

            next_waves = []
            for sw in shockwaves:
                sw_r, sw_a, sw_ci = sw
                sw_r += max(w, h) * (0.017 + 0.011 * smooth_bass)
                sw_a -= 13.0
                if sw_a > 6:
                    c = (
                        col_crimson
                        if mode == "bass_quake"
                        else (col_pri if mode == "solar_pulse" else wave_palette[int(sw_ci)])
                    )
                    draw_bg.ellipse(
                        (w * 0.5 - sw_r, h * 0.5 - sw_r, w * 0.5 + sw_r, h * 0.5 + sw_r),
                        outline=(*c, int(sw_a)),
                        width=max(2, int(5 * (sw_a / 220.0))),
                    )
                    next_waves.append([sw_r, sw_a, sw_ci])
            shockwaves = next_waves

            if mode in MEDALLION_MODES:
                ring = Image.new("RGBA", (ring_size, ring_size), (0, 0, 0, 0))
                rdraw = ImageDraw.Draw(ring)
                rcx = rcy = ring_size // 2
                pulse_scale = 1.0 + 0.085 * smooth_bass
                r_inner = (med_dia * 0.5) * pulse_scale + 10.0
                max_len = ring_size * 0.22

                if mode == "psy_vortex":
                    vortex_angle += 0.014 + 0.048 * smooth_bass
                    _draw_star_polygon(
                        rdraw, rcx, rcy,
                        r_outer=ring_size * (0.42 + 0.05 * smooth_bass),
                        r_inner=ring_size * (0.28 + 0.03 * smooth_energy),
                        points=8,
                        angle_offset=vortex_angle,
                        color=(*col_violet, 170),
                        width=3,
                    )
                    _draw_star_polygon(
                        rdraw, rcx, rcy,
                        r_outer=ring_size * (0.37 + 0.04 * smooth_energy),
                        r_inner=ring_size * (0.24 + 0.03 * smooth_bass),
                        points=12,
                        angle_offset=-vortex_angle * 1.35,
                        color=(*col_acc, 155),
                        width=2,
                    )
                elif mode == "eclipse_halo":
                    vortex_angle += 0.010 + 0.030 * smooth_bass
                    halo_r = r_inner + max_len * 0.55
                    rdraw.ellipse(
                        (rcx - halo_r, rcy - halo_r, rcx + halo_r, rcy + halo_r),
                        outline=(*col_pri, int(140 + 100 * smooth_bass)),
                        width=max(4, int(6 + 6 * smooth_bass)),
                    )
                    n_rays = 24
                    for ri in range(n_rays):
                        ang = vortex_angle + (ri * 2.0 * math.pi / n_rays)
                        ray_len = (18.0 + 55.0 * smooth_energy) * (1.35 if ri % 2 == 0 else 0.75)
                        rx0 = rcx + math.cos(ang) * (halo_r + 4)
                        ry0 = rcy + math.sin(ang) * (halo_r + 4)
                        rx1 = rcx + math.cos(ang) * (halo_r + ray_len)
                        ry1 = rcy + math.sin(ang) * (halo_r + ray_len)
                        rdraw.line((rx0, ry0, rx1, ry1), fill=(*col_pri, 175), width=3)
                    for orb_i in range(4):
                        o_ang = -vortex_angle * 1.8 + orb_i * (math.pi / 2.0)
                        ox = rcx + math.cos(o_ang) * halo_r
                        oy = rcy + math.sin(o_ang) * halo_r
                        orad = 7.0 + 6.0 * smooth_bass
                        rdraw.ellipse((ox - orad, oy - orad, ox + orad, oy + orad), fill=(*col_acc, 240))
                elif mode == "solar_pulse":
                    vortex_angle += 0.012 + 0.032 * smooth_mid
                    _draw_solar_pulse_layer(
                        rdraw, rcx, rcy, r_inner, max_len,
                        smooth_bass, smooth_mid, smooth_high, smooth_onset, vortex_angle, palette,
                    )
                elif mode == "mandalas_bloom":
                    vortex_angle += 0.011 + 0.028 * smooth_mid
                    _draw_mandalas_bloom_layer(
                        rdraw, rcx, rcy, r_inner, max_len,
                        smooth_bass, smooth_mid, smooth_high, smooth_onset, vortex_angle, palette,
                    )

                mirrored = np.concatenate([smooth_bars, smooth_bars[::-1]])
                total_b = len(mirrored)
                bar_w = max(4, int(ring_size * 0.0085))
                rot_shift = (
                    vortex_angle * 0.35
                    if mode in ("psy_vortex", "void_tunnel")
                    else (vortex_angle * 0.15 if mode == "mandalas_bloom" else 0.0)
                )

                for i, val in enumerate(mirrored):
                    ang = (i / total_b) * 2.0 * math.pi - math.pi / 2.0 + rot_shift
                    dist_from_top = abs((i / total_b) - 0.5) * 2.0
                    if mode == "void_tunnel":
                        col = _lerp_color(col_acc, col_crimson, dist_from_top)
                    elif mode in ("eclipse_halo", "solar_pulse"):
                        col = _lerp_color(
                            col_pri, col_sec if mode == "solar_pulse" else col_acc, dist_from_top
                        )
                    elif mode == "mandalas_bloom":
                        col = (
                            _lerp_color(col_acc, col_pri, dist_from_top)
                            if dist_from_top < 0.65
                            else _lerp_color(col_pri, col_violet, (dist_from_top - 0.65) / 0.35)
                        )
                    elif mode == "psy_vortex":
                        col = (
                            _lerp_color(col_magenta, col_acc, dist_from_top)
                            if dist_from_top < 0.5
                            else _lerp_color(col_acc, col_pri, (dist_from_top - 0.5) * 2.0)
                        )
                    else:
                        col = (
                            _lerp_color(col_acc, col_pri, dist_from_top)
                            if dist_from_top < 0.7
                            else _lerp_color(col_pri, col_violet, (dist_from_top - 0.7) / 0.3)
                        )
                    blen = 6.0 + float(val) * max_len * (1.0 + 0.22 * smooth_bass)
                    dx, dy = math.cos(ang), math.sin(ang)
                    x0, y0 = rcx + dx * r_inner, rcy + dy * r_inner
                    x1, y1 = rcx + dx * (r_inner + blen), rcy + dy * (r_inner + blen)
                    rdraw.line((x0, y0, x1, y1), fill=(*col, 235), width=bar_w)
                    rdraw.ellipse(
                        (x1 - bar_w * 0.5, y1 - bar_w * 0.5, x1 + bar_w * 0.5, y1 + bar_w * 0.5),
                        fill=(*col, 240),
                    )

                glow = (
                    ring.resize((ring_size // 4, ring_size // 4), Image.Resampling.BILINEAR)
                    .filter(ImageFilter.GaussianBlur(4))
                    .resize((ring_size, ring_size), Image.Resampling.BILINEAR)
                )
                rx, ry = (w - ring_size) // 2, (h - ring_size) // 2
                frame.paste(glow, (rx, ry), glow)
                frame.paste(ring, (rx, ry), ring)

                cur_dia = int(round(med_dia * pulse_scale))
                med_scaled = medallion.resize((cur_dia, cur_dia), Image.Resampling.BILINEAR)
                frame.paste(med_scaled, ((w - cur_dia) // 2, (h - cur_dia) // 2), med_scaled)

            elif mode == "sonic_monolith":
                _draw_sonic_monolith_scene(
                    frame, w, h, smooth_bars,
                    smooth_bass, smooth_mid, smooth_high, smooth_onset, palette,
                )

            elif mode in ("neon_wave", "bass_quake"):
                wave_h = int(h * 0.36)
                wave_img = Image.new("RGBA", (w, wave_h), (0, 0, 0, 0))
                wdraw = ImageDraw.Draw(wave_img)
                mirrored = np.concatenate([smooth_bars[::-1], smooth_bars])
                n_pts = len(mirrored)
                span_w = int(w * (0.92 if mode == "bass_quake" else 0.88))
                x_start = (w - span_w) // 2
                mid_y = wave_h // 2
                amp = (wave_h * (0.46 if mode == "bass_quake" else 0.42)) * (1.0 + 0.22 * smooth_bass)

                top_pts = []
                bot_pts = []
                for i, val in enumerate(mirrored):
                    x = x_start + (i / max(1, n_pts - 1)) * span_w
                    dy = 4.0 + float(val) * amp
                    top_pts.append((x, mid_y - dy))
                    bot_pts.append((x, mid_y + dy))

                poly = top_pts + bot_pts[::-1]
                fill_col = (*col_crimson, 75) if mode == "bass_quake" else (*col_acc, 65)
                top_col = (*col_pri, 250) if mode == "bass_quake" else (*col_acc, 245)
                bot_col = (*col_crimson, 240) if mode == "bass_quake" else (*col_pri, 225)

                wdraw.polygon(poly, fill=fill_col)
                wdraw.line(top_pts, fill=top_col, width=6 if mode == "bass_quake" else 5, joint="curve")
                wdraw.line(bot_pts, fill=bot_col, width=5 if mode == "bass_quake" else 4, joint="curve")
                wdraw.line([(x_start, mid_y), (x_start + span_w, mid_y)], fill=(255, 255, 255, 125), width=2)

                glow = (
                    wave_img.resize((w // 4, wave_h // 4), Image.Resampling.BILINEAR)
                    .filter(ImageFilter.GaussianBlur(5))
                    .resize((w, wave_h), Image.Resampling.BILINEAR)
                )
                wy = int(h * (0.60 if mode == "bass_quake" else 0.56))
                frame.paste(glow, (0, wy), glow)
                frame.paste(wave_img, (0, wy), wave_img)

            else:  # cinematic & cyber_grid bottom EQ
                eq_h = int(h * 0.28)
                eq = Image.new("RGBA", (w, eq_h), (0, 0, 0, 0))
                edraw = ImageDraw.Draw(eq)
                mirrored = np.concatenate([smooth_bars[::-1], smooth_bars])
                n_bars = len(mirrored)
                span_w = int(w * 0.86)
                x_start = (w - span_w) // 2
                slot = span_w / n_bars
                bw = max(4, int(slot * 0.58))
                base_y = eq_h - 32
                max_h = eq_h - 54

                for i, val in enumerate(mirrored):
                    center_dist = abs((i + 0.5) / n_bars - 0.5) * 2.0
                    col = (
                        _lerp_color(col_magenta, col_acc, center_dist)
                        if mode == "cyber_grid"
                        else _lerp_color(col_pri, col_acc, center_dist)
                    )
                    bh = max(5, int(float(val) * max_h * (1.0 + 0.16 * smooth_bass)))
                    bx = int(x_start + i * slot + (slot - bw) * 0.5)
                    edraw.rounded_rectangle([bx, base_y - bh, bx + bw, base_y], radius=bw // 2, fill=(*col, 235))
                    ref_h = max(2, bh // 5)
                    edraw.rounded_rectangle(
                        [bx, base_y + 4, bx + bw, base_y + 4 + ref_h],
                        radius=bw // 2,
                        fill=(*col, 65),
                    )

                glow = (
                    eq.resize((w // 4, eq_h // 4), Image.Resampling.BILINEAR)
                    .filter(ImageFilter.GaussianBlur(4))
                    .resize((w, eq_h), Image.Resampling.BILINEAR)
                )
                frame.paste(glow, (0, h - eq_h), glow)
                frame.paste(eq, (0, h - eq_h), eq)

            rgb_gain = 36.0 if mode in ("bass_quake", "void_tunnel", "sonic_monolith") else 26.0
            frame = _apply_rgb_split(frame, smooth_bass, gain=rgb_gain)

            if lyrics_cache:
                for s, e, cap in lyrics_cache:
                    if s <= t <= e:
                        fade = min(1.0, (t - s) / 0.22, (e - t) / 0.22)
                        if fade < 0.99:
                            c_img = cap.copy()
                            a = c_img.getchannel("A").point(lambda v: int(v * fade))
                            c_img.putalpha(a)
                        else:
                            c_img = cap
                        ly = int(h * 0.84) if mode in MEDALLION_MODES else int(h * 0.42)
                        frame.paste(c_img, ((w - c_img.width) // 2, ly), c_img)
                        break

            proc.stdin.write(frame.tobytes())

            now = time.time()
            if now - last_log >= 4.0:
                pct = 100.0 * (f_idx + 1) / max(1, total_frames)
                cur_fps = (f_idx + 1) / max(0.01, now - t0)
                logger.info(
                    "Rendering %5.1f%% (%d/%d frames) | %.1f fps",
                    pct, f_idx + 1, total_frames, cur_fps,
                )
                last_log = now

        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"FFmpeg failed (code {ret}): {err}")
    except Exception:
        proc.kill()
        raise

    dt = time.time() - t0
    logger.info("Visualizer finished in %.1fs -> '%s'", dt, out_path)
    return out_path


def maybe_render_video(
    options: VideoOptions,
    audio_path: Path,
    cover_path: Optional[Path],
    out_dir: Path,
    vocal_map_override: Optional[Path] = None,
    out_path: Optional[Path] = None,
) -> Optional[Path]:
    if not options.enabled:
        return None
    if not cover_path:
        raise ValueError("Video rendering requires cover_path.")

    w, h = VIDEO_SIZE_VERTICAL if options.vertical else VIDEO_SIZE_LANDSCAPE
    suffix = f"{options.mode}_vertical" if options.vertical else options.mode
    audio_path = Path(audio_path)
    if out_path is not None:
        resolved_out = Path(out_path)
        resolved_out.parent.mkdir(parents=True, exist_ok=True)
    else:
        target_dir = TrackArtifacts.resolve_track_dir(Path(out_dir), audio_path, create_dir=True)
        resolved_out = target_dir / f"{audio_path.stem}_{suffix}.mp4"
    vmap = vocal_map_override if vocal_map_override is not None else options.vocal_map

    return render_visualizer(
        audio_path=audio_path,
        cover_path=cover_path,
        out_path=resolved_out,
        mode=options.mode,
        vocal_map=vmap,
        w=w,
        h=h,
        fps=options.fps,
    )
