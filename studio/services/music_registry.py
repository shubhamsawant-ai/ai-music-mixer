from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field

WorkflowMode = Literal["create", "remix", "mashup"]


class LanguageSpec(BaseModel):
    code: str
    label: str
    acestep_lang: str = "en"
    script_hint: str = "Romanized phonetic phrasing for clean vocal articulation"
    seo_keywords: List[str] = Field(default_factory=list)
    seo_hashtags: List[str] = Field(default_factory=list)
    is_custom: bool = False


class StyleSpec(BaseModel):
    id: str
    label: str
    modes: List[WorkflowMode] = Field(default_factory=lambda: ["create", "remix", "mashup"])
    bpm_min: int = 90
    bpm_max: int = 150
    default_bpm: int = 128
    target_lufs: float = -9.5
    default_video_mode: str = "bass_quake"
    vocal_pocket_db: float = -2.8
    acestep_tags: str = ""
    seo_keywords: List[str] = Field(default_factory=list)
    seo_hashtags: List[str] = Field(default_factory=list)
    description: str = ""
    is_custom: bool = False


class RegistryFileSchema(BaseModel):
    languages: List[LanguageSpec] = Field(default_factory=list)
    styles: List[StyleSpec] = Field(default_factory=list)


BUILTIN_LANGUAGES: List[LanguageSpec] = [
    LanguageSpec(
        code="en",
        label="English",
        acestep_lang="en",
        script_hint="Standard English lyrics with concise rhythmic cadence.",
        seo_keywords=["english music", "vocal mix", "electronic anthem"],
        seo_hashtags=["#EnglishMusic", "#VocalMix"],
    ),
    LanguageSpec(
        code="hi",
        label="Hindi",
        acestep_lang="hi",
        script_hint="Write clean Romanized Hindi (or Devanagari) with vowel-aligned syllables.",
        seo_keywords=["hindi song", "bollywood remix", "desi music"],
        seo_hashtags=["#HindiSong", "#BollywoodRemix"],
    ),
    LanguageSpec(
        code="hinglish",
        label="Hinglish (Hindi + English)",
        acestep_lang="hi",
        script_hint="Code-switched Romanized Hindi hooks blended with punchy English drops.",
        seo_keywords=["hinglish song", "hinglish mashup", "desi club mix", "indian edm"],
        seo_hashtags=["#HinglishMusic", "#DesiMashup", "#IndianEDM"],
    ),
    LanguageSpec(
        code="pa",
        label="Punjabi",
        acestep_lang="hi",
        script_hint="Romanized Punjabi with strong rhythmic consonants suited for dhol/808 pockets.",
        seo_keywords=["punjabi remix", "punjabi mashup", "bhangra bass", "punjabi workout"],
        seo_hashtags=["#PunjabiRemix", "#PunjabiMashup", "#BhangraEDM"],
    ),
    LanguageSpec(
        code="punglish",
        label="Punglish (Punjabi + English)",
        acestep_lang="hi",
        script_hint="Punjabi chorus hooks paired with English hype/rap verses.",
        seo_keywords=["punjabi english mashup", "punglish remix", "desi trap bass"],
        seo_hashtags=["#Punglish", "#PunjabiTrap", "#DesiBass"],
    ),
    LanguageSpec(
        code="bho",
        label="Bhojpuri",
        acestep_lang="hi",
        script_hint="Romanized Bhojpuri with strong rhythmic delivery.",
        seo_keywords=["bhojpuri remix", "bhojpuri mashup", "desi hip hop"],
        seo_hashtags=["#BhojpuriRemix", "#BhojpuriMashup"],
    ),
    LanguageSpec(
        code="ta",
        label="Tamil",
        acestep_lang="hi",
        script_hint="Romanized Tamil phonetic syllables with clear rhythmic phrasing.",
        seo_keywords=["tamil remix", "tamil mashup", "kuthu bass", "kollywood dj mix"],
        seo_hashtags=["#TamilRemix", "#TamilMashup", "#KuthuBass"],
    ),
    LanguageSpec(
        code="te",
        label="Telugu",
        acestep_lang="hi",
        script_hint="Romanized Telugu with open rhythmic vowels for club & mass drops.",
        seo_keywords=["telugu remix", "telugu mashup", "tollywood dj mix", "mass beat"],
        seo_hashtags=["#TeluguRemix", "#TeluguMashup", "#MassBeat"],
    ),
    LanguageSpec(
        code="mr",
        label="Marathi",
        acestep_lang="hi",
        script_hint="Romanized Marathi phonetic lyrics tuned for festive/dhol-tasha grooves.",
        seo_keywords=["marathi remix", "marathi dj mix", "marathi mashup"],
        seo_hashtags=["#MarathiRemix", "#MarathiDJ"],
    ),
    LanguageSpec(
        code="bn",
        label="Bengali",
        acestep_lang="hi",
        script_hint="Romanized Bengali with flowing melodic phrasing.",
        seo_keywords=["bengali remix", "bangla mashup", "bengali lofi"],
        seo_hashtags=["#BengaliMusic", "#BanglaMashup"],
    ),
    LanguageSpec(
        code="gu",
        label="Gujarati",
        acestep_lang="hi",
        script_hint="Romanized Gujarati suited for garba grooves and festive EDM drops.",
        seo_keywords=["gujarati remix", "garba edm", "gujarati mashup"],
        seo_hashtags=["#GujaratiRemix", "#GarbaEDM"],
    ),
    LanguageSpec(
        code="hr",
        label="Haryanvi",
        acestep_lang="hi",
        script_hint="Romanized Haryanvi with bold, percussive gym/phonk delivery.",
        seo_keywords=["haryanvi remix", "haryanvi gym mix", "desi phonk"],
        seo_hashtags=["#HaryanviRemix", "#DesiPhonk"],
    ),
    LanguageSpec(
        code="sa",
        label="Sanskrit (Mantra / Chant)",
        acestep_lang="hi",
        script_hint="Clean syllable-spaced Romanized Sanskrit chants with hypnotic phrasing.",
        seo_keywords=["sanskrit mantra", "shamanic psytrance", "devotional edm"],
        seo_hashtags=["#SanskritMantra", "#SpiritualEDM"],
    ),
    LanguageSpec(
        code="es",
        label="Spanish",
        acestep_lang="es",
        script_hint="Standard Spanish lyrics tuned for Latin/Afro house and club rhythms.",
        seo_keywords=["latin house", "spanish remix", "reggaeton mashup"],
        seo_hashtags=["#SpanishRemix", "#LatinHouse"],
    ),
    LanguageSpec(
        code="ar",
        label="Arabic",
        acestep_lang="ar",
        script_hint="Phonetic Arabic vocal motifs suited for oriental deep house & phonk.",
        seo_keywords=["arabic remix", "oriental deep house", "arabic phonk"],
        seo_hashtags=["#ArabicRemix", "#OrientalHouse"],
    ),
    LanguageSpec(
        code="ja",
        label="Japanese",
        acestep_lang="ja",
        script_hint="Romaji Japanese phrasing for synthwave, anime phonk, and future bass.",
        seo_keywords=["japanese phonk", "anime remix", "tokyo synthwave"],
        seo_hashtags=["#JapanesePhonk", "#AnimeRemix"],
    ),
    LanguageSpec(
        code="ko",
        label="Korean",
        acestep_lang="ko",
        script_hint="Romanized Korean hooks suited for K-pop club & future bass flips.",
        seo_keywords=["korean remix", "kpop mashup", "seoul club mix"],
        seo_hashtags=["#KpopMashup", "#KoreanRemix"],
    ),
    LanguageSpec(
        code="instrumental",
        label="Instrumental (No Vocals)",
        acestep_lang="en",
        script_hint="Use [Instrumental] markers only; zero vocals for clean backing beds.",
        seo_keywords=["instrumental beat", "backing track", "focus music"],
        seo_hashtags=["#Instrumental", "#BackingBeat"],
    ),
]


