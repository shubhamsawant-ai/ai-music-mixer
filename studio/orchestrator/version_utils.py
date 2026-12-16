from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

_VERSION_SUFFIX_RE = re.compile(r"(?:/v\d+|_v\d+)$", flags=re.IGNORECASE)
_VERSION_DIR_RE = re.compile(r"^(?:.+_)?v(\d+)$", flags=re.IGNORECASE)


def strip_version_suffix(slug: str) -> str:
    """Normalizes 'my_track_v5' or 'my_track/v2' -> 'my_track'."""
    cleaned = str(slug or "").strip().strip("/")
    while cleaned and _VERSION_SUFFIX_RE.search(cleaned):
        cleaned = _VERSION_SUFFIX_RE.sub("", cleaned).strip("_/")
    return cleaned or "mfx_track"


def version_folder_name(base_slug: str, version_num: int) -> str:
    """Standard version name: <base_slug>_v<number> (e.g. normal_v2)."""
    base = strip_version_suffix(base_slug)
    return f"{base}_v{max(1, int(version_num or 1))}"


def normalize_cover_filename(raw: Optional[str]) -> Optional[str]:
    val = str(raw or "").strip()
    if not val:
        return None
    if "/" not in val and "\\" not in val:
        return f"cover_image/{val}"
    return val


def resolve_cover_file(
    raw: Optional[str],
    project_root: Path,
    cover_dir: Optional[Path] = None,
) -> Tuple[Optional[str], Optional[Path]]:
    norm = normalize_cover_filename(raw)
    if not norm:
        return None, None

    resolved_cover_dir = (cover_dir or (project_root / "cover_image")).resolve()
    raw_path = Path(str(raw).strip()).expanduser()

    candidates: List[Path] = []
    if raw_path.is_absolute():
        candidates.append(raw_path)
    else:
        candidates.append((project_root / norm).resolve())
        if norm.startswith("cover_image/"):
            candidates.append((resolved_cover_dir / norm[len("cover_image/"):]).resolve())
        candidates.append((resolved_cover_dir / raw_path.name).resolve())

    for cand in candidates:
        if cand.is_file():
            return norm, cand
    return norm, None


