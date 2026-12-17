"""Helper functions used by studio.cockpit.routes.release."""

from __future__ import annotations

from pathlib import Path


def to_output_media_url(file_path: str, output_dir: Path) -> str:
    if not file_path:
        return ""
    p = Path(file_path).resolve()
    out = Path(output_dir).resolve()
    try:
        rel = p.relative_to(out).as_posix()
        return f"/api/output-file/{rel}"
    except ValueError:
        return f"/api/output-file/{p.name}"
