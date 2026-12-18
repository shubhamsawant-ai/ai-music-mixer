from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from studio.helpers.pipeline_adapter_helpers import resolve_acestep_lang
from studio.models.agent_state import MusicState, TrackSpec
from studio.orchestrator.style_normalizer import normalize_style
from studio.orchestrator.workflow_nodes import default_finalize_release
from studio.services.thumbnail_service import generate_youtube_thumbnail
from studio.utils.track_versions import (
    discover_versions,
    find_version_artifacts,
    resolve_cover_file,
    strip_version_suffix,
    version_folder_name,
)


class StudioAdapter:
    """
    Connects MusicOrchestrator to the existing ai-music-mixer MVC CLI pipeline.
    Runs heavy ACE-Step / Demucs / FFmpeg jobs in isolated subprocesses so the
    Cockpit FastAPI process stays lightweight on a 16 GB MacBook Air.
    """

    def __init__(
        self,
        project_root: Path = Path("."),
        python_bin: Optional[str] = None,
        output_dir: Optional[Path] = None,
    ) -> None:
        self.project_root = Path(project_root).resolve()
        self.python_bin = python_bin or sys.executable
        self.output_dir = Path(output_dir) if output_dir else self.project_root / "output"

    def _run_cmd(self, cmd: List[str], env_overrides: Optional[Dict[str, str]] = None) -> str:
        import os

        env = os.environ.copy()
        if env_overrides:
            env.update(env_overrides)
        proc = subprocess.run(
            cmd,
            cwd=str(self.project_root),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-1200:]
            raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{tail}")
        return proc.stdout

    def _resolve_cover_path(self, cover_path: Optional[str]) -> Optional[str]:
        _, resolved = resolve_cover_file(cover_path, project_root=self.project_root)
        return str(resolved) if resolved else None

    def build_audio_command(self, spec: TrackSpec, lyrics_path: Optional[Path] = None) -> List[str]:
        """Builds main.py create or remix command targeting output/<base_slug>/v<version>/."""
        main_py = str(self.project_root / "main.py")
        safe_style, extra_style_notes = normalize_style(spec.style, mode=spec.mode)
        effective_prompt = spec.prompt.strip()
        if extra_style_notes and extra_style_notes.lower() not in effective_prompt.lower():
            effective_prompt = f"{effective_prompt}, {extra_style_notes}".strip(" ,")

        base_slug = strip_version_suffix(spec.slug)
        version_num = max(1, int(getattr(spec, "version", 1) or 1))
        version_name = version_folder_name(base_slug, version_num)
        base_out_dir = self.output_dir / base_slug
        base_out_dir.mkdir(parents=True, exist_ok=True)

        if spec.mode == "remix":
            if not spec.input_audio_path:
                raise ValueError("Remix mode requires spec.input_audio_path.")
            cmd = [
                self.python_bin,
                main_py,
                "remix",
                "--input",
                spec.input_audio_path,
                "--style",
                safe_style,
                "--lang",
                resolve_acestep_lang(spec.lang),
                "--title",
                spec.title,
                "--artist",
                spec.artist,
                "--album",
                spec.album,
                "--output-dir",
                str(base_out_dir),
                "--name",
                version_name,
            ]
        else:
            cmd = [
                self.python_bin,
                main_py,
                "create",
                "--style",
                safe_style,
                "--bpm",
                str(spec.bpm),
                "--key",
                spec.key,
                "--duration",
                str(spec.duration),
                "--steps",
                str(spec.steps),
                "--target-lufs",
                str(spec.target_lufs),
                "--bitrate",
                spec.bitrate,
                "--title",
                spec.title,
                "--artist",
                spec.artist,
                "--album",
                spec.album,
                "--output-dir",
                str(base_out_dir),
                "--name",
                version_name,
            ]
            if effective_prompt:
                cmd.extend(["--prompt", effective_prompt])
            if spec.lyrics_text.strip() and lyrics_path and lyrics_path.is_file():
                cmd.extend(["--lyrics-file", str(lyrics_path), "--lang", resolve_acestep_lang(spec.lang)])
                cmd.extend(["--voice-type", spec.voice_type])
                if spec.voice.strip():
                    cmd.extend(["--voice", spec.voice.strip()])
            elif spec.voice.strip():
                cmd.extend(["--voice", spec.voice.strip()])

        resolved_cover = self._resolve_cover_path(spec.cover_path)
        if resolved_cover:
            cmd.extend(["--cover", resolved_cover])

        return cmd

    def render_audio(self, spec: TrackSpec, lyrics_path: Path) -> Dict[str, Any]:
        """Renders raw + mastered audio into output/<base_slug>/v<N>/ and returns artifact paths."""
        resolved_lyrics = lyrics_path if lyrics_path.is_file() else None
        base_slug = strip_version_suffix(spec.slug)
        version_num = max(1, int(getattr(spec, "version", 1) or 1))
        version_name = version_folder_name(base_slug, version_num)
        version_dir = self.output_dir / base_slug / version_name

        cmd = self.build_audio_command(spec, lyrics_path=resolved_lyrics)
        env_overrides = {"PYTORCH_ENABLE_MPS_FALLBACK": "1"} if spec.mode == "remix" else None
        stdout = self._run_cmd(cmd, env_overrides=env_overrides)

        arts = find_version_artifacts(version_dir, output_dir=self.output_dir)
        # Fallback if a remix CLI ignored --output-dir and wrote to output/v<N>
        if not arts["master_wav"] and (self.output_dir / version_name).is_dir():
            alt = find_version_artifacts(self.output_dir / version_name, output_dir=self.output_dir)
            if alt["master_wav"]:
                arts = alt

        return {
            **arts,
            "base_slug": base_slug,
            "version": version_num,
            "version_label": f"v{version_num}",
            "cli_stdout_tail": stdout.strip()[-800:],
        }

    def render_video(
        self,
        slug: str,
        mode: str = "psy_vortex",
        vertical: bool = False,
        fps: int = 30,
        cover_path: Optional[str] = None,
        duration: Optional[int] = None,
        version: Optional[int] = None,
        master_wav: Optional[str] = None,
        output_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Renders visualizer MP4 from an existing versioned or legacy mastered WAV."""
        base_slug = strip_version_suffix(slug)
        candidate_dirs: List[Path] = []
        if master_wav:
            resolved_master_wav = Path(master_wav).expanduser().resolve()
            if not resolved_master_wav.is_file():
                raise FileNotFoundError(f"Selected master WAV not found: '{resolved_master_wav}'.")
            master_wav_path = resolved_master_wav
            track_dir = Path(output_dir).expanduser().resolve() if output_dir else resolved_master_wav.parent
        else:
            if version is not None:
                candidate_dirs.append(
                    self.output_dir / base_slug / version_folder_name(base_slug, int(version))
                )
                candidate_dirs.append(self.output_dir / base_slug / f"v{int(version)}")
                candidate_dirs.append(self.output_dir / f"{base_slug}_v{int(version)}")
                matching_version = next(
                    (item for item in discover_versions(self.output_dir, base_slug)
                     if int(item.get("version") or 0) == int(version)),
                    None,
                )
                if matching_version:
                    candidate_dirs.append(Path(matching_version["track_dir"]))
                if int(version) == 1:
                    candidate_dirs.append(self.output_dir / base_slug)
            else:
                if "/" in str(slug):
                    candidate_dirs.append(self.output_dir / str(slug))
                discovered = discover_versions(self.output_dir, base_slug)
                if discovered:
                    candidate_dirs.append(Path(discovered[-1]["track_dir"]))
                candidate_dirs.extend((self.output_dir / slug, self.output_dir / base_slug))

            track_dir = None
            master_wav_path = None
            for candidate_dir in dict.fromkeys(candidate_dirs):
                arts = find_version_artifacts(candidate_dir)
                candidate_master = Path(arts["master_wav"]) if arts["master_wav"] else None
                if candidate_master and candidate_master.is_file():
                    track_dir = candidate_dir
                    master_wav_path = candidate_master
                    break

            if not master_wav_path or not track_dir:
                version_note = f" v{version}" if version is not None else ""
                raise FileNotFoundError(
                    f"Master WAV not found for '{base_slug}'{version_note}; "
                    "checked only the requested version directories."
                )

        if master_wav_path is None or track_dir is None:
            raise FileNotFoundError(f"Unable to resolve the selected audio/version for '{base_slug}'.")

        cmd = [
            self.python_bin,
            str(self.project_root / "main.py"),
            "video",
            "--audio",
            str(master_wav_path),
            "--out",
            str(track_dir / f"{master_wav_path.stem}_{mode}{'_vertical' if vertical else ''}.mp4"),
            "--output-dir",
            str(self.output_dir),
            "--mode",
            mode,
            "--fps",
            str(fps),
        ]
        if vertical:
            cmd.append("--vertical")

        resolved_cover = self._resolve_cover_path(cover_path) or self._resolve_cover_path(f"{base_slug}.png")
        if not resolved_cover:
            generated_cover = generate_youtube_thumbnail(
                cover_dir=track_dir,
                filename=f"{base_slug}_video_cover.jpg",
                title=base_slug.replace("_", " "),
                subtitle="OFFICIAL MUSIC VIDEO",
                accent_tag=mode.replace("_", " "),
            )
            resolved_cover = str(track_dir / generated_cover["filename"])
        cmd.extend(["--cover", resolved_cover])

        if duration is not None:
            cmd.extend(["--duration", str(int(duration))])
        stdout = self._run_cmd(cmd)
        mp4_candidates = sorted(track_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        return {
            "slug": base_slug,
            "version": version,
            "mode": mode,
            "vertical": vertical,
            "fps": fps,
            "cover_path": resolved_cover,
            "master_wav": str(master_wav_path),
            "video_mp4": str(mp4_candidates[0]) if mp4_candidates else "",
            "cli_stdout_tail": stdout.strip()[-600:],
        }

    def finalize_release(
        self,
        spec: TrackSpec,
        artifacts: Dict[str, Any],
        state: MusicState,
    ) -> Dict[str, Any]:
        """Renders visualizer video for the active version if master_wav exists, then writes track.json."""
        updated_artifacts = dict(artifacts)
        master_wav = updated_artifacts.get("master_wav")
        version_num = int(updated_artifacts.get("version") or getattr(spec, "version", 1) or 1)
        if master_wav and Path(master_wav).exists():
            try:
                vid = self.render_video(
                    slug=strip_version_suffix(spec.slug),
                    mode=spec.video_mode,
                    vertical=spec.vertical,
                    fps=spec.fps,
                    cover_path=spec.cover_path,
                    version=version_num,
                )
                if vid.get("video_mp4"):
                    updated_artifacts["video_mp4"] = vid["video_mp4"]
            except Exception as exc:
                updated_artifacts["video_error"] = str(exc)

        return default_finalize_release(spec, updated_artifacts, state, output_dir=self.output_dir)
