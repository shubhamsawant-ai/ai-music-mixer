"""Helper functions used by studio.services.track_deletion_service."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, List, Set, Tuple


def is_strictly_within(child: Path, parent: Path) -> bool:
    """Path-traversal guard: ensures target is strictly inside parent and never equals parent."""
    try:
        c = child.resolve()
        p = parent.resolve()
        return c != p and p in c.parents
    except Exception:
        return False


def extract_sqlite_paths_and_conns(obj: Any) -> Tuple[List[sqlite3.Connection], List[Path]]:
    conns: List[sqlite3.Connection] = []
    paths: List[Path] = []
    if obj is None:
        return conns, paths

    candidates = [
        obj,
        getattr(obj, "checkpointer", None),
        getattr(obj, "_checkpointer", None),
        getattr(obj, "saver", None),
        getattr(obj, "store", None),
    ]
    seen_ids: Set[int] = set()
    for target in candidates:
        if target is None or id(target) in seen_ids:
            continue
        seen_ids.add(id(target))

        for attr in ("conn", "_conn", "connection", "_connection"):
            c = getattr(target, attr, None)
            if isinstance(c, sqlite3.Connection) and c not in conns:
                conns.append(c)

        for attr in ("db_path", "_db_path", "sqlite_path", "path"):
            p = getattr(target, attr, None)
            if p:
                pp = Path(str(p))
                if pp.is_file() and pp.suffix.lower() in {".sqlite", ".sqlite3", ".db"} and pp not in paths:
                    paths.append(pp)

    return conns, paths


def list_checkpoint_thread_ids(orchestrator: Any) -> Set[str]:
    tids: Set[str] = set()
    conns, paths = extract_sqlite_paths_and_conns(orchestrator)

    def _scan_conn(conn: sqlite3.Connection) -> None:
        try:
            tables = [
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            ]
            for tbl in tables:
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                if "thread_id" in cols:
                    for (tid,) in conn.execute(f'SELECT DISTINCT thread_id FROM "{tbl}"').fetchall():
                        if tid:
                            tids.add(str(tid))
        except Exception:
            pass

    for c in conns:
        _scan_conn(c)
    if not conns:
        for p in paths:
            try:
                with sqlite3.connect(str(p)) as c:
                    _scan_conn(c)
            except Exception:
                pass
    return tids