BUILTIN_VOCAL_MIX_STYLES: List[StyleSpec] = [
    StyleSpec(
        id="bollywood_club_mashup",
        label="Bollywood Club Mashup",
        modes=["create", "remix", "mashup"],
        bpm_min=122,
        bpm_max=136,
        default_bpm=128,
        target_lufs=-9.0,
        default_video_mode="bass_quake",
        vocal_pocket_db=-3.2,
        acestep_tags="bollywood club dj mashup, punchy four-on-the-floor kick, crisp dholak and claps, sidechained sub bass, wide vocal pocket",
        seo_keywords=["bollywood mashup", "desi dj club", "hindi party remix", "club bass mix"],
        seo_hashtags=["#BollywoodMashup", "#DesiDJ", "#PartyMix"],
        description="High-energy club bed carved specifically for multi-song Hindi/Hinglish vocal mashups.",
    ),
    StyleSpec(
        id="punjabi_bhangra_edm",
        label="Punjabi Bhangra EDM",
        modes=["create", "remix", "mashup"],
        bpm_min=100,
        bpm_max=132,
        default_bpm=124,
        target_lufs=-8.8,
        default_video_mode="bass_quake",
        vocal_pocket_db=-3.0,
        acestep_tags="punjabi bhangra edm festival remix, energetic dhol and tumbi groove, euphoric supersaw drop, heavy 808 sub bass",
        seo_keywords=["punjabi bhangra edm", "punjabi dj mashup", "bhangra bass drop", "workout bhangra"],
        seo_hashtags=["#BhangraEDM", "#PunjabiMashup", "#DesiDrop"],
        description="Festival EDM + dhol/tumbi groove designed for Punjabi and Punglish vocal drops.",
    ),
    StyleSpec(
        id="desi_bass_trap",
        label="Desi Bass Trap",
        modes=["create", "remix", "mashup"],
        bpm_min=95,
        bpm_max=138,
        default_bpm=130,
        target_lufs=-9.0,
        default_video_mode="bass_quake",
        vocal_pocket_db=-3.0,
        acestep_tags="modern desi bass trap, gliding 808 sub bass, crisp trap hi-hats, dark sitar plucks, acoustic tabla fills",
        seo_keywords=["desi bass trap", "indian trap remix", "808 bass boosted", "desi vocal flip"],
        seo_hashtags=["#DesiTrap", "#BassBoosted", "#808Mix"],
        description="Heavy gliding 808s and tabla/sitar percussion with mid-pocket room for rap & chopped vocals.",
    ),
    StyleSpec(
        id="dark_brazilian_phonk",
        label="Dark Brazilian Phonk",
        modes=["create", "remix", "mashup"],
        bpm_min=124,
        bpm_max=148,
        default_bpm=136,
        target_lufs=-8.5,
        default_video_mode="bass_quake",
        vocal_pocket_db=-2.8,
        acestep_tags="dark brazilian phonk, distorted 808 cowbell melody, aggressive sub bass, gritty chopped vocal hook, hard gym percussion",
        seo_keywords=["dark brazilian phonk", "gym phonk remix", "vocal phonk mashup", "aggressive bass"],
        seo_hashtags=["#BrazilianPhonk", "#GymPhonk", "#PhonkRemix"],
        description="Distorted cowbell + sub-bass phonk tuned for chopped multilingual hooks and gym drops.",
    ),
    StyleSpec(
        id="sufi_deep_house",
        label="Sufi Deep House",
        modes=["create", "remix", "mashup"],
        bpm_min=116,
        bpm_max=126,
        default_bpm=120,
        target_lufs=-10.5,
        default_video_mode="psy_vortex",
        vocal_pocket_db=-3.4,
        acestep_tags="soulful sufi deep house, warm analog sub bass, organic shakers and tabla groove, ethereal pads, lush vocal reverb space",
        seo_keywords=["sufi deep house", "sufi vocal remix", "soulful hindi house", "night drive sufi"],
        seo_hashtags=["#SufiHouse", "#DeepHouse", "#SoulfulRemix"],
        description="Warm hypnotic deep house bed that gives soulful vocals wide atmospheric breathing room.",
    ),
    StyleSpec(
        id="lofi_vocal_flip",
        label="Lo-Fi Vocal Flip (Slowed + Reverb)",
        modes=["create", "remix", "mashup"],
        bpm_min=70,
        bpm_max=92,
        default_bpm=82,
        target_lufs=-13.5,
        default_video_mode="neon_wave",
        vocal_pocket_db=-2.6,
        acestep_tags="warm lofi vocal flip, dusty boom-bap drums, mellow rhodes electric piano, subtle vinyl crackle, intimate tape warmth",
        seo_keywords=["lofi vocal remix", "slowed and reverb mashup", "chill study mix", "hindi lofi"],
        seo_hashtags=["#LofiRemix", "#SlowedAndReverb", "#ChillMashup"],
        description="Intimate slowed-reverb lo-fi flip for blending emotional vocal slices across tracks.",
    ),
    StyleSpec(
        id="uplifting_vocal_trance",
        label="Uplifting Vocal Trance",
        modes=["create", "remix", "mashup"],
        bpm_min=134,
        bpm_max=142,
        default_bpm=138,
        target_lufs=-9.5,
        default_video_mode="neon_wave",
        vocal_pocket_db=-3.0,
        acestep_tags="uplifting euphoric vocal trance, rolling 16th bassline, wide supersaw lead, emotional breakdown pad, soaring vocal spotlight",
        seo_keywords=["uplifting vocal trance", "euphoric trance remix", "138 bpm trance", "vocal trance mix"],
        seo_hashtags=["#VocalTrance", "#UpliftingTrance", "#138BPM"],
        description="Rolling 138 BPM trance with spacious emotional breakdowns for soaring vocal hooks.",
    ),
    StyleSpec(
        id="afro_desi_groove",
        label="Afro Desi Groove",
        modes=["create", "remix", "mashup"],
        bpm_min=116,
        bpm_max=124,
        default_bpm=120,
        target_lufs=-10.0,
        default_video_mode="psy_vortex",
        vocal_pocket_db=-2.8,
        acestep_tags="afro desi melodic house, organic conga and shaker polyrhythm, deep log drum bass, warm sitar plucks, hypnotic vocal chant",
        seo_keywords=["afro desi house", "afro house remix", "melodic vocal mashup", "organic house mix"],
        seo_hashtags=["#AfroHouse", "#AfroDesi", "#MelodicHouse"],
        description="Organic Afro-house percussion + subtle Indian instrumentation for smooth vocal blends.",
    ),
    StyleSpec(
        id="hinglish_hiphop_hustle",
        label="Hinglish Hip-Hop Hustle",
        modes=["create", "remix", "mashup"],
        bpm_min=86,
        bpm_max=106,
        default_bpm=94,
        target_lufs=-10.0,
        default_video_mode="neon_wave",
        vocal_pocket_db=-3.5,
        acestep_tags="hinglish hip hop hustle beat, punchy boom-bap trap drums, warm brass stabs, gritty sub bass, upfront dry vocal pocket",
        seo_keywords=["hinglish rap", "desi hip hop", "corporate hustle rap", "indian hip hop beat"],
        seo_hashtags=["#DesiHipHop", "#HinglishRap", "#HustleVibes"],
        description="Upfront vocal-first hip-hop pocket ideal for original lyrics mixed with sampled choruses.",
    ),
    StyleSpec(
        id="synthwave_vocal_remix",
        label="Synthwave Vocal Remix",
        modes=["create", "remix", "mashup"],
        bpm_min=100,
        bpm_max=122,
        default_bpm=112,
        target_lufs=-11.0,
        default_video_mode="neon_wave",
        vocal_pocket_db=-2.8,
        acestep_tags="retrowave synthwave night drive, analog arpeggio bass, gated reverb snare, lush juno pads, neon retro vocal chorus",
        seo_keywords=["synthwave vocal remix", "night drive mashup", "retro 80s flip", "cyberpunk mix"],
        seo_hashtags=["#Synthwave", "#NightDrive", "#RetroRemix"],
        description="Neon 80s analog arps and gated drums built for nostalgic retro vocal flips.",
    ),
    StyleSpec(
        id="bhakti_ambient_chill",
        label="Bhakti / Mantra Ambient Chill",
        modes=["create", "remix", "mashup"],
        bpm_min=68,
        bpm_max=96,
        default_bpm=80,
        target_lufs=-13.5,
        default_video_mode="psy_vortex",
        vocal_pocket_db=-2.5,
        acestep_tags="serene devotional ambient chill, bansuri bamboo flute, soft tanpura drone, gentle acoustic tabla, cathedral mantra reverb",
        seo_keywords=["devotional chill", "mantra ambient remix", "peaceful bhakti lofi", "meditation vocals"],
        seo_hashtags=["#MantraChill", "#DevotionalAmbient", "#PeacefulVibes"],
        description="Warm acoustic flute, tanpura, and gentle percussion for Sanskrit/Hindi mantra layering.",
    ),
    StyleSpec(
        id="hardstyle_vocal_anthem",
        label="Hardstyle Vocal Anthem",
        modes=["create", "remix", "mashup"],
        bpm_min=146,
        bpm_max=156,
        default_bpm=150,
        target_lufs=-8.5,
        default_video_mode="bass_quake",
        vocal_pocket_db=-3.0,
        acestep_tags="euphoric hardstyle gym anthem, distorted reverse bass kick, huge supersaw melody, tense snare buildup, pitched vocal drop",
        seo_keywords=["hardstyle vocal remix", "150 bpm gym mashup", "pr workout music", "euphoric hardstyle"],
        seo_hashtags=["#HardstyleRemix", "#150BPM", "#GymAnthem"],
        description="High-BPM distorted kick + supersaw festival drops tailored for gym vocal mashups.",
    ),
]



