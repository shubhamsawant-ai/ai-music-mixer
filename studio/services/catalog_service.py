from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


def _apply_versioned_catalog_slug(data, path_hint=None):
    """Returns a shallow copy of a state/track dict with slug='<base>_v<N>' when version > 1."""
    if not isinstance(data, dict):
        return data
    out = dict(data)
    spec = dict(out.get("spec") or {}) if isinstance(out.get("spec"), dict) else None
    raw_slug = (spec.get("slug") if spec else None) or out.get("slug") or ""
    ver = int(
        out.get("current_version")
        or (spec.get("version") if spec else 0)
        or (out.get("artifacts") or {}).get("version")
        or 0
    )
    if ver <= 0 and path_hint is not None:
        p = Path(path_hint)
        parent = p.parent if p.is_file() or p.suffix else p
        m_v = re.match(r"^v(\d+)$", parent.name, flags=re.IGNORECASE)
        if m_v:
            ver = int(m_v.group(1))
            if not raw_slug:
                raw_slug = parent.parent.name
    base = re.sub(r"(?:/v\d+|_v\d+)$", "", str(raw_slug or ""), flags=re.IGNORECASE).strip("_/")
    if ver > 1 and base:
        v_slug = f"{base}_v{ver}"
        if spec is not None:
            spec["slug"] = v_slug
            out["spec"] = spec
        if "slug" in out or spec is None:
            out["slug"] = v_slug
        if not out.get("parent_slug"):
            out["parent_slug"] = base if ver == 2 else f"{base}_v{ver - 1}"
    return out


