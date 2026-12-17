"""Preview, create and analyse sessions."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Dict, List, Optional

from studio.constants.session_gate_constants import CALM_STYLE_HINTS
from studio.helpers.session_gate_helpers import (
    count_syllables_rough,
)
from studio.models.session import (
    AnalysisReport,
    SessionCreateRequest,
    SessionManifest,
    SessionSpec,
)
from studio.services.multi_track_mashup_service import (
    compute_pitch_shift_semitones,
)
from studio.services.reference_intake_service import (
    build_three_minute_arrangement,
    contains_raw_url,
    sanitize_title_and_slug,
)

logger = logging.getLogger("momentumfx.gate")


class SessionIntakeMixin:
    """Preview, create and analyse sessions."""

    def preview_intake(self, req: SessionCreateRequest) -> Dict[str, Any]:
        intake, cues, layers = self.intake_service.analyze_intake(
            concept=req.concept,
            youtube_url=req.youtube_url,
            local_audio_paths=req.local_audio_paths,
            reference_mode=req.reference_mode,
            download_youtube_audio=False,
            extract_stems_flag=False,
            allow_network=req.allow_network,
        )
        style_id = req.style or cues.get("style") or "bollywood_club_mashup"
        st_spec = self.registry.get_style(style_id)
        lang_code = req.language or cues.get("language") or "en"
        lg_spec = self.registry.get_language(lang_code)
        suggested_title, suggested_slug = sanitize_title_and_slug(
            req.title or cues.get("yt_title"),
            intake.clean_concept,
            st_spec.label if st_spec else style_id.replace("_", " ").title(),
        )
        return {
            "intake": intake.model_dump(mode="json"),
            "suggested_spec": {
                "title": suggested_title,
                "slug": suggested_slug,
                "workflow_intent": req.workflow_intent or cues.get("inferred_workflow") or "original",
                "style": st_spec.id if st_spec else style_id,
                "style_label": st_spec.label if st_spec else style_id,
                "language": lg_spec.code if lg_spec else lang_code,
                "language_label": lg_spec.label if lg_spec else lang_code,
                "master_bpm": req.master_bpm
                or intake.detected_bpm
                or (st_spec.default_bpm if st_spec else 124.0),
                "master_key": req.master_key or intake.detected_key or "A minor",
                "target_duration_sec": req.target_duration_sec or cues.get("duration_sec") or 180,
                "target_lufs": req.target_lufs
                if req.target_lufs is not None
                else (st_spec.target_lufs if st_spec else -10.0),
            },
            "layers": [l.model_dump(mode="json") for l in layers],
        }

    def create_session(self, req: SessionCreateRequest) -> SessionManifest:
        intake, cues, layers = self.intake_service.analyze_intake(
            concept=req.concept,
            youtube_url=req.youtube_url,
            local_audio_paths=req.local_audio_paths,
            reference_mode=req.reference_mode,
            download_youtube_audio=req.download_youtube_audio,
            extract_stems_flag=req.extract_stems,
            allow_network=req.allow_network,
        )

        style_id = req.style or cues.get("style") or "bollywood_club_mashup"
        st_spec = self.registry.get_style(style_id)
        lang_code = req.language or cues.get("language") or "en"
        lg_spec = self.registry.get_language(lang_code)

        title, slug = sanitize_title_and_slug(
            req.title or cues.get("yt_title"),
            intake.clean_concept,
            st_spec.label if st_spec else style_id.replace("_", " ").title(),
        )
        # Avoid overwriting an unrelated existing session with identical slug
        base_slug = slug
        if self.store.manifest_path(base_slug).is_file():
            base_slug = f"{slug}_{uuid.uuid4().hex[:4]}"

        bpm = float(req.master_bpm or intake.detected_bpm or (st_spec.default_bpm if st_spec else 124.0))
        key = str(req.master_key or intake.detected_key or "A minor").strip()
        duration_sec = int(req.target_duration_sec or cues.get("duration_sec") or 180)
        target_lufs = float(
            req.target_lufs if req.target_lufs is not None else (st_spec.target_lufs if st_spec else -10.0)
        )
        workflow = req.workflow_intent or cues.get("inferred_workflow") or "original"
        voice_type = req.voice_type or ("instrumental" if lang_code == "instrumental" else "female")

        sections = build_three_minute_arrangement(
            bpm=bpm,
            target_duration_sec=duration_sec,
            style_label=st_spec.label if st_spec else style_id.replace("_", " ").title(),
            vibe_tags=intake.vibe_tags,
        )

        from studio.services.track_creation_service import generate_idea_aligned_prompt

        agg_cues = {
            "aggressive",
            "heavy",
            "distorted",
            "raw",
            "hard",
            "intense",
            "high-energy",
            "phonk",
            "hardstyle",
            "techno",
            "tandav",
            "hype",
            "gym",
        }
        idea_blob = f"{req.concept or ''} {intake.clean_concept or ''} {style_id}".lower()
        is_aggressive = (
            any(w in idea_blob for w in agg_cues)
            or any(w in intake.vibe_tags for w in agg_cues)
            or style_id
            in {
                "dark_brazilian_phonk",
                "hardstyle_vocal_anthem",
                "hard_techno_rave",
                "drift_phonk_aggressive",
                "hardstyle_pr",
                "aggressive_phonk_rave",
                "hard_techno_industrial",
                "psy_trance_tandav",
                "desi_hype_trap",
                "cyber_synth_action",
            }
        )
        if not req.style and not cues.get("style") and is_aggressive:
            for cand_style in (
                "aggressive_phonk_rave",
                "hard_techno_industrial",
                "psy_trance_tandav",
                "desi_hype_trap",
                "cyber_synth_action",
            ):
                cand_spec = self.registry.get_style(cand_style)
                if cand_spec:
                    st_spec = cand_spec
                    style_id = cand_spec.id
                    break
        if is_aggressive and not req.master_bpm and not intake.detected_bpm and cues.get("bpm") is None:
            if st_spec and st_spec.default_bpm >= 124:
                bpm = float(max(st_spec.default_bpm, 138))
            else:
                bpm = 144.0
        initial_prompt = (req.music_prompt or "").strip()
        if not initial_prompt:
            initial_prompt = generate_idea_aligned_prompt(
                concept=req.concept or intake.clean_concept,
                style_id=style_id,
                style_label=st_spec.label if st_spec else style_id.replace("_", " ").title(),
                acestep_tags=st_spec.acestep_tags if st_spec else style_id.replace("_", " "),
                language_label=lg_spec.label if lg_spec else lang_code,
                bpm=bpm,
                key=key,
                duration_sec=duration_sec,
                vibe_tags=intake.vibe_tags,
                llm_fn=self.llm_fn,
            )

        spec = SessionSpec(
            title=title,
            slug=base_slug,
            workflow_intent=workflow,
            style=st_spec.id if st_spec else style_id,
            language=lg_spec.code if lg_spec else lang_code,
            master_bpm=bpm,
            master_key=key,
            target_duration_sec=duration_sec,
            target_lufs=target_lufs,
            voice_type=voice_type,
            voice_description=(req.voice_description or "").strip(),
            music_prompt=initial_prompt,
            emotional_arc_summary=(
                f"Intimate opening -> warm groove -> rising pre-drop tension -> heartfelt full drop -> "
                f"spacious breakdown -> climactic final peak ({duration_sec}s, {int(round(bpm))} BPM, {key})"
            ),
            lyrics_text=(req.lyrics_text or "").strip(),
            video_mode=req.video_mode or (st_spec.default_video_mode if st_spec else "psy_vortex"),
            cover_path=req.cover_path,
            search_query=intake.clean_concept[:100],
        )

        manifest = SessionManifest(
            session_id=f"sess_{uuid.uuid4().hex[:10]}",
            base_slug=base_slug,
            gate_stage="draft",
            intake=intake,
            spec=spec,
            sections=sections,
            layers=layers,
        )

        return self._run_gate_and_save(manifest, trigger="initial_create")

    def analyze_session(self, manifest: SessionManifest) -> AnalysisReport:
        spec = manifest.spec
        st_spec = self.registry.get_style(spec.style)
        findings: List[str] = []
        blocking: List[str] = []

        if contains_raw_url(spec.title) or contains_raw_url(spec.slug):
            blocking.append(
                "Raw URL detected in Title or Slug; must be sanitized into a clean musical title."
            )

        prompt_words = [w for w in re.split(r"\s+", spec.music_prompt.strip()) if w]
        if len(prompt_words) < 8:
            blocking.append(
                f"Music prompt is too sparse ({len(prompt_words)} words); ACE-Step needs 10+ concrete musical descriptors (instruments, groove, space, emotional arc)."
            )
        else:
            findings.append(f"Prompt carries {len(prompt_words)} musical tokens.")

        is_inst = (
            spec.language == "instrumental"
            or spec.voice_type == "instrumental"
            or bool(getattr(spec, "skip_lyrics", False))
        )
        est_syl_bar: Optional[float] = None
        if not is_inst:
            if not spec.voice_description.strip():
                findings.append(
                    "Voice description is empty; adding vocal timbre & intimacy cues improves emotional delivery."
                )
            lyric_lines = [
                ln.strip()
                for ln in spec.lyrics_text.splitlines()
                if ln.strip() and not ln.strip().startswith("[") and not ln.strip().startswith("(")
            ]
            if len(lyric_lines) < 4:
                blocking.append(
                    "Vocal track has fewer than 4 lyric lines; add structured lyrics or switch to Instrumental."
                )
            else:
                syls = [count_syllables_rough(ln) for ln in lyric_lines]
                est_syl_bar = round(sum(syls) / max(1, len(syls)), 1)
                findings.append(f"Lyrics have {len(lyric_lines)} sung lines (~{est_syl_bar} syllables/line).")
                if est_syl_bar > 18:
                    findings.append(
                        "Lines are slightly wordy; tightening syllable density will feel smoother in the pocket."
                    )
        else:
            findings.append("Instrumental track: lyric completeness checks bypassed.")

        # Dynamic contrast & LUFS check
        is_calm = any(k in spec.style.lower() for k in CALM_STYLE_HINTS)
        ideal_lufs = st_spec.target_lufs if st_spec else (-12.5 if is_calm else -9.5)
        if is_calm and spec.target_lufs > -10.0:
            blocking.append(
                f"Target LUFS ({spec.target_lufs}) is too loud for '{spec.style}' and risks crushing emotional dynamics; recommend ~{ideal_lufs} LUFS."
            )
            contrast_note = (
                f"Over-compressed risk ({spec.target_lufs} LUFS vs recommended {ideal_lufs} LUFS)."
            )
        else:
            contrast_note = f"Balanced dynamic headroom targeting {spec.target_lufs} LUFS."

        # 3-minute arrangement continuity check
        covered = round(sum(max(0.0, s.end_sec - s.start_sec) for s in manifest.sections), 2)
        gap_found = False
        for i in range(1, len(manifest.sections)):
            if abs(manifest.sections[i].start_sec - manifest.sections[i - 1].end_sec) > 0.25:
                gap_found = True
                break
        if gap_found:
            blocking.append(
                "Section timeline has gaps or overlaps; needs beat-locked normalization for single-flow playback."
            )
        if abs(covered - spec.target_duration_sec) > max(20.0, spec.target_duration_sec * 0.18):
            findings.append(
                f"Arrangement duration ({covered:.0f}s) diverges from target ({spec.target_duration_sec}s); bar counts can be rebalanced."
            )
        else:
            findings.append(f"Seamless {len(manifest.sections)}-section arrangement covering {covered:.0f}s.")

        # Layer harmonic & tempo sync check
        harmonic_status = "clean"
        for layer in manifest.layers:
            if layer.kind == "vocal_stem" and layer.detected_bpm:
                ratio = round(spec.master_bpm / layer.detected_bpm, 3)
                layer.stretch_ratio = ratio
                if ratio < 0.80 or ratio > 1.28:
                    harmonic_status = "caution"
                    findings.append(
                        f"Layer '{layer.label}' tempo stretch ({ratio:.2f}x from {layer.detected_bpm} -> {spec.master_bpm} BPM) is wide."
                    )
            if layer.kind == "vocal_stem" and layer.detected_key:
                semi, compat = compute_pitch_shift_semitones(
                    layer.detected_key, spec.master_key, max_semitones=4
                )
                layer.pitch_shift_semitones = semi
                if compat == "caution":
                    harmonic_status = "caution"
                    findings.append(
                        f"Layer '{layer.label}' ({layer.detected_key}) clamped to {semi:+d} st toward {spec.master_key}."
                    )

        intake_summary = (
            f"Mode: {manifest.intake.intake_type} ({manifest.intake.reference_mode}) | "
            f"Workflow: {spec.workflow_intent} | {spec.master_bpm:.0f} BPM · {spec.master_key} · {spec.target_duration_sec}s"
        )

        return AnalysisReport(
            intake_summary=intake_summary,
            detected_bpm=manifest.intake.detected_bpm,
            detected_key=manifest.intake.detected_key,
            target_duration_sec=spec.target_duration_sec,
            section_count=len(manifest.sections),
            covered_duration_sec=covered,
            estimated_syllables_per_bar=est_syl_bar,
            dynamic_contrast_note=contrast_note,
            harmonic_status=harmonic_status,
            findings=findings,
            blocking_issues=blocking,
            ready_for_judge=True,
        )