EXTRA_DYNAMIC_STYLES: List[StyleSpec] = [
    StyleSpec(
        id="aggressive_phonk_rave",
        label="Aggressive Drift Phonk Rave",
        modes=["create", "remix", "mashup"],
        bpm_min=135,
        bpm_max=158,
        default_bpm=146,
        target_lufs=-8.0,
        default_video_mode="bass_quake",
        vocal_pocket_db=-2.8,
        acestep_tags="aggressive drift phonk rave, distorted 808 sub bass, relentless metallic cowbell riff, raw hard-hitting kick, intense club tension",
        seo_keywords=["aggressive phonk", "drift phonk rave", "146 bpm phonk", "heavy 808 bass"],
        seo_hashtags=["#AggressivePhonk", "#DriftPhonk", "#146BPM"],
        description="High-intensity aggressive drift phonk with distorted 808s and sharp cowbell drive.",
    ),
    StyleSpec(
        id="hard_techno_industrial",
        label="Hard Techno Industrial",
        modes=["create", "remix", "mashup"],
        bpm_min=140,
        bpm_max=162,
        default_bpm=150,
        target_lufs=-8.2,
        default_video_mode="cyber_grid",
        vocal_pocket_db=-3.2,
        acestep_tags="hard industrial techno, pounding four-on-the-floor kick, dark acid 303 synth stabs, metallic percussion rolls, relentless warehouse groove",
        seo_keywords=["hard techno", "industrial techno", "150 bpm techno", "dark rave mix"],
        seo_hashtags=["#HardTechno", "#IndustrialTechno", "#150BPM"],
        description="Relentless industrial hard techno built for high-BPM warehouse and workout momentum.",
    ),
    StyleSpec(
        id="psy_trance_tandav",
        label="Psytrance Tandav / Vedic Rave",
        modes=["create", "remix", "mashup"],
        bpm_min=136,
        bpm_max=152,
        default_bpm=144,
        target_lufs=-8.5,
        default_video_mode="psy_vortex",
        vocal_pocket_db=-2.8,
        acestep_tags="shamanic psytrance tandav groove, rolling 16th-note psy bassline, hypnotic acid leads, tribal dhol and tabla transients, ecstatic trance build",
        seo_keywords=["psytrance tandav", "vedic rave", "shamanic psytrance", "144 bpm trance"],
        seo_hashtags=["#Psytrance", "#TandavRave", "#VedicEDM"],
        description="High-energy psytrance and tribal percussion tailored for energetic chants and mantras.",
    ),
    StyleSpec(
        id="desi_hype_trap",
        label="Desi Hype Trap & Dhol",
        modes=["create", "remix", "mashup"],
        bpm_min=120,
        bpm_max=145,
        default_bpm=134,
        target_lufs=-8.5,
        default_video_mode="bass_quake",
        vocal_pocket_db=-3.0,
        acestep_tags="desi hype trap, booming 808 sub bass, punchy dhol and tasha fills, crisp trap hi-hats, aggressive festival club drop",
        seo_keywords=["desi hype trap", "indian trap dhol", "808 desi mix", "club hype beat"],
        seo_hashtags=["#DesiTrap", "#DholBass", "#HypeBeat"],
        description="Punchy desi percussion combined with heavy 808 sub bass and festival trap energy.",
    ),
    StyleSpec(
        id="cyber_synth_action",
        label="Cyberpunk Synth Action",
        modes=["create", "remix", "mashup"],
        bpm_min=124,
        bpm_max=146,
        default_bpm=135,
        target_lufs=-9.0,
        default_video_mode="neon_wave",
        vocal_pocket_db=-3.0,
        acestep_tags="dark cyberpunk synth action, pulsing analog bass arpeggio, heavy gated percussion, tense sci-fi brass swells, high-adrenaline drive",
        seo_keywords=["cyberpunk synth", "dark synthwave action", "135 bpm synth", "night drive action"],
        seo_hashtags=["#CyberpunkSynth", "#DarkSynth", "#ActionMix"],
        description="Driving dark synthwave and industrial action pulses for high-focus or high-speed ideas.",
    ),
    StyleSpec(
        id="melodic_progressive_peak",
        label="Melodic Progressive Peak",
        modes=["create", "remix", "mashup"],
        bpm_min=124,
        bpm_max=136,
        default_bpm=130,
        target_lufs=-9.5,
        default_video_mode="eclipse_halo",
        vocal_pocket_db=-3.0,
        acestep_tags="melodic progressive peak trance, soaring supersaw chords, emotional breakdown pads, tight sidechained bass, uplifting stadium drop",
        seo_keywords=["melodic progressive", "peak trance", "130 bpm progressive", "festival anthem"],
        seo_hashtags=["#MelodicProgressive", "#PeakTrance", "#130BPM"],
        description="Emotional harmonic progression building into soaring melodic peak drops.",
    ),
]


