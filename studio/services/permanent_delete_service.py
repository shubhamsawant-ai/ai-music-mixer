from __future__ import annotations

import logging
import re
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

logger = logging.getLogger("momentumfx.delete")

_VERSION_SUFFIX_RE = re.compile(r"(?:[_\-\s]+v\d+)+$", flags=re.IGNORECASE)


def canonical_root_slug(raw: Optional[str]) -> str:
    """
    Normalizes any slug, thread_id, or double-versioned name down to its root slug.
    Examples:
      'bandwidth_full_hai_v2_v1' -> 'bandwidth_full_hai'
      'disk_neon_ghats_v3'       -> 'neon_ghats'
    """
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    while s.startswith("disk_"):
        s = s[5:]
    prev: Optional[str] = None
    while s != prev:
        prev = s
        s = _VERSION_SUFFIX_RE.sub("", s).strip("_- ")
    return s if len(s) >= 2 else ""


def _name_matches_root_slug(name: str, root_slug: str) -> bool:
    """Matches exact root slug, any versioned variant (_v1, _v2_v1), or versioned artifact stem."""
    if not root_slug or len(root_slug) < 2:
        return False
    low = str(name or "").strip().lower()
    if not low:
        return False
    if canonical_root_slug(low) == root_slug:
        return True
    pattern = rf"^{re.escape(root_slug)}(?:[_\-]v\d+)+(?:[_\-.]|$)"
    return bool(re.match(pattern, low, flags=re.IGNORECASE))


def _is_strictly_within(child: Path, parent: Path) -> bool:
    """Path-traversal guard: ensures target is strictly inside parent and never equals parent."""
    try:
        c = child.resolve()
        p = parent.resolve()
        return c != p and p in c.parents
    except Exception:
        return False


def _extract_sqlite_paths_and_conns(obj: Any) -> Tuple[List[sqlite3.Connection], List[Path]]:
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


def _extract_state_hints(state: Any) -> Tuple[Set[str], Set[str], Set[str]]:
    """Extracts (root_slugs, linked_thread_ids, track_dirs) from a run state or synced dict."""
    root_slugs: Set[str] = set()
    linked_tids: Set[str] = set()
    track_dirs: Set[str] = set()

    if hasattr(state, "model_dump"):
        state = state.model_dump()
    if not isinstance(state, dict):
        return root_slugs, linked_tids, track_dirs

    spec = state.get("spec") if isinstance(state.get("spec"), dict) else {}
    for raw_s in (
        spec.get("slug"),
        spec.get("base_slug"),
        state.get("slug"),
        state.get("base_slug"),
    ):
        rs = canonical_root_slug(raw_s)
        if rs:
            root_slugs.add(rs)

    for key in (
        "thread_id",
        "parent_thread_id",
        "source_thread_id",
        "regenerated_from",
        "origin_thread_id",
    ):
        val = state.get(key) or spec.get(key)
        if val and isinstance(val, str) and val.strip():
            linked_tids.add(val.strip())

    artifacts = state.get("artifacts") if isinstance(state.get("artifacts"), dict) else {}
    for key in ("base_slug", "slug"):
        rs = canonical_root_slug(artifacts.get(key))
        if rs:
            root_slugs.add(rs)
    if artifacts.get("track_dir"):
        track_dirs.add(str(artifacts["track_dir"]))
    for key in ("master_wav", "raw_wav", "mp3", "video_mp4"):
        fp = artifacts.get(key)
        if fp:
            track_dirs.add(str(Path(str(fp)).parent))

    versions = state.get("versions")
    if isinstance(versions, list):
        for entry in versions:
            if not isinstance(entry, dict):
                continue
            for key in ("slug", "base_slug", "version_slug"):
                rs = canonical_root_slug(entry.get(key))
                if rs:
                    root_slugs.add(rs)
            if entry.get("track_dir"):
                track_dirs.add(str(entry["track_dir"]))
            if entry.get("thread_id"):
                linked_tids.add(str(entry["thread_id"]).strip())

    return root_slugs, linked_tids, track_dirs


