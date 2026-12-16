from __future__ import annotations

from studio.config.presets import CREATE_PRESETS, REMIX_PRESETS, VOICE_PRESETS


def test_create_presets_schema() -> None:
    required = {"bpm", "key", "target_lufs", "genre", "default_voice", "de_hiss_cutoff", "prompt", "structure"}
    assert len(CREATE_PRESETS) >= 19
    for name, cfg in CREATE_PRESETS.items():
        missing = required - set(cfg.keys())
        assert not missing, f"CREATE_PRESETS[{name!r}] missing keys: {missing}"
        assert 60 <= int(cfg["bpm"]) <= 220, f"Invalid BPM in {name}"
        assert -20.0 <= float(cfg["target_lufs"]) <= -5.0, f"Invalid LUFS in {name}"
        assert 10000.0 <= float(cfg["de_hiss_cutoff"]) <= 18000.0, f"Invalid de_hiss_cutoff in {name}"
        assert cfg["prompt"].strip(), f"Empty prompt in {name}"
        assert "[" in cfg["structure"], f"Missing [Section] cues in {name} structure"


def test_remix_presets_schema() -> None:
    required = {
        "instruments",
        "step2_prompt",
        "step3_prompt",
        "cover_strength",
        "genre",
        "target_lufs",
        "de_hiss_cutoff",
    }
    assert len(REMIX_PRESETS) >= 20
    for name, cfg in REMIX_PRESETS.items():
        missing = required - set(cfg.keys())
        assert not missing, f"REMIX_PRESETS[{name!r}] missing keys: {missing}"
        assert 0.2 <= float(cfg["cover_strength"]) <= 0.95, f"Invalid cover_strength in {name}"
        assert 10000.0 <= float(cfg["de_hiss_cutoff"]) <= 18000.0, f"Invalid de_hiss_cutoff in {name}"
        assert cfg["instruments"].strip(), f"Empty instruments in {name}"
        assert cfg["step2_prompt"].strip(), f"Empty step2_prompt in {name}"
        assert cfg["step3_prompt"].strip(), f"Empty step3_prompt in {name}"


def test_voice_presets_schema() -> None:
    for name in ("male", "female", "duet"):
        assert name in VOICE_PRESETS
        assert "default" in VOICE_PRESETS[name]
        assert "hi" in VOICE_PRESETS[name]
