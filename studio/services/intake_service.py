from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from studio.models.session import (
    ArrangementSection,
    IntakeReference,
    IntakeType,
    ReferenceMode,
    SessionLayer,
    WorkflowIntent,
)
from studio.pipeline.analyzer import analyze_file
from studio.pipeline.stems import extract_stems
from studio.services.music_registry import MusicRegistryService, get_default_registry

logger = logging.getLogger("momentumfx.intake")

_YT_URL_RE = re.compile(
    r"(https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?[^\s]+|shorts/[^\s]+)|youtu\.be/[^\s]+))",
    flags=re.IGNORECASE,
)
_ANY_URL_RE = re.compile(r"https?://\S+", flags=re.IGNORECASE)
_BPM_RE = re.compile(r"\b(6\d|7\d|8\d|9\d|1\d\d|200)\s*bpm\b", flags=re.IGNORECASE)
_KEY_RE = re.compile(r"\b([A-G][#b]?)\s*(major|minor|maj|min)\b", flags=re.IGNORECASE)
_DURATION_MIN_RE = re.compile(r"\b([1-6](?:\.\d)?)\s*(?:min|mins|minute|minutes)\b", flags=re.IGNORECASE)

_STYLE_KEYWORDS: List[Tuple[str, str]] = [
    ("bollywood", "bollywood_club_mashup"),
    ("bhangra", "punjabi_bhangra_edm"),
    ("punjabi", "punjabi_bhangra_edm"),
    ("sufi", "sufi_deep_house"),
    ("deep house", "sufi_deep_house"),
    ("lofi", "lofi_vocal_flip"),
    ("lo-fi", "lofi_vocal_flip"),
    ("slowed", "lofi_vocal_flip"),
    ("phonk", "dark_brazilian_phonk"),
    ("trance", "uplifting_vocal_trance"),
    ("afro", "afro_desi_groove"),
    ("hip hop", "hinglish_hiphop_hustle"),
    ("hip-hop", "hinglish_hiphop_hustle"),
    ("rap", "hinglish_hiphop_hustle"),
    ("synthwave", "synthwave_vocal_remix"),
    ("retro", "synthwave_vocal_remix"),
    ("bhakti", "bhakti_ambient_chill"),
    ("mantra", "bhakti_ambient_chill"),
    ("meditation", "bhakti_ambient_chill"),
    ("devotional", "bhakti_ambient_chill"),
    ("hardstyle", "hardstyle_vocal_anthem"),
    ("hard techno", "hardstyle_vocal_anthem"),
    ("techno", "hardstyle_vocal_anthem"),
    ("aggressive", "dark_brazilian_phonk"),
    ("gym", "hardstyle_vocal_anthem"),
    ("trap", "desi_bass_trap"),
    ("desi bass", "desi_bass_trap"),
]

_LANG_KEYWORDS: List[Tuple[str, str]] = [
    ("hinglish", "hinglish"),
    ("punglish", "punglish"),
    ("punjabi", "pa"),
    ("hindi", "hi"),
    ("bhojpuri", "bho"),
    ("tamil", "ta"),
    ("telugu", "te"),
    ("marathi", "mr"),
    ("bengali", "bn"),
    ("gujarati", "gu"),
    ("haryanvi", "hr"),
    ("sanskrit", "sa"),
    ("sankirt", "sa"),
    ("sanskirt", "sa"),
    ("spanish", "es"),
    ("arabic", "ar"),
    ("japanese", "ja"),
    ("korean", "ko"),
    ("instrumental", "instrumental"),
    ("english", "en"),
]


def contains_raw_url(text: Optional[str]) -> bool:
    s = str(text or "").strip().lower()
    return bool(
        _ANY_URL_RE.search(s)
        or "youtube_com" in s
        or "youtu_be" in s
        or "https_www" in s
        or "http_www" in s
    )


