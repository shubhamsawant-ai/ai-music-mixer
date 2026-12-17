"""Rebuild run details from track folders on disk."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger("MFX.cockpit")


def build_disk_run_loader(*, resolved_output):
    """Rebuild run details from track folders on disk."""

    def load_disk_run(thread_id: str) -> Optional[Dict[str, Any]]:
        slug = thread_id[5:] if thread_id.startswith("disk_") else thread_id
        if not slug or "/" in slug or "\\" in slug:
            return None
        track_dir = (resolved_output / slug).resolve()
        if not track_dir.is_relative_to(resolved_output) or not track_dir.is_dir():
            return None

        track_json = track_dir / "track.json"
        if not track_json.is_file():
            nested = sorted(
                track_dir.glob("*/track.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if nested:
                track_json = nested[0]

        data: Dict[str, Any] = {}
        if track_json.is_file():
            try:
                data = json.loads(track_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
        elif (track_dir / "session.json").is_file():
            try:
                sdata = json.loads((track_dir / "session.json").read_text(encoding="utf-8"))
                sspec = sdata.get("spec") if isinstance(sdata, dict) else {}
                if isinstance(sspec, dict):
                    data = {
                        "title": sspec.get("title") or slug.replace("_", " ").title(),
                        "spec": {
                            "slug": slug,
                            "title": sspec.get("title") or slug.replace("_", " ").title(),
                            "mode": "remix" if sspec.get("workflow_intent") == "remix" else "create",
                            "style": sspec.get("style") or "shamanic_psy_mantra",
                            "bpm": int(round(float(sspec.get("master_bpm") or 148))),
                            "duration": int(sspec.get("target_duration_sec") or 180),
                            "key": sspec.get("master_key") or "Eb minor",
                            "target_lufs": float(sspec.get("target_lufs") or -10.0),
                            "lang": sspec.get("language") or "en",
                            "voice_type": "male"
                            if sspec.get("voice_type") == "instrumental"
                            else (sspec.get("voice_type") or "female"),
                            "voice_description": sspec.get("voice_description") or "",
                            "prompt": sspec.get("music_prompt") or "",
                            "lyrics_text": sspec.get("lyrics_text") or "",
                            "video_mode": sspec.get("video_mode") or "psy_vortex",
                        },
                        "artifacts": dict(sdata.get("artifacts") or {}),
                        "status": sdata.get("gate_stage") or "approved",
                    }
            except (OSError, json.JSONDecodeError):
                data = {}
        else:
            has_media = (
                any(track_dir.rglob("*.wav"))
                or any(track_dir.rglob("*.mp3"))
                or any(track_dir.rglob("*.mp4"))
            )
            if not has_media:
                return None

        spec = dict(data.get("spec") or {})
        spec.setdefault("slug", slug)
        spec.setdefault("title", data.get("title") or slug.replace("_", " ").title())
        spec.setdefault("mode", data.get("mode") or "create")
        spec.setdefault("style", data.get("style") or "shamanic_psy_mantra")
        spec.setdefault("bpm", data.get("bpm") or 148)
        spec.setdefault("key", data.get("key") or "Eb minor")
        for key in (
            "lang",
            "voice_type",
            "voice",
            "prompt",
            "lyrics_text",
            "video_mode",
            "target_lufs",
        ):
            if key in data and key not in spec:
                spec[key] = data[key]

        artifacts = dict(data.get("artifacts") or {})
        master_wav = track_dir / f"{slug}_master.wav"
        raw_wav = track_dir / f"{slug}_raw.wav"
        mp3_file = track_dir / f"{slug}.mp3"
        mp4_files = sorted(track_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)

        if not artifacts.get("master_wav") and master_wav.is_file():
            artifacts["master_wav"] = str(master_wav)
        if not artifacts.get("raw_wav") and raw_wav.is_file():
            artifacts["raw_wav"] = str(raw_wav)
        if not artifacts.get("mp3") and mp3_file.is_file():
            artifacts["mp3"] = str(mp3_file)
        if not artifacts.get("video_mp4") and mp4_files:
            artifacts["video_mp4"] = str(mp4_files[0])
        artifacts.setdefault("track_json", str(track_json))

        return {
            "thread_id": thread_id,
            "parent_thread_id": data.get("parent_thread_id"),
            "user_intent": data.get("user_intent") or spec["title"],
            "mode": spec["mode"],
            "trend_brief": data.get("trend_brief") or {},
            "spec": spec,
            "pre_verdict": data.get("pre_verdict") or {},
            "audio_metrics": data.get("audio_metrics") or {},
            "post_verdict": data.get("post_verdict") or {},
            "post_suggestions": data.get("post_suggestions") or [],
            "spec_retries": data.get("spec_retries", 0),
            "audio_retries": data.get("audio_retries", 0),
            "artifacts": artifacts,
            "seo_report": data.get("seo_report") or {},
            "events": data.get("events") or [],
            "status": data.get("status", "completed"),
        }

    return load_disk_run
