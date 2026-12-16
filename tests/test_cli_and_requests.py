from __future__ import annotations

from pathlib import Path

from studio.config.settings import VALID_VIDEO_MODES
from studio.models.requests import CreateTrackRequest, RemixTrackRequest, VideoRenderRequest
from studio.views.cli import build_parser


def test_cli_create_new_preset_and_cleanup_toggle() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "create",
            "--style",
            "brazilian_phonk_slowed",
            "--duration",
            "150",
            "--comment",
            "MFX Custom Tag",
            "--video",
            "--video-mode",
            "void_tunnel",
            "--cover",
            "cover_image/test.png",
        ]
    )
    req = CreateTrackRequest.from_args(args)
    assert req.style == "brazilian_phonk_slowed"
    assert req.clean_ai_artifacts is True
    assert req.metadata.comment == "MFX Custom Tag"
    assert req.video.mode == "void_tunnel"

    args_off = parser.parse_args(["create", "--style", "cyber_ronin", "--no-clean-ai"])
    assert CreateTrackRequest.from_args(args_off).clean_ai_artifacts is False


def test_cli_remix_new_preset_and_cleanup_toggle() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "remix",
            "--input",
            "input/song.mp3",
            "--style",
            "hardstyle_gym",
            "--comment",
            "MFX Remix Tag",
            "--video-mode",
            "psy_vortex",
        ]
    )
    req = RemixTrackRequest.from_args(args)
    assert req.style == "hardstyle_gym"
    assert req.input_path == Path("input/song.mp3")
    assert req.clean_ai_artifacts is True
    assert req.metadata.comment == "MFX Remix Tag"

    args_off = parser.parse_args(
        ["remix", "--input", "input/song.mp3", "--style", "hardstyle_gym", "--no-clean-ai"]
    )
    assert RemixTrackRequest.from_args(args_off).clean_ai_artifacts is False


def test_cli_video_clean_audio_and_modes() -> None:
    parser = build_parser()
    for mode in VALID_VIDEO_MODES:
        args = parser.parse_args(
            [
                "video",
                "--audio",
                "output/a.wav",
                "--cover",
                "cover_image/c.png",
                "--mode",
                mode,
                "--clean-audio",
                "--force-clean-audio",
            ]
        )
        req = VideoRenderRequest.from_args(args)
        assert req.mode == mode
        assert req.clean_audio is True
        assert req.force_clean_audio is True
