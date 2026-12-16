from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import List, Optional

from studio.models.session import SessionManifest, utc_now_iso


class SessionStore:
    """
    Thread-safe Single Source of Truth store anchored at `output/<base_slug>/session.json`.
    Uses atomic temp-file replacement to prevent partial writes.
    """

    def __init__(self, output_dir: Path = Path("output")) -> None:
        self._lock = threading.RLock()
        self.output_dir = Path(output_dir)

    def manifest_path(self, base_slug: str) -> Path:
        return self.output_dir / base_slug / "session.json"

    def save(self, manifest: SessionManifest) -> SessionManifest:
        with self._lock:
            manifest.updated_at = utc_now_iso()
            dest = self.manifest_path(manifest.base_slug)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(manifest.model_dump(mode="json"), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, dest)
            return manifest

    def list_sessions(self) -> List[SessionManifest]:
        with self._lock:
            if not self.output_dir.is_dir():
                return []
            items: List[SessionManifest] = []
            for fp in self.output_dir.glob("*/session.json"):
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    items.append(SessionManifest(**raw))
                except Exception:
                    continue
            items.sort(key=lambda m: m.updated_at or "", reverse=True)
            return items

    def get(self, session_id_or_slug: str) -> Optional[SessionManifest]:
        key = str(session_id_or_slug or "").strip()
        if not key:
            return None
        with self._lock:
            direct = self.manifest_path(key)
            if direct.is_file():
                try:
                    return SessionManifest(**json.loads(direct.read_text(encoding="utf-8")))
                except Exception:
                    pass
            for m in self.list_sessions():
                if m.session_id == key or m.base_slug == key:
                    return m
            return None