def sanitize_title_and_slug(
    raw_title: Optional[str],
    fallback_concept: str = "",
    style_label: str = "Studio Track",
) -> Tuple[str, str]:
    """Guarantees a clean musical title & slug and never leaks raw URLs."""
    candidates = [raw_title or "", fallback_concept or ""]
    chosen = ""
    for cand in candidates:
        stripped = _ANY_URL_RE.sub(" ", str(cand)).strip()
        stripped = re.sub(r"\b(?:https?|www|youtube|youtu|watch|com)\b", " ", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"[^A-Za-z0-9\s\-&'+]", " ", stripped)
        stripped = re.sub(r"\s+", " ", stripped).strip()
        if len(stripped) >= 3:
            words = stripped.split()[:6]
            chosen = " ".join(words).strip()
            break

    if not chosen:
        chosen = f"MFX {style_label}"

    title = chosen[:64].strip()
    if title.islower():
        title = title.title()
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:48] or "mfx_track"
    return title, slug


def _build_ssl_context():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def fetch_youtube_oembed(url: str, timeout_sec: float = 8.0) -> Dict[str, str]:
    """Fetches public YouTube title & channel metadata without downloading media."""
    endpoint = f"https://www.youtube.com/oembed?url={urllib.parse.quote(url, safe='')}&format=json"
    req = urllib.request.Request(
        endpoint,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
        },
    )
    ctx = _build_ssl_context()
    with urllib.request.urlopen(req, timeout=timeout_sec, context=ctx) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return {
            "title": str(data.get("title") or "").strip(),
            "author": str(data.get("author_name") or "").strip(),
        }


def infer_musical_cues_from_text(
    text: str,
    registry: Optional[MusicRegistryService] = None,
) -> Dict[str, Any]:
    """Extracts BPM, key, duration, style, language, and mood tags from free-hand text."""
    reg = registry or get_default_registry()
    clean = _ANY_URL_RE.sub(" ", str(text or "")).strip()
    low = clean.lower()

    bpm: Optional[float] = None
    m_bpm = _BPM_RE.search(clean)
    if m_bpm:
        bpm = float(m_bpm.group(1))

    key: Optional[str] = None
    m_key = _KEY_RE.search(clean)
    if m_key:
        note = m_key.group(1).upper()
        mode = "minor" if m_key.group(2).lower().startswith("min") else "major"
        key = f"{note} {mode}"

    duration_sec: Optional[int] = None
    m_dur = _DURATION_MIN_RE.search(clean)
    if m_dur:
        duration_sec = max(60, min(360, int(round(float(m_dur.group(1)) * 60))))

    style: Optional[str] = None
    for st in reg.list_styles():
        if st.id in low or st.label.lower() in low:
            style = st.id
            break
    if not style:
        for kw, mapped in _STYLE_KEYWORDS:
            if kw in low:
                style = mapped
                break

    lang: Optional[str] = None
    for kw, code in _LANG_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", low):
            lang = code
            break
    if not lang:
        for lg in reg.list_languages():
            if len(lg.code) >= 3 and re.search(rf"\b{re.escape(lg.code)}\b", low):
                lang = lg.code
                break

    mood_vocab = [
        "aggressive", "heavy", "distorted", "raw", "hard", "intense", "high-energy",
        "soulful", "heartfelt", "emotional", "dreamy", "warm", "nostalgic",
        "dark", "euphoric", "hypnotic", "cinematic", "uplifting",
        "peaceful", "intimate", "energetic", "late-night", "rain", "festive",
        "devotional", "hustle", "melodic", "club", "bass", "acoustic",
    ]
    vibe_tags = [w for w in mood_vocab if w in low]

    return {
        "clean_text": clean,
        "bpm": bpm,
        "key": key,
        "duration_sec": duration_sec,
        "style": style,
        "language": lang,
        "vibe_tags": vibe_tags,
    }


