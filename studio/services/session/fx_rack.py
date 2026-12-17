"""Attach, update, remove and reorder session effects."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from studio.models.session import (
    SessionManifest,
)

logger = logging.getLogger("momentumfx.gate")


class SessionFxRackMixin:
    """Attach, update, remove and reorder session effects."""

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
