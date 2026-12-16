from __future__ import annotations

import copy
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from studio.models.session import (
    AIPatchProposal,
    AnalysisReport,
    ArrangementSection,
    DirectorCommandRequest,
    JudgeCheckItem,
    JudgeReport,
    SessionApprovalRequest,
    SessionCreateRequest,
    SessionManifest,
    SessionPatchRequest,
    SessionPreviewRequest,
    SessionRenderRequest,
    SessionRevision,
    SessionSpec,
    utc_now_iso,
)
from studio.services.intake_service import (
    IntakeService,
    build_three_minute_arrangement,
    contains_raw_url,
    infer_musical_cues_from_text,
    sanitize_title_and_slug,
)
from studio.services.mashup_service import (
    MashupRenderRequest,
    MultiVocalMashupService,
    VocalSourceSlot,
    compute_pitch_shift_semitones,
)
from studio.services.fx_engine import FxEngineService, get_default_fx_engine
from studio.services.music_registry import MusicRegistryService, get_default_registry
from studio.services.seamless_flow_engine import SeamlessFlowEngine
from studio.services.session_store import SessionStore

logger = logging.getLogger("momentumfx.gate")

_CALM_STYLE_HINTS = ("lofi", "ambient", "bhakti", "mantra", "sleep", "relax", "sufi", "chill")
_SECTION_MARKER_RE = re.compile(r"\[[^\]]+\]")


def _count_syllables_rough(line: str) -> int:
    clean = re.sub(r"[^a-zA-Z\s]", " ", line).strip()
    if not clean:
        return 0
    total = 0
    for word in clean.split():
        groups = re.findall(r"[aeiouyAEIOUY]+", word)
        total += max(1, len(groups))
    return total


def _build_heartfelt_lyrics_scaffold(
    *,
    title: str,
    concept: str,
    language_label: str,
    style_label: str,
    sections: List[ArrangementSection],
) -> str:
    theme = concept.strip() if concept.strip() and not contains_raw_url(concept) else title
    theme_short = " ".join(theme.split()[:10])
    blocks: List[str] = []
    for sec in sections:
        sid = sec.id.lower()
        if "intro" in sid:
            blocks.append(f"[{sec.name}]\n(Soft instrumental breathing space — {sec.mood_note})")
        elif "verse" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"Quiet night lights fading slow as we breathe in {theme_short}\n"
                f"Every heartbeat finds the pocket where the honest story stays\n"
                f"No rush in the melody, let every line feel close and true\n"
                f"Carrying the fire forward till the horizon turns to gold"
            )
        elif "pre" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"Hold the silence for a second, feel the pulse begin to rise\n"
                f"Hands up to the midnight sky, we are ready for the drop"
            )
        elif "drop_1" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"{title} — let the rhythm hit the chest and open wide\n"
                f"Move in one unbroken flow, {language_label} soul alive tonight"
            )
        elif "breakdown" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"Strip the drums back to a whisper, let the warm melody speak\n"
                f"Even in the quiet space, this feeling never lets go"
            )
        elif "drop_2" in sid:
            blocks.append(
                f"[{sec.name}]\n"
                f"{title} — higher lift, wider chords, every layer locked in sync\n"
                f"Carry the echo past the fade, built to replay from the heart"
            )
        else:
            blocks.append(f"[{sec.name}]\n(Warm {style_label.lower()} release fading cleanly on the final bar)")
    return "\n\n".join(blocks)


def _normalize_sections_timeline(
    sections: List[ArrangementSection],
    bpm: float,
    target_duration_sec: int,
) -> List[ArrangementSection]:
    """Re-chains section start/end timestamps seamlessly with zero gaps or overlaps."""
    if not sections:
        return build_three_minute_arrangement(bpm=bpm, target_duration_sec=target_duration_sec)
    bar_sec = (60.0 / max(60.0, min(190.0, float(bpm or 124.0)))) * 4.0
    out: List[ArrangementSection] = []
    cursor = 0.0
    for idx, sec in enumerate(sections):
        s_copy = sec.model_copy(deep=True)
        desired_dur = max(4.0, round(max(2, s_copy.bars) * bar_sec, 2))
        s_copy.start_sec = round(cursor, 2)
        s_copy.end_sec = round(cursor + desired_dur, 2)
        cursor = s_copy.end_sec
        out.append(s_copy)
    return out