def build_three_minute_arrangement(
    *,
    bpm: float,
    target_duration_sec: int = 180,
    style_label: str = "Studio Mix",
    vibe_tags: Optional[List[str]] = None,
) -> List[ArrangementSection]:
    """
    Creates a cohesive ~3-minute beat-locked arrangement (7 connected musical sections)
    with dynamic contrast (intimate opening -> tension -> drop -> emotional breakdown -> final peak -> outro).
    """
    safe_bpm = max(60.0, min(190.0, float(bpm or 124.0)))
    bar_sec = (60.0 / safe_bpm) * 4.0
    total_bars = max(24, int(round(float(target_duration_sec) / bar_sec)))
    mood = ", ".join((vibe_tags or [])[:3]) or style_label.lower()

    # Proportional musical arc summing to 100% of bars
    blueprint = [
        ("intro", "Intro", 0.10, 0.30, f"Atmospheric space, soft motif establishing {mood}"),
        ("verse_1", "Verse 1", 0.18, 0.52, "Intimate pocket, vocal clarity and warm groove"),
        ("pre_drop", "Pre-Drop Build", 0.10, 0.74, "Rising harmonic tension, filtered percussion swell"),
        ("drop_1", "Drop / Chorus 1", 0.20, 0.92, "Full bass/drum arrival with clear vocal spotlight"),
        ("breakdown", "Emotional Breakdown", 0.14, 0.44, "Stripped melodic heart, spacious reverb tail"),
        ("drop_2", "Final Drop / Climax", 0.18, 0.98, "Peak emotional lift with layered harmonies and punch"),
        ("outro", "Outro", 0.10, 0.28, "Smooth beat-locked release and lingering reverb decay"),
    ]

    bar_alloc: List[int] = []
    remaining = total_bars
    for idx, (_, _, frac, _, _) in enumerate(blueprint):
        if idx == len(blueprint) - 1:
            bars = max(4, remaining)
        else:
            raw_b = max(4, int(round(total_bars * frac)))
            # Prefer even bar counts (multiples of 2 or 4) for clean phrasing
            bars = max(4, int(round(raw_b / 2.0) * 2))
            bars = min(bars, max(4, remaining - 4 * (len(blueprint) - idx - 1)))
            remaining -= bars
        bar_alloc.append(bars)

    sections: List[ArrangementSection] = []
    cursor_sec = 0.0
    for idx, ((sid, name, _, energy, note), bars) in enumerate(zip(blueprint, bar_alloc)):
        dur = round(bars * bar_sec, 2)
        end_sec = float(target_duration_sec) if idx == len(blueprint) - 1 else round(cursor_sec + dur, 2)
        if end_sec <= cursor_sec + 1.0:
            end_sec = round(cursor_sec + max(4.0, dur), 2)
        sections.append(
            ArrangementSection(
                id=sid,
                name=name,
                start_sec=round(cursor_sec, 2),
                end_sec=end_sec,
                bars=bars,
                energy=energy,
                mood_note=note,
            )
        )
        cursor_sec = end_sec

    return sections


