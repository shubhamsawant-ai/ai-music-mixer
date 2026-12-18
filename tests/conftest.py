from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np
import pytest

# Ensure the project package is importable when pytest is run from elsewhere.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from studio.config.studio_config import MixerConfig, StudioWorkspaceConfig
from studio.services.fx_engine import FxEngineService
from studio.services.language_style_registry import MusicRegistryService
from studio.services.session_gate_service import StudioGateService


def create_test_wav(
    path: Path,
    *,
    duration_sec: float = 3.0,
    sr: int = 22050,
    freq_hz: float = 220.0,
    amplitude: float = 0.25,
) -> Path:
    """Create a deterministic stereo PCM WAV file inside a test directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    num_samples = max(1, int(sr * duration_sec))
    timeline = np.linspace(0.0, duration_sec, num_samples, endpoint=False, dtype=np.float32)
    mono_wave = (amplitude * np.sin(2.0 * np.pi * freq_hz * timeline)).astype(np.float32)
    pcm_samples = np.clip(mono_wave * 32767.0, -32768, 32767).astype(np.int16)
    stereo_frames = np.stack([pcm_samples, pcm_samples], axis=1)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(2)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sr)
        wav_file.writeframes(stereo_frames.tobytes())
    return path


@pytest.fixture()
def studio_config(tmp_path: Path) -> StudioWorkspaceConfig:
    """Provide isolated workspace directories for each test run."""
    return StudioWorkspaceConfig(
        vocal_root=tmp_path / "vocal",
        output_dir=tmp_path / "output",
        cover_dir=tmp_path / "cover_image",
        server_port=8765,
    )


@pytest.fixture()
def mixer_config() -> MixerConfig:
    """Provide default DSP mixer configuration."""
    return MixerConfig()


@pytest.fixture()
def music_registry(tmp_path: Path) -> MusicRegistryService:
    """Provide an isolated music registry backed by a temporary JSON file."""
    return MusicRegistryService(registry_path=tmp_path / "music_registry.json")


@pytest.fixture()
def fx_engine(tmp_path: Path) -> FxEngineService:
    """Provide an isolated FX engine backed by a temporary recipe registry."""
    return FxEngineService(registry_path=tmp_path / "fx_registry.json")


@pytest.fixture()
def gate_service(
    studio_config: StudioWorkspaceConfig,
    music_registry: MusicRegistryService,
    fx_engine: FxEngineService,
) -> StudioGateService:
    """Provide a wired StudioGateService instance for session tests."""
    return StudioGateService(
        output_dir=studio_config.output_dir,
        vocal_root=studio_config.vocal_root,
        cover_dir=studio_config.cover_dir,
        registry=music_registry,
        fx_engine=fx_engine,
    )
