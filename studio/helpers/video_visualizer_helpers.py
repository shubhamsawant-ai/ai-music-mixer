"""Helper functions used by studio.services.video_visualizer_service."""

from __future__ import annotations

import json
import logging
import math
import textwrap
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import librosa
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

logger = logging.getLogger("studio.services.visualizer")


def lerp_color(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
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


def make_bottom_vignette(w: int, h: int, strip_h: int) -> Image.Image:
    grad = np.zeros((strip_h, w, 4), dtype=np.uint8)
    alpha = np.linspace(0, 205, strip_h, dtype=np.float32) ** 1.05
    grad[:, :, 3] = np.clip(alpha, 0, 215).astype(np.uint8)[:, None]
    return Image.fromarray(grad, mode="RGBA")


def apply_rgb_split(frame: Image.Image, bass: float, gain: float = 26.0) -> Image.Image:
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


def draw_polygon_ring(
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


def draw_star_polygon(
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


def draw_solar_pulse_layer(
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
        ring_col = lerp_color(c_pri, c_acc if ring_i == 4 else c_sec, ring_i / 4.0)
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
        scol = lerp_color(c_sec, c_pri, (i % 8) / 7.0)
        rdraw.line((x0, y0, x1, y1), fill=(*scol, 215), width=2)


def draw_mandalas_bloom_layer(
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


def draw_sonic_monolith_scene(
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
            lerp_color(c_sec, c_pri, 1.0 - norm) if i < n_cols // 2 else lerp_color(c_vio, c_acc, 1.0 - norm)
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
    rim_col = lerp_color(c_pri, c_acc, min(1.0, 0.35 + 0.65 * high))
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


def prerender_lyrics(vocal_map_path: Optional[Path], w: int) -> List[Tuple[float, float, Image.Image]]:
    if not vocal_map_path or not vocal_map_path.exists():
        return []
    try:
        data = json.loads(vocal_map_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Could not read vocal map '%s': %s", vocal_map_path, exc)
        return []

    font = load_font(max(32, int(w * 0.025)))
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


def extract_audio_features(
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
