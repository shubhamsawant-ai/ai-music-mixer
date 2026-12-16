from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import librosa
import numpy as np

from studio.config.settings import VALID_VIDEO_MODES
from studio.models.agent_state import AudioMetrics, JudgeVerdict, TrackSpec, TrendBrief
from studio.orchestrator.category_blueprints import get_category_blueprint

FORBIDDEN_NEGATIVE_PHRASES = (
    "no slow",
    "no ambient",
    "no rock",
    "no dubstep",
    "no pop",
    "no vocals",
    "no pads",
    "without slow",
    "without ambient",
)

LLMJudgeFn = Callable[[str, str], str]


def _estimate_syllables(line: str) -> int:
    """Approximates spoken/chanted syllable count for English & Romanized Sanskrit/Hindi."""
    cleaned = re.sub(r"\([^)]*\)", "", line)
    cleaned = re.sub(r"[^A-Za-z\s-]", " ", cleaned).strip()
    if not cleaned:
        return 0
    tokens = [t for t in re.split(r"[\s-]+", cleaned) if t]
    count = 0
    for tok in tokens:
        groups = re.findall(r"[aeiouyAEIOUY]+", tok)
        count += max(1, len(groups))
    return count


def validate_track_spec(
    spec: TrackSpec,
    valid_styles: Optional[Tuple[str, ...]] = None,
) -> Tuple[bool, List[str]]:
    """
    Deterministic pre-flight checks for prompt hygiene, BPM consistency,
    and BPM-appropriate syllable pacing before invoking ACE-Step 1.5.
    """
    issues: List[str] = []

    if valid_styles and spec.style not in valid_styles:
        issues.append(f"Unknown style '{spec.style}'. Expected one of: {valid_styles}")

    if spec.video_mode not in VALID_VIDEO_MODES:
        issues.append(f"Unsupported video_mode '{spec.video_mode}'. Expected: {VALID_VIDEO_MODES}")

    prompt_lower = spec.prompt.lower().strip()
    voice_lower = spec.voice.lower().strip()

    if not prompt_lower:
        issues.append("Prompt cannot be empty.")

    for bad in FORBIDDEN_NEGATIVE_PHRASES:
        if bad in prompt_lower or bad in voice_lower:
            issues.append(
                f"Avoid negative phrase '{bad}' in prompt/voice; use positive rhythmic descriptors instead."
            )

    if voice_lower and len(voice_lower) > 12 and voice_lower in prompt_lower:
        issues.append(
            "Do not duplicate --voice inside --prompt; prompt_builder appends --voice automatically."
        )

    if "wordless" in prompt_lower and spec.lyrics_text.strip():
        issues.append("Do not combine 'wordless' with non-empty lyrics_text.")

    bpm_matches = re.findall(r"\b(\d{2,3})\s*bpm\b", prompt_lower)
    for m in bpm_matches:
        if int(m) != spec.bpm:
            issues.append(f"Prompt mentions {m} BPM, which conflicts with spec.bpm={spec.bpm}.")

    lyrics = spec.lyrics_text.strip()
    if lyrics:
        lines = lyrics.splitlines()
        for idx, line in enumerate(lines):
            stripped = line.strip()
            is_marker = stripped.lower() in {"[instrumental]", "[instrumental break]"}
            if stripped.startswith("[") and stripped.endswith("]") and not is_marker and idx > 0:
                if lines[idx - 1].strip() != "":
                    issues.append(
                        f"Missing blank line before section header '{stripped}' at line {idx + 1}."
                    )

        # Check syllable pacing on non-header, non-instrumental lines
        chant_lines = [
            ln.strip()
            for ln in lines
            if ln.strip()
            and not (ln.strip().startswith("[") and ln.strip().endswith("]"))
        ]
        if chant_lines and spec.bpm >= 142:
            syl_counts = [_estimate_syllables(ln) for ln in chant_lines]
            avg_syl = sum(syl_counts) / max(1, len(syl_counts))
            if avg_syl > 10.5:
                issues.append(
                    f"Average line length ({avg_syl:.1f} syllables) is too dense/slow for {spec.bpm} BPM; "
                    "keep lines under 8-9 syllables for fast staccato cadence."
                )

    return (len(issues) == 0), issues


