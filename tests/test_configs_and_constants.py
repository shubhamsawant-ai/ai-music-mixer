from __future__ import annotations

from pathlib import Path

from studio.config import presets as config_presets
from studio.config import settings as config_settings
from studio.configs.studio_config import MixerConfig, StudioWorkspaceConfig
from studio.constants.studio_constants import (
    AGGRESSIVE_CUES,
    AUDIO_EXTENSIONS,
    DEFAULT_SAMPLE_RATE,
    LANGUAGE_ALIASES,
    NOTE_TO_PITCH_CLASS,
)


def test_workspace_and_mixer_configs() -> None:
    ws = StudioWorkspaceConfig()
    assert ws.server_port == 8765
    assert isinstance(ws.vocal_root, Path)
    assert isinstance(ws.output_dir, Path)

    mx = MixerConfig()
    assert mx.sample_rate == 44100
    assert mx.limiter_threshold_db == -1.0


def test_constants_and_legacy_settings() -> None:
    assert DEFAULT_SAMPLE_RATE == 44100
    assert ".wav" in AUDIO_EXTENSIONS and ".mp3" in AUDIO_EXTENSIONS
    assert "aggressive" in AGGRESSIVE_CUES
    assert LANGUAGE_ALIASES["sankirt"][0] == "sa"
    assert NOTE_TO_PITCH_CLASS["C"] == 0
    assert len(config_settings.VALID_VIDEO_MODES) > 0
    assert len(config_presets.CREATE_PRESETS) > 0
    assert len(config_presets.REMIX_PRESETS) > 0
