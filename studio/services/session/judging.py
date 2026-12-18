"""Score a session and propose AI changes."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from studio.constants.session_gate_constants import CALM_STYLE_HINTS, SECTION_MARKER_RE
from studio.models.session import (
    AIPatchProposal,
    AnalysisReport,
    ArrangementSection,
    JudgeCheckItem,
    JudgeReport,
    SessionManifest,
)
from studio.orchestrator.ai_assistant import prepare_lyric_prompt, suggest_lyrics
from studio.services.reference_intake_service import (
    build_three_minute_arrangement,
    contains_raw_url,
    sanitize_title_and_slug,
)

logger = logging.getLogger("momentumfx.gate")


class SessionJudgingMixin:
    """Score a session and propose AI changes."""

    def judge_session(self, manifest: SessionManifest, analysis: AnalysisReport) -> JudgeReport:
        spec = manifest.spec
        st_spec = self.registry.get_style(spec.style)
        is_inst = (
            spec.language == "instrumental"
            or spec.voice_type == "instrumental"
            or bool(getattr(spec, "skip_lyrics", False))
        )
        checks: List[JudgeCheckItem] = []

        # 1. URL hygiene
        url_bad = contains_raw_url(spec.title) or contains_raw_url(spec.slug)
        checks.append(
            JudgeCheckItem(
                id="url_hygiene",
                dimension="url_hygiene",
                passed=not url_bad,
                severity="fix_required" if url_bad else "info",
                message="Raw URL detected in Title/Slug."
                if url_bad
                else "Title and slug are clean musical identifiers.",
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
                suggested_fix="Expand prompt with style instrumentation, groove pocket, stereo space, and emotional arc."
                if not p_ok
                else "",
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
            has_markers = bool(SECTION_MARKER_RE.search(spec.lyrics_text))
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
                    suggested_fix="Generate section-aligned lyrics and heartfelt voice description."
                    if not lyr_ok
                    else "",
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
                suggested_fix="Rebuild 7-section emotional arc with intimate breakdown and full drop climax."
                if not arc_ok
                else "",
            )
        )

        # 5. Dynamic headroom (LUFS)
        is_calm = any(k in spec.style.lower() for k in CALM_STYLE_HINTS)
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
                suggested_fix=f"Set target LUFS to {ideal_lufs} for breathable emotional contrast."
                if not lufs_ok
                else "",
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
                suggested_fix="Normalize section bars and timestamps to form one continuous beat-locked flow."
                if not flow_ok
                else "",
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
                suggested_fix="Adjust Master BPM/Key closer to lead vocal stem if stretch sounds tight."
                if not harm_ok
                else "",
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
                    else (
                        "No unverified FX attached."
                        if fx_ok
                        else f"Unverified FX detected: {', '.join(unverified_fx)}"
                    )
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
            base_tags = (
                st_spec.acestep_tags if st_spec else f"{style_label.lower()}, warm analog bass, crisp drums"
            )
            vibe = (
                ", ".join(manifest.intake.vibe_tags)
                if manifest.intake.vibe_tags
                else "soulful, heartfelt, emotional"
            )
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
            if len(lyric_lines) < 4 or not SECTION_MARKER_RE.search(spec.lyrics_text):
                new_title = str(changes.get("title", {}).get("after") or spec.title)
                if callable(self.llm_fn):
                    section_plan = "\n".join(
                        f"[{section.name}] {section.bars} bars"
                        + (f", energy {section.energy:.1f}" if section.energy is not None else "")
                        + (
                            f", cue: {section.lyrics_cue or section.mood_note}"
                            if section.lyrics_cue or section.mood_note
                            else ""
                        )
                        for section in manifest.sections
                    )
                    concept = manifest.intake.clean_concept
                    try:
                        creative_brief = prepare_lyric_prompt(
                            title=new_title,
                            concept=concept,
                            style=spec.style,
                            style_label=style_label,
                            bpm=int(round(spec.master_bpm)),
                            lang=spec.language,
                            language_label=lang_label,
                            voice_type=spec.voice_type,
                            section_plan=section_plan,
                            llm_fn=self.llm_fn,
                        )
                        generation_instruction = (
                            f"Write original, natural lyrics strictly based on this user concept: {concept}\n"
                            f"Title: {new_title}. Style: {style_label}. Language: {lang_label}. "
                            f"Tempo: {int(round(spec.master_bpm))} BPM.\n"
                            f"Follow this section plan in order:\n{section_plan}\n"
                            f"Prepared songwriting brief:\n{creative_brief}"
                        )
                        lyric_result = suggest_lyrics(
                            mood=concept,
                            bpm=int(round(spec.master_bpm)),
                            style=spec.style,
                            lang=spec.language,
                            voice_type=spec.voice_type,
                            instruction=generation_instruction,
                            llm_fn=self.llm_fn,
                        )
                        new_lyrics = str(lyric_result.get("lyrics_text") or "").strip()
                        if new_lyrics:
                            changes["lyrics_text"] = {
                                "before": spec.lyrics_text,
                                "after": new_lyrics,
                            }
                        else:
                            reasons.append("AI lyric generation returned no lyrics; existing lyrics were kept.")
                    except Exception as exc:
                        logger.warning(
                            "AI lyric refinement failed for session %s: %s",
                            manifest.session_id,
                            exc,
                        )
                        reasons.append("AI lyric refinement failed; existing lyrics were kept.")
                else:
                    logger.warning(
                        "AI lyric refinement skipped for session %s because no LLM is configured.",
                        manifest.session_id,
                    )
                    reasons.append("AI lyric refinement was skipped because no LLM is configured.")
            if len(spec.voice_description.strip()) < 8 or "lyrics_text" in changes:
                reasons.append("Added an expressive voice profile and concept-driven section lyrics.")

        # 4. Rebalance dynamic headroom (LUFS)
        if any(c.id == "dynamic_headroom" for c in failing):
            is_calm = any(k in spec.style.lower() for k in CALM_STYLE_HINTS)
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
            reasons.append(
                f"Normalized {len(rebuilt)}-section beat grid for seamless {spec.target_duration_sec}s flow."
            )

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