def _list_checkpoint_thread_ids(orchestrator: Any) -> Set[str]:
    tids: Set[str] = set()
    conns, paths = _extract_sqlite_paths_and_conns(orchestrator)

    def _scan_conn(conn: sqlite3.Connection) -> None:
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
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


def _delete_from_sqlite(
    obj: Any,
    *,
    thread_ids: Set[str],
    root_slugs: Set[str],
) -> int:
    deleted_rows = 0
    if not thread_ids and not root_slugs:
        return 0

    conns, paths = _extract_sqlite_paths_and_conns(obj)
    lock = getattr(getattr(obj, "checkpointer", None), "lock", None)

    def _purge_conn(conn: sqlite3.Connection) -> int:
        count = 0
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            for tbl in tables:
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                if "thread_id" in cols and thread_ids:
                    placeholders = ",".join("?" for _ in thread_ids)
                    cur = conn.execute(
                        f'DELETE FROM "{tbl}" WHERE thread_id IN ({placeholders})',
                        tuple(thread_ids),
                    )
                    count += max(0, cur.rowcount or 0)

                slug_cols = [c for c in ("slug", "base_slug", "track_slug") if c in cols]
                if slug_cols and root_slugs:
                    for scol in slug_cols:
                        rows = conn.execute(f'SELECT rowid, "{scol}" FROM "{tbl}"').fetchall()
                        kill_rowids = [
                            rid
                            for rid, val in rows
                            if val and any(_name_matches_root_slug(str(val), rs) for rs in root_slugs)
                        ]
                        if kill_rowids:
                            placeholders = ",".join("?" for _ in kill_rowids)
                            cur = conn.execute(
                                f'DELETE FROM "{tbl}" WHERE rowid IN ({placeholders})',
                                tuple(kill_rowids),
                            )
                            count += max(0, cur.rowcount or 0)
            conn.commit()
        except Exception:
            logger.debug("SQLite purge error on %s", type(obj).__name__, exc_info=True)
        return count

    if conns:
        for c in conns:
            if lock is not None:
                with lock:
                    deleted_rows += _purge_conn(c)
            else:
                deleted_rows += _purge_conn(c)
    else:
        for p in paths:
            try:
                with sqlite3.connect(str(p)) as c:
                    deleted_rows += _purge_conn(c)
            except Exception:
                pass
    return deleted_rows


def _scan_catalog_lineage(
    catalog: Any,
    seed_tids: Set[str],
    seed_slugs: Set[str],
) -> Tuple[Set[str], Set[str]]:
    """Finds any additional thread_ids and root_slugs linked in the catalog SQLite DB."""
    found_tids: Set[str] = set()
    found_slugs: Set[str] = set()
    conns, paths = _extract_sqlite_paths_and_conns(catalog)

    def _inspect(conn: sqlite3.Connection) -> None:
        try:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            for tbl in tables:
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                has_tid = "thread_id" in cols
                slug_cols = [c for c in ("slug", "base_slug", "track_slug") if c in cols]
                if not has_tid and not slug_cols:
                    continue
                sel_cols = (["thread_id"] if has_tid else []) + slug_cols
                cols_sql = ", ".join(f'"{c}"' for c in sel_cols)
                q = f'SELECT {cols_sql} FROM "{tbl}"'
                for row in conn.execute(q).fetchall():
                    row_tid = str(row[0]).strip() if has_tid and row[0] else ""
                    row_slugs = [
                        canonical_root_slug(v)
                        for v in (row[1:] if has_tid else row)
                        if v
                    ]
                    row_slugs = [rs for rs in row_slugs if rs]
                    matched = (row_tid in seed_tids) or any(rs in seed_slugs for rs in row_slugs)
                    if matched:
                        if row_tid:
                            found_tids.add(row_tid)
                        found_slugs.update(row_slugs)
        except Exception:
            pass

    if conns:
        for c in conns:
            _inspect(c)
    else:
        for p in paths:
            try:
                with sqlite3.connect(str(p)) as c:
                    _inspect(c)
            except Exception:
                pass

    return found_tids, found_slugs


