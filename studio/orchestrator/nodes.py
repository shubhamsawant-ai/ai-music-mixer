from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from langgraph.types import interrupt

from studio.models.agent_state import JudgeVerdict, MusicState, TrackSpec, TrendBrief
from studio.orchestrator.assist import (
    LLMNotConfiguredError,
    _extract_json,
    _normalize_spec_data,
    build_post_render_suggestions,
)
from studio.orchestrator.evaluators import (
    FORBIDDEN_NEGATIVE_PHRASES,
    LLMJudgeFn,
    evaluate_post_render,
    evaluate_pre_render,
)
from studio.orchestrator.llm_client import RuntimeLLMRouter
from studio.orchestrator.style_utils import get_valid_styles, normalize_style
from studio.orchestrator.version_utils import (
    discover_versions,
    merge_versions_list,
    next_version_number,
    normalize_cover_filename,
    strip_version_suffix,
    to_output_media_url,
    version_folder_name,
)
from studio.services.trend_service import TrendResearchService

RenderAudioFn = Callable[[TrackSpec, Path], Dict[str, Any]]
FinalizeReleaseFn = Callable[[TrackSpec, Dict[str, Any], MusicState], Dict[str, Any]]


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug[:48] or "mfx_track"


def _clean_spec_style(
    spec_dict: Dict[str, Any],
    valid_styles: Optional[Tuple[str, ...]] = None,
) -> Dict[str, Any]:
    """Splits any EQ/mix notes out of style into prompt and enforces a valid CLI preset."""
    mode = str(spec_dict.get("mode") or "create")
    choices = valid_styles or get_valid_styles(mode=mode)
    clean_style, extra_notes = normalize_style(
        spec_dict.get("style"),
        valid_styles=choices,
        mode=mode,
    )
    spec_dict["style"] = clean_style
    if extra_notes:
        prompt = str(spec_dict.get("prompt") or "").strip()
        if extra_notes.lower() not in prompt.lower():
            spec_dict["prompt"] = f"{prompt}, {extra_notes}".strip(" ,")
    return spec_dict