class CatalogService:
    """
    Relational SQLite catalog (data/studio_catalog.sqlite) isolated from LangGraph's
    binary checkpoint store (data/checkpoints.sqlite).

    Stores queryable track metadata, DSP audio metrics history, online SEO snapshots,
    and TTL-indexed trend research cache.
    """

    def __init__(self, db_path: Path = Path("data/studio_catalog.sqlite")) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS tracks (
                    slug TEXT PRIMARY KEY,
                    thread_id TEXT,
                    parent_thread_id TEXT,
                    parent_slug TEXT,
                    title TEXT NOT NULL,
                    mode TEXT DEFAULT 'create',
                    style TEXT,
                    bpm INTEGER,
                    key_sig TEXT,
                    duration INTEGER DEFAULT 135,
                    lang TEXT DEFAULT 'en',
                    status TEXT DEFAULT 'completed',
                    pre_score REAL,
                    post_score REAL,
                    master_wav TEXT,
                    raw_wav TEXT,
                    video_mp4 TEXT,
                    track_json TEXT,
                    spec_json TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audio_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL,
                    thread_id TEXT,
                    duration_sec REAL,
                    detected_bpm REAL,
                    bpm_delta REAL,
                    onset_density_per_sec REAL,
                    sub_bass_ratio REAL,
                    vocal_mid_ratio REAL,
                    high_air_ratio REAL,
                    rms_db REAL,
                    crest_factor_db REAL,
                    max_silence_gap_sec REAL,
                    drop_to_verse_sub_contrast REAL,
                    recorded_at REAL NOT NULL,
                    FOREIGN KEY (slug) REFERENCES tracks(slug) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS seo_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL,
                    source TEXT NOT NULL,
                    seed_queries_json TEXT DEFAULT '[]',
                    live_keywords_json TEXT DEFAULT '[]',
                    title TEXT,
                    description TEXT,
                    tags TEXT,
                    hashtags TEXT,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (slug) REFERENCES tracks(slug) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS trend_cache (
                    query_key TEXT PRIMARY KEY,
                    raw_signals_json TEXT DEFAULT '{}',
                    brief_json TEXT NOT NULL,
                    fetched_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_tracks_style ON tracks(style);
                CREATE INDEX IF NOT EXISTS idx_tracks_bpm ON tracks(bpm);
                CREATE INDEX IF NOT EXISTS idx_tracks_updated ON tracks(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_metrics_slug ON audio_metrics(slug, recorded_at DESC);
                CREATE INDEX IF NOT EXISTS idx_seo_slug ON seo_snapshots(slug, created_at DESC);
                """
            )
            self._conn.commit()

    @staticmethod
    def _infer_parent_slug(slug: str, parent_thread_id: Optional[str]) -> Optional[str]:
        if parent_thread_id and parent_thread_id.startswith("disk_"):
            return parent_thread_id[5:]
        m = re.match(r"^(.+)_v(\d+)$", slug)
        if m:
            ver = int(m.group(2))
            return m.group(1) if ver <= 2 else f"{m.group(1)}_v{ver - 1}"
        return None

    def upsert_track_from_state(self, state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Syncs a completed or disk-loaded MusicState/track.json dict into SQLite."""
        state = _apply_versioned_catalog_slug(state)
        spec = dict(state.get("spec") or {})
        slug = str(spec.get("slug") or "").strip()
        if not slug:
            return None

        now = time.time()
        artifacts = dict(state.get("artifacts") or {})
        pre_verdict = dict(state.get("pre_verdict") or {})
        post_verdict = dict(state.get("post_verdict") or {})
        metrics = dict(state.get("audio_metrics") or {})
        seo = dict(state.get("seo_report") or {})
        parent_tid = state.get("parent_thread_id")
        parent_slug = state.get("parent_slug") or self._infer_parent_slug(slug, parent_tid)

        with self._lock:
            cur = self._conn.cursor()
            cur.execute("SELECT created_at FROM tracks WHERE slug = ?", (slug,))
            row = cur.fetchone()
            created_at = float(row["created_at"]) if row else now

            cur.execute(
                """
                INSERT INTO tracks (
                    slug, thread_id, parent_thread_id, parent_slug, title, mode, style,
                    bpm, key_sig, duration, lang, status, pre_score, post_score,
                    master_wav, raw_wav, video_mp4, track_json, spec_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    thread_id=excluded.thread_id,
                    parent_thread_id=COALESCE(excluded.parent_thread_id, tracks.parent_thread_id),
                    parent_slug=COALESCE(excluded.parent_slug, tracks.parent_slug),
                    title=excluded.title,
                    mode=excluded.mode,
                    style=excluded.style,
                    bpm=excluded.bpm,
                    key_sig=excluded.key_sig,
                    duration=excluded.duration,
                    lang=excluded.lang,
                    status=excluded.status,
                    pre_score=COALESCE(excluded.pre_score, tracks.pre_score),
                    post_score=COALESCE(excluded.post_score, tracks.post_score),
                    master_wav=COALESCE(excluded.master_wav, tracks.master_wav),
                    raw_wav=COALESCE(excluded.raw_wav, tracks.raw_wav),
                    video_mp4=COALESCE(excluded.video_mp4, tracks.video_mp4),
                    track_json=COALESCE(excluded.track_json, tracks.track_json),
                    spec_json=excluded.spec_json,
                    updated_at=excluded.updated_at
                """,
                (
                    slug,
                    state.get("thread_id"),
                    parent_tid,
                    parent_slug,
                    spec.get("title") or slug,
                    spec.get("mode") or state.get("mode") or "create",
                    spec.get("style"),
                    spec.get("bpm"),
                    spec.get("key"),
                    spec.get("duration", 135),
                    spec.get("lang", "en"),
                    state.get("status", "completed"),
                    pre_verdict.get("score"),
                    post_verdict.get("score"),
                    artifacts.get("master_wav"),
                    artifacts.get("raw_wav"),
                    artifacts.get("video_mp4"),
                    artifacts.get("track_json"),
                    json.dumps(spec, ensure_ascii=False),
                    created_at,
                    now,
                ),
            )

            if metrics and metrics.get("detected_bpm") is not None:
                cur.execute(
                    """
                    INSERT INTO audio_metrics (
                        slug, thread_id, duration_sec, detected_bpm, bpm_delta,
                        onset_density_per_sec, sub_bass_ratio, vocal_mid_ratio,
                        high_air_ratio, rms_db, crest_factor_db,
                        max_silence_gap_sec, drop_to_verse_sub_contrast, recorded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        slug,
                        state.get("thread_id"),
                        metrics.get("duration_sec"),
                        metrics.get("detected_bpm"),
                        metrics.get("bpm_delta"),
                        metrics.get("onset_density_per_sec"),
                        metrics.get("sub_bass_ratio"),
                        metrics.get("vocal_mid_ratio"),
                        metrics.get("high_air_ratio"),
                        metrics.get("rms_db"),
                        metrics.get("crest_factor_db"),
                        metrics.get("max_silence_gap_sec"),
                        metrics.get("drop_to_verse_sub_contrast"),
                        now,
                    ),
                )

            if seo and (seo.get("title") or seo.get("tags")):
                tags_val = ", ".join(seo["tags"]) if isinstance(seo.get("tags"), list) else str(seo.get("tags") or "")
                hashtags_val = (
                    " ".join(seo["hashtags"]) if isinstance(seo.get("hashtags"), list) else str(seo.get("hashtags") or "")
                )
                cur.execute(
                    """
                    INSERT INTO seo_snapshots (
                        slug, source, seed_queries_json, live_keywords_json,
                        title, description, tags, hashtags, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        slug,
                        str(seo.get("source") or "track_json"),
                        json.dumps(seo.get("seed_queries") or [], ensure_ascii=False),
                        json.dumps(seo.get("live_keywords") or [], ensure_ascii=False),
                        seo.get("title"),
                        seo.get("description"),
                        tags_val,
                        hashtags_val,
                        now,
                    ),
                )

            self._conn.commit()
        return self.get_track(slug)

    def backfill_from_output_dir(self, output_dir: Path = Path("output")) -> int:
        """Indexes existing output/*/track.json files into the SQLite catalog."""
        root = Path(output_dir)
        if not root.exists():
            return 0
        count = 0
        for track_json in sorted(root.rglob("track.json")):
            try:
                data = json.loads(track_json.read_text(encoding="utf-8"))
                data = _apply_versioned_catalog_slug(data, path_hint=track_json)
            except (OSError, json.JSONDecodeError):
                continue
            slug = (data.get("spec") or {}).get("slug") or track_json.parent.name
            spec = dict(data.get("spec") or {})
            spec.setdefault("slug", slug)
            spec.setdefault("title", data.get("title") or slug.replace("_", " ").title())
            data["spec"] = spec
            data.setdefault("thread_id", f"disk_{slug}")
            artifacts = dict(data.get("artifacts") or {})
            artifacts.setdefault("track_json", str(track_json))
            data["artifacts"] = artifacts
            if self.upsert_track_from_state(data):
                count += 1
        return count

    def list_tracks(
        self,
        style: Optional[str] = None,
        min_bpm: Optional[int] = None,
        max_bpm: Optional[int] = None,
        min_score: Optional[float] = None,
        q: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if style:
            clauses.append("style = ?")
            params.append(style)
        if min_bpm is not None:
            clauses.append("bpm >= ?")
            params.append(min_bpm)
        if max_bpm is not None:
            clauses.append("bpm <= ?")
            params.append(max_bpm)
        if min_score is not None:
            clauses.append("COALESCE(post_score, pre_score, 0) >= ?")
            params.append(min_score)
        if q:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(slug) LIKE ? OR LOWER(COALESCE(style, '')) LIKE ?)")
            like = f"%{q.lower().strip()}%"
            params.extend([like, like, like])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM tracks {where} ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(limit, 500)))

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_track(r) for r in rows]

    def get_track(self, slug: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tracks WHERE slug = ?", (slug,)).fetchone()
            if not row:
                return None
            m_row = self._conn.execute(
                "SELECT * FROM audio_metrics WHERE slug = ? ORDER BY recorded_at DESC LIMIT 1",
                (slug,),
            ).fetchone()
            s_row = self._conn.execute(
                "SELECT * FROM seo_snapshots WHERE slug = ? ORDER BY created_at DESC LIMIT 1",
                (slug,),
            ).fetchone()

        track = self._row_to_track(row)
        track["latest_metrics"] = dict(m_row) if m_row else None
        if s_row:
            seo = dict(s_row)
            seo["seed_queries"] = json.loads(seo.pop("seed_queries_json", "[]") or "[]")
            seo["live_keywords"] = json.loads(seo.pop("live_keywords_json", "[]") or "[]")
            track["latest_seo"] = seo
        else:
            track["latest_seo"] = None
        return track

    def compare_versions(self, slug: str, other_slug: Optional[str] = None) -> Dict[str, Any]:
        """Returns side-by-side TrackSpec & DSP audio metric deltas between two versions."""
        target = self.get_track(slug)
        if not target:
            raise KeyError(f"Track '{slug}' not found in catalog.")

        baseline_slug = other_slug or target.get("parent_slug")
        baseline = self.get_track(baseline_slug) if baseline_slug else None
        if not baseline:
            raise KeyError(
                f"No comparison version found for '{slug}'. Pass ?other=<slug> explicitly."
            )

        m_new = target.get("latest_metrics") or {}
        m_old = baseline.get("latest_metrics") or {}
        metric_keys = (
            "detected_bpm",
            "bpm_delta",
            "onset_density_per_sec",
            "sub_bass_ratio",
            "vocal_mid_ratio",
            "high_air_ratio",
            "rms_db",
            "crest_factor_db",
            "max_silence_gap_sec",
        )
        metric_deltas: Dict[str, Optional[float]] = {}
        for k in metric_keys:
            if m_new.get(k) is not None and m_old.get(k) is not None:
                metric_deltas[k] = round(float(m_new[k]) - float(m_old[k]), 4)
            else:
                metric_deltas[k] = None

        return {
            "baseline": baseline,
            "target": target,
            "metric_deltas": metric_deltas,
        }

    def save_seo_snapshot(self, slug: str, snapshot: Dict[str, Any]) -> int:
        now = time.time()
        tags_val = ", ".join(snapshot["tags"]) if isinstance(snapshot.get("tags"), list) else str(snapshot.get("tags") or "")
        hashtags_val = (
            " ".join(snapshot["hashtags"]) if isinstance(snapshot.get("hashtags"), list) else str(snapshot.get("hashtags") or "")
        )
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                INSERT INTO seo_snapshots (
                    slug, source, seed_queries_json, live_keywords_json,
                    title, description, tags, hashtags, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    slug,
                    str(snapshot.get("source") or "online_only"),
                    json.dumps(snapshot.get("seed_queries") or [], ensure_ascii=False),
                    json.dumps(snapshot.get("live_keywords") or [], ensure_ascii=False),
                    snapshot.get("title"),
                    snapshot.get("description"),
                    tags_val,
                    hashtags_val,
                    now,
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_cached_trend(self, query_key: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT raw_signals_json, brief_json, fetched_at, expires_at FROM trend_cache WHERE query_key = ?",
                (query_key.lower().strip(),),
            ).fetchone()
        if not row or float(row["expires_at"]) < now:
            return None
        return {
            "raw_signals": json.loads(row["raw_signals_json"] or "{}"),
            "brief": json.loads(row["brief_json"]),
            "fetched_at": row["fetched_at"],
            "expires_at": row["expires_at"],
        }

    def set_cached_trend(
        self,
        query_key: str,
        raw_signals: Any,
        brief: Dict[str, Any],
        ttl_hours: int = 24,
    ) -> None:
        now = time.time()
        expires = now + max(1, ttl_hours) * 3600
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trend_cache (query_key, raw_signals_json, brief_json, fetched_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(query_key) DO UPDATE SET
                    raw_signals_json=excluded.raw_signals_json,
                    brief_json=excluded.brief_json,
                    fetched_at=excluded.fetched_at,
                    expires_at=excluded.expires_at
                """,
                (
                    query_key.lower().strip(),
                    json.dumps(raw_signals, ensure_ascii=False),
                    json.dumps(brief, ensure_ascii=False),
                    now,
                    expires,
                ),
            )
            self._conn.commit()

    def delete_track(self, slug: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM tracks WHERE slug = ?", (slug,))
            self._conn.commit()
            return cur.rowcount > 0

    @staticmethod
    def _row_to_track(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["spec"] = json.loads(d.pop("spec_json", "{}") or "{}")
        return d

    def close(self) -> None:
        with self._lock:
            self._conn.close()
