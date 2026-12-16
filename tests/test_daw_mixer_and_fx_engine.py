from __future__ import annotations

import numpy as np

from studio.models.session import DawBus, SessionLayer
from studio.services.daw_mixer_engine import DawMixerEngine, process_channel_strip
from studio.services.fx_engine import FxEngineService


def test_fx_engine_verification_and_chain(fx_engine: FxEngineService) -> None:
    assert len(fx_engine.list_plugins()) > 0
    assert len(fx_engine.list_recipes()) > 0

    nodes, ver = fx_engine.build_verified_nodes(
        plugin_id="highpass_filter",
        params={"cutoff_hz": 110.0},
        scope="full",
        bpm=128.0,
    )
    assert ver.verified is True
    assert len(nodes) == 1

    sr = 22050
    t = np.linspace(0.0, 0.5, sr // 2, endpoint=False, dtype=np.float32)
    stereo = np.stack([0.2 * np.sin(2 * np.pi * 300 * t), 0.2 * np.sin(2 * np.pi * 300 * t)], axis=1)
    processed = fx_engine.apply_fx_chain(stereo, sr, nodes, bpm=128.0)
    assert processed.shape == stereo.shape
    assert np.all(np.isfinite(processed))


def test_daw_mixer_channel_and_buses(fx_engine: FxEngineService) -> None:
    sr = 22050
    t = np.linspace(0.0, 0.5, sr // 2, endpoint=False, dtype=np.float32)
    voc = np.stack([0.2 * np.sin(2 * np.pi * 440 * t), 0.2 * np.sin(2 * np.pi * 440 * t)], axis=1)
    bed = np.stack([0.25 * np.sin(2 * np.pi * 110 * t), 0.25 * np.sin(2 * np.pi * 110 * t)], axis=1)

    l1 = SessionLayer(id="v1", label="Lead Vocal", kind="vocal_stem", gain_db=1.0, pan=-0.2)
    l2 = SessionLayer(id="b1", label="Beat Bed", kind="ai_bed", gain_db=-1.0, pan=0.2)

    strip = process_channel_strip(voc, sr, l1, bpm=128.0, fx_engine=fx_engine)
    assert strip.shape == voc.shape and np.all(np.isfinite(strip))

    mixer = DawMixerEngine(fx_engine=fx_engine)
    buses = mixer.ensure_buses([DawBus(id="bus_lead_vocal", label="Lead Vocal Bus", kind="group")])
    res = mixer.mix_session(
        layer_buffers={"v1": voc, "b1": bed},
        sr=sr,
        layers=[l1, l2],
        buses=buses,
        target_lufs=-10.0,
        bpm=128.0,
    )
    assert res["master"].shape == voc.shape
    assert np.all(np.isfinite(res["master"]))
    assert float(np.max(np.abs(res["master"]))) <= 1.0
