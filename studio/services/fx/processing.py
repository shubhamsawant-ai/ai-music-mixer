"""Apply effect chains to audio."""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Sequence, Tuple

import librosa
import numpy as np
from pedalboard import (
    Chorus,
    Compressor,
    Delay,
    Distortion,
    HighpassFilter,
    Limiter,
    LowpassFilter,
    Pedalboard,
    Phaser,
    Reverb,
)

from studio.constants.fx_constants import (
    BPM_DIVISIONS,
    SCOPE_RANGE_RE,
    SCOPE_SECTION_RE,
)
from studio.helpers.fx_helpers import (
    biquad_shelf_or_peak,
    run_pedalboard,
    to_samples_first,
)
from studio.models.session import ArrangementSection, FxNode


class FxProcessingMixin:
    """Apply effect chains to audio."""

    def _apply_atomic_dsp(
        self,
        stereo_nf: np.ndarray,
        sr: int,
        plugin_id: str,
        params: Dict[str, Any],
        bpm: float = 124.0,
    ) -> np.ndarray:
        audio = to_samples_first(stereo_nf)
        n = len(audio)
        if n < 8:
            return audio

        if plugin_id == "highpass_filter":
            return run_pedalboard(
                audio, sr, Pedalboard([HighpassFilter(cutoff_frequency_hz=float(params["cutoff_hz"]))])
            )

        if plugin_id == "lowpass_filter":
            return run_pedalboard(
                audio, sr, Pedalboard([LowpassFilter(cutoff_frequency_hz=float(params["cutoff_hz"]))])
            )

        if plugin_id == "warm_eq":
            out = biquad_shelf_or_peak(audio, sr, 110.0, float(params["low_db"]), q=0.75, mode="lowshelf")
            out = biquad_shelf_or_peak(out, sr, 2800.0, float(params["mid_db"]), q=1.1, mode="peak")
            out = biquad_shelf_or_peak(out, sr, 10000.0, float(params["high_db"]), q=0.75, mode="highshelf")
            return out

        if plugin_id == "vocal_glue_comp":
            board = Pedalboard(
                [
                    Compressor(
                        threshold_db=float(params["threshold_db"]),
                        ratio=float(params["ratio"]),
                        attack_ms=float(params["attack_ms"]),
                        release_ms=float(params["release_ms"]),
                    )
                ]
            )
            return run_pedalboard(audio, sr, board)

        if plugin_id == "hall_reverb":
            wet = float(params["wet_level"])
            board = Pedalboard(
                [
                    Reverb(
                        room_size=float(params["room_size"]),
                        damping=float(params["damping"]),
                        wet_level=wet,
                        dry_level=max(0.25, 1.0 - wet * 0.45),
                        width=float(params["width"]),
                    )
                ]
            )
            return run_pedalboard(audio, sr, board)

        if plugin_id == "bpm_delay_throw":
            beats = BPM_DIVISIONS.get(str(params["division"]), 0.5)
            delay_sec = max(0.03, min(1.8, (60.0 / max(60.0, float(bpm))) * beats))
            board = Pedalboard(
                [
                    Delay(
                        delay_seconds=delay_sec,
                        feedback=float(params["feedback"]),
                        mix=float(params["mix"]),
                    )
                ]
            )
            return run_pedalboard(audio, sr, board)

        if plugin_id == "tape_saturation":
            drive = float(params["drive_db"])
            mix = float(params["mix"])
            sat = run_pedalboard(audio, sr, Pedalboard([Distortion(drive_db=drive)]))
            # Soft analog warmth ceiling so drive never spikes harshly
            sat = np.tanh(sat * 1.15).astype(np.float32) * 0.92
            return (audio * (1.0 - mix) + sat * mix).astype(np.float32)

        if plugin_id == "chorus_shimmer":
            board = Pedalboard(
                [
                    Chorus(
                        rate_hz=float(params["rate_hz"]),
                        depth=float(params["depth"]),
                        mix=float(params["mix"]),
                    )
                ]
            )
            return run_pedalboard(audio, sr, board)

        if plugin_id == "phaser_swirl":
            board = Pedalboard(
                [
                    Phaser(
                        rate_hz=float(params["rate_hz"]),
                        depth=float(params["depth"]),
                        feedback=float(params["feedback"]),
                        mix=float(params["mix"]),
                    )
                ]
            )
            return run_pedalboard(audio, sr, board)

        if plugin_id == "stereo_widener":
            width = float(params["width"])
            mid = 0.5 * (audio[:, 0] + audio[:, 1])
            side = 0.5 * (audio[:, 0] - audio[:, 1]) * width
            return np.stack([mid + side, mid - side], axis=1).astype(np.float32)

        if plugin_id == "pitch_shift":
            semi = float(params["semitones"])
            if abs(semi) < 0.05:
                return audio
            left = librosa.effects.pitch_shift(audio[:, 0], sr=sr, n_steps=semi)
            right = librosa.effects.pitch_shift(audio[:, 1], sr=sr, n_steps=semi)
            m = min(len(left), len(right))
            return np.stack([left[:m], right[:m]], axis=1).astype(np.float32)

        if plugin_id == "filter_sweep":
            start_hz = float(params["start_hz"])
            end_hz = float(params["end_hz"])
            # Render 6 smooth log-spaced filter slices blended with overlap-add ramps
            steps = 6
            freqs = np.geomspace(max(120.0, start_hz), max(120.0, end_hz), steps)
            out = np.zeros_like(audio, dtype=np.float32)
            chunk = max(32, n // steps)
            for idx, fc in enumerate(freqs):
                s_i = idx * chunk
                e_i = n if idx == steps - 1 else min(n, (idx + 1) * chunk)
                pad_s = max(0, s_i - 512)
                pad_e = min(n, e_i + 512)
                seg = run_pedalboard(
                    audio[pad_s:pad_e], sr, Pedalboard([LowpassFilter(cutoff_frequency_hz=float(fc))])
                )
                core = seg[s_i - pad_s : e_i - pad_s]
                out[s_i:e_i] = core
            return out

        if plugin_id == "beat_stutter":
            beats = BPM_DIVISIONS.get(str(params["division"]), 0.5)
            mix = float(params["mix"])
            slice_len = max(256, min(n // 2, int(((60.0 / max(60.0, float(bpm))) * beats) * sr)))
            wet = np.empty_like(audio, dtype=np.float32)
            pos = 0
            while pos < n:
                end = min(n, pos + slice_len * 2)
                grain = audio[pos : min(n, pos + slice_len)]
                if len(grain) == 0:
                    break
                reps = int(math.ceil((end - pos) / len(grain)))
                tiled = np.tile(grain, (reps, 1))[: end - pos]
                wet[pos:end] = tiled
                pos = end
            return (audio * (1.0 - mix) + wet * mix).astype(np.float32)

        if plugin_id == "vinyl_lofi_texture":
            warm = run_pedalboard(
                audio, sr, Pedalboard([LowpassFilter(cutoff_frequency_hz=float(params["warmth_hz"]))])
            )
            crackle = float(params["crackle_level"])
            if crackle > 0.0:
                rng = np.random.default_rng(42)
                noise = rng.normal(0.0, crackle * 0.25, size=warm.shape).astype(np.float32)
                pops = (rng.random(size=warm.shape) > 0.9992).astype(np.float32) * rng.uniform(
                    -crackle, crackle, size=warm.shape
                ).astype(np.float32)
                warm = (warm + noise + pops).astype(np.float32)
            return warm

        if plugin_id == "master_limiter":
            board = Pedalboard(
                [
                    Limiter(
                        threshold_db=float(params["threshold_db"]),
                        release_ms=float(params["release_ms"]),
                    )
                ]
            )
            return run_pedalboard(audio, sr, board)

        raise ValueError(f"Unsupported FX plugin_id '{plugin_id}'.")

    def _resolve_scope_bounds(
        self,
        scope: str,
        total_samples: int,
        sr: int,
        sections: Optional[Sequence[ArrangementSection]] = None,
    ) -> Tuple[int, int]:
        sc = str(scope or "full").strip().lower()
        if sc == "full":
            return 0, total_samples
        m_sec = SCOPE_SECTION_RE.match(sc)
        if m_sec and sections:
            target = m_sec.group(1)
            for s in sections:
                if s.id.lower() == target:
                    s_i = max(0, min(total_samples, int(s.start_sec * sr)))
                    e_i = max(s_i, min(total_samples, int(s.end_sec * sr)))
                    return s_i, e_i
        m_rng = SCOPE_RANGE_RE.match(sc)
        if m_rng:
            s_i = max(0, min(total_samples, int(float(m_rng.group(1)) * sr)))
            e_i = max(s_i, min(total_samples, int(float(m_rng.group(2)) * sr)))
            return s_i, e_i
        return 0, total_samples

    def apply_fx_chain(
        self,
        audio: np.ndarray,
        sr: int,
        fx_nodes: Sequence[FxNode],
        *,
        bpm: float = 124.0,
        sections: Optional[Sequence[ArrangementSection]] = None,
        fade_sec: float = 0.12,
    ) -> np.ndarray:
        """Applies enabled FX nodes sequentially with smooth section/range crossfades."""
        out = to_samples_first(audio).copy()
        total = len(out)
        if total < 8 or not fx_nodes:
            return out

        for node in fx_nodes:
            if not node.enabled:
                continue
            clean_params, errs = self.validate_and_normalize_params(node.plugin_id, node.params)
            if errs:
                raise ValueError(f"Unverified/invalid FX node '{node.id}': {'; '.join(errs)}")

            s_i, e_i = self._resolve_scope_bounds(node.scope, total, sr, sections=sections)
            if e_i - s_i < 16:
                continue

            if s_i == 0 and e_i == total:
                out = self._apply_atomic_dsp(out, sr, node.plugin_id, clean_params, bpm=bpm)
                continue

            seg_dry = out[s_i:e_i].copy()
            seg_wet = self._apply_atomic_dsp(seg_dry, sr, node.plugin_id, clean_params, bpm=bpm)
            m = min(len(seg_dry), len(seg_wet))
            seg_dry = seg_dry[:m]
            seg_wet = seg_wet[:m]

            # Smooth cosine wet/dry envelope at region boundaries so there are zero clicks
            fade_n = min(int(fade_sec * sr), m // 4)
            mask = np.ones((m, 1), dtype=np.float32)
            if fade_n > 2:
                ramp = (0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade_n, dtype=np.float32)))[:, None]
                mask[:fade_n] = ramp
                mask[-fade_n:] = ramp[::-1]

            out[s_i : s_i + m] = (seg_dry * (1.0 - mask) + seg_wet * mask).astype(np.float32)

        return out