def _slugify_id(raw: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    return clean


def _dedupe(items: Sequence[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for x in items:
        s = str(x or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


class MusicRegistryService:
    """
    Thread-safe dynamic registry for music languages and vocal-mix/create/remix/mashup styles.
    Single source of truth shared by FastAPI /api/options, style_utils, seo_service,
    metadata_service, and MultiVocalMashupService.
    """

    def __init__(self, registry_path: Path = Path("data/music_registry.json")) -> None:
        self._lock = threading.RLock()
        self.registry_path = Path(registry_path)

    def _read_custom_file(self) -> RegistryFileSchema:
        if not self.registry_path.is_file():
            return RegistryFileSchema()
        try:
            raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return RegistryFileSchema(**raw)
        except Exception:
            pass
        return RegistryFileSchema()

    def _write_custom_file(self, data: RegistryFileSchema) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry_path.write_text(
            json.dumps(data.model_dump(mode="json"), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def list_languages(self) -> List[LanguageSpec]:
        with self._lock:
            merged: Dict[str, LanguageSpec] = {lang.code: lang for lang in BUILTIN_LANGUAGES}
            custom = self._read_custom_file()
            for lang in custom.languages:
                merged[lang.code] = lang
            return list(merged.values())

    def get_language(self, code: Optional[str]) -> Optional[LanguageSpec]:
        target = str(code or "").strip().lower()
        if not target:
            return None
        for lang in self.list_languages():
            if lang.code.lower() == target or lang.label.lower() == target:
                return lang
        return None

    def upsert_language(self, payload: Dict[str, Any]) -> LanguageSpec:
        code = _slugify_id(payload.get("code") or payload.get("label") or "")
        if not code:
            raise ValueError("Language code or label is required.")
        label = str(payload.get("label") or code.replace("_", " ").title()).strip()
        acestep_lang = str(payload.get("acestep_lang") or ("hi" if code in {"hinglish", "punglish"} else "en")).strip()
        script_hint = str(payload.get("script_hint") or f"Natural phonetic phrasing for {label} vocals.").strip()

        raw_kw = payload.get("seo_keywords") or []
        if isinstance(raw_kw, str):
            seo_kw = [k.strip() for k in raw_kw.split(",") if k.strip()]
        else:
            seo_kw = [str(k).strip() for k in raw_kw if str(k).strip()]
        if not seo_kw:
            seo_kw = [f"{label.lower()} remix", f"{label.lower()} mashup"]

        raw_h = payload.get("seo_hashtags") or []
        if isinstance(raw_h, str):
            seo_h = [h.strip() for h in re.split(r"[\s,]+", raw_h) if h.strip()]
        else:
            seo_h = [str(h).strip() for h in raw_h if str(h).strip()]
        seo_h = [h if h.startswith("#") else f"#{re.sub(r'[^A-Za-z0-9_]', '', h)}" for h in seo_h]
        seo_h = [h for h in _dedupe(seo_h) if len(h) > 1]
        if not seo_h:
            clean_tag = re.sub(r"[^A-Za-z0-9_]", "", label)
            seo_h = [f"#{clean_tag}Music"] if clean_tag else []

        spec = LanguageSpec(
            code=code,
            label=label,
            acestep_lang=acestep_lang,
            script_hint=script_hint,
            seo_keywords=_dedupe(seo_kw),
            seo_hashtags=seo_h,
            is_custom=True,
        )

        with self._lock:
            custom = self._read_custom_file()
            remaining = [l for l in custom.languages if l.code != code]
            remaining.append(spec)
            custom.languages = remaining
            self._write_custom_file(custom)
        return spec

    def list_styles(self, mode: Optional[str] = None) -> List[StyleSpec]:
        with self._lock:
            merged: Dict[str, StyleSpec] = {s.id: s for s in [*BUILTIN_VOCAL_MIX_STYLES, *EXTRA_DYNAMIC_STYLES]}
            custom = self._read_custom_file()
            for st in custom.styles:
                merged[st.id] = st
            items = list(merged.values())
            if mode and mode != "all":
                items = [s for s in items if mode in s.modes]
            return items

    def get_style(self, style_id: Optional[str]) -> Optional[StyleSpec]:
        target = _slugify_id(style_id or "")
        if not target:
            return None
        for st in self.list_styles():
            if st.id == target:
                return st
        return None

    def upsert_style(self, payload: Dict[str, Any]) -> StyleSpec:
        sid = _slugify_id(payload.get("id") or payload.get("label") or "")
        if not sid:
            raise ValueError("Style id or label is required.")
        label = str(payload.get("label") or sid.replace("_", " ").title()).strip()

        raw_modes = payload.get("modes") or ["create", "remix", "mashup"]
        if isinstance(raw_modes, str):
            raw_modes = [m.strip().lower() for m in raw_modes.split(",") if m.strip()]
        modes: List[WorkflowMode] = [
            m for m in raw_modes if m in ("create", "remix", "mashup")
        ] or ["create", "remix", "mashup"]

        bpm_min = max(45, min(200, int(payload.get("bpm_min") or 95)))
        bpm_max = max(bpm_min, min(210, int(payload.get("bpm_max") or 145)))
        default_bpm = max(bpm_min, min(bpm_max, int(payload.get("default_bpm") or ((bpm_min + bpm_max) // 2))))
        target_lufs = float(payload.get("target_lufs") if payload.get("target_lufs") is not None else -9.5)
        vocal_pocket_db = float(payload.get("vocal_pocket_db") if payload.get("vocal_pocket_db") is not None else -3.0)

        raw_kw = payload.get("seo_keywords") or []
        if isinstance(raw_kw, str):
            seo_kw = [k.strip() for k in raw_kw.split(",") if k.strip()]
        else:
            seo_kw = [str(k).strip() for k in raw_kw if str(k).strip()]
        if not seo_kw:
            seo_kw = [label.lower(), f"{label.lower()} mix", f"{default_bpm} bpm"]

        raw_h = payload.get("seo_hashtags") or []
        if isinstance(raw_h, str):
            seo_h = [h.strip() for h in re.split(r"[\s,]+", raw_h) if h.strip()]
        else:
            seo_h = [str(h).strip() for h in raw_h if str(h).strip()]
        seo_h = [h if h.startswith("#") else f"#{re.sub(r'[^A-Za-z0-9_]', '', h)}" for h in seo_h]
        seo_h = [h for h in _dedupe(seo_h) if len(h) > 1]
        if not seo_h:
            clean_tag = re.sub(r"[^A-Za-z0-9_]", "", label)
            seo_h = [f"#{clean_tag}"] if clean_tag else []

        spec = StyleSpec(
            id=sid,
            label=label,
            modes=modes,
            bpm_min=bpm_min,
            bpm_max=bpm_max,
            default_bpm=default_bpm,
            target_lufs=target_lufs,
            default_video_mode=str(payload.get("default_video_mode") or "bass_quake").strip(),
            vocal_pocket_db=vocal_pocket_db,
            acestep_tags=str(payload.get("acestep_tags") or f"{label.lower()}, clean mix, punchy low end, vocal pocket").strip(),
            seo_keywords=_dedupe(seo_kw),
            seo_hashtags=seo_h,
            description=str(payload.get("description") or f"Custom vocal-mix style: {label}").strip(),
            is_custom=True,
        )

        with self._lock:
            custom = self._read_custom_file()
            remaining = [s for s in custom.styles if s.id != sid]
            remaining.append(spec)
            custom.styles = remaining
            self._write_custom_file(custom)
        return spec

    def export_catalog(self) -> Dict[str, Any]:
        langs = self.list_languages()
        styles = self.list_styles()
        return {
            "languages": [l.code for l in langs],
            "languages_catalog": [l.model_dump(mode="json") for l in langs],
            "styles_catalog": [s.model_dump(mode="json") for s in styles],
            "mashup_styles": [s.id for s in styles if "mashup" in s.modes],
            "workflows": [
                {"id": "create", "label": "Create (Original)"},
                {"id": "remix", "label": "Remix (Single Vocal)"},
                {"id": "mashup", "label": "Mashup (Multi-Song Vocals + Lyrics)"},
            ],
        }


_DEFAULT_REGISTRY = MusicRegistryService()


def get_default_registry() -> MusicRegistryService:
    return _DEFAULT_REGISTRY


def set_default_registry_path(path: Path) -> MusicRegistryService:
    global _DEFAULT_REGISTRY
    _DEFAULT_REGISTRY = MusicRegistryService(registry_path=path)
    return _DEFAULT_REGISTRY