def extract_post_render_metrics(audio_path: Path, target_bpm: int) -> AudioMetrics:
    """Computes objective tempo, spectral energy balance, and dead-air metrics."""
    y, sr = librosa.load(str(audio_path), sr=22050, mono=True)
    duration_sec = float(len(y) / sr)

    tempo_arr, _ = librosa.beat.beat_track(y=y, sr=sr)
    detected_bpm = float(np.atleast_1d(tempo_arr)[0]) if np.size(tempo_arr) else float(target_bpm)
    # Handle half-time / double-time octave ambiguity
    candidates = [detected_bpm, detected_bpm * 2.0, detected_bpm * 0.5]
    best_bpm = min(candidates, key=lambda b: abs(b - target_bpm))
    bpm_delta = abs(best_bpm - float(target_bpm))

    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    peaks = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr)
    onset_density = float(len(peaks) / max(0.1, duration_sec))

    stft_pow = np.abs(librosa.stft(y, n_fft=2048, hop_length=512)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    total_pow = float(np.sum(stft_pow)) + 1e-12

    sub_mask = (freqs >= 35.0) & (freqs <= 140.0)
    mid_mask = (freqs >= 300.0) & (freqs <= 2500.0)
    high_mask = (freqs >= 4000.0) & (freqs <= 10500.0)

    sub_ratio = float(np.sum(stft_pow[sub_mask, :]) / total_pow)
    mid_ratio = float(np.sum(stft_pow[mid_mask, :]) / total_pow)
    high_ratio = float(np.sum(stft_pow[high_mask, :]) / total_pow)

    rms_val = float(np.sqrt(np.mean(y ** 2))) + 1e-9
    peak_val = float(np.max(np.abs(y))) + 1e-9
    rms_db = float(20.0 * np.log10(rms_val))
    crest_factor_db = float(20.0 * np.log10(peak_val / rms_val))

    # Measure longest near-silent gap (> -48 dBFS)
    frame_rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0]
    silent_frames = frame_rms < 0.004
    max_run = 0
    cur_run = 0
    for is_sil in silent_frames:
        if is_sil:
            cur_run += 1
            if cur_run > max_run:
                max_run = cur_run
        else:
            cur_run = 0
    max_silence_gap_sec = float((max_run * 512) / sr)

    # Contrast between peak sub-bass windows and median sub-bass windows
    frame_sub = np.sum(stft_pow[sub_mask, :], axis=0) / (np.sum(stft_pow, axis=0) + 1e-12)
    p90_sub = float(np.percentile(frame_sub, 90))
    p35_sub = float(np.percentile(frame_sub, 35))
    drop_contrast = max(0.0, p90_sub - p35_sub)

    return AudioMetrics(
        duration_sec=round(duration_sec, 2),
        detected_bpm=round(best_bpm, 1),
        bpm_delta=round(bpm_delta, 1),
        onset_density_per_sec=round(onset_density, 2),
        sub_bass_ratio=round(sub_ratio, 4),
        vocal_mid_ratio=round(mid_ratio, 4),
        high_air_ratio=round(high_ratio, 4),
        rms_db=round(rms_db, 2),
        crest_factor_db=round(crest_factor_db, 2),
        max_silence_gap_sec=round(max_silence_gap_sec, 2),
        drop_to_verse_sub_contrast=round(drop_contrast, 4),
    )


def evaluate_pre_render(
    spec: TrackSpec,
    trend_brief: Optional[TrendBrief] = None,
    llm_judge: Optional[LLMJudgeFn] = None,
    pass_threshold: float = 7.5,
    valid_styles: Optional[Tuple[str, ...]] = None,
) -> JudgeVerdict:
    """Runs deterministic spec validation first, then optional LLM musicality scoring."""
    ok, issues = validate_track_spec(spec, valid_styles=valid_styles)
    if not ok:
        return JudgeVerdict(
            stage="pre_render",
            passed=False,
            score=4.5,
            issues=issues,
            fix_instructions="; ".join(issues),
        )

    if llm_judge is None:
        return JudgeVerdict(
            stage="pre_render",
            passed=True,
            score=8.5,
            issues=[],
            fix_instructions="",
        )

    system_prompt = (
        "You are a senior electronic & Indian fusion music producer judging an ACE-Step 1.5 TrackSpec "
        "before rendering. Return strict JSON with keys: score (0-10 float), issues (list[str]), "
        "fix_instructions (str)."
    )
    user_payload = json.dumps(
        {
            "spec": spec.model_dump(),
            "trend_brief": trend_brief.model_dump() if trend_brief else None,
        },
        ensure_ascii=False,
    )
    raw = llm_judge(system_prompt, user_payload)
    parsed = json.loads(raw)
    score = float(parsed.get("score", 8.0))
    llm_issues = [str(x) for x in parsed.get("issues", [])]
    fix_text = str(parsed.get("fix_instructions", ""))
    return JudgeVerdict(
        stage="pre_render",
        passed=score >= pass_threshold and len(llm_issues) == 0,
        score=score,
        issues=llm_issues,
        fix_instructions=fix_text,
    )