def to_output_media_url(file_path: Optional[str], output_dir: Path) -> str:
    """Converts a local file path inside output_dir to a browser-safe /api/output-file/... URL."""
    raw = str(file_path or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    base_out = Path(output_dir).resolve()
    try:
        rel = p.resolve().relative_to(base_out).as_posix()
    except Exception:
        marker = "/output/"
        idx = raw.rfind(marker)
        if idx != -1:
            rel = raw[idx + len(marker) :].lstrip("/")
        elif raw.startswith("output/"):
            rel = raw[len("output/") :].lstrip("/")
        else:
            return ""
    encoded = "/".join(quote(seg, safe="") for seg in rel.split("/") if seg)
    return f"/api/output-file/{encoded}" if encoded else ""


def find_version_artifacts(version_dir: Path, output_dir: Optional[Path] = None) -> Dict[str, str]:
    """Finds master_wav, raw_wav, mp3, video_mp4 and builds ready-to-play URLs."""
    if not version_dir.is_dir():
        return {
            "track_dir": str(version_dir),
            "master_wav": "",
            "raw_wav": "",
            "mp3": "",
            "video_mp4": "",
            "master_url": "",
            "raw_url": "",
            "mp3_url": "",
            "video_url": "",
        }

    def _latest(pattern: str) -> str:
        matches = sorted(version_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        return str(matches[0]) if matches else ""

    master_wav = _latest("*_master.wav")
    raw_wav = _latest("*_raw.wav")
    mp3 = _latest("*.mp3")
    video_mp4 = _latest("*.mp4")

    res = {
        "track_dir": str(version_dir),
        "master_wav": master_wav,
        "raw_wav": raw_wav,
        "mp3": mp3,
        "video_mp4": video_mp4,
        "master_url": to_output_media_url(master_wav, output_dir) if output_dir else "",
        "raw_url": to_output_media_url(raw_wav, output_dir) if output_dir else "",
        "mp3_url": to_output_media_url(mp3, output_dir) if output_dir else "",
        "video_url": to_output_media_url(video_mp4, output_dir) if output_dir else "",
    }
    return res


def discover_versions(output_dir: Path, base_slug: str) -> List[Dict[str, Any]]:
    """
    Scans all versions for a track:
      - output/<base_slug>/<base_slug>_v<N>/  (new standard)
      - output/<base_slug>/v<N>/              (previous v<N> subdirs)
      - output/<base_slug>_v<N>/              (legacy sibling folders)
      - output/<base_slug>/                   (legacy flat v1 audio)
    """
    base = strip_version_suffix(base_slug)
    out_root = Path(output_dir)
    root_dir = out_root / base
    by_ver: Dict[int, Dict[str, Any]] = {}

    def _register(ver_num: int, folder: Path) -> None:
        arts = find_version_artifacts(folder, output_dir=out_root)
        if not any(arts[k] for k in ("master_wav", "raw_wav", "mp3", "video_mp4")):
            return
        candidate = {
            "version": ver_num,
            "label": f"v{ver_num}",
            "folder_name": folder.name,
            "base_slug": base,
            **arts,
        }
        # Prefer newest directory if both v2/ and <base>_v2/ exist for the same number
        if ver_num in by_ver:
            prev_p = Path(by_ver[ver_num]["master_wav"] or by_ver[ver_num]["track_dir"])
            cur_p = Path(arts["master_wav"] or folder)
            if cur_p.exists() and prev_p.exists() and cur_p.stat().st_mtime < prev_p.stat().st_mtime:
                return
        by_ver[ver_num] = candidate

    # 1. Subdirectories inside output/<base_slug>/
    if root_dir.is_dir():
        for child in root_dir.iterdir():
            if not child.is_dir():
                continue
            m = _VERSION_DIR_RE.match(child.name)
            if m:
                _register(int(m.group(1)), child)

        # Legacy flat files directly inside output/<base_slug>/
        if 1 not in by_ver:
            _register(1, root_dir)

    # 2. Legacy sibling directories output/<base_slug>_v<N>/
    if out_root.is_dir():
        sib_re = re.compile(rf"^{re.escape(base)}_v(\d+)$", flags=re.IGNORECASE)
        for child in out_root.iterdir():
            if not child.is_dir():
                continue
            m = sib_re.match(child.name)
            if m:
                _register(int(m.group(1)), child)

    return [by_ver[k] for k in sorted(by_ver.keys())]


def discover_all_library_tracks(output_dir: Path) -> List[Dict[str, Any]]:
    """Lists every generated track folder under output_dir along with all of its versions."""
    out_root = Path(output_dir)
    if not out_root.is_dir():
        return []

    seen_bases: set[str] = set()
    for child in out_root.iterdir():
        if not child.is_dir() or child.name.startswith("."):
            continue
        seen_bases.add(strip_version_suffix(child.name))

    tracks: List[Dict[str, Any]] = []
    for base in sorted(seen_bases):
        versions = discover_versions(out_root, base)
        if not versions:
            continue
        latest_mtime = 0.0
        for v in versions:
            p = Path(v.get("master_wav") or v.get("raw_wav") or v.get("track_dir") or "")
            if p.exists():
                latest_mtime = max(latest_mtime, p.stat().st_mtime)
        tracks.append(
            {
                "base_slug": base,
                "version_count": len(versions),
                "latest_version": versions[-1]["version"],
                "latest_mtime": latest_mtime,
                "versions": versions,
            }
        )

    tracks.sort(key=lambda t: t["latest_mtime"], reverse=True)
    return tracks


def next_version_number(
    output_dir: Path,
    base_slug: str,
    existing_versions: Optional[List[Dict[str, Any]]] = None,
) -> int:
    max_v = 0
    for item in discover_versions(output_dir, base_slug):
        max_v = max(max_v, int(item.get("version") or 0))
    for item in existing_versions or []:
        if isinstance(item, dict):
            max_v = max(max_v, int(item.get("version") or 0))
    return max_v + 1


def merge_versions_list(
    existing: Optional[List[Dict[str, Any]]],
    discovered: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    existing_by_ver: Dict[int, Dict[str, Any]] = {}
    for item in existing or []:
        if isinstance(item, dict) and item.get("version"):
            existing_by_ver[int(item["version"])] = dict(item)

    by_ver: Dict[int, Dict[str, Any]] = {}
    for item in discovered:
        v = int(item["version"])
        prev = existing_by_ver.get(v, {})
        merged = {**prev, **item}
        for keep_key in ("score", "passed", "detected_bpm", "rms_db", "issues", "spec_snapshot"):
            if keep_key in prev and keep_key not in item:
                merged[keep_key] = prev[keep_key]
        by_ver[v] = merged

    return [by_ver[k] for k in sorted(by_ver.keys())]
