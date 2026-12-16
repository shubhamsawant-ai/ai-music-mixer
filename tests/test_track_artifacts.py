from __future__ import annotations

import json
import tempfile
from pathlib import Path

from studio.models.track import TrackArtifacts


def test_for_track_routes_all_files_into_output_name_dir() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_root = Path(tmp) / "output"
        art = TrackArtifacts.for_track(out_root, "cyber_ronin_master")

        assert art.track_dir == out_root / "cyber_ronin"
        assert art.track_dir.is_dir()
        assert art.raw_wav == out_root / "cyber_ronin" / "cyber_ronin_raw.wav"
        assert art.wav == out_root / "cyber_ronin" / "cyber_ronin_master.wav"
        assert art.mp3 == out_root / "cyber_ronin" / "cyber_ronin_master.mp3"
        assert art.video_path("void_tunnel") == out_root / "cyber_ronin" / "cyber_ronin_void_tunnel.mp4"
        assert (
            art.video_path("psy_vortex", vertical=True)
            == out_root / "cyber_ronin" / "cyber_ronin_psy_vortex_vertical.mp4"
        )

        art.video = art.video_path("void_tunnel")
        manifest_path = art.write_manifest({"workflow": "create", "style": "cyber_ronin"})
        assert manifest_path == out_root / "cyber_ronin" / "track.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert data["ai_generated"] is True
        assert data["style"] == "cyber_ronin"
        assert data["artifacts"]["video"].endswith("cyber_ronin_void_tunnel.mp4")


def test_resolve_track_dir_handles_nested_and_flat_audio() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_root = Path(tmp) / "output"
        out_root.mkdir()

        # Already nested inside output/<name>/
        nested_audio = out_root / "my_track" / "my_track_master.wav"
        nested_audio.parent.mkdir(parents=True)
        nested_audio.write_bytes(b"RIFF")
        assert TrackArtifacts.resolve_track_dir(out_root, nested_audio, create_dir=False) == nested_audio.parent

        # Flat legacy file directly inside output/
        flat_audio = out_root / "legacy_song_master.wav"
        flat_audio.write_bytes(b"RIFF")
        assert TrackArtifacts.resolve_track_dir(out_root, flat_audio, create_dir=False) == out_root / "legacy_song"