class StudioGateService:
    """
    Core Studio v2 service implementing the mandatory 5-stage precision loop:
      1. Analyze -> 2. Judge -> 3. AI Update (1-2 bounded tries) -> 4. Human Approval -> 5. Create / Mix.
    Works uniformly for brand-new ideas, YouTube references, local remixes, and multi-song mashups.
    """

    def __init__(
        self,
        *,
        output_dir: Path = Path("output"),
        vocal_root: Path = Path("vocal"),
        cover_dir: Path = Path("cover_image"),
        registry: Optional[MusicRegistryService] = None,
        store: Optional[SessionStore] = None,
        intake_service: Optional[IntakeService] = None,
        mashup_service: Optional[MultiVocalMashupService] = None,
        fx_engine: Optional[FxEngineService] = None,
        flow_engine: Optional[SeamlessFlowEngine] = None,
        base_generator_fn: Optional[Callable[[SessionManifest, SessionRenderRequest], Path]] = None,
        trend_service: Any = None,
        llm_fn: Optional[Callable[[str, str], str]] = None,
        render_fn: Optional[Callable[[SessionManifest, SessionRenderRequest], Dict[str, Any]]] = None,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.vocal_root = Path(vocal_root)
        self.cover_dir = Path(cover_dir)
        self.registry = registry or get_default_registry()
        self.store = store or SessionStore(output_dir=self.output_dir)
        self.intake_service = intake_service or IntakeService(
            vocal_root=self.vocal_root,
            registry=self.registry,
        )
        self.mashup_service = mashup_service or MultiVocalMashupService(
            vocal_root=self.vocal_root,
            output_dir=self.output_dir,
            cover_dir=self.cover_dir,
            registry=self.registry,
        )
        self.fx_engine = fx_engine or get_default_fx_engine()
        self.flow_engine = flow_engine or SeamlessFlowEngine(output_dir=self.output_dir, fx_engine=self.fx_engine)
        self.base_generator_fn = base_generator_fn
        self.trend_service = trend_service
        self.llm_fn = llm_fn
        self.render_fn = render_fn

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
                "master_bpm": req.master_bpm or intake.detected_bpm or (st_spec.default_bpm if st_spec else 124.0),
                "master_key": req.master_key or intake.detected_key or "A minor",
                "target_duration_sec": req.target_duration_sec or cues.get("duration_sec") or 180,
                "target_lufs": req.target_lufs if req.target_lufs is not None else (st_spec.target_lufs if st_spec else -10.0),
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
        target_lufs = float(req.target_lufs if req.target_lufs is not None else (st_spec.target_lufs if st_spec else -10.0))
        workflow = req.workflow_intent or cues.get("inferred_workflow") or "original"
        voice_type = req.voice_type or ("instrumental" if lang_code == "instrumental" else "female")

        sections = build_three_minute_arrangement(
            bpm=bpm,
            target_duration_sec=duration_sec,
            style_label=st_spec.label if st_spec else style_id.replace("_", " ").title(),
            vibe_tags=intake.vibe_tags,
        )

        from studio.services.track_creation_service import generate_idea_aligned_prompt
        agg_cues = {"aggressive", "heavy", "distorted", "raw", "hard", "intense", "high-energy", "phonk", "hardstyle", "techno", "tandav", "hype", "gym"}
        idea_blob = f"{req.concept or ''} {intake.clean_concept or ''} {style_id}".lower()
        is_aggressive = any(w in idea_blob for w in agg_cues) or any(w in intake.vibe_tags for w in agg_cues) or style_id in {"dark_brazilian_phonk", "hardstyle_vocal_anthem", "hard_techno_rave", "drift_phonk_aggressive", "hardstyle_pr", "aggressive_phonk_rave", "hard_techno_industrial", "psy_trance_tandav", "desi_hype_trap", "cyber_synth_action"}
        if not req.style and not cues.get("style") and is_aggressive:
            for cand_style in ("aggressive_phonk_rave", "hard_techno_industrial", "psy_trance_tandav", "desi_hype_trap", "cyber_synth_action"):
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
            blocking.append("Raw URL detected in Title or Slug; must be sanitized into a clean musical title.")

        prompt_words = [w for w in re.split(r"\s+", spec.music_prompt.strip()) if w]
        if len(prompt_words) < 8:
            blocking.append(
                f"Music prompt is too sparse ({len(prompt_words)} words); ACE-Step needs 10+ concrete musical descriptors (instruments, groove, space, emotional arc)."
            )
        else:
            findings.append(f"Prompt carries {len(prompt_words)} musical tokens.")

        is_inst = spec.language == "instrumental" or spec.voice_type == "instrumental" or bool(getattr(spec, "skip_lyrics", False))
        est_syl_bar: Optional[float] = None
        if not is_inst:
            if not spec.voice_description.strip():
                findings.append("Voice description is empty; adding vocal timbre & intimacy cues improves emotional delivery.")
            lyric_lines = [
                ln.strip()
                for ln in spec.lyrics_text.splitlines()
                if ln.strip() and not ln.strip().startswith("[") and not ln.strip().startswith("(")
            ]
            if len(lyric_lines) < 4:
                blocking.append("Vocal track has fewer than 4 lyric lines; add structured lyrics or switch to Instrumental.")
            else:
                syls = [_count_syllables_rough(ln) for ln in lyric_lines]
                est_syl_bar = round(sum(syls) / max(1, len(syls)), 1)
                findings.append(f"Lyrics have {len(lyric_lines)} sung lines (~{est_syl_bar} syllables/line).")
                if est_syl_bar > 18:
                    findings.append("Lines are slightly wordy; tightening syllable density will feel smoother in the pocket.")
        else:
            findings.append("Instrumental track: lyric completeness checks bypassed.")

        # Dynamic contrast & LUFS check
        is_calm = any(k in spec.style.lower() for k in _CALM_STYLE_HINTS)
        ideal_lufs = st_spec.target_lufs if st_spec else (-12.5 if is_calm else -9.5)
        if is_calm and spec.target_lufs > -10.0:
            blocking.append(
                f"Target LUFS ({spec.target_lufs}) is too loud for '{spec.style}' and risks crushing emotional dynamics; recommend ~{ideal_lufs} LUFS."
            )
            contrast_note = f"Over-compressed risk ({spec.target_lufs} LUFS vs recommended {ideal_lufs} LUFS)."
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
            blocking.append("Section timeline has gaps or overlaps; needs beat-locked normalization for single-flow playback.")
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
                semi, compat = compute_pitch_shift_semitones(layer.detected_key, spec.master_key, max_semitones=4)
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

    def judge_session(self, manifest: SessionManifest, analysis: AnalysisReport) -> JudgeReport:
        spec = manifest.spec
        st_spec = self.registry.get_style(spec.style)
        is_inst = spec.language == "instrumental" or spec.voice_type == "instrumental" or bool(getattr(spec, "skip_lyrics", False))
        checks: List[JudgeCheckItem] = []

        # 1. URL hygiene
        url_bad = contains_raw_url(spec.title) or contains_raw_url(spec.slug)
        checks.append(
            JudgeCheckItem(
                id="url_hygiene",
                dimension="url_hygiene",
                passed=not url_bad,
                severity="fix_required" if url_bad else "info",
                message="Raw URL detected in Title/Slug." if url_bad else "Title and slug are clean musical identifiers.",
                suggested_fix="Replace URL fragments with a clean musical title and slug." if url_bad else "",
            )
        )

        # 2. Prompt richness
        p_words = len([w for w in spec.music_prompt.split() if w])
        p_ok = p_words >= 10
        checks.append(
            JudgeCheckItem(
                id="prompt_richness",
                dimension="prompt_richness",
                passed=p_ok,
                severity="fix_required" if not p_ok else "info",
                message=f"Music prompt has {p_words} words (minimum 10 recommended for cohesive synthesis)."
                if not p_ok
                else f"Rich production prompt ({p_words} words).",
                suggested_fix="Expand prompt with style instrumentation, groove pocket, stereo space, and emotional arc." if not p_ok else "",
            )
        )

        # 3. Lyrics & voice prosody
        if is_inst:
            checks.append(
                JudgeCheckItem(
                    id="lyrics_prosody",
                    dimension="lyrics_prosody",
                    passed=True,
                    severity="info",
                    message="Instrumental / Skip-Lyrics mode active; vocal/lyrics gate cleanly bypassed.",
                )
            )
        else:
            lyric_lines = [
                ln.strip()
                for ln in spec.lyrics_text.splitlines()
                if ln.strip() and not ln.strip().startswith("[") and not ln.strip().startswith("(")
            ]
            has_markers = bool(_SECTION_MARKER_RE.search(spec.lyrics_text))
            has_voice = len(spec.voice_description.strip()) >= 8
            lyr_ok = len(lyric_lines) >= 4 and has_markers and has_voice
            checks.append(
                JudgeCheckItem(
                    id="lyrics_prosody",
                    dimension="lyrics_prosody",
                    passed=lyr_ok,
                    severity="fix_required" if not lyr_ok else "info",
                    message="Vocal delivery needs structured section markers, >=4 lyric lines, and a descriptive voice profile."
                    if not lyr_ok
                    else f"Structured vocal lyrics ({len(lyric_lines)} lines) paired with expressive voice timbre.",
                    suggested_fix="Generate section-aligned lyrics and heartfelt voice description." if not lyr_ok else "",
                )
            )

        # 4. Emotional arc & section contrast
        energies = [s.energy for s in manifest.sections]
        contrast = (max(energies) - min(energies)) if len(energies) >= 2 else 0.0
        arc_ok = len(manifest.sections) >= 4 and contrast >= 0.35
        checks.append(
            JudgeCheckItem(
                id="emotional_arc",
                dimension="emotional_arc",
                passed=arc_ok,
                severity="warn" if not arc_ok else "info",
                message=f"Dynamic section contrast is strong ({contrast:.2f} spread across {len(manifest.sections)} sections)."
                if arc_ok
                else "Arrangement energy is flat; widen contrast between intro/breakdown and main drops.",
                suggested_fix="Rebuild 7-section emotional arc with intimate breakdown and full drop climax." if not arc_ok else "",
            )
        )

        # 5. Dynamic headroom (LUFS)
        is_calm = any(k in spec.style.lower() for k in _CALM_STYLE_HINTS)
        ideal_lufs = st_spec.target_lufs if st_spec else (-12.5 if is_calm else -9.5)
        lufs_ok = not (is_calm and spec.target_lufs > -10.0) and (-18.0 <= spec.target_lufs <= -7.5)
        checks.append(
            JudgeCheckItem(
                id="dynamic_headroom",
                dimension="dynamic_headroom",
                passed=lufs_ok,
                severity="fix_required" if not lufs_ok else "info",
                message=f"Target {spec.target_lufs} LUFS preserves genre-appropriate warmth & punch."
                if lufs_ok
                else f"Target {spec.target_lufs} LUFS will crush dynamics for '{spec.style}'.",
                suggested_fix=f"Set target LUFS to {ideal_lufs} for breathable emotional contrast." if not lufs_ok else "",
            )
        )

        # 6. Seamless ~3-minute flow
        has_gap = any(
            abs(manifest.sections[i].start_sec - manifest.sections[i - 1].end_sec) > 0.25
            for i in range(1, len(manifest.sections))
        )
        flow_ok = not has_gap and analysis.covered_duration_sec >= max(30.0, spec.target_duration_sec * 0.78)
        checks.append(
            JudgeCheckItem(
                id="duration_flow",
                dimension="duration_flow",
                passed=flow_ok,
                severity="fix_required" if not flow_ok else "info",
                message=f"Single-flow beat grid covers {analysis.covered_duration_sec:.0f}s cleanly."
                if flow_ok
                else "Section boundaries have gaps or fall short of target flow duration.",
                suggested_fix="Normalize section bars and timestamps to form one continuous beat-locked flow." if not flow_ok else "",
            )
        )

        # 7. Harmonic & tempo sync
        harm_ok = analysis.harmonic_status == "clean"
        checks.append(
            JudgeCheckItem(
                id="harmonic_sync",
                dimension="harmonic_sync",
                passed=harm_ok,
                severity="warn" if not harm_ok else "info",
                message="All layers are harmonically and rhythmically locked."
                if harm_ok
                else "One or more vocal layers require notable stretch or clamped pitch shift.",
                suggested_fix="Adjust Master BPM/Key closer to lead vocal stem if stretch sounds tight." if not harm_ok else "",
            )
        )

        # 8. Verified FX safety check
        all_fx = list(manifest.master_fx)
        for _lyr in manifest.layers:
            all_fx.extend(_lyr.fx_chain)
        unverified_fx = [f.label for f in all_fx if f.enabled and not f.verified]
        fx_ok = len(unverified_fx) == 0
        checks.append(
            JudgeCheckItem(
                id="fx_safety",
                dimension="fx_safety",
                passed=fx_ok,
                severity="fix_required" if not fx_ok else "info",
                message=(
                    f"All {len(all_fx)} attached FX node(s) passed DSP verification."
                    if all_fx and fx_ok
                    else ("No unverified FX attached." if fx_ok else f"Unverified FX detected: {', '.join(unverified_fx)}")
                ),
                suggested_fix="Run pre-attach FX DSP verification before rendering." if not fx_ok else "",
            )
        )

        # Weighted score out of 10
        score = 10.0
        for item in checks:
            if not item.passed:
                score -= 1.6 if item.severity == "fix_required" else 0.5
        score = round(max(1.0, min(10.0, score)), 1)
        has_fix_req = any((not c.passed) and c.severity == "fix_required" for c in checks)
        passed = (score >= 7.8) and (not has_fix_req)

        readiness = (
            "Ready for studio render with strong emotional arc & musical dynamics."
            if passed
            else "Needs targeted AI refinement (or explicit operator override) before rendering."
        )
        failed_dims = [c.dimension for c in checks if not c.passed]
        summary = (
            f"Score {score}/10 — All core gates passed."
            if passed
            else f"Score {score}/10 — Flagged: {', '.join(failed_dims)}."
        )

        return JudgeReport(
            score=score,
            passed=passed,
            emotional_readiness=readiness,
            checks=checks,
            summary=summary,
        )

    def propose_ai_update(
        self,
        manifest: SessionManifest,
        analysis: AnalysisReport,
        judge: JudgeReport,
        iteration: int = 1,
    ) -> Optional[AIPatchProposal]:
        failing = [c for c in judge.checks if not c.passed]
        if not failing:
            return None

        spec = manifest.spec
        st_spec = self.registry.get_style(spec.style)
        lg_spec = self.registry.get_language(spec.language)
        style_label = st_spec.label if st_spec else spec.style.replace("_", " ").title()
        lang_label = lg_spec.label if lg_spec else spec.language

        changes: Dict[str, Dict[str, Any]] = {}
        reasons: List[str] = []

        # 1. Clean URL leakage
        if any(c.id == "url_hygiene" for c in failing):
            new_title, new_slug = sanitize_title_and_slug(
                manifest.intake.youtube_title,
                manifest.intake.clean_concept,
                style_label,
            )
            changes["title"] = {"before": spec.title, "after": new_title}
            changes["slug"] = {"before": spec.slug, "after": new_slug}
            reasons.append("Sanitized URL-polluted title/slug.")

        # 2. Enrich sparse prompt
        if any(c.id == "prompt_richness" for c in failing):
            base_tags = st_spec.acestep_tags if st_spec else f"{style_label.lower()}, warm analog bass, crisp drums"
            vibe = ", ".join(manifest.intake.vibe_tags) if manifest.intake.vibe_tags else "soulful, heartfelt, emotional"
            new_prompt = (
                f"{base_tags}, {int(round(spec.master_bpm))} BPM, {spec.master_key}, {vibe} dynamics, "
                f"expressive melodic tension and release, wide stereo immersion, studio warmth, "
                f"seamless {spec.target_duration_sec}s single-flow arrangement"
            )
            changes["music_prompt"] = {"before": spec.music_prompt, "after": new_prompt}
            reasons.append("Expanded sparse prompt with concrete instrumentation, pocket, and emotional arc.")

        # 3. Voice description & section-structured lyrics
        if any(c.id == "lyrics_prosody" for c in failing):
            if len(spec.voice_description.strip()) < 8:
                v_desc = (
                    f"Intimate, expressive {spec.voice_type} {lang_label} vocal, warm chest resonance, "
                    f"subtle airy breath on sustained phrases, natural studio reverb tail"
                )
                changes["voice_description"] = {"before": spec.voice_description, "after": v_desc}
            lyric_lines = [
                ln.strip()
                for ln in spec.lyrics_text.splitlines()
                if ln.strip() and not ln.strip().startswith("[") and not ln.strip().startswith("(")
            ]
            if len(lyric_lines) < 4 or not _SECTION_MARKER_RE.search(spec.lyrics_text):
                new_title = str(changes.get("title", {}).get("after") or spec.title)
                new_lyrics = _build_heartfelt_lyrics_scaffold(
                    title=new_title,
                    concept=manifest.intake.clean_concept,
                    language_label=lang_label,
                    style_label=style_label,
                    sections=manifest.sections,
                )
                changes["lyrics_text"] = {"before": spec.lyrics_text, "after": new_lyrics}
            reasons.append("Added expressive voice profile and beat-aligned section lyrics.")

        # 4. Rebalance dynamic headroom (LUFS)
        if any(c.id == "dynamic_headroom" for c in failing):
            is_calm = any(k in spec.style.lower() for k in _CALM_STYLE_HINTS)
            ideal_lufs = st_spec.target_lufs if st_spec else (-12.5 if is_calm else -9.5)
            changes["target_lufs"] = {"before": spec.target_lufs, "after": ideal_lufs}
            reasons.append(f"Adjusted loudness to {ideal_lufs} LUFS for natural emotional contrast.")

        # 5. Seamless 3-minute arrangement repair
        if any(c.id in ("duration_flow", "emotional_arc") for c in failing):
            rebuilt = build_three_minute_arrangement(
                bpm=spec.master_bpm,
                target_duration_sec=spec.target_duration_sec,
                style_label=style_label,
                vibe_tags=manifest.intake.vibe_tags,
            )
            changes["sections"] = {
                "before": f"{len(manifest.sections)} sections ({analysis.covered_duration_sec:.0f}s)",
                "after": [s.model_dump(mode="json") for s in rebuilt],
            }
            reasons.append(f"Normalized {len(rebuilt)}-section beat grid for seamless {spec.target_duration_sec}s flow.")

        if not changes:
            return None

        # Simulate applying patch on a copy to compute projected Judge score (verifies 1-2 try convergence)
        sim = manifest.model_copy(deep=True)
        self._apply_changes_dict(sim, changes)
        sim_analysis = self.analyze_session(sim)
        sim_judge = self.judge_session(sim, sim_analysis)

        return AIPatchProposal(
            iteration=iteration,
            rationale=" ".join(reasons),
            changes=changes,
            projected_score=sim_judge.score,
            projected_passed=sim_judge.passed,
            applied=False,
        )

    def _apply_changes_dict(self, manifest: SessionManifest, changes: Dict[str, Dict[str, Any]]) -> None:
        for field, diff in changes.items():
            val = diff.get("after")
            if field == "sections" and isinstance(val, list):
                manifest.sections = [ArrangementSection(**item) for item in val]
            elif hasattr(manifest.spec, field):
                setattr(manifest.spec, field, val)

    def _run_gate_and_save(self, manifest: SessionManifest, *, trigger: str) -> SessionManifest:
        manifest.approved_for_render = False
        manifest.override_used = False
        manifest.pending_approval = True

        analysis = self.analyze_session(manifest)
        manifest.analysis = analysis
        manifest.gate_stage = "analyzed"

        judge = self.judge_session(manifest, analysis)
        manifest.judge = judge
        manifest.gate_stage = "judged"

        manifest.refinement_count = min(manifest.max_refinements, manifest.refinement_count + 1)
        proposal = self.propose_ai_update(manifest, analysis, judge, iteration=manifest.refinement_count)
        manifest.ai_patch = proposal
        manifest.gate_stage = "awaiting_approval"

        next_rev = len(manifest.revisions) + 1
        manifest.revisions.append(
            SessionRevision(
                rev=next_rev,
                trigger=trigger,
                gate_stage=manifest.gate_stage,
                judge_score=judge.score,
                approved=False,
            )
        )
        return self.store.save(manifest)

    def patch_session(self, session_id: str, req: SessionPatchRequest) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        # Apply manual spec field edits
        for k, v in (req.spec_updates or {}).items():
            if hasattr(manifest.spec, k) and v is not None:
                setattr(manifest.spec, k, v)

        # Apply partial timeframe section edits (edit/stretch/modify specific section cleanly)
        if req.section_patches:
            sec_by_id = {s.id: s for s in manifest.sections}
            for sp in req.section_patches:
                target = sec_by_id.get(sp.id)
                if target is None:
                    continue
                if sp.name is not None:
                    target.name = sp.name
                if sp.bars is not None:
                    target.bars = max(2, int(sp.bars))
                if sp.energy is not None:
                    target.energy = max(0.0, min(1.0, float(sp.energy)))
                if sp.mood_note is not None:
                    target.mood_note = sp.mood_note
                if sp.lyrics_cue is not None:
                    target.lyrics_cue = sp.lyrics_cue
                if sp.locked is not None:
                    target.locked = bool(sp.locked)
                if sp.start_sec is not None and sp.end_sec is not None and sp.end_sec > sp.start_sec:
                    bar_sec = (60.0 / max(60.0, manifest.spec.master_bpm)) * 4.0
                    target.bars = max(2, int(round((sp.end_sec - sp.start_sec) / bar_sec)))

            manifest.sections = _normalize_sections_timeline(
                manifest.sections,
                manifest.spec.master_bpm,
                manifest.spec.target_duration_sec,
            )
            manifest.spec.target_duration_sec = int(
                round(manifest.sections[-1].end_sec)
            )

        if req.layers is not None:
            manifest.layers = req.layers

        return self._run_gate_and_save(manifest, trigger=req.trigger or "manual_edit")

    def apply_director_command(self, session_id: str, req: DirectorCommandRequest) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        text = str(req.instruction or "").strip()
        if not text:
            raise ValueError("Director instruction cannot be empty.")

        cues = infer_musical_cues_from_text(text, registry=self.registry)
        spec_updates: Dict[str, Any] = {}
        if cues.get("bpm"):
            spec_updates["master_bpm"] = cues["bpm"]
        if cues.get("key"):
            spec_updates["master_key"] = cues["key"]
        if cues.get("duration_sec"):
            spec_updates["target_duration_sec"] = cues["duration_sec"]
        if cues.get("style"):
            spec_updates["style"] = cues["style"]
            st_spec = self.registry.get_style(cues["style"])
            if st_spec:
                spec_updates["target_lufs"] = st_spec.target_lufs
        if cues.get("language"):
            spec_updates["language"] = cues["language"]

        m_lufs = re.search(r"(-\d{1,2}(?:\.\d)?)\s*lufs", text, flags=re.IGNORECASE)
        if m_lufs:
            spec_updates["target_lufs"] = float(m_lufs.group(1))

        # Append expressive vibe instructions into music_prompt without duplicating
        if cues.get("vibe_tags") or len(text.split()) >= 3:
            clean_note = re.sub(r"\s+", " ", text).strip()
            existing = manifest.spec.music_prompt.strip()
            if any(w in text.lower() for w in ("aggressive", "heavy", "distorted", "phonk", "hardstyle", "techno", "fast", "hard")):
                existing = existing.replace("warm, heartfelt, dynamic", "aggressive, heavy, driving")
                if not cues.get("bpm") and not req.instruction.lower().find("bpm") >= 0 and manifest.spec.master_bpm < 128:
                    spec_updates["master_bpm"] = 140.0
            spec_updates["music_prompt"] = f"{existing}, {clean_note}" if existing else clean_note

        # Optional targeted section patch via Director Bar (e.g. "make drop 1 more emotional")
        section_patches = []
        low = text.lower()
        target_sec = None
        if req.target_section_id:
            target_sec = next((s for s in manifest.sections if s.id == req.target_section_id), None)
        else:
            for s in manifest.sections:
                if s.id.replace("_", " ") in low or s.name.lower() in low:
                    target_sec = s
                    break

        if target_sec is not None:
            from studio.models.session import SectionPatchItem

            new_energy = target_sec.energy
            if any(w in low for w in ("soft", "calm", "strip", "intimate", "quiet")):
                new_energy = max(0.2, round(target_sec.energy - 0.15, 2))
            elif any(w in low for w in ("hard", "punch", "bigger", "climax", "heavy", "lift")):
                new_energy = min(1.0, round(target_sec.energy + 0.12, 2))

            new_bars = target_sec.bars
            m_ext = re.search(r"(?:stretch|extend)\s+(?:by\s+)?(\d+)\s*bars?", low)
            if m_ext:
                new_bars = target_sec.bars + int(m_ext.group(1))

            section_patches.append(
                SectionPatchItem(
                    id=target_sec.id,
                    bars=new_bars,
                    energy=new_energy,
                    mood_note=f"{target_sec.mood_note}; Director note: {text[:120]}".strip("; "),
                )
            )

        # Match & verify any free-hand FX request in the Director instruction
        fx_matches = self.fx_engine.match_director_fx_requests(text, sections=manifest.sections)
        if fx_matches:
            for m_fx in fx_matches:
                nodes, ver = self.fx_engine.build_verified_nodes(
                    plugin_id=m_fx.get("plugin_id"),
                    recipe_id=m_fx.get("recipe_id"),
                    scope=m_fx.get("scope") or "full",
                    bpm=manifest.spec.master_bpm,
                    sections=manifest.sections,
                )
                if ver.verified and nodes:
                    if m_fx.get("target") == "vocal":
                        v_layer = next((l for l in manifest.layers if l.kind == "vocal_stem"), None)
                        if v_layer is not None:
                            v_layer.fx_chain.extend(nodes)
                        else:
                            manifest.master_fx.extend(nodes)
                    else:
                        manifest.master_fx.extend(nodes)
            self.store.save(manifest)

        return self.patch_session(
            session_id,
            SessionPatchRequest(
                spec_updates=spec_updates,
                section_patches=section_patches,
                trigger="director_command",
            ),
        )

    def recheck_session(self, session_id: str) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")
        return self._run_gate_and_save(manifest, trigger="manual_recheck")

    def approve_session(self, session_id: str, req: SessionApprovalRequest) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        if req.apply_ai_patch and manifest.ai_patch and manifest.ai_patch.changes and not manifest.ai_patch.applied:
            self._apply_changes_dict(manifest, manifest.ai_patch.changes)
            manifest.ai_patch.applied = True
            manifest.gate_stage = "ai_updated"

        # Re-run fast Analyze & Judge after applying AI patch so approval state reflects final truth
        analysis = self.analyze_session(manifest)
        judge = self.judge_session(manifest, analysis)
        manifest.analysis = analysis
        manifest.judge = judge

        if not judge.passed and not req.override:
            failed = [f"{c.dimension}: {c.message}" for c in judge.checks if not c.passed and c.severity == "fix_required"]
            raise ValueError(
                "Pre-render Judge has unresolved items ("
                + "; ".join(failed or [judge.summary])
                + "). Apply AI Update, edit the flagged fields, or pass override=true to force approval."
            )

        manifest.approved_for_render = True
        manifest.pending_approval = False
        manifest.override_used = bool(req.override and not judge.passed)
        manifest.gate_stage = "approved"
        manifest.revisions.append(
            SessionRevision(
                rev=len(manifest.revisions) + 1,
                trigger="human_approval",
                gate_stage="approved",
                judge_score=judge.score,
                approved=True,
                override_approved=manifest.override_used,
                approval_note=req.note,
            )
        )
        return self.store.save(manifest)

    def render_session(self, session_id: str, req: SessionRenderRequest) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        if not manifest.approved_for_render:
            raise PermissionError(
                "Session is not approved yet. Complete Analyze -> Judge -> AI Update -> Human Approval before starting creation/mixing."
            )

        manifest.gate_stage = "rendering"
        self.store.save(manifest)

        try:
            if callable(self.render_fn):
                result = self.render_fn(manifest, req)
            else:
                result = self._default_render(manifest, req)
        except Exception:
            # Never leave session stuck in rendering; restore approved state cleanly
            manifest.gate_stage = "approved"
            self.store.save(manifest)
            raise

        manifest.artifacts = dict(result.get("artifacts") or manifest.artifacts)
        if result.get("seo_report"):
            manifest.seo_report = result["seo_report"]
        if result.get("metadata_record"):
            manifest.metadata_record = result["metadata_record"]
        manifest.gate_stage = "rendered"
        manifest.revisions.append(
            SessionRevision(
                rev=len(manifest.revisions) + 1,
                trigger="partial_section_render" if req.section_id else "studio_render",
                gate_stage="rendered",
                judge_score=manifest.judge.score if manifest.judge else None,
                approved=True,
                override_approved=manifest.override_used,
                artifacts=manifest.artifacts,
            )
        )
        return self.store.save(manifest)

    def _resolve_fx_target_list(self, manifest: SessionManifest, target_id: str) -> List[Any]:
        tid = str(target_id or "master").strip()
        if tid.lower() == "master":
            return manifest.master_fx
        for layer in manifest.layers:
            if layer.id == tid:
                return layer.fx_chain
        raise ValueError(f"FX target '{tid}' not found (use 'master' or a valid layer id).")

    def attach_fx(
        self,
        session_id: str,
        *,
        target_id: str = "master",
        plugin_id: Optional[str] = None,
        recipe_id: Optional[str] = None,
        params: Optional[Dict[str, Any]] = None,
        scope: str = "full",
        label: Optional[str] = None,
    ) -> Tuple[SessionManifest, List[Dict[str, Any]], Dict[str, Any]]:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        target_list = self._resolve_fx_target_list(manifest, target_id)
        nodes, ver = self.fx_engine.build_verified_nodes(
            plugin_id=plugin_id,
            recipe_id=recipe_id,
            params=params,
            scope=scope,
            label=label,
            bpm=manifest.spec.master_bpm,
            sections=manifest.sections,
        )
        if not ver.verified:
            raise ValueError(ver.summary)

        target_list.extend(nodes)
        updated = self._run_gate_and_save(manifest, trigger=f"fx_attach:{target_id}")
        return updated, [n.model_dump(mode="json") for n in nodes], ver.model_dump(mode="json")

    def update_fx(
        self,
        session_id: str,
        fx_id: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        scope: Optional[str] = None,
        enabled: Optional[bool] = None,
        label: Optional[str] = None,
    ) -> Tuple[SessionManifest, Dict[str, Any], Dict[str, Any]]:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        found_node = None
        for chain in [manifest.master_fx, *(l.fx_chain for l in manifest.layers)]:
            for node in chain:
                if node.id == fx_id:
                    found_node = node
                    break
            if found_node is not None:
                break
        if found_node is None:
            raise FileNotFoundError(f"FX node '{fx_id}' not found in session '{session_id}'.")

        merged_params = dict(found_node.params)
        if params is not None:
            merged_params.update(params)
        new_scope = (scope if scope is not None else found_node.scope).strip().lower()

        ver, norm_steps = self.fx_engine.verify_steps(
            [(found_node.plugin_id, merged_params)],
            scope=new_scope,
            bpm=manifest.spec.master_bpm,
            sections=manifest.sections,
        )
        if not ver.verified:
            raise ValueError(ver.summary)

        found_node.params = norm_steps[0][1]
        found_node.scope = new_scope
        if enabled is not None:
            found_node.enabled = bool(enabled)
        if label is not None and label.strip():
            found_node.label = label.strip()
        found_node.verified = True
        found_node.verification_notes = ver.summary

        updated = self._run_gate_and_save(manifest, trigger=f"fx_update:{fx_id}")
        return updated, found_node.model_dump(mode="json"), ver.model_dump(mode="json")

    def remove_fx(self, session_id: str, fx_id: str) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        removed = False
        for chain in [manifest.master_fx, *(l.fx_chain for l in manifest.layers)]:
            for i, node in enumerate(chain):
                if node.id == fx_id:
                    chain.pop(i)
                    removed = True
                    break
            if removed:
                break
        if not removed:
            raise FileNotFoundError(f"FX node '{fx_id}' not found in session '{session_id}'.")

        return self._run_gate_and_save(manifest, trigger=f"fx_remove:{fx_id}")

    def reorder_fx(self, session_id: str, target_id: str, ordered_ids: List[str]) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        target_list = self._resolve_fx_target_list(manifest, target_id)
        by_id = {n.id: n for n in target_list}
        reordered = [by_id[i] for i in ordered_ids if i in by_id]
        remaining = [n for n in target_list if n.id not in set(ordered_ids)]
        target_list[:] = reordered + remaining
        return self._run_gate_and_save(manifest, trigger=f"fx_reorder:{target_id}")

    def get_dirty_status(self, session_id: str) -> Dict[str, Any]:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")
        return self.flow_engine.get_dirty_status(manifest)

    def render_preview(self, session_id: str, req: SessionPreviewRequest) -> Dict[str, Any]:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")
        return self.flow_engine.render_preview_clip(manifest, req)

    def resolve_audio_file(
        self,
        session_id: str,
        *,
        rev: Optional[int] = None,
        preview: Optional[str] = None,
        prefer_mp3: bool = False,
    ) -> Path:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        if preview:
            safe_name = Path(preview).name
            cdir = self.flow_engine.cache_dir(manifest.base_slug).resolve()
            cand = (cdir / safe_name).resolve()
            if cdir in cand.parents and cand.is_file():
                return cand
            raise FileNotFoundError(f"Preview clip '{safe_name}' not found.")

        artifacts = manifest.artifacts
        if rev is not None:
            match = next((r for r in manifest.revisions if r.rev == int(rev) and r.artifacts), None)
            if match is None:
                # Also match by artifact version number
                match = next(
                    (r for r in manifest.revisions if int(r.artifacts.get("version") or -1) == int(rev)),
                    None,
                )
            if match is None:
                raise FileNotFoundError(f"Revision/version {rev} has no audio artifact.")
            artifacts = match.artifacts

        keys = ("mp3", "master_wav", "raw_wav") if prefer_mp3 else ("master_wav", "mp3", "raw_wav")
        for k in keys:
            fp_str = str(artifacts.get(k) or "").strip()
            if fp_str and Path(fp_str).is_file():
                return Path(fp_str).resolve()
        raise FileNotFoundError(f"No rendered audio file found for session '{session_id}'.")

    def _generate_base_wav(self, manifest: SessionManifest, req: SessionRenderRequest) -> Path:
        if callable(self.base_generator_fn):
            return Path(self.base_generator_fn(manifest, req))

        vocal_layers = [l for l in manifest.layers if l.kind == "vocal_stem" and l.source_path]
        if manifest.spec.workflow_intent == "mashup" or len(vocal_layers) >= 2:
            slots = [
                VocalSourceSlot(
                    source_path=str(l.source_path),
                    label=l.label,
                    role="lead_vocal" if i == 0 else "hook_vocal",
                    use_stem="vocals",
                    start_sec=l.start_sec,
                    end_sec=l.end_sec,
                    target_offset_sec=l.target_offset_sec,
                    gain_db=l.gain_db,
                    detected_bpm=l.detected_bpm,
                    detected_key=l.detected_key,
                    lyrics_snippet=l.lyrics_snippet,
                )
                for i, l in enumerate(vocal_layers)
            ]
            mreq = MashupRenderRequest(
                title=manifest.spec.title,
                slug=manifest.base_slug,
                style=manifest.spec.style,
                language=manifest.spec.language,
                master_bpm=manifest.spec.master_bpm,
                master_key=manifest.spec.master_key,
                backing_mode="source_instrumental",
                custom_lyrics=manifest.spec.lyrics_text,
                sources=slots,
                extract_stems_if_missing=req.extract_stems_if_missing,
                auto_generate_seo=False,
                auto_embed_metadata=False,
                export_mp3=False,
                cover_path=manifest.spec.cover_path,
            )
            res = self.mashup_service.render_mashup(mreq, llm_fn=self.llm_fn)
            return Path(res["artifacts"]["raw_wav"])

        from studio.models.agent_state import TrackSpec
        from studio.orchestrator.studio_adapter import StudioAdapter

        adapter = StudioAdapter(output_dir=self.output_dir)
        spec_obj = TrackSpec(
            mode="remix" if manifest.spec.workflow_intent == "remix" else "create",
            slug=manifest.base_slug,
            title=manifest.spec.title,
            style=manifest.spec.style,
            bpm=int(round(manifest.spec.master_bpm)),
            duration=int(manifest.spec.target_duration_sec),
            key=manifest.spec.master_key,
            target_lufs=float(manifest.spec.target_lufs),
            lang=manifest.spec.language,
            voice_type="male" if manifest.spec.voice_type == "instrumental" else manifest.spec.voice_type,
            voice_description=manifest.spec.voice_description,
            prompt=manifest.spec.music_prompt,
            lyrics_text=manifest.spec.lyrics_text,
            video_mode=manifest.spec.video_mode,
            cover_path=manifest.spec.cover_path,
            input_audio_path=vocal_layers[0].source_path if vocal_layers else None,
        )
        lyrics_dir = getattr(self, "lyrics_dir", None) or (self.output_dir.parent / "lyrics")
        lyrics_dir_path = Path(lyrics_dir)
        lyrics_dir_path.mkdir(parents=True, exist_ok=True)
        lyrics_path = lyrics_dir_path / f"{manifest.base_slug}.txt"
        if (spec_obj.lyrics_text or "").strip():
            lyrics_path.write_text(spec_obj.lyrics_text, encoding="utf-8")

        for meth_name in ("render_audio", "run_audio", "execute_audio"):
            fn = getattr(adapter, meth_name, None)
            if callable(fn):
                art = fn(spec_obj, lyrics_path) if meth_name == "render_audio" else fn(spec_obj)
                if hasattr(art, "model_dump"):
                    art = art.model_dump(mode="json")
                if isinstance(art, dict):
                    for key in ("raw_wav", "master_wav"):
                        if art.get(key) and Path(str(art[key])).is_file():
                            return Path(str(art[key]))
        raise RuntimeError("StudioAdapter did not return a valid base WAV file.")

    def _default_render(self, manifest: SessionManifest, req: SessionRenderRequest) -> Dict[str, Any]:
        defaults_path = self.output_dir.resolve().parent / "data" / "metadata_defaults.json"
        return self.flow_engine.render_incremental_session(
            manifest,
            req,
            base_generator_fn=self._generate_base_wav,
            trend_service=self.trend_service,
            llm_fn=self.llm_fn,
            metadata_defaults_path=defaults_path,
        )
