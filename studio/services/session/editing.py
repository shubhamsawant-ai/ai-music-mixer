"""Manual edits, director commands and approval."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict

from studio.helpers.session_gate_helpers import (
    normalize_sections_timeline,
)
from studio.models.session import (
    DawBus,
    DirectorCommandRequest,
    SessionLayer,
    SessionApprovalRequest,
    SessionManifest,
    SessionPatchRequest,
    SessionRevision,
)
from studio.models.daw_mixer_models import DawBusPatch, DawChannelStripPatch
from studio.services.reference_intake_service import (
    infer_musical_cues_from_text,
)

logger = logging.getLogger("momentumfx.gate")


class SessionEditingMixin:
    """Manual edits, director commands and approval."""

    def update_daw_channel_strip(self, session_id: str, layer_id: str, updates: Dict[str, Any]) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        layer_index = next((i for i, layer in enumerate(manifest.layers) if layer.id == layer_id), None)
        if layer_index is None:
            raise FileNotFoundError(f"Session layer '{layer_id}' not found.")
        unknown = set(updates) - DawChannelStripPatch.model_fields.keys()
        if unknown:
            raise ValueError(f"Unsupported channel-strip field(s): {', '.join(sorted(unknown))}.")

        layer = manifest.layers[layer_index]
        manifest.layers[layer_index] = SessionLayer.model_validate({**layer.model_dump(), **updates})
        return self._run_gate_and_save(manifest, trigger=f"daw_channel_update:{layer_id}")

    def update_daw_bus(self, session_id: str, bus_id: str, updates: Dict[str, Any]) -> SessionManifest:
        manifest = self.store.get(session_id)
        if manifest is None:
            raise FileNotFoundError(f"Session '{session_id}' not found.")

        manifest.buses = self.daw_engine.ensure_buses(manifest.buses)
        bus_index = next((i for i, bus in enumerate(manifest.buses) if bus.id == bus_id), None)
        if bus_index is None:
            raise FileNotFoundError(f"DAW bus '{bus_id}' not found.")
        unknown = set(updates) - DawBusPatch.model_fields.keys()
        if unknown:
            raise ValueError(f"Unsupported bus field(s): {', '.join(sorted(unknown))}.")

        bus = manifest.buses[bus_index]
        manifest.buses[bus_index] = DawBus.model_validate({**bus.model_dump(), **updates})
        return self._run_gate_and_save(manifest, trigger=f"daw_bus_update:{bus_id}")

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

            manifest.sections = normalize_sections_timeline(
                manifest.sections,
                manifest.spec.master_bpm,
                manifest.spec.target_duration_sec,
            )
            manifest.spec.target_duration_sec = int(round(manifest.sections[-1].end_sec))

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
            if any(
                w in text.lower()
                for w in ("aggressive", "heavy", "distorted", "phonk", "hardstyle", "techno", "fast", "hard")
            ):
                existing = existing.replace("warm, heartfelt, dynamic", "aggressive, heavy, driving")
                if (
                    not cues.get("bpm")
                    and not req.instruction.lower().find("bpm") >= 0
                    and manifest.spec.master_bpm < 128
                ):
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

        if (
            req.apply_ai_patch
            and manifest.ai_patch
            and manifest.ai_patch.changes
            and not manifest.ai_patch.applied
        ):
            self._apply_changes_dict(manifest, manifest.ai_patch.changes)
            manifest.ai_patch.applied = True
            manifest.gate_stage = "ai_updated"

        # Re-run fast Analyze & Judge after applying AI patch so approval state reflects final truth
        analysis = self.analyze_session(manifest)
        judge = self.judge_session(manifest, analysis)
        manifest.analysis = analysis
        manifest.judge = judge

        if not judge.passed and not req.override:
            failed = [
                f"{c.dimension}: {c.message}"
                for c in judge.checks
                if not c.passed and c.severity == "fix_required"
            ]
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