def _sanitize_spec_dict(spec_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic self-heal pass for common prompt/lyrics anti-patterns."""
    prompt = str(spec_dict.get("prompt", ""))
    voice = str(spec_dict.get("voice", ""))
    bpm = int(spec_dict.get("bpm", 148))

    for bad in FORBIDDEN_NEGATIVE_PHRASES:
        prompt = re.sub(re.escape(bad), "", prompt, flags=re.IGNORECASE)
        voice = re.sub(re.escape(bad), "", voice, flags=re.IGNORECASE)

    if voice.strip() and voice.strip().lower() in prompt.lower():
        prompt = re.sub(re.escape(voice.strip()), "", prompt, flags=re.IGNORECASE)

    prompt = re.sub(r"\b\d{2,3}\s*bpm\b", f"{bpm} BPM", prompt, flags=re.IGNORECASE)
    prompt = re.sub(r"\s{2,}", " ", prompt).strip(" ,")
    voice = re.sub(r"\s{2,}", " ", voice).strip(" ,")

    lyrics = str(spec_dict.get("lyrics_text", "")).strip()
    if lyrics:
        fixed_lines: List[str] = []
        for line in lyrics.splitlines():
            stripped = line.strip()
            is_header = (
                stripped.startswith("[")
                and stripped.endswith("]")
                and stripped.lower() not in {"[instrumental]", "[instrumental break]"}
            )
            if is_header and fixed_lines and fixed_lines[-1] != "":
                fixed_lines.append("")
            if not stripped.startswith("[") and bpm >= 142:
                words = stripped.split()
                if len(words) > 5:
                    stripped = " ".join(words[:4])
            fixed_lines.append(stripped)
        lyrics = "\n".join(fixed_lines) + "\n"

    spec_dict["prompt"] = prompt
    spec_dict["voice"] = voice
    spec_dict["lyrics_text"] = lyrics
    return _clean_spec_style(spec_dict)


def _default_draft_spec(
    intent: str,
    mode: str,
    brief: TrendBrief,
    input_audio_path: Optional[str],
) -> TrackSpec:
    """Minimal instrumental scaffold used only in offline/test mode when no LLM is attached."""
    low_bpm, high_bpm = brief.target_bpm_range
    bpm = int(round((low_bpm + high_bpm) / 2))
    style = brief.dominant_subgenres[0] if brief.dominant_subgenres else "shamanic_psy_mantra"
    slug = _slugify(intent)
    title = " ".join(w.capitalize() for w in slug.split("_")[:5])
    video_mode = "psy_vortex" if style in {"shamanic_psy_mantra", "psytrance_drive"} else "void_tunnel"

    prompt = (
        f"fast driving {style.replace('_', ' ')} hybrid, {bpm} BPM, F minor, "
        f"hard-hitting punchy kick and rapid rolling 16th-note sub bass, "
        f"{', '.join(brief.hook_motifs[:3]) or 'dark driving synths'}, "
        f"high-energy festival drops, clean club master"
    )

    return TrackSpec(
        mode="remix" if mode == "remix" else "create",
        slug=slug,
        title=title,
        style=style,
        bpm=bpm,
        key="F minor",
        duration=135,
        steps=20,
        target_lufs=-8.0,
        bitrate="320k",
        lang="en",
        voice_type="male",
        voice="",
        prompt=prompt,
        lyrics_text="",
        input_audio_path=input_audio_path,
        cover_path=f"cover_image/{slug}.png",
        video_mode=video_mode,
        vertical=False,
        fps=30,
    )


def default_finalize_release(
    spec: TrackSpec,
    artifacts: Dict[str, Any],
    state: MusicState,
    output_dir: Path = Path("output"),
) -> Dict[str, Any]:
    """Persists unified track.json including parent_thread_id lineage."""
    raw_tdir = (artifacts or {}).get("track_dir")
    track_dir = Path(raw_tdir) if raw_tdir else (output_dir / spec.slug)
    track_dir.mkdir(parents=True, exist_ok=True)
    track_json_path = track_dir / "track.json"

    payload = {
        "thread_id": state.get("thread_id"),
        "parent_thread_id": state.get("parent_thread_id"),
        "regen_scope": state.get("regen_scope", "full"),
        "status": "completed",
        "user_intent": state.get("user_intent"),
        "trend_brief": state.get("trend_brief", {}),
        "spec": spec.model_dump(),
        "pre_verdict": state.get("pre_verdict", {}),
        "audio_metrics": state.get("audio_metrics", {}),
        "post_verdict": state.get("post_verdict", {}),
        "post_suggestions": state.get("post_suggestions", []),
        "spec_retries": state.get("spec_retries", 0),
        "audio_retries": state.get("audio_retries", 0),
        "artifacts": artifacts,
        "seo_report": state.get("seo_report", {}),
    }
    track_json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "artifacts": {**artifacts, "track_json": str(track_json_path)},
        "seo_report": state.get("seo_report", {}),
    }


@dataclass
class OrchestratorDeps:
    """Dependency container bridging LangGraph nodes to existing MVC services/controllers."""
    trend_service: TrendResearchService = field(default_factory=TrendResearchService)
    llm_fn: Optional[LLMJudgeFn] = None
    llm_router: Optional[RuntimeLLMRouter] = None
    require_llm: bool = False
    render_audio_fn: Optional[RenderAudioFn] = None
    finalize_fn: Optional[FinalizeReleaseFn] = None
    valid_styles: Optional[Tuple[str, ...]] = None
    lyrics_dir: Path = Path("lyrics")
    output_dir: Path = Path("output")
    max_spec_retries: int = 2
    max_audio_retries: int = 1
    pre_judge_threshold: float = 7.5
    post_judge_threshold: float = 7.0

    def get_llm(self) -> Optional[LLMJudgeFn]:
        if self.llm_router is not None:
            return self.llm_router.active_callable()
        return self.llm_fn


def build_nodes(deps: OrchestratorDeps) -> Dict[str, Callable[[MusicState], Dict[str, Any]]]:
    """Constructs all LangGraph node callables bound to OrchestratorDeps."""

    def _append_event(state: MusicState, msg: str) -> List[str]:
        return [*(state.get("events") or []), msg]

    def trend_scout_node(state: MusicState) -> Dict[str, Any]:
        query = state.get("reference_query") or state.get("user_intent") or "shamanic psytrance phonk"
        brief = deps.trend_service.research(query)
        return {
            "trend_brief": brief.model_dump(),
            "status": "trend_researched",
            "events": _append_event(state, f"trend_scout: researched '{brief.query}' ({brief.target_bpm_range} BPM)"),
        }

    def spec_drafter_node(state: MusicState) -> Dict[str, Any]:
        intent = state.get("user_intent", "high energy track")
        mode = state.get("mode", "create")
        raw_brief = state.get("trend_brief") or {}
        brief = TrendBrief(**raw_brief) if raw_brief.get("query") else TrendBrief(query=intent)

        prev_spec = state.get("spec")
        prev_verdict = state.get("pre_verdict")
        retries = int(state.get("spec_retries", 0))
        regen_scope = state.get("regen_scope", "full")
        regen_instruction = (state.get("regen_instruction") or "").strip()
        is_initial_with_overrides = bool(prev_spec) and prev_verdict is None and retries == 0

        active_llm = deps.get_llm()
        if deps.require_llm and active_llm is None:
            raise LLMNotConfiguredError(
                "No AI model is connected. Select Local Ollama or Gemini in the Cockpit header."
            )

        if active_llm is not None:
            system_prompt = (
                "You are an expert ACE-Step 1.5 music producer drafting a TrackSpec JSON. "
                "Write completely original music prompts, voice cues, and lyrics tailored to the user's intent. "
                "Keep --prompt focused on genre, BPM, key, bass, percussion, and mix; keep --voice strictly "
                "for vocal texture/cadence (never duplicate --voice inside --prompt). Avoid negative phrases "
                "like 'no slow' or 'no ambient'. lang MUST be 'en' or 'hi'; voice_type MUST be 'male', 'female', or 'duet'. "
                "Ensure blank lines before every [Section] header in lyrics_text and concise 4-8 syllable lines for BPM >= 142. "
                "Return strict JSON matching TrackSpec."
            )
            is_regen_redraft = bool(state.get("parent_thread_id")) and regen_scope in {"spec_only", "full"}
            feedback = prev_verdict.get("fix_instructions") if prev_verdict else None
            if is_regen_redraft and retries == 0:
                feedback = regen_instruction or "Create a fresh, improved creative variation of the previous spec and lyrics."

            user_payload = json.dumps(
                {
                    "user_intent": intent,
                    "mode": mode,
                    "input_audio_path": state.get("input_audio_path"),
                    "trend_brief": brief.model_dump(),
                    "user_overrides": prev_spec if (is_initial_with_overrides and not is_regen_redraft) else None,
                    "previous_spec": prev_spec if (is_regen_redraft or not is_initial_with_overrides) else None,
                    "judge_feedback": feedback,
                },
                ensure_ascii=False,
            )
            parsed = _extract_json(active_llm(system_prompt, user_payload))
            raw_spec = dict(parsed.get("spec") if isinstance(parsed.get("spec"), dict) else parsed)
            normalized = _normalize_spec_data(raw_spec, mode=mode, mood=intent, brief=brief)

            if is_initial_with_overrides and isinstance(prev_spec, dict):
                if is_regen_redraft:
                    # Preserve target slug/mode/paths while allowing fresh AI prompt, voice & lyrics
                    for keep_key in ("slug", "mode", "input_audio_path", "cover_path"):
                        if prev_spec.get(keep_key):
                            normalized[keep_key] = prev_spec[keep_key]
                else:
                    locked = {k: v for k, v in prev_spec.items() if v is not None and v != ""}
                    normalized.update(locked)

            if is_initial_with_overrides and isinstance(prev_spec, dict):
                if prev_spec.get("duration") is not None:
                    normalized["duration"] = max(30, min(300, int(prev_spec["duration"])))
                if prev_spec.get("target_lufs") is not None:
                    normalized["target_lufs"] = float(prev_spec["target_lufs"])
            spec_dict = TrackSpec(**_clean_spec_style(normalized, deps.valid_styles)).model_dump()
        else:
            if is_initial_with_overrides and isinstance(prev_spec, dict):
                base = _default_draft_spec(
                    intent=intent,
                    mode=mode,
                    brief=brief,
                    input_audio_path=state.get("input_audio_path"),
                ).model_dump()
                if isinstance(prev_spec, dict):
                    if prev_spec.get("duration") is not None:
                        base["duration"] = max(30, min(300, int(prev_spec["duration"])))
                    if prev_spec.get("target_lufs") is not None:
                        base["target_lufs"] = max(-24.0, min(-5.0, float(prev_spec["target_lufs"])))
                merged = {**base, **{k: v for k, v in prev_spec.items() if v is not None and v != ""}}
                spec_dict = TrackSpec(**_clean_spec_style(merged, deps.valid_styles)).model_dump()
            elif prev_spec and prev_verdict and not prev_verdict.get("passed", True):
                spec_dict = TrackSpec(**_sanitize_spec_dict(dict(prev_spec))).model_dump()
            else:
                spec_dict = _default_draft_spec(
                    intent=intent,
                    mode=mode,
                    brief=brief,
                    input_audio_path=state.get("input_audio_path"),
                ).model_dump()

        attempt = retries + 1
        info = deps.llm_router.get_info() if deps.llm_router else {}
        source = (
            f"{info.get('provider', 'llm')}:{info.get('model', '')}".rstrip(":")
            if active_llm is not None
            else "offline-instrumental"
        )
        return {
            "spec": spec_dict,
            "status": "spec_drafted",
            "events": _append_event(state, f"spec_drafter ({source}): drafted '{spec_dict['slug']}' (attempt {attempt})"),
        }

    def pre_render_judge_node(state: MusicState) -> Dict[str, Any]:
        spec = TrackSpec(**state["spec"])
        raw_brief = state.get("trend_brief") or {}
        brief = TrendBrief(**raw_brief) if raw_brief.get("query") else None
        verdict = evaluate_pre_render(
            spec=spec,
            trend_brief=brief,
            llm_judge=deps.get_llm(),
            pass_threshold=deps.pre_judge_threshold,
            valid_styles=deps.valid_styles or get_valid_styles(mode=spec.mode),
        )
        retries = int(state.get("spec_retries", 0))
        if not verdict.passed:
            retries += 1

        return {
            "pre_verdict": verdict.model_dump(),
            "spec_retries": retries,
            "status": "pre_judge_passed" if verdict.passed else "pre_judge_failed",
            "events": _append_event(
                state,
                f"pre_render_judge: passed={verdict.passed} score={verdict.score} issues={len(verdict.issues)}",
            ),
        }

    def hitl_approval_gate_node(state: MusicState) -> Dict[str, Any]:
        if state.get("auto_approve", False):
            return {
                "status": "approved_auto",
                "events": _append_event(state, "hitl_approval_gate: auto-approved"),
            }

        decision = interrupt(
            {
                "type": "spec_review",
                "thread_id": state.get("thread_id"),
                "spec": state.get("spec"),
                "pre_verdict": state.get("pre_verdict"),
                "trend_brief": state.get("trend_brief"),
            }
        )

        if isinstance(decision, dict):
            action = str(decision.get("action", "approve")).lower()
            if action == "cancel":
                return {
                    "status": "cancelled",
                    "events": _append_event(state, "hitl_approval_gate: cancelled by user"),
                }
            if action in {"edit", "approve"} and isinstance(decision.get("spec"), dict) and decision["spec"]:
                merged = _clean_spec_style({**state["spec"], **decision["spec"]}, deps.valid_styles)
                validated = TrackSpec(**merged).model_dump()
                return {
                    "spec": validated,
                    "status": "approved_edited" if action == "edit" else "approved_human",
                    "events": _append_event(state, f"hitl_approval_gate: approved ({action})"),
                }

        return {
            "status": "approved_human",
            "events": _append_event(state, "hitl_approval_gate: approved by human"),
        }

    def render_audio_node(state: MusicState) -> Dict[str, Any]:
        spec_dict = dict(state["spec"])
        base_slug = strip_version_suffix(state.get("base_slug") or spec_dict.get("slug") or "mfx_track")
        existing_versions = list(state.get("versions") or [])

        # Allocate next v<N> subdir cleanly without overwriting prior takes
        requested_ver = int(state.get("current_version") or spec_dict.get("version") or 1)
        existing_nums = {int(v.get("version") or 0) for v in existing_versions if isinstance(v, dict)}
        if requested_ver in existing_nums or state.get("status") in {"post_rerender_requested", "post_judge_failed"}:
            version_num = next_version_number(deps.output_dir, base_slug, existing_versions)
        else:
            version_num = max(1, requested_ver)

        spec_dict["slug"] = base_slug
        spec_dict["version"] = version_num
        if spec_dict.get("cover_path"):
            spec_dict["cover_path"] = normalize_cover_filename(spec_dict["cover_path"])
        if spec_dict.get("thumbnail_path"):
            spec_dict["thumbnail_path"] = normalize_cover_filename(spec_dict["thumbnail_path"])

        spec = TrackSpec(**spec_dict)
        deps.lyrics_dir.mkdir(parents=True, exist_ok=True)
        lyrics_path = deps.lyrics_dir / f"{base_slug}_v{version_num}.txt"
        if spec.lyrics_text.strip():
            lyrics_path.write_text(spec.lyrics_text, encoding="utf-8")

        if deps.llm_router is not None:
            deps.llm_router.release_local_memory()
        artifacts = deps.render_audio_fn(spec, lyrics_path)
        artifacts = dict(artifacts or {})
        artifacts.setdefault("track_dir", str(deps.output_dir / base_slug / version_folder_name(base_slug, version_num)))
        artifacts.setdefault("base_slug", base_slug)
        artifacts.setdefault("version", version_num)
        artifacts.setdefault("version_label", f"v{version_num}")

        version_entry = {
            "version": version_num,
            "label": f"v{version_num}",
            "base_slug": base_slug,
            "track_dir": artifacts.get("track_dir", str(deps.output_dir / base_slug / version_folder_name(base_slug, version_num))),
            "folder_name": Path(artifacts.get("track_dir", version_folder_name(base_slug, version_num))).name,
            "master_url": artifacts.get("master_url") or to_output_media_url(artifacts.get("master_wav"), deps.output_dir),
            "raw_url": artifacts.get("raw_url") or to_output_media_url(artifacts.get("raw_wav"), deps.output_dir),
            "mp3_url": artifacts.get("mp3_url") or to_output_media_url(artifacts.get("mp3"), deps.output_dir),
            "video_url": artifacts.get("video_url") or to_output_media_url(artifacts.get("video_mp4"), deps.output_dir),
            "master_wav": artifacts.get("master_wav", ""),
            "raw_wav": artifacts.get("raw_wav", ""),
            "mp3": artifacts.get("mp3", ""),
            "video_mp4": artifacts.get("video_mp4", ""),
            "spec_snapshot": spec.model_dump(),
        }
        merged_versions = merge_versions_list(
            [*existing_versions, version_entry],
            discover_versions(deps.output_dir, base_slug),
        )

        return {
            "spec": spec.model_dump(),
            "base_slug": base_slug,
            "current_version": version_num,
            "versions": merged_versions,
            "artifacts": artifacts,
            "status": "audio_rendered",
            "events": _append_event(state, f"render_audio: rendered {base_slug}/v{version_num}"),
        }

    def post_render_judge_node(state: MusicState) -> Dict[str, Any]:
        spec = TrackSpec(**state["spec"])
        artifacts = state.get("artifacts") or {}
        master_wav = artifacts.get("master_wav")
        base_slug = strip_version_suffix(state.get("base_slug") or spec.slug)
        version_num = int(state.get("current_version") or artifacts.get("version") or getattr(spec, "version", 1) or 1)
        versions = [dict(v) for v in (state.get("versions") or []) if isinstance(v, dict)]

        if not master_wav or not Path(master_wav).exists():
            verdict = JudgeVerdict(
                stage="post_render",
                passed=False,
                score=0.0,
                issues=["Missing master_wav artifact from render_audio_node."],
                fix_instructions="Verify CreateController/RemixController returned a valid master_wav path.",
            )
            suggestions = build_post_render_suggestions(spec, None, verdict, llm_fn=None)
            return {
                "post_verdict": verdict.model_dump(),
                "post_suggestions": suggestions,
                "audio_retries": int(state.get("audio_retries", 0)) + 1,
                "status": "post_judge_failed",
                "events": _append_event(state, f"post_render_judge (v{version_num}): master_wav missing"),
            }

        active_llm = deps.get_llm()
        metrics, verdict = evaluate_post_render(
            audio_path=Path(master_wav),
            spec=spec,
            llm_judge=active_llm,
            pass_threshold=deps.post_judge_threshold,
        )
        suggestions = build_post_render_suggestions(spec, metrics, verdict, llm_fn=active_llm)

        for entry in versions:
            if int(entry.get("version") or 0) == version_num:
                entry["score"] = verdict.score
                entry["passed"] = verdict.passed
                entry["detected_bpm"] = metrics.detected_bpm
                entry["rms_db"] = metrics.rms_db
                entry["issues"] = list(verdict.issues)

        audio_retries = int(state.get("audio_retries", 0))
        updated_spec = dict(state["spec"])
        if not verdict.passed and not state.get("pause_after_render", False):
            audio_retries += 1
            if any("sub_bass_ratio" in issue for issue in verdict.issues):
                updated_spec["prompt"] = f"{updated_spec['prompt']}, heavier sub bass and punchier kick"
            if any("onset density" in issue for issue in verdict.issues):
                updated_spec["prompt"] = f"{updated_spec['prompt']}, faster driving percussion transients"

        return {
            "spec": updated_spec,
            "base_slug": base_slug,
            "current_version": version_num,
            "versions": versions,
            "audio_metrics": metrics.model_dump(),
            "post_verdict": verdict.model_dump(),
            "post_suggestions": suggestions,
            "audio_retries": audio_retries,
            "status": "post_judge_passed" if verdict.passed else "post_judge_failed",
            "events": _append_event(
                state,
                f"post_render_judge (v{version_num}): passed={verdict.passed} score={verdict.score} bpm={metrics.detected_bpm}",
            ),
        }

    def post_hitl_approval_gate_node(state: MusicState) -> Dict[str, Any]:
        if state.get("auto_approve", False) or not state.get("pause_after_render", False):
            return {
                "status": "post_approved_auto",
                "events": _append_event(state, "post_hitl_approval_gate: auto-proceed"),
            }

        decision = interrupt(
            {
                "type": "post_render_review",
                "thread_id": state.get("thread_id"),
                "current_version": state.get("current_version", 1),
                "versions": state.get("versions", []),
                "spec": state.get("spec"),
                "audio_metrics": state.get("audio_metrics"),
                "post_verdict": state.get("post_verdict"),
                "post_suggestions": state.get("post_suggestions", []),
                "artifacts": state.get("artifacts", {}),
            }
        )

        if isinstance(decision, dict):
            action = str(decision.get("action", "approve")).lower()
            if action == "cancel":
                return {
                    "status": "cancelled",
                    "events": _append_event(state, "post_hitl_approval_gate: cancelled by user"),
                }

            base_slug = strip_version_suffix(state.get("base_slug") or state["spec"].get("slug") or "mfx_track")
            updated_spec = dict(state["spec"])
            if isinstance(decision.get("spec"), dict) and decision["spec"]:
                merged = _clean_spec_style({**state["spec"], **decision["spec"]}, deps.valid_styles)
                merged["slug"] = base_slug
                updated_spec = TrackSpec(**merged).model_dump()

            if action == "rerender":
                next_ver = next_version_number(deps.output_dir, base_slug, state.get("versions"))
                updated_spec["slug"] = base_slug
                updated_spec["version"] = next_ver
                return {
                    "spec": updated_spec,
                    "base_slug": base_slug,
                    "current_version": next_ver,
                    "audio_retries": int(state.get("audio_retries", 0)) + 1,
                    "status": "post_rerender_requested",
                    "events": _append_event(
                        state,
                        f"post_hitl_approval_gate: re-rendering in same thread as {base_slug}/v{next_ver}",
                    ),
                }

            return {
                "spec": updated_spec,
                "status": "post_approved_human",
                "events": _append_event(state, "post_hitl_approval_gate: approved for video & SEO"),
            }

        return {
            "status": "post_approved_human",
            "events": _append_event(state, "post_hitl_approval_gate: approved for video & SEO"),
        }

    def finalize_release_node(state: MusicState) -> Dict[str, Any]:
        spec = TrackSpec(**state["spec"])
        artifacts = dict(state.get("artifacts") or {})
        if deps.finalize_fn is not None:
            result = deps.finalize_fn(spec, artifacts, state)
        else:
            result = default_finalize_release(spec, artifacts, state, output_dir=deps.output_dir)

        return {
            "artifacts": result.get("artifacts", artifacts),
            "seo_report": result.get("seo_report", state.get("seo_report", {})),
            "status": "completed",
            "events": _append_event(state, f"finalize_release: finalized '{spec.slug}'"),
        }

    return {
        "trend_scout": trend_scout_node,
        "spec_drafter": spec_drafter_node,
        "pre_render_judge": pre_render_judge_node,
        "hitl_approval_gate": hitl_approval_gate_node,
        "render_audio": render_audio_node,
        "post_render_judge": post_render_judge_node,
        "post_hitl_approval_gate": post_hitl_approval_gate_node,
        "finalize_release": finalize_release_node,
    }
