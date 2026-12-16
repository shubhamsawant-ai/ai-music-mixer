from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import librosa
import numpy as np
from pedalboard import (
    Chorus,
    Compressor,
    Delay,
    Distortion,
    HighpassFilter,
    Limiter,
    LowpassFilter,
    Pedalboard,
    Phaser,
    Reverb,
)
from pydantic import BaseModel, Field
from scipy import signal

from studio.models.session import ArrangementSection, FxNode

FxCategory = Literal["eq_filter", "dynamics", "space_time", "modulation", "tone_character", "creative"]
ParamType = Literal["float", "int", "choice", "bool"]

_SCOPE_SECTION_RE = re.compile(r"^section:([a-z0-9_\-]+)$", flags=re.IGNORECASE)
_SCOPE_RANGE_RE = re.compile(r"^range:(\d+(?:\.\d+)?)\-(\d+(?:\.\d+)?)$", flags=re.IGNORECASE)

_BPM_DIVISIONS: Dict[str, float] = {
    "1/16": 0.25,
    "1/8": 0.5,
    "1/8d": 0.75,
    "1/4": 1.0,
    "1/4d": 1.5,
    "1/2": 2.0,
}


class FxParamSchema(BaseModel):
    name: str
    label: str
    param_type: ParamType = "float"
    default: Any
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    step: Optional[float] = None
    unit: str = ""
    choices: List[str] = Field(default_factory=list)


class FxPluginSpec(BaseModel):
    id: str
    label: str
    category: FxCategory
    description: str
    keywords: List[str] = Field(default_factory=list)
    params: List[FxParamSchema] = Field(default_factory=list)


class FxRecipeStep(BaseModel):
    plugin_id: str
    params: Dict[str, Any] = Field(default_factory=dict)


class FxRecipeSpec(BaseModel):
    id: str
    label: str
    description: str = ""
    keywords: List[str] = Field(default_factory=list)
    default_scope: str = "full"
    steps: List[FxRecipeStep] = Field(default_factory=list)
    verified: bool = False
    verification_notes: str = ""
    is_custom: bool = False


class FxVerificationResult(BaseModel):
    verified: bool
    peak_db: Optional[float] = None
    rms_db: Optional[float] = None
    dc_offset: Optional[float] = None
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    summary: str = ""


class FxRegistryFile(BaseModel):
    recipes: List[FxRecipeSpec] = Field(default_factory=list)