class PermanentDeleteService:
    """
    Permanently deletes a run and ALL related versions (nested v1..vN, legacy flat *_vN,
    double-versioned *_vN_vM, sibling/regenerated threads, checkpoints, catalog rows,
    synced overrides, and generated lyrics) while keeping vocal/ and cover_image/ safe.
    """

    def __init__(
        self,
        *,
        orchestrator: Any,
        output_dir: Path,
        lyrics_dir: Optional[Path] = None,
        catalog: Any = None,
        load_disk_run: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
        read_overrides: Optional[Callable[[], Dict[str, Any]]] = None,
        write_overrides: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.output_dir = Path(output_dir)
        deps_lyrics = getattr(getattr(orchestrator, "deps", None), "lyrics_dir", None)
        self.lyrics_dir = Path(lyrics_dir) if lyrics_dir else (Path(deps_lyrics) if deps_lyrics else None)
        self.catalog = catalog
        self.load_disk_run = load_disk_run
        self.read_overrides = read_overrides
        self.write_overrides = write_overrides

    def _safe_get_state(self, tid: str) -> Dict[str, Any]:
        try:
            snap = self.orchestrator.get_state(tid)
            if isinstance(snap, dict) and isinstance(snap.get("values"), dict):
                return dict(snap["values"])
        except Exception:
            pass
        return {}

    def collect_lineage(self, target_thread_id: str) -> Dict[str, Any]:
        target_tid = str(target_thread_id or "").strip()
        related_tids: Set[str] = {target_tid}
        root_slugs: Set[str] = set()
        recorded_dirs: Set[str] = set()
        exists_anywhere = False

        if target_tid.startswith("disk_"):
            rs = canonical_root_slug(target_tid)
            if rs:
                root_slugs.add(rs)

        # Seed from target orchestrator state & disk run
        st0 = self._safe_get_state(target_tid)
        if st0:
            exists_anywhere = True
            s0, t0, d0 = _extract_state_hints(st0)
            root_slugs.update(s0)
            related_tids.update(t0)
            recorded_dirs.update(d0)

        if callable(self.load_disk_run):
            try:
                dr0 = self.load_disk_run(target_tid)
                if dr0:
                    exists_anywhere = True
                    s0, t0, d0 = _extract_state_hints(dr0)
                    root_slugs.update(s0)
                    related_tids.update(t0)
                    recorded_dirs.update(d0)
            except Exception:
                pass

        store = self.read_overrides() if callable(self.read_overrides) else {}
        synced_map = store.get("synced_by_thread") if isinstance(store, dict) else {}
        if not isinstance(synced_map, dict):
            synced_map = {}

        if target_tid in synced_map:
            exists_anywhere = True
            s0, t0, d0 = _extract_state_hints(synced_map[target_tid])
            root_slugs.update(s0)
            related_tids.update(t0)
            recorded_dirs.update(d0)

        # Gather all known candidate threads across checkpoints & overrides
        all_known_tids: Set[str] = set(synced_map.keys()) | _list_checkpoint_thread_ids(self.orchestrator)

        # Fixed-point BFS expansion so "versions of related versions" are fully swept
        for _ in range(6):
            before_t = len(related_tids)
            before_s = len(root_slugs)

            # 1. Check catalog rows
            c_tids, c_slugs = _scan_catalog_lineage(self.catalog, related_tids, root_slugs)
            if c_tids or c_slugs:
                exists_anywhere = True
            related_tids.update(c_tids)
            root_slugs.update(c_slugs)

            # 2. Check synced_by_thread entries
            for cand_tid, syn in synced_map.items():
                s_h, t_h, d_h = _extract_state_hints(syn)
                cand_root = canonical_root_slug(cand_tid) if cand_tid.startswith("disk_") else ""
                if (
                    cand_tid in related_tids
                    or (cand_root and cand_root in root_slugs)
                    or bool(s_h & root_slugs)
                    or bool(t_h & related_tids)
                ):
                    related_tids.add(cand_tid)
                    root_slugs.update(s_h)
                    if cand_root:
                        root_slugs.add(cand_root)
                    related_tids.update(t_h)
                    recorded_dirs.update(d_h)

            # 3. Check all orchestrator checkpointed threads
            for cand_tid in all_known_tids:
                cand_root = canonical_root_slug(cand_tid) if cand_tid.startswith("disk_") else ""
                if cand_root and cand_root in root_slugs:
                    related_tids.add(cand_tid)
                st = self._safe_get_state(cand_tid)
                if not st:
                    continue
                s_h, t_h, d_h = _extract_state_hints(st)
                if (
                    cand_tid in related_tids
                    or bool(s_h & root_slugs)
                    or bool(t_h & related_tids)
                ):
                    related_tids.add(cand_tid)
                    root_slugs.update(s_h)
                    related_tids.update(t_h)
                    recorded_dirs.update(d_h)

            # 4. Also add synthetic disk_<root_slug> IDs
            for rs in list(root_slugs):
                related_tids.add(f"disk_{rs}")

            if len(related_tids) == before_t and len(root_slugs) == before_s:
                break

        # Discover all matching disk paths strictly inside output_dir
        output_targets: List[Path] = []
        seen_resolved: Set[Path] = set()
        if self.output_dir.is_dir():
            out_root = self.output_dir.resolve()
            # Direct scan of output_dir children catches:
            #   output/<root_slug>/ (and all nested v1..vN inside it)
            #   output/<root_slug>_v1/, output/<root_slug>_v2_v1/ (legacy flat & version-of-version)
            #   any loose versioned files directly in output/
            for child in sorted(out_root.iterdir()):
                if any(_name_matches_root_slug(child.stem if child.is_file() else child.name, rs) for rs in root_slugs):
                    r = child.resolve()
                    if _is_strictly_within(r, out_root) and r not in seen_resolved:
                        seen_resolved.add(r)
                        output_targets.append(r)
                        exists_anywhere = True

            # Also include any explicitly recorded track_dir strictly inside output_dir
            for raw_dir in sorted(recorded_dirs):
                if not raw_dir:
                    continue
                dp = Path(raw_dir)
                if not dp.is_absolute():
                    dp = (out_root.parent / dp).resolve()
                else:
                    dp = dp.resolve()
                if dp.exists() and _is_strictly_within(dp, out_root):
                    # If already covered by a parent directory in seen_resolved, skip duplicate
                    if any(parent in dp.parents or parent == dp for parent in seen_resolved):
                        continue
                    seen_resolved.add(dp)
                    output_targets.append(dp)
                    exists_anywhere = True

        # Discover matching generated lyrics files strictly inside lyrics_dir
        lyrics_targets: List[Path] = []
        if self.lyrics_dir and self.lyrics_dir.is_dir() and root_slugs:
            lyr_root = self.lyrics_dir.resolve()
            for child in sorted(lyr_root.iterdir()):
                if child.is_file() and any(_name_matches_root_slug(child.stem, rs) for rs in root_slugs):
                    r = child.resolve()
                    if _is_strictly_within(r, lyr_root):
                        lyrics_targets.append(r)

        return {
            "exists": exists_anywhere,
            "thread_id": target_tid,
            "root_slugs": sorted(root_slugs),
            "related_thread_ids": sorted(related_tids),
            "output_targets": output_targets,
            "lyrics_targets": lyrics_targets,
        }

    def permanent_delete(self, target_thread_id: str) -> Dict[str, Any]:
        lineage = self.collect_lineage(target_thread_id)
        if not lineage["exists"]:
            raise FileNotFoundError(f"Run '{target_thread_id}' not found.")

        related_tids = set(lineage["related_thread_ids"])
        root_slugs = set(lineage["root_slugs"])

        # 1. Delete all output version folders & files strictly inside output_dir
        deleted_output_paths: List[str] = []
        for p in lineage["output_targets"]:
            if not p.exists() or not _is_strictly_within(p, self.output_dir):
                continue
            try:
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink(missing_ok=True)
                deleted_output_paths.append(str(p))
            except Exception:
                logger.exception("Failed deleting output path %s", p)

        # Clean up any empty parent folder left inside output_dir (e.g. if only nested vdir was targeted)
        if self.output_dir.is_dir():
            for rs in root_slugs:
                parent_cand = (self.output_dir / rs).resolve()
                if parent_cand.is_dir() and _is_strictly_within(parent_cand, self.output_dir):
                    try:
                        if not any(parent_cand.iterdir()):
                            parent_cand.rmdir()
                    except Exception:
                        pass

        # 2. Delete matching generated lyrics files strictly inside lyrics_dir
        deleted_lyrics_files: List[str] = []
        if self.lyrics_dir:
            for p in lineage["lyrics_targets"]:
                if p.is_file() and _is_strictly_within(p, self.lyrics_dir):
                    try:
                        p.unlink(missing_ok=True)
                        deleted_lyrics_files.append(str(p))
                    except Exception:
                        logger.debug("Could not delete lyrics file %s", p, exc_info=True)

        # 3. Delete all related threads from LangGraph SQLite checkpoints
        deleted_checkpoint_rows = _delete_from_sqlite(
            self.orchestrator,
            thread_ids=related_tids,
            root_slugs=root_slugs,
        )

        # 4. Delete all related runs & version entries from Catalog DB
        deleted_catalog_rows = 0
        if self.catalog is not None:
            for tid in related_tids:
                for meth in ("delete_run", "delete_thread", "delete_track"):
                    fn = getattr(self.catalog, meth, None)
                    if callable(fn):
                        try:
                            fn(tid)
                        except Exception:
                            pass
            for rs in root_slugs:
                for meth in ("delete_by_slug", "delete_track"):
                    fn = getattr(self.catalog, meth, None)
                    if callable(fn):
                        try:
                            fn(rs)
                        except Exception:
                            pass
            deleted_catalog_rows += _delete_from_sqlite(
                self.catalog,
                thread_ids=related_tids,
                root_slugs=root_slugs,
            )

        # 5. Purge overrides / synced_by_thread / cover_by_thread entries
        deleted_override_keys = 0
        if callable(self.read_overrides) and callable(self.write_overrides):
            store = self.read_overrides()
            if isinstance(store, dict):
                modified = False
                for section_key, section_val in list(store.items()):
                    if not isinstance(section_val, dict):
                        continue
                    for k in list(section_val.keys()):
                        k_str = str(k)
                        val = section_val.get(k)
                        val_slugs, val_tids, _ = _extract_state_hints(val)
                        should_drop = (
                            k_str in related_tids
                            or any(_name_matches_root_slug(k_str, rs) for rs in root_slugs)
                            or bool(val_slugs & root_slugs)
                            or bool(val_tids & related_tids)
                        )
                        if should_drop:
                            del section_val[k]
                            deleted_override_keys += 1
                            modified = True
                if modified:
                    self.write_overrides(store)

        return {
            "deleted": True,
            "thread_id": target_thread_id,
            "root_slugs": sorted(root_slugs),
            "deleted_thread_ids": sorted(related_tids),
            "deleted_output_paths": deleted_output_paths,
            "deleted_lyrics_files": deleted_lyrics_files,
            "deleted_checkpoint_rows": deleted_checkpoint_rows,
            "deleted_catalog_rows": deleted_catalog_rows,
            "deleted_override_keys": deleted_override_keys,
        }