class IntakeService:
    """
    Unified intake analyzer supporting:
    1) Brand-new original ideas (plain text concept, lyrics, mood, language, style)
    2) YouTube reference links (Vibe Reference vs. Extract Vocals/Stems vs. Hybrid)
    3) Local audio tracks under vocal/ (single remix or multi-song vocal mashup)
    """

    def __init__(
        self,
        vocal_root: Path = Path("vocal"),
        registry: Optional[MusicRegistryService] = None,
    ) -> None:
        self.vocal_root = Path(vocal_root)
        self.registry = registry or get_default_registry()

    def _resolve_local_audio(self, path_str: str) -> Optional[Path]:
        raw = str(path_str or "").strip()
        if not raw:
            return None
        p = Path(raw)
        if p.is_file():
            return p.resolve()
        cand_v = (self.vocal_root / p).resolve()
        if cand_v.is_file():
            return cand_v
        cand_root = (self.vocal_root.resolve().parent / p).resolve()
        if cand_root.is_file():
            return cand_root
        return None

    def _find_cached_stems(self, audio_path: Path) -> Dict[str, str]:
        found: Dict[str, str] = {}
        for d in (audio_path.parent, self.vocal_root / audio_path.stem):
            if not d.is_dir():
                continue
            for fname, key in (
                ("dry_vocal.wav", "vocals"),
                ("vocals.wav", "vocals"),
                ("raw_vocal.wav", "vocals"),
                ("no_vocals.wav", "no_vocals"),
                ("instrumental.wav", "no_vocals"),
            ):
                fp = d / fname
                if fp.is_file() and key not in found:
                    found[key] = str(fp.resolve())
        return found

    def _download_youtube_audio(self, url: str, safe_stem: str) -> Tuple[Optional[Path], Optional[str]]:
        yt_dlp = shutil.which("yt-dlp")
        if not yt_dlp:
            return None, "yt-dlp is not installed locally; falling back to Vibe Reference mode (or upload audio into vocal/)."

        dest_dir = self.vocal_root / "youtube"
        dest_dir.mkdir(parents=True, exist_ok=True)
        out_tmpl = str(dest_dir / f"{safe_stem}.%(ext)s")
        try:
            proc = subprocess.run(
                [
                    yt_dlp,
                    "--no-playlist",
                    "-x",
                    "--audio-format",
                    "wav",
                    "-o",
                    out_tmpl,
                    url,
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            wav_path = dest_dir / f"{safe_stem}.wav"
            if proc.returncode == 0 and wav_path.is_file():
                return wav_path.resolve(), None
            err = (proc.stderr or proc.stdout or "yt-dlp failed").strip().splitlines()[-1]
            return None, f"YouTube audio pull failed ({err}); continuing in Vibe Reference mode."
        except Exception as exc:
            return None, f"YouTube audio pull failed ({exc}); continuing in Vibe Reference mode."

    def analyze_intake(
        self,
        *,
        concept: str = "",
        youtube_url: Optional[str] = None,
        local_audio_paths: Optional[List[str]] = None,
        reference_mode: Optional[ReferenceMode] = None,
        download_youtube_audio: bool = False,
        extract_stems_flag: bool = False,
        allow_network: bool = True,
    ) -> Tuple[IntakeReference, Dict[str, Any], List[SessionLayer]]:
        raw_concept = str(concept or "").strip()
        local_paths = [str(p).strip() for p in (local_audio_paths or []) if str(p).strip()]

        # Extract YouTube URL even if user pasted it directly inside the concept box
        yt_url = str(youtube_url or "").strip() or None
        if not yt_url:
            m_yt = _YT_URL_RE.search(raw_concept)
            if m_yt:
                yt_url = m_yt.group(1)

        has_yt = bool(yt_url)
        has_local = len(local_paths) > 0
        yt_dlp_ok = bool(shutil.which("yt-dlp"))

        if has_yt and has_local:
            intake_type: IntakeType = "hybrid"
            available_modes: List[ReferenceMode] = [
                "hybrid_vibe_and_stems",
                "vibe_reference",
                "extract_stems",
            ]
            resolved_ref_mode: ReferenceMode = reference_mode or "hybrid_vibe_and_stems"
        elif has_yt:
            intake_type = "youtube_url"
            available_modes = ["vibe_reference", "extract_stems", "hybrid_vibe_and_stems"]
            resolved_ref_mode = reference_mode or "vibe_reference"
        elif has_local:
            intake_type = "local_audio"
            available_modes = ["extract_stems", "vibe_reference", "hybrid_vibe_and_stems"]
            resolved_ref_mode = reference_mode or "extract_stems"
        else:
            intake_type = "new_idea"
            available_modes = ["original_idea"]
            resolved_ref_mode = "original_idea"

        warnings: List[str] = []
        yt_title: Optional[str] = None
        yt_author: Optional[str] = None
        extracted_stems: Dict[str, str] = {}
        downloaded_yt_wav: Optional[Path] = None

        # Strip raw URLs out of free-hand text so URL never leaks into title/slug
        clean_concept = _ANY_URL_RE.sub(" ", raw_concept).strip()
        clean_concept = re.sub(r"\s+", " ", clean_concept).strip()

        if yt_url:
            if allow_network:
                try:
                    meta = fetch_youtube_oembed(yt_url)
                    yt_title = meta.get("title") or None
                    yt_author = meta.get("author") or None
                except Exception as exc:
                    warnings.append(
                        f"Could not fetch live YouTube oEmbed metadata ({type(exc).__name__}: {exc}); using concept text & style cues."
                    )
            else:
                warnings.append("YouTube link detected; metadata fetch skipped in offline/test mode.")

            if resolved_ref_mode in ("extract_stems", "hybrid_vibe_and_stems") and download_youtube_audio:
                _, safe_stem = sanitize_title_and_slug(yt_title, clean_concept, "yt_reference")
                downloaded_yt_wav, dl_warn = self._download_youtube_audio(yt_url, safe_stem)
                if dl_warn:
                    warnings.append(dl_warn)
                if downloaded_yt_wav:
                    local_paths.insert(0, str(downloaded_yt_wav))

        combined_text = " ".join(x for x in [clean_concept, yt_title or "", yt_author or ""] if x).strip()
        cues = infer_musical_cues_from_text(combined_text, registry=self.registry)

        layers: List[SessionLayer] = []
        detected_bpm: Optional[float] = None
        detected_key: Optional[str] = None
        resolved_local_strs: List[str] = []

        for idx, raw_p in enumerate(local_paths):
            fp = self._resolve_local_audio(raw_p)
            if fp is None:
                warnings.append(f"Local audio file not found: '{raw_p}'")
                continue
            resolved_local_strs.append(str(fp))
            stems = self._find_cached_stems(fp)

            if extract_stems_flag and (not stems.get("vocals") or not stems.get("no_vocals")):
                try:
                    out_stems = extract_stems(fp, vocal_root=self.vocal_root, reuse=True)
                    if isinstance(out_stems, dict):
                        if out_stems.get("vocals"):
                            stems["vocals"] = str(Path(out_stems["vocals"]).resolve())
                        if out_stems.get("no_vocals"):
                            stems["no_vocals"] = str(Path(out_stems["no_vocals"]).resolve())
                except Exception as exc:
                    warnings.append(f"Stem extraction skipped for '{fp.name}': {exc}")

            if stems.get("vocals"):
                extracted_stems[f"{fp.stem}_vocals"] = stems["vocals"]
            if stems.get("no_vocals"):
                extracted_stems[f"{fp.stem}_no_vocals"] = stems["no_vocals"]

            track_bpm: Optional[float] = None
            track_key: Optional[str] = None
            track_dur: Optional[float] = None
            try:
                dna = analyze_file(fp, target_sr=22050)
                track_bpm = round(float(dna.bpm), 1)
                track_key = f"{dna.key} {dna.scale}".strip() if getattr(dna, "scale", "") else str(dna.key)
                track_dur = round(float(dna.duration_sec), 2)
            except Exception as exc:
                warnings.append(f"Audio DNA analysis fallback for '{fp.name}': {exc}")

            if detected_bpm is None and track_bpm:
                detected_bpm = track_bpm
            if detected_key is None and track_key:
                detected_key = track_key

            if resolved_ref_mode != "vibe_reference":
                layers.append(
                    SessionLayer(
                        id=f"vocal_{idx + 1}",
                        label=fp.stem.replace("_", " ").title(),
                        kind="vocal_stem",
                        source_path=stems.get("vocals") or str(fp),
                        start_sec=0.0,
                        end_sec=track_dur,
                        target_offset_sec=0.0 if idx == 0 else float(idx * 24),
                        detected_bpm=track_bpm,
                        detected_key=track_key,
                    )
                )

        # Always include a cohesive AI or instrumental backing bed layer
        if not layers:
            layers.append(
                SessionLayer(
                    id="bed_main",
                    label="Primary AI Musical Bed",
                    kind="ai_bed",
                    start_sec=0.0,
                    target_offset_sec=0.0,
                )
            )
        elif resolved_ref_mode in ("extract_stems", "hybrid_vibe_and_stems"):
            layers.insert(
                0,
                SessionLayer(
                    id="bed_main",
                    label="Synced Backing Bed",
                    kind="ai_bed" if resolved_ref_mode == "hybrid_vibe_and_stems" else "instrumental_stem",
                    start_sec=0.0,
                    target_offset_sec=0.0,
                ),
            )

        inferred_workflow: WorkflowIntent
        if resolved_ref_mode in ("original_idea", "vibe_reference"):
            inferred_workflow = "original"
        elif len([l for l in layers if l.kind == "vocal_stem"]) >= 2:
            inferred_workflow = "mashup"
        elif resolved_ref_mode == "hybrid_vibe_and_stems":
            inferred_workflow = "hybrid"
        else:
            inferred_workflow = "remix"

        intake = IntakeReference(
            intake_type=intake_type,
            reference_mode=resolved_ref_mode,
            raw_input=raw_concept or yt_url or ", ".join(local_paths),
            clean_concept=clean_concept or (yt_title or "Fresh original studio concept"),
            youtube_url=yt_url,
            youtube_title=yt_title,
            youtube_author=yt_author,
            yt_dlp_available=yt_dlp_ok,
            available_modes=available_modes,
            local_audio_paths=resolved_local_strs,
            extracted_stem_paths=extracted_stems,
            detected_bpm=detected_bpm or cues["bpm"],
            detected_key=detected_key or cues["key"],
            vibe_tags=cues["vibe_tags"],
            warnings=warnings,
        )

        cues["inferred_workflow"] = inferred_workflow
        cues["yt_title"] = yt_title
        return intake, cues, layers