def _slugify(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")


def _unwrap_audio(result: Any) -> np.ndarray:
    raw = result[0] if isinstance(result, tuple) else result
    return _to_samples_first(raw)


def _to_samples_first(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.ascontiguousarray(np.stack([arr, arr], axis=1), dtype=np.float32)
    if arr.shape[0] <= 2 and arr.shape[1] > 2:
        arr = arr.T
    if arr.shape[1] == 1:
        arr = np.repeat(arr, 2, axis=1)
    return np.ascontiguousarray(arr[:, :2], dtype=np.float32)


def _to_channels_first(audio: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(_to_samples_first(audio).T, dtype=np.float32)


def _run_pedalboard(stereo_nf: np.ndarray, sr: int, board: Pedalboard) -> np.ndarray:
    if len(stereo_nf) <= 4:
        return stereo_nf.copy()
    ch_first = _to_channels_first(stereo_nf)
    out = board(ch_first, sr)
    return _to_samples_first(out)


def _biquad_shelf_or_peak(
    stereo_nf: np.ndarray,
    sr: int,
    freq_hz: float,
    gain_db: float,
    q: float = 0.85,
    mode: Literal["lowshelf", "highshelf", "peak"] = "peak",
) -> np.ndarray:
    if abs(gain_db) < 0.05 or len(stereo_nf) < 16:
        return stereo_nf
    nyq = sr * 0.5
    f0 = max(20.0, min(nyq * 0.92, float(freq_hz)))
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    A = 10.0 ** (float(gain_db) / 40.0)
    alpha = sin_w0 / (2.0 * max(0.2, float(q)))

    if mode == "peak":
        b0 = 1.0 + alpha * A
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * A
        a0 = 1.0 + alpha / A
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / A
    elif mode == "lowshelf":
        sq = 2.0 * math.sqrt(A) * alpha
        b0 = A * ((A + 1.0) - (A - 1.0) * cos_w0 + sq)
        b1 = 2.0 * A * ((A - 1.0) - (A + 1.0) * cos_w0)
        b2 = A * ((A + 1.0) - (A - 1.0) * cos_w0 - sq)
        a0 = (A + 1.0) + (A - 1.0) * cos_w0 + sq
        a1 = -2.0 * ((A - 1.0) + (A + 1.0) * cos_w0)
        a2 = (A + 1.0) + (A - 1.0) * cos_w0 - sq
    else:
        sq = 2.0 * math.sqrt(A) * alpha
        b0 = A * ((A + 1.0) + (A - 1.0) * cos_w0 + sq)
        b1 = -2.0 * A * ((A - 1.0) + (A + 1.0) * cos_w0)
        b2 = A * ((A + 1.0) + (A - 1.0) * cos_w0 - sq)
        a0 = (A + 1.0) - (A - 1.0) * cos_w0 + sq
        a1 = 2.0 * ((A - 1.0) - (A + 1.0) * cos_w0)
        a2 = (A + 1.0) - (A - 1.0) * cos_w0 - sq

    b = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
    a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    out = np.empty_like(stereo_nf, dtype=np.float32)
    for ch in range(2):
        out[:, ch] = signal.lfilter(b, a, stereo_nf[:, ch].astype(np.float64)).astype(np.float32)
    return out


BUILTIN_PLUGINS: List[FxPluginSpec] = [
    FxPluginSpec(
        id="highpass_filter",
        label="High-Pass Filter (HPF)",
        category="eq_filter",
        description="Removes sub-rumble and cleans vocal low-end mud.",
        keywords=["hpf", "highpass", "high pass", "low cut", "rumble"],
        params=[
            FxParamSchema(name="cutoff_hz", label="Cutoff", param_type="float", default=95.0, min_val=25.0, max_val=2000.0, step=5.0, unit="Hz"),
        ],
    ),
    FxPluginSpec(
        id="lowpass_filter",
        label="Low-Pass Filter (LPF)",
        category="eq_filter",
        description="Softens harsh highs or creates warm underwater/muffled breakdown texture.",
        keywords=["lpf", "lowpass", "low pass", "high cut", "muffled", "underwater", "soften"],
        params=[
            FxParamSchema(name="cutoff_hz", label="Cutoff", param_type="float", default=6500.0, min_val=250.0, max_val=18000.0, step=50.0, unit="Hz"),
        ],
    ),
    FxPluginSpec(
        id="warm_eq",
        label="3-Band Musical EQ (Warmth / Pocket / Air)",
        category="eq_filter",
        description="Sculpts sub warmth (110Hz), vocal mid pocket (2.8kHz), and top-end air shimmer (10kHz).",
        keywords=["eq", "warmth", "air", "shimmer", "vocal pocket", "mid scoop", "bass boost"],
        params=[
            FxParamSchema(name="low_db", label="Low Warmth (110Hz)", param_type="float", default=1.5, min_val=-9.0, max_val=9.0, step=0.5, unit="dB"),
            FxParamSchema(name="mid_db", label="Vocal Mid (2.8kHz)", param_type="float", default=0.0, min_val=-9.0, max_val=9.0, step=0.5, unit="dB"),
            FxParamSchema(name="high_db", label="Air Shimmer (10kHz)", param_type="float", default=1.0, min_val=-9.0, max_val=9.0, step=0.5, unit="dB"),
        ],
    ),
    FxPluginSpec(
        id="vocal_glue_comp",
        label="Studio Glue Compressor",
        category="dynamics",
        description="Evens vocal dynamics and glues layers into one cohesive pocket.",
        keywords=["compressor", "glue", "punch", "dynamics", "level"],
        params=[
            FxParamSchema(name="threshold_db", label="Threshold", param_type="float", default=-16.0, min_val=-36.0, max_val=-2.0, step=0.5, unit="dB"),
            FxParamSchema(name="ratio", label="Ratio", param_type="float", default=3.0, min_val=1.2, max_val=10.0, step=0.2, unit=":1"),
            FxParamSchema(name="attack_ms", label="Attack", param_type="float", default=10.0, min_val=1.0, max_val=80.0, step=1.0, unit="ms"),
            FxParamSchema(name="release_ms", label="Release", param_type="float", default=100.0, min_val=20.0, max_val=400.0, step=5.0, unit="ms"),
        ],
    ),
    FxPluginSpec(
        id="hall_reverb",
        label="Lush Hall / Plate Reverb",
        category="space_time",
        description="Adds intimate room bloom or sweeping emotional hall space.",
        keywords=["reverb", "hall", "cathedral", "dreamy", "space", "ambient", "bloom"],
        params=[
            FxParamSchema(name="room_size", label="Room Size", param_type="float", default=0.45, min_val=0.05, max_val=0.95, step=0.05),
            FxParamSchema(name="damping", label="Damping", param_type="float", default=0.50, min_val=0.05, max_val=0.95, step=0.05),
            FxParamSchema(name="wet_level", label="Wet Mix", param_type="float", default=0.22, min_val=0.02, max_val=0.80, step=0.02),
            FxParamSchema(name="width", label="Stereo Width", param_type="float", default=0.90, min_val=0.10, max_val=1.0, step=0.05),
        ],
    ),
    FxPluginSpec(
        id="bpm_delay_throw",
        label="BPM-Synced Echo / Delay Throw",
        category="space_time",
        description="Locks stereo delay repeats to the session master BPM for musical tails and throws.",
        keywords=["delay", "echo", "throw", "repeat", "tail", "bpm delay"],
        params=[
            FxParamSchema(name="division", label="Beat Division", param_type="choice", default="1/8", choices=["1/16", "1/8", "1/8d", "1/4", "1/4d", "1/2"]),
            FxParamSchema(name="feedback", label="Feedback", param_type="float", default=0.35, min_val=0.05, max_val=0.78, step=0.05),
            FxParamSchema(name="mix", label="Wet Mix", param_type="float", default=0.24, min_val=0.05, max_val=0.75, step=0.02),
        ],
    ),
    FxPluginSpec(
        id="tape_saturation",
        label="Analog Tape Saturation",
        category="tone_character",
        description="Adds rich harmonic warmth and subtle analog edge without digital harshness.",
        keywords=["tape", "saturation", "analog", "warm", "grit", "drive", "harmonic"],
        params=[
            FxParamSchema(name="drive_db", label="Tape Drive", param_type="float", default=4.0, min_val=0.5, max_val=16.0, step=0.5, unit="dB"),
            FxParamSchema(name="mix", label="Blend", param_type="float", default=0.35, min_val=0.05, max_val=1.0, step=0.05),
        ],
    ),
    FxPluginSpec(
        id="chorus_shimmer",
        label="Stereo Chorus Shimmer",
        category="modulation",
        description="Thickens vocals, pads, and synth hooks with lush stereo movement.",
        keywords=["chorus", "shimmer", "lush", "thicken", "retro", "widener"],
        params=[
            FxParamSchema(name="rate_hz", label="Rate", param_type="float", default=1.2, min_val=0.1, max_val=6.0, step=0.1, unit="Hz"),
            FxParamSchema(name="depth", label="Depth", param_type="float", default=0.25, min_val=0.05, max_val=0.85, step=0.05),
            FxParamSchema(name="mix", label="Mix", param_type="float", default=0.30, min_val=0.05, max_val=0.80, step=0.05),
        ],
    ),
    FxPluginSpec(
        id="phaser_swirl",
        label="Hypnotic Phaser Swirl",
        category="modulation",
        description="Creates psychedelic swirling movement ideal for trance, Sufi house, and psy builds.",
        keywords=["phaser", "swirl", "psychedelic", "hypnotic", "8d"],
        params=[
            FxParamSchema(name="rate_hz", label="Rate", param_type="float", default=0.6, min_val=0.1, max_val=5.0, step=0.1, unit="Hz"),
            FxParamSchema(name="depth", label="Depth", param_type="float", default=0.45, min_val=0.1, max_val=0.95, step=0.05),
            FxParamSchema(name="feedback", label="Feedback", param_type="float", default=0.30, min_val=0.0, max_val=0.75, step=0.05),
            FxParamSchema(name="mix", label="Mix", param_type="float", default=0.35, min_val=0.05, max_val=0.80, step=0.05),
        ],
    ),
    FxPluginSpec(
        id="stereo_widener",
        label="Mid/Side Stereo Widener",
        category="space_time",
        description="Narrows bass or expands hooks/pads across the stereo field safely.",
        keywords=["stereo", "wide", "widener", "width", "mono", "immersive"],
        params=[
            FxParamSchema(name="width", label="Width", param_type="float", default=1.25, min_val=0.0, max_val=1.85, step=0.05, unit="x"),
        ],
    ),
    FxPluginSpec(
        id="pitch_shift",
        label="Harmonic Pitch Shift",
        category="creative",
        description="Transposes vocals or melodic stems cleanly in semitones.",
        keywords=["pitch", "transpose", "semitone", "octave", "deep voice", "high voice"],
        params=[
            FxParamSchema(name="semitones", label="Semitones", param_type="float", default=0.0, min_val=-12.0, max_val=12.0, step=1.0, unit="st"),
        ],
    ),
    FxPluginSpec(
        id="filter_sweep",
        label="Automated Filter Sweep (Riser / Drop)",
        category="creative",
        description="Smoothly sweeps cutoff frequency across a section to build tension into drops or ease into breakdowns.",
        keywords=["sweep", "filter sweep", "riser", "build", "opening", "closing", "transition"],
        params=[
            FxParamSchema(name="start_hz", label="Start Cutoff", param_type="float", default=450.0, min_val=150.0, max_val=16000.0, step=50.0, unit="Hz"),
            FxParamSchema(name="end_hz", label="End Cutoff", param_type="float", default=14000.0, min_val=150.0, max_val=16000.0, step=50.0, unit="Hz"),
        ],
    ),
    FxPluginSpec(
        id="beat_stutter",
        label="BPM-Locked Beat Stutter / Chop",
        category="creative",
        description="Slices and repeats beat-synced phrases for hype pre-drop vocal chops.",
        keywords=["stutter", "chop", "glitch", "beat repeat", "phonk chop"],
        params=[
            FxParamSchema(name="division", label="Slice Division", param_type="choice", default="1/8", choices=["1/16", "1/8", "1/4"]),
            FxParamSchema(name="mix", label="Wet Mix", param_type="float", default=0.65, min_val=0.1, max_val=1.0, step=0.05),
        ],
    ),
    FxPluginSpec(
        id="vinyl_lofi_texture",
        label="Vinyl & Cassette Lo-Fi Texture",
        category="tone_character",
        description="Adds nostalgic cassette mid focus and soft vinyl ambience.",
        keywords=["vinyl", "crackle", "lofi", "cassette", "nostalgic", "vintage", "dusty"],
        params=[
            FxParamSchema(name="warmth_hz", label="Tone Ceiling", param_type="float", default=5200.0, min_val=1800.0, max_val=12000.0, step=100.0, unit="Hz"),
            FxParamSchema(name="crackle_level", label="Vinyl Dust", param_type="float", default=0.012, min_val=0.0, max_val=0.05, step=0.002),
        ],
    ),
    FxPluginSpec(
        id="master_limiter",
        label="True-Peak Safety Limiter",
        category="dynamics",
        description="Protects master headroom at -1.0 dBTP without harsh digital clipping.",
        keywords=["limiter", "ceiling", "master", "loudness", "headroom"],
        params=[
            FxParamSchema(name="threshold_db", label="Ceiling", param_type="float", default=-1.0, min_val=-6.0, max_val=-0.2, step=0.1, unit="dB"),
            FxParamSchema(name="release_ms", label="Release", param_type="float", default=80.0, min_val=20.0, max_val=250.0, step=5.0, unit="ms"),
        ],
    ),
]


BUILTIN_RECIPES: List[FxRecipeSpec] = [
    FxRecipeSpec(
        id="telephone_radio_intro",
        label="Telephone / Vintage Radio Intro",
        description="Narrow band-pass + subtle analog saturation for intimate nostalgic vocal openings.",
        keywords=["telephone", "radio", "vintage intro", "megaphone", "phone vocal"],
        default_scope="section:intro",
        steps=[
            FxRecipeStep(plugin_id="highpass_filter", params={"cutoff_hz": 480.0}),
            FxRecipeStep(plugin_id="lowpass_filter", params={"cutoff_hz": 2900.0}),
            FxRecipeStep(plugin_id="tape_saturation", params={"drive_db": 6.5, "mix": 0.45}),
        ],
        verified=True,
        verification_notes="Built-in studio verified chain",
    ),
    FxRecipeSpec(
        id="bollywood_hall_shimmer",
        label="Bollywood Hall Shimmer",
        description="Airy vocal EQ + stereo chorus + expansive hall reverb for soaring heartfelt choruses.",
        keywords=["bollywood shimmer", "soaring vocal", "heartfelt chorus", "dreamy vocal", "cathedral vocal"],
        default_scope="section:drop_1",
        steps=[
            FxRecipeStep(plugin_id="highpass_filter", params={"cutoff_hz": 100.0}),
            FxRecipeStep(plugin_id="warm_eq", params={"low_db": 1.0, "mid_db": 1.5, "high_db": 2.5}),
            FxRecipeStep(plugin_id="chorus_shimmer", params={"rate_hz": 0.9, "depth": 0.2, "mix": 0.22}),
            FxRecipeStep(plugin_id="hall_reverb", params={"room_size": 0.62, "damping": 0.45, "wet_level": 0.28, "width": 0.95}),
        ],
        verified=True,
        verification_notes="Built-in studio verified chain",
    ),
    FxRecipeSpec(
        id="underwater_breakdown",
        label="Dreamy Underwater Breakdown",
        description="Smooth low-pass warmth + wide hall reverb for emotional stripped-back sections.",
        keywords=["underwater", "dreamy breakdown", "muffled breakdown", "intimate breakdown", "floating"],
        default_scope="section:breakdown",
        steps=[
            FxRecipeStep(plugin_id="lowpass_filter", params={"cutoff_hz": 1200.0}),
            FxRecipeStep(plugin_id="hall_reverb", params={"room_size": 0.72, "damping": 0.55, "wet_level": 0.36, "width": 1.0}),
            FxRecipeStep(plugin_id="stereo_widener", params={"width": 1.3}),
        ],
        verified=True,
        verification_notes="Built-in studio verified chain",
    ),
    FxRecipeSpec(
        id="lofi_cassette_warmth",
        label="Lo-Fi Cassette Warmth",
        description="Analog tape saturation + vinyl dust texture + warm mellow low-pass.",
        keywords=["lofi warmth", "cassette", "nostalgic tape", "slowed vibe", "rainy chill"],
        default_scope="full",
        steps=[
            FxRecipeStep(plugin_id="tape_saturation", params={"drive_db": 4.5, "mix": 0.4}),
            FxRecipeStep(plugin_id="vinyl_lofi_texture", params={"warmth_hz": 4800.0, "crackle_level": 0.012}),
            FxRecipeStep(plugin_id="hall_reverb", params={"room_size": 0.5, "damping": 0.6, "wet_level": 0.2, "width": 0.85}),
        ],
        verified=True,
        verification_notes="Built-in studio verified chain",
    ),
    FxRecipeSpec(
        id="pre_drop_riser_sweep",
        label="Pre-Drop Filter Riser Sweep",
        description="Opens cutoff from 400Hz to 15kHz while widening stereo space into the drop.",
        keywords=["pre drop riser", "build sweep", "riser sweep", "drop buildup", "tension build"],
        default_scope="section:pre_drop",
        steps=[
            FxRecipeStep(plugin_id="filter_sweep", params={"start_hz": 400.0, "end_hz": 15000.0}),
            FxRecipeStep(plugin_id="stereo_widener", params={"width": 1.35}),
        ],
        verified=True,
        verification_notes="Built-in studio verified chain",
    ),
    FxRecipeSpec(
        id="vocal_exit_echo_throw",
        label="Vocal Exit Echo Throw",
        description="BPM-locked 1/8d echo + lush reverb bloom for smooth phrase transitions.",
        keywords=["echo throw", "vocal throw", "vocal tail", "delay throw", "transition echo"],
        default_scope="section:pre_drop",
        steps=[
            FxRecipeStep(plugin_id="bpm_delay_throw", params={"division": "1/8d", "feedback": 0.42, "mix": 0.32}),
            FxRecipeStep(plugin_id="hall_reverb", params={"room_size": 0.58, "damping": 0.42, "wet_level": 0.26, "width": 0.95}),
        ],
        verified=True,
        verification_notes="Built-in studio verified chain",
    ),
]


def _make_verification_signal(sr: int = 44100, duration_sec: float = 0.6) -> np.ndarray:
    """Generates a broadband stereo test signal (fundamental + harmonics + transient) for DSP verification."""
    n = int(sr * duration_sec)
    t = np.linspace(0.0, duration_sec, n, endpoint=False, dtype=np.float32)
    env = np.minimum(1.0, t / 0.02) * np.minimum(1.0, (duration_sec - t) / 0.03)
    left = (
        0.22 * np.sin(2.0 * np.pi * 220.0 * t)
        + 0.14 * np.sin(2.0 * np.pi * 660.0 * t)
        + 0.08 * np.sin(2.0 * np.pi * 2800.0 * t)
    ) * env
    right = (
        0.22 * np.sin(2.0 * np.pi * 220.0 * t + 0.15)
        + 0.14 * np.sin(2.0 * np.pi * 880.0 * t)
        + 0.08 * np.sin(2.0 * np.pi * 3200.0 * t)
    ) * env
    return np.stack([left, right], axis=1).astype(np.float32)


class FxEngineService:
    """
    Self-describing, pre-attach verified DSP FX engine + composable recipe registry.
    Every FX node or custom recipe is schema-checked AND dry-run DSP verified before
    attaching to a SessionManifest or saving to data/fx_registry.json.
    """

    def __init__(self, registry_path: Path = Path("data/fx_registry.json")) -> None:
        self._lock = threading.RLock()
        self.registry_path = Path(registry_path)
        self._plugins_by_id: Dict[str, FxPluginSpec] = {p.id: p for p in BUILTIN_PLUGINS}

    def _read_custom_recipes(self) -> FxRegistryFile:
        if not self.registry_path.is_file():
            return FxRegistryFile()
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return FxRegistryFile(**raw)
        except Exception:
            pass
        return FxRegistryFile()

    def _write_custom_recipes(self, data: FxRegistryFile) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(data.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, self.registry_path)

    def list_plugins(self) -> List[FxPluginSpec]:
        return list(BUILTIN_PLUGINS)

    def get_plugin(self, plugin_id: str) -> Optional[FxPluginSpec]:
        return self._plugins_by_id.get(_slugify(plugin_id))

    def list_recipes(self) -> List[FxRecipeSpec]:
        with self._lock:
            merged: Dict[str, FxRecipeSpec] = {r.id: r for r in BUILTIN_RECIPES}
            for r in self._read_custom_recipes().recipes:
                merged[r.id] = r
            return list(merged.values())

    def get_recipe(self, recipe_id: str) -> Optional[FxRecipeSpec]:
        key = _slugify(recipe_id)
        for r in self.list_recipes():
            if r.id == key:
                return r
        return None

    def export_catalog(self) -> Dict[str, Any]:
        plugins = self.list_plugins()
        recipes = self.list_recipes()
        return {
            "plugins": [p.model_dump(mode="json") for p in plugins],
            "recipes": [r.model_dump(mode="json") for r in recipes],
            "scope_syntax": [
                "full",
                "section:<section_id> (e.g. section:intro, section:pre_drop, section:breakdown, section:drop_1)",
                "range:<start_sec>-<end_sec> (e.g. range:48.0-56.0)",
            ],
        }

    def validate_scope(
        self,
        scope: str,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[bool, str]:
        sc = str(scope or "full").strip().lower()
        if sc == "full":
            return True, ""
        m_sec = _SCOPE_SECTION_RE.match(sc)
        if m_sec:
            sec_id = m_sec.group(1)
            if sections is not None:
                valid_ids = {s.id.lower() for s in sections}
                if valid_ids and sec_id not in valid_ids:
                    return False, f"Unknown section '{sec_id}'. Available: {sorted(valid_ids)}"
            return True, ""
        m_rng = _SCOPE_RANGE_RE.match(sc)
        if m_rng:
            s_sec = float(m_rng.group(1))
            e_sec = float(m_rng.group(2))
            if e_sec <= s_sec + 0.05:
                return False, f"Invalid range '{scope}': end_sec ({e_sec}) must exceed start_sec ({s_sec})."
            return True, ""
        return False, f"Invalid FX scope '{scope}'. Use 'full', 'section:<id>', or 'range:<start>-<end>'."

    def validate_and_normalize_params(
        self,
        plugin_id: str,
        raw_params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], List[str]]:
        spec = self.get_plugin(plugin_id)
        if spec is None:
            return {}, [f"Unknown FX plugin '{plugin_id}'."]

        provided = dict(raw_params or {})
        schema_by_name = {p.name: p for p in spec.params}
        errors: List[str] = []
        clean: Dict[str, Any] = {}

        for key in provided:
            if key not in schema_by_name:
                errors.append(f"Unknown parameter '{key}' for plugin '{spec.id}'.")

        for p in spec.params:
            val = provided.get(p.name, p.default)
            if p.param_type == "choice":
                s_val = str(val)
                if p.choices and s_val not in p.choices:
                    errors.append(f"Parameter '{p.name}'='{s_val}' must be one of {p.choices}.")
                else:
                    clean[p.name] = s_val
            elif p.param_type == "bool":
                clean[p.name] = bool(val)
            else:
                try:
                    num = int(val) if p.param_type == "int" else float(val)
                except (TypeError, ValueError):
                    errors.append(f"Parameter '{p.name}' must be numeric (got {val!r}).")
                    continue
                if not math.isfinite(num):
                    errors.append(f"Parameter '{p.name}' must be finite.")
                    continue
                if p.min_val is not None and num < p.min_val:
                    errors.append(f"Parameter '{p.name}' ({num}) is below min ({p.min_val}).")
                elif p.max_val is not None and num > p.max_val:
                    errors.append(f"Parameter '{p.name}' ({num}) exceeds max ({p.max_val}).")
                else:
                    clean[p.name] = num

        return clean, errors

    def _apply_atomic_dsp(
        self,
        stereo_nf: np.ndarray,
        sr: int,
        plugin_id: str,
        params: Dict[str, Any],
        bpm: float = 124.0,
    ) -> np.ndarray:
        audio = _to_samples_first(stereo_nf)
        n = len(audio)
        if n < 8:
            return audio

        if plugin_id == "highpass_filter":
            return _run_pedalboard(audio, sr, Pedalboard([HighpassFilter(cutoff_frequency_hz=float(params["cutoff_hz"]))]))

        if plugin_id == "lowpass_filter":
            return _run_pedalboard(audio, sr, Pedalboard([LowpassFilter(cutoff_frequency_hz=float(params["cutoff_hz"]))]))

        if plugin_id == "warm_eq":
            out = _biquad_shelf_or_peak(audio, sr, 110.0, float(params["low_db"]), q=0.75, mode="lowshelf")
            out = _biquad_shelf_or_peak(out, sr, 2800.0, float(params["mid_db"]), q=1.1, mode="peak")
            out = _biquad_shelf_or_peak(out, sr, 10000.0, float(params["high_db"]), q=0.75, mode="highshelf")
            return out

        if plugin_id == "vocal_glue_comp":
            board = Pedalboard(
                [
                    Compressor(
                        threshold_db=float(params["threshold_db"]),
                        ratio=float(params["ratio"]),
                        attack_ms=float(params["attack_ms"]),
                        release_ms=float(params["release_ms"]),
                    )
                ]
            )
            return _run_pedalboard(audio, sr, board)

        if plugin_id == "hall_reverb":
            wet = float(params["wet_level"])
            board = Pedalboard(
                [
                    Reverb(
                        room_size=float(params["room_size"]),
                        damping=float(params["damping"]),
                        wet_level=wet,
                        dry_level=max(0.25, 1.0 - wet * 0.45),
                        width=float(params["width"]),
                    )
                ]
            )
            return _run_pedalboard(audio, sr, board)

        if plugin_id == "bpm_delay_throw":
            beats = _BPM_DIVISIONS.get(str(params["division"]), 0.5)
            delay_sec = max(0.03, min(1.8, (60.0 / max(60.0, float(bpm))) * beats))
            board = Pedalboard(
                [
                    Delay(
                        delay_seconds=delay_sec,
                        feedback=float(params["feedback"]),
                        mix=float(params["mix"]),
                    )
                ]
            )
            return _run_pedalboard(audio, sr, board)

        if plugin_id == "tape_saturation":
            drive = float(params["drive_db"])
            mix = float(params["mix"])
            sat = _run_pedalboard(audio, sr, Pedalboard([Distortion(drive_db=drive)]))
            # Soft analog warmth ceiling so drive never spikes harshly
            sat = np.tanh(sat * 1.15).astype(np.float32) * 0.92
            return (audio * (1.0 - mix) + sat * mix).astype(np.float32)

        if plugin_id == "chorus_shimmer":
            board = Pedalboard(
                [
                    Chorus(
                        rate_hz=float(params["rate_hz"]),
                        depth=float(params["depth"]),
                        mix=float(params["mix"]),
                    )
                ]
            )
            return _run_pedalboard(audio, sr, board)

        if plugin_id == "phaser_swirl":
            board = Pedalboard(
                [
                    Phaser(
                        rate_hz=float(params["rate_hz"]),
                        depth=float(params["depth"]),
                        feedback=float(params["feedback"]),
                        mix=float(params["mix"]),
                    )
                ]
            )
            return _run_pedalboard(audio, sr, board)

        if plugin_id == "stereo_widener":
            width = float(params["width"])
            mid = 0.5 * (audio[:, 0] + audio[:, 1])
            side = 0.5 * (audio[:, 0] - audio[:, 1]) * width
            return np.stack([mid + side, mid - side], axis=1).astype(np.float32)

        if plugin_id == "pitch_shift":
            semi = float(params["semitones"])
            if abs(semi) < 0.05:
                return audio
            left = librosa.effects.pitch_shift(audio[:, 0], sr=sr, n_steps=semi)
            right = librosa.effects.pitch_shift(audio[:, 1], sr=sr, n_steps=semi)
            m = min(len(left), len(right))
            return np.stack([left[:m], right[:m]], axis=1).astype(np.float32)

        if plugin_id == "filter_sweep":
            start_hz = float(params["start_hz"])
            end_hz = float(params["end_hz"])
            # Render 6 smooth log-spaced filter slices blended with overlap-add ramps
            steps = 6
            freqs = np.geomspace(max(120.0, start_hz), max(120.0, end_hz), steps)
            out = np.zeros_like(audio, dtype=np.float32)
            chunk = max(32, n // steps)
            for idx, fc in enumerate(freqs):
                s_i = idx * chunk
                e_i = n if idx == steps - 1 else min(n, (idx + 1) * chunk)
                pad_s = max(0, s_i - 512)
                pad_e = min(n, e_i + 512)
                seg = _run_pedalboard(audio[pad_s:pad_e], sr, Pedalboard([LowpassFilter(cutoff_frequency_hz=float(fc))]))
                core = seg[s_i - pad_s : e_i - pad_s]
                out[s_i:e_i] = core
            return out

        if plugin_id == "beat_stutter":
            beats = _BPM_DIVISIONS.get(str(params["division"]), 0.5)
            mix = float(params["mix"])
            slice_len = max(256, min(n // 2, int(((60.0 / max(60.0, float(bpm))) * beats) * sr)))
            wet = np.empty_like(audio, dtype=np.float32)
            pos = 0
            while pos < n:
                end = min(n, pos + slice_len * 2)
                grain = audio[pos : min(n, pos + slice_len)]
                if len(grain) == 0:
                    break
                reps = int(math.ceil((end - pos) / len(grain)))
                tiled = np.tile(grain, (reps, 1))[: end - pos]
                wet[pos:end] = tiled
                pos = end
            return (audio * (1.0 - mix) + wet * mix).astype(np.float32)

        if plugin_id == "vinyl_lofi_texture":
            warm = _run_pedalboard(audio, sr, Pedalboard([LowpassFilter(cutoff_frequency_hz=float(params["warmth_hz"]))]))
            crackle = float(params["crackle_level"])
            if crackle > 0.0:
                rng = np.random.default_rng(42)
                noise = rng.normal(0.0, crackle * 0.25, size=warm.shape).astype(np.float32)
                pops = (rng.random(size=warm.shape) > 0.9992).astype(np.float32) * rng.uniform(-crackle, crackle, size=warm.shape).astype(np.float32)
                warm = (warm + noise + pops).astype(np.float32)
            return warm

        if plugin_id == "master_limiter":
            board = Pedalboard(
                [
                    Limiter(
                        threshold_db=float(params["threshold_db"]),
                        release_ms=float(params["release_ms"]),
                    )
                ]
            )
            return _run_pedalboard(audio, sr, board)

        raise ValueError(f"Unsupported FX plugin_id '{plugin_id}'.")

    def _resolve_scope_bounds(
        self,
        scope: str,
        total_samples: int,
        sr: int,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[int, int]:
        sc = str(scope or "full").strip().lower()
        if sc == "full":
            return 0, total_samples
        m_sec = _SCOPE_SECTION_RE.match(sc)
        if m_sec and sections:
            target = m_sec.group(1)
            for s in sections:
                if s.id.lower() == target:
                    s_i = max(0, min(total_samples, int(s.start_sec * sr)))
                    e_i = max(s_i, min(total_samples, int(s.end_sec * sr)))
                    return s_i, e_i
        m_rng = _SCOPE_RANGE_RE.match(sc)
        if m_rng:
            s_i = max(0, min(total_samples, int(float(m_rng.group(1)) * sr)))
            e_i = max(s_i, min(total_samples, int(float(m_rng.group(2)) * sr)))
            return s_i, e_i
        return 0, total_samples

    def apply_fx_chain(
        self,
        audio: np.ndarray,
        sr: int,
        fx_nodes: Sequence[FxNode],
        *,
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
        fade_sec: float = 0.12,
    ) -> np.ndarray:
        """Applies enabled FX nodes sequentially with smooth section/range crossfades."""
        out = _to_samples_first(audio).copy()
        total = len(out)
        if total < 8 or not fx_nodes:
            return out

        for node in fx_nodes:
            if not node.enabled:
                continue
            clean_params, errs = self.validate_and_normalize_params(node.plugin_id, node.params)
            if errs:
                raise ValueError(f"Unverified/invalid FX node '{node.id}': {'; '.join(errs)}")

            s_i, e_i = self._resolve_scope_bounds(node.scope, total, sr, sections=sections)
            if e_i - s_i < 16:
                continue

            if s_i == 0 and e_i == total:
                out = self._apply_atomic_dsp(out, sr, node.plugin_id, clean_params, bpm=bpm)
                continue

            seg_dry = out[s_i:e_i].copy()
            seg_wet = self._apply_atomic_dsp(seg_dry, sr, node.plugin_id, clean_params, bpm=bpm)
            m = min(len(seg_dry), len(seg_wet))
            seg_dry = seg_dry[:m]
            seg_wet = seg_wet[:m]

            # Smooth cosine wet/dry envelope at region boundaries so there are zero clicks
            fade_n = min(int(fade_sec * sr), m // 4)
            mask = np.ones((m, 1), dtype=np.float32)
            if fade_n > 2:
                ramp = (0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade_n, dtype=np.float32)))[:, None]
                mask[:fade_n] = ramp
                mask[-fade_n:] = ramp[::-1]

            out[s_i : s_i + m] = (seg_dry * (1.0 - mask) + seg_wet * mask).astype(np.float32)

        return out

    def verify_steps(
        self,
        steps: Sequence[Tuple[str, Dict[str, Any]]],
        *,
        scope: str = "full",
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[FxVerificationResult, List[Tuple[str, Dict[str, Any]]]]:
        """
        Mandatory pre-attach verification gate:
        1) Validates scope & every plugin parameter against strict schemas.
        2) Runs a real stereo DSP dry-run checking finite values, RMS integrity, DC offset, and peak safety.
        """
        errors: List[str] = []
        warnings: List[str] = []
        normalized_steps: List[Tuple[str, Dict[str, Any]]] = []

        scope_ok, scope_err = self.validate_scope(scope, sections=sections)
        if not scope_ok:
            errors.append(scope_err)

        if not steps:
            errors.append("At least one FX step is required.")

        for idx, (pid, raw_params) in enumerate(steps):
            clean_p, p_errs = self.validate_and_normalize_params(pid, raw_params)
            if p_errs:
                errors.extend(f"Step {idx + 1}: {e}" for e in p_errs)
            else:
                normalized_steps.append((_slugify(pid), clean_p))

        if errors:
            return (
                FxVerificationResult(
                    verified=False,
                    errors=errors,
                    warnings=warnings,
                    summary="Verification failed schema validation: " + "; ".join(errors),
                ),
                normalized_steps,
            )

        # Dry-run stereo DSP safety test
        sr = 44100
        dry = _make_verification_signal(sr=sr, duration_sec=0.6)
        try:
            test_nodes = [
                FxNode(
                    id=f"verify_{i}",
                    plugin_id=pid,
                    label=pid,
                    params=params,
                    scope="full",
                    enabled=True,
                    verified=False,
                )
                for i, (pid, params) in enumerate(normalized_steps)
            ]
            wet = self.apply_fx_chain(dry, sr, test_nodes, bpm=bpm)
        except Exception as exc:
            return (
                FxVerificationResult(
                    verified=False,
                    errors=[f"DSP dry-run crashed: {exc}"],
                    summary=f"DSP dry-run crashed: {exc}",
                ),
                normalized_steps,
            )

        if not np.all(np.isfinite(wet)):
            errors.append("DSP output contains NaN or Infinite samples.")
        if wet.ndim != 2 or wet.shape[1] != 2 or len(wet) < 100:
            errors.append(f"Unexpected stereo shape returned: {wet.shape}.")

        if errors:
            return (
                FxVerificationResult(
                    verified=False,
                    errors=errors,
                    summary="; ".join(errors),
                ),
                normalized_steps,
            )

        peak = float(np.max(np.abs(wet)))
        rms = float(np.sqrt(np.mean(np.square(wet))))
        dc = float(np.max(np.abs(np.mean(wet, axis=0))))

        peak_db = round(20.0 * math.log10(max(peak, 1e-7)), 2)
        rms_db = round(20.0 * math.log10(max(rms, 1e-7)), 2)

        if peak > 2.0:
            errors.append(f"Runaway gain detected ({peak_db} dBFS > +6.0 dBFS limit); reduce drive or EQ boost.")
        elif peak > 0.98:
            warnings.append(f"Hot dry-run peak ({peak_db} dBFS); master limiter will catch peaks during mixdown.")

        if rms < 1e-4:
            errors.append("Signal collapsed to near silence during DSP verification.")

        if dc > 0.08:
            errors.append(f"Excessive DC offset detected ({dc:.4f}).")

        verified = len(errors) == 0
        summary = (
            f"Verified OK (peak {peak_db} dBFS · RMS {rms_db} dBFS · DC {dc:.4f})"
            if verified
            else "Verification rejected: " + "; ".join(errors)
        )
        return (
            FxVerificationResult(
                verified=verified,
                peak_db=peak_db,
                rms_db=rms_db,
                dc_offset=round(dc, 5),
                errors=errors,
                warnings=warnings,
                summary=summary,
            ),
            normalized_steps,
        )

    def build_verified_nodes(
        self,
        *,
        plugin_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
        scope: str = "full",
        label: Optional[str] = None,
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[List[FxNode], FxVerificationResult]:
        """Builds & verifies 1 atomic FxNode or expands a verified FxRecipe into FxNodes."""
        if recipe_id:
            rec = self.get_recipe(recipe_id)
            if rec is None:
                res = FxVerificationResult(
                    verified=False,
                    errors=[f"Unknown FX recipe '{recipe_id}'."],
                    summary=f"Unknown FX recipe '{recipe_id}'.",
                )
                return [], res
            steps = [(st.plugin_id, dict(st.params)) for st in rec.steps]
            ver, norm_steps = self.verify_steps(steps, scope=scope, bpm=bpm, sections=sections)
            if not ver.verified:
                return [], ver
            nodes = [
                FxNode(
                    id=f"fx_{uuid.uuid4().hex[:8]}",
                    plugin_id=pid,
                    label=f"{label or rec.label} · {self.get_plugin(pid).label if self.get_plugin(pid) else pid}",
                    params=p,
                    scope=scope.strip().lower() or rec.default_scope,
                    enabled=True,
                    verified=True,
                    verification_notes=ver.summary,
                )
                for pid, p in norm_steps
            ]
            return nodes, ver

        if not plugin_id:
            res = FxVerificationResult(
                verified=False,
                errors=["Provide either 'plugin_id' or 'recipe_id'."],
                summary="Provide either 'plugin_id' or 'recipe_id'.",
            )
            return [], res

        ver, norm_steps = self.verify_steps(
            [(plugin_id, dict(params or {}))],
            scope=scope,
            bpm=bpm,
            sections=sections,
        )
        if not ver.verified:
            return [], ver

        pid, clean_p = norm_steps[0]
        pspec = self.get_plugin(pid)
        node = FxNode(
            id=f"fx_{uuid.uuid4().hex[:8]}",
            plugin_id=pid,
            label=label or (pspec.label if pspec else pid),
            params=clean_p,
            scope=scope.strip().lower() or "full",
            enabled=True,
            verified=True,
            verification_notes=ver.summary,
        )
        return [node], ver

    def upsert_verified_recipe(self, payload: Dict[str, Any]) -> Tuple[FxRecipeSpec, FxVerificationResult]:
        """Verifies a multi-step custom FX recipe via DSP dry-run and persists it to data/fx_registry.json."""
        rid = _slugify(payload.get("id") or payload.get("label") or "")
        if not rid:
            raise ValueError("Recipe id or label is required.")
        label = str(payload.get("label") or rid.replace("_", " ").title()).strip()
        raw_steps = payload.get("steps") or []
        if not isinstance(raw_steps, list) or not raw_steps:
            raise ValueError("Recipe requires at least 1 atomic plugin step.")

        parsed_steps: List[Tuple[str, Dict[str, Any]]] = []
        for item in raw_steps:
            if not isinstance(item, dict) or not item.get("plugin_id"):
                raise ValueError("Each recipe step must include 'plugin_id'.")
            parsed_steps.append((str(item["plugin_id"]), dict(item.get("params") or {})))

        default_scope = str(payload.get("default_scope") or "full").strip().lower()
        ver, norm_steps = self.verify_steps(parsed_steps, scope=default_scope)
        if not ver.verified:
            raise ValueError(ver.summary)

        raw_kw = payload.get("keywords") or []
        if isinstance(raw_kw, str):
            kws = [k.strip().lower() for k in raw_kw.split(",") if k.strip()]
        else:
            kws = [str(k).strip().lower() for k in raw_kw if str(k).strip()]
        if not kws:
            kws = [label.lower()]

        recipe = FxRecipeSpec(
            id=rid,
            label=label,
            description=str(payload.get("description") or f"Verified custom FX recipe: {label}").strip(),
            keywords=kws,
            default_scope=default_scope,
            steps=[FxRecipeStep(plugin_id=pid, params=p) for pid, p in norm_steps],
            verified=True,
            verification_notes=ver.summary,
            is_custom=True,
        )

        with self._lock:
            reg = self._read_custom_recipes()
            remaining = [r for r in reg.recipes if r.id != rid]
            remaining.append(recipe)
            reg.recipes = remaining
            self._write_custom_recipes(reg)

        return recipe, ver

    def match_director_fx_requests(
        self,
        instruction: str,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> List[Dict[str, Any]]:
        """Matches plain-language Director Bar instructions to verified recipes or atomic plugins."""
        low = str(instruction or "").lower()
        if not low.strip():
            return []

        # Detect target scope from instruction (range or named section or full)
        scope = "full"
        m_rng = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec)?\s*(?:to|\-)\s*(\d+(?:\.\d+)?)\s*(?:s|sec)?", low)
        if m_rng:
            a, b = float(m_rng.group(1)), float(m_rng.group(2))
            if b > a + 0.2:
                scope = f"range:{a}-{b}"
        elif sections:
            for s in sections:
                if s.id.replace("_", " ") in low or s.name.lower() in low:
                    scope = f"section:{s.id}"
                    break

        target = "master"
        if any(w in low for w in ("vocal", "voice", "singing", "lyrics")):
            target = "vocal"

        matches: List[Dict[str, Any]] = []
        # Check creative recipes first (more expressive compound intent)
        for rec in self.list_recipes():
            if rec.id.replace("_", " ") in low or any(kw in low for kw in rec.keywords if len(kw) >= 4):
                matches.append(
                    {
                        "kind": "recipe",
                        "recipe_id": rec.id,
                        "scope": scope if scope != "full" else rec.default_scope,
                        "target": target,
                    }
                )
                if len(matches) >= 2:
                    return matches

        # Fall back to matching atomic plugins
        if not matches:
            for plug in self.list_plugins():
                if plug.id.replace("_", " ") in low or any(kw in low for kw in plug.keywords if len(kw) >= 4):
                    matches.append(
                        {
                            "kind": "plugin",
                            "plugin_id": plug.id,
                            "scope": scope,
                            "target": target,
                        }
                    )
                    if len(matches) >= 2:
                        break

        return matches


_DEFAULT_FX_ENGINE = FxEngineService()


def get_default_fx_engine() -> FxEngineService:
    return _DEFAULT_FX_ENGINE


def set_default_fx_registry_path(path: Path) -> FxEngineService:
    global _DEFAULT_FX_ENGINE
    _DEFAULT_FX_ENGINE = FxEngineService(registry_path=path)
    return _DEFAULT_FX_ENGINE
