from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

DEFAULT_ACESTEP_URL = "http://127.0.0.1:8001"
DEFAULT_OLLAMA_MODEL = "llama3.1:8b"

DEFAULT_OUTPUT_DIR = Path("output")
DEFAULT_VOCAL_ROOT = Path("vocal")
DEFAULT_RAW_CREATED_DIR = Path("output/raw_created")  # Kept for backward compatibility

DEFAULT_SAMPLE_RATE = 44100
DEFAULT_BITRATE = "320k"
DEFAULT_FPS = 30
DEFAULT_YEAR = "2026"
DEFAULT_COMMENT = "MFX — Beat built for momentum"
DEFAULT_DEHISS_CUTOFF_HZ = 13500.0

VIDEO_SIZE_LANDSCAPE = (1920, 1080)
VIDEO_SIZE_VERTICAL = (1080, 1920)

VALID_VIDEO_MODES = (
    "radial",
    "cinematic",
    "psy_vortex",
    "neon_wave",
    "void_tunnel",
    "bass_quake",
    "eclipse_halo",
    "cyber_grid",
    "solar_pulse",
    "mandalas_bloom",
    "sonic_monolith",
)
