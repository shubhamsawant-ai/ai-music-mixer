"""Data models used by studio.services.mastering_service."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class AudioCleanupReport:
    """Diagnostic summary of Hybrid Adaptive ACE-Step cleanup decisions."""

    mode: str
    harshness_db: float
    hiss_db: float
    stereo_corr: float
    applied_notch_db: float
    applied_lpf_hz: Optional[float]
    applied_stereo_width: float
    elapsed_ms: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        lpf_str = f"{self.applied_lpf_hz:.0f}Hz" if self.applied_lpf_hz else "bypass"
        return (
            f"mode={self.mode} | harsh={self.harshness_db:+.1f}dB (notch={self.applied_notch_db:+.2f}dB) | "
            f"hiss={self.hiss_db:+.1f}dB (lpf={lpf_str}) | "
            f"corr={self.stereo_corr:.2f} (width={self.applied_stereo_width:.2f}x) | {self.elapsed_ms:.0f}ms"
        )