def _parse_judge_json(raw: str) -> Dict[str, Any]:
    """Strips reasoning tags / markdown fences and parses a JSON object from an LLM judge."""
    cleaned = re.sub(r"<think>.*?</think>", "", str(raw or ""), flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s == -1 or e <= s:
            return {}
        parsed = json.loads(cleaned[s : e + 1])
    return parsed if isinstance(parsed, dict) else {}


def _dedupe_issues(heuristic_issues: List[str], llm_issues: List[Any]) -> List[str]:
    """Merges deterministic and LLM issues while removing exact and dead-air/metric duplicates."""
    merged: List[str] = []
    seen_norm = set()
    has_dead_air = any("dead-air" in i.lower() or "dead air" in i.lower() for i in heuristic_issues)

    for item in [*heuristic_issues, *[str(x).strip() for x in llm_issues if str(x).strip()]]:
        norm = re.sub(r"\s+", " ", item.strip().lower()).rstrip(".")
        if not norm or norm in seen_norm:
            continue
        # Avoid LLM echoing the deterministic dead-air warning with slightly different wording
        if item not in heuristic_issues and has_dead_air and (
            "dead-air" in norm or "dead air" in norm or "silence gap" in norm
        ):
            continue
        seen_norm.add(norm)
        merged.append(item.strip())
    return merged


def evaluate_post_render(
    audio_path: Path,
    spec: TrackSpec,
    llm_judge: Optional[LLMJudgeFn] = None,
    pass_threshold: float = 7.0,
) -> Tuple[AudioMetrics, JudgeVerdict]:
    """Evaluates rendered master WAV using category-calibrated DSP metrics + optional LLM critique."""
    metrics = extract_post_render_metrics(audio_path, target_bpm=spec.bpm)
    blueprint = get_category_blueprint(intent=f"{spec.title} {spec.prompt}", style=spec.style)
    th = blueprint["dsp_thresholds"]
    cat_id = blueprint["id"]
    issues: List[str] = []

    if metrics.max_silence_gap_sec > th["max_silence_sec"]:
        issues.append(
            f"Detected dead-air gap of {metrics.max_silence_gap_sec:.2f}s (limit {th['max_silence_sec']}s for {cat_id}); "
            "tighten section transitions."
        )
    if spec.bpm >= 140 and metrics.onset_density_per_sec < th["min_onset_density"]:
        issues.append(
            f"Low rhythmic onset density ({metrics.onset_density_per_sec}/s) for {spec.bpm} BPM {cat_id}; "
            "shorten chant lines or boost percussion drive."
        )
    if cat_id == "relax" and metrics.onset_density_per_sec > th["max_onset_density"]:
        issues.append(
            f"Too busy/percussive for relaxing music (onset_density={metrics.onset_density_per_sec}/s); "
            "soften drums and favor sustained warm pads/piano."
        )
    if th["min_sub_bass_ratio"] > 0 and metrics.sub_bass_ratio < th["min_sub_bass_ratio"]:
        issues.append(
            f"Weak low-end weight (sub_bass_ratio={metrics.sub_bass_ratio:.2f}) for {cat_id}; "
            "reinforce warm bass / low-end foundation."
        )

    base_score = max(0.0, 9.0 - 1.5 * len(issues))
    if llm_judge is None:
        return metrics, JudgeVerdict(
            stage="post_render",
            passed=(len(issues) == 0 and base_score >= pass_threshold),
            score=round(base_score, 2),
            issues=issues,
            fix_instructions="; ".join(issues),
            metrics=metrics.model_dump(),
        )

    system_prompt = (
        "You are a mastering and arrangement judge evaluating objective librosa audio metrics "
        "against the target TrackSpec. Calibration rules you MUST obey:\n"
        "1. Do NOT repeat items already listed in heuristic_issues.\n"
        "2. BPM tolerance: librosa beat_track naturally varies by +/-4.0 BPM (or ~3%) on electronic "
        "tracks with breakdowns. Do NOT flag bpm_delta <= 4.0 as an issue or penalize the score for it.\n"
        "3. RMS vs LUFS: audio_metrics.rms_db is unweighted full-track RMS, which normally reads 2.5 to 4.5 dB "
        "lower than K-weighted target_lufs on tracks with melodic breakdowns. Only flag loudness if "
        "rms_db < (target_lufs - 5.5).\n"
        "4. Dead air: max_silence_gap_sec > 1.75 is a real defect for workout/festival tracks; recommend "
        "removing pause cues from prompt and tightening transitions.\n"
        "Return strict JSON with keys: score (0-10 float), issues (list[str] of NEW issues only), "
        "fix_instructions (str)."
    )
    user_payload = json.dumps(
        {
            "category": {"id": cat_id, "label": blueprint["label"], "sound_palette": blueprint["sound_palette"]},
            "spec": spec.model_dump(),
            "audio_metrics": metrics.model_dump(),
            "heuristic_issues": issues,
        },
        ensure_ascii=False,
    )
    raw = llm_judge(system_prompt, user_payload)
    parsed = _parse_judge_json(raw)
    score = max(0.0, min(10.0, float(parsed.get("score", base_score))))
    combined_issues = _dedupe_issues(issues, parsed.get("issues") or [])
    fix_text = str(parsed.get("fix_instructions", "")).strip() or "; ".join(combined_issues)
    return metrics, JudgeVerdict(
        stage="post_render",
        passed=(score >= pass_threshold and len(combined_issues) == 0),
        score=round(score, 2),
        issues=combined_issues,
        fix_instructions=fix_text,
        metrics=metrics.model_dump(),
    )
