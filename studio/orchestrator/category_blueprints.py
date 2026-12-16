from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


CATEGORY_BLUEPRINTS: Dict[str, Dict[str, Any]] = {
    "gym": {
        "id": "gym",
        "label": "Gym / Workout Motivation",
        "description": "High-adrenaline PR energy, punchy distorted kick/bass, gapless transitions, tight hype vocals.",
        "default_style": "hardstyle_pr",
        "alt_styles": ["workout_hype", "drift_phonk_aggressive", "hard_techno_rave", "motivational_anthem"],
        "bpm_range": (145, 156),
        "default_bpm": 150,
        "default_key": "G minor",
        "target_lufs": -7.5,
        "recommended_video_mode": "bass_quake",
        "voice_type": "male",
        "voice_cue": "aggressive high-adrenaline male hype vocal and raw workout motivation chant, locked tightly to the beat with crowd backing shouts",
        "sound_palette": "punchy hardstyle kick or distorted 808 sub bass, soaring supersaw lead, tension snare rolls, continuous gapless drops, loud club master",
        "avoid_cues": ["long silence", "sleepy ambient pad", "abrupt pre-drop pause"],
        "keywords": ("gym", "workout", "pr", "hardstyle", "lift", "pump", "beast", "hustle", "motivation", "fitness", "phonk"),
        "dsp_thresholds": {
            "max_silence_sec": 1.6,
            "min_sub_bass_ratio": 0.14,
            "min_onset_density": 2.4,
            "max_onset_density": 14.0,
            "loudness_floor_offset_db": 5.0,
        },
        "build_steps": [
            {
                "step": 1,
                "section": "[Intro]",
                "goal": "Set immediate adrenaline tension in 4–8 bars",
                "music_cue": "Filtered kick pulse + dark riser synth + subtle crowd/breath FX (zero dead air)",
                "script_cue": "Short 2–4 word spoken rally cue or [Instrumental] pulse lock",
            },
            {
                "step": 2,
                "section": "[Verse 1]",
                "goal": "Establish relentless forward momentum",
                "music_cue": "Tight rolling sub bass + crisp 16th-note percussion transients",
                "script_cue": "Punchy 4–6 syllable grit lines locked directly to kick/snare",
            },
            {
                "step": 3,
                "section": "[Build-up 1]",
                "goal": "Escalate heart rate right before the heavy set",
                "music_cue": "Accelerating snare rolls (8th -> 16th -> 32nd) + rising supersaw pitch sweep",
                "script_cue": "One sharp call-and-response shout (crowd echo in parentheses) leading straight into the drop",
            },
            {
                "step": 4,
                "section": "[Drop 1]",
                "goal": "Maximum bass-boosted PR payoff",
                "music_cue": "Full crunchy gated kick + reverse bass + wide detuned supersaw anthem hook",
                "script_cue": "[Instrumental] or single-word chanted hook hits on beat 1",
            },
            {
                "step": 5,
                "section": "[Breakdown] -> [Drop 2]",
                "goal": "Brief emotional lift without losing groove, then bigger second drop",
                "music_cue": "Keep light pulsing pad/arp underneath strings/piano so no silence gap forms, launch faster snare build into Drop 2",
                "script_cue": "Short triumphant 2-line mantra before explosive final drop",
            },
            {
                "step": 6,
                "section": "[Outro]",
                "goal": "Clean DJ/playlist-ready ending",
                "music_cue": "Strip to driving kick + sub tail for 4 bars and end cleanly",
                "script_cue": "[Instrumental]",
            },
        ],
    },
    "relax": {
        "id": "relax",
        "label": "Relax / Calm / Ambient",
        "description": "Soothing slow tempo, warm pads, felt piano/flute, gentle dynamics, restorative calm mood.",
        "default_style": "relaxing_ambient",
        "alt_styles": ["chill_deep_house", "sufi_deep_trance"],
        "bpm_range": (68, 88),
        "default_bpm": 76,
        "default_key": "C major",
        "target_lufs": -13.0,
        "recommended_video_mode": "cinematic",
        "voice_type": "female",
        "voice_cue": "soft warm breathy vocal hums and gentle airy harmonies with lush hall reverb",
        "sound_palette": "warm analog synth pads, gentle felt grand piano arpeggios, soft bamboo flute, subtle rain or ocean breeze texture, smooth warm low end, spacious stereo mix",
        "avoid_cues": ["distorted hardstyle kick", "aggressive screech", "harsh limiter clipping", "rapid snare roll"],
        "keywords": ("relax", "relaxing", "calm", "sleep", "meditation", "peace", "ambient", "chill", "zen", "healing", "spa", "lofi", "soothing", "stress"),
        "dsp_thresholds": {
            "max_silence_sec": 3.5,
            "min_sub_bass_ratio": 0.0,
            "min_onset_density": 0.25,
            "max_onset_density": 4.2,
            "loudness_floor_offset_db": 7.0,
        },
        "build_steps": [
            {
                "step": 1,
                "section": "[Intro]",
                "goal": "Slow breathing rate and open a safe acoustic space",
                "music_cue": "Warm low-passed analog pad swell + soft nature/rain texture + sparse felt piano notes",
                "script_cue": "[Instrumental] or gentle sustained wordless vocal hum",
            },
            {
                "step": 2,
                "section": "[Verse 1]",
                "goal": "Introduce a soothing, predictable melodic motif",
                "music_cue": "Slow fingerpicked acoustic guitar or felt piano arpeggios at 72–80 BPM with soft warm sub drone",
                "script_cue": "Slow 5–7 syllable calming imagery lines with wide breathing room (or stay purely instrumental)",
            },
            {
                "step": 3,
                "section": "[Chorus]",
                "goal": "Warm emotional bloom without volume spikes",
                "music_cue": "Layer soft bamboo flute or cello counter-melody + silky shimmer pad",
                "script_cue": "Gentle repeating reassuring refrain (soft harmony in parentheses)",
            },
            {
                "step": 4,
                "section": "[Bridge]",
                "goal": "Deep meditative drift",
                "music_cue": "Let percussion fade completely; sustain warm major-7th chords with delicate bell/chime accents",
                "script_cue": "[Instrumental]",
            },
            {
                "step": 5,
                "section": "[Chorus 2]",
                "goal": "Return to the comforting home motif",
                "music_cue": "Bring back gentle brushed pulse + piano + flute in balanced warm stereo",
                "script_cue": "Soft reprise of the main calming motif",
            },
            {
                "step": 6,
                "section": "[Outro]",
                "goal": "Gradual fade into stillness",
                "music_cue": "Peel layers one by one down to a single warm pad chord and soft ambience fade",
                "script_cue": "[Instrumental]",
            },
        ],
    },
    "focus": {
        "id": "focus",
        "label": "Deep Focus / Study / Coding",
        "description": "Hypnotic flow-state groove, steady rhythm without distracting vocal hooks, clean balanced mix.",
        "default_style": "melodic_techno",
        "alt_styles": ["neuro_dnb_focus", "chill_deep_house", "night_drive_synth"],
        "bpm_range": (116, 130),
        "default_bpm": 124,
        "default_key": "A minor",
        "target_lufs": -10.5,
        "recommended_video_mode": "cyber_grid",
        "voice_type": "female",
        "voice_cue": "minimal ethereal atmospheric vocal chops tucked softly behind the groove",
        "sound_palette": "hypnotic rolling arpeggio synth, clean tight kick, warm pulsing bassline, subtle crisp hi-hats, evolving analog filter sweeps, smooth fatigue-free mix",
        "avoid_cues": ["loud shouting", "abrupt stop-start jumps", "harsh treble resonance"],
        "keywords": ("focus", "study", "coding", "deep work", "flow", "productive", "concentration", "techno", "dnb"),
        "dsp_thresholds": {
            "max_silence_sec": 2.2,
            "min_sub_bass_ratio": 0.08,
            "min_onset_density": 1.2,
            "max_onset_density": 10.0,
            "loudness_floor_offset_db": 6.0,
        },
        "build_steps": [
            {
                "step": 1,
                "section": "[Intro]",
                "goal": "Lock into steady cognitive rhythm smoothly",
                "music_cue": "Filtered hypnotic 16th-note synth arp + soft kick pulse",
                "script_cue": "[Instrumental]",
            },
            {
                "step": 2,
                "section": "[Groove A]",
                "goal": "Establish distraction-free forward pulse",
                "music_cue": "Warm rolling bassline + crisp closed hi-hats + gradual cutoff modulation",
                "script_cue": "[Instrumental] or subtle atmospheric vocal texture",
            },
            {
                "step": 3,
                "section": "[Progression]",
                "goal": "Maintain engagement with subtle harmonic evolution",
                "music_cue": "Add airy secondary pluck + wide stereo pad swells",
                "script_cue": "[Instrumental]",
            },
            {
                "step": 4,
                "section": "[Breakdown]",
                "goal": "Brief mental reset without breaking concentration",
                "music_cue": "Drop kick for 4–8 bars while keeping the arp ticking softly",
                "script_cue": "Single subtle whispered/echoed phrase (optional)",
            },
            {
                "step": 5,
                "section": "[Groove B]",
                "goal": "Full immersive flow state",
                "music_cue": "Full steady kick, bass, arp, and warm lead motif with smooth top end",
                "script_cue": "[Instrumental]",
            },
            {
                "step": 6,
                "section": "[Outro]",
                "goal": "Loop-friendly smooth wind-down",
                "music_cue": "Gradually close low-pass filter over 8 bars to clean finish",
                "script_cue": "[Instrumental]",
            },
        ],
    },
    "spiritual_mantra": {
        "id": "spiritual_mantra",
        "label": "Spiritual / Shamanic Mantra",
        "description": "Hypnotic Indian fusion or psytrance mantra with crisp rhythmic chant cadence and deep sub-bass.",
        "default_style": "shamanic_psy_mantra",
        "alt_styles": ["sufi_deep_trance", "desi_trance", "psytrance_drive"],
        "bpm_range": (136, 148),
        "default_bpm": 144,
        "default_key": "Eb minor",
        "target_lufs": -8.5,
        "recommended_video_mode": "psy_vortex",
        "voice_type": "male",
        "voice_cue": "deep resonant rhythmic male mantra chant with sacred temple choir backing harmonics",
        "sound_palette": "rolling 16th-note psytrance sub bass, shamanic frame drums and tabla transients, mystical bansuri/sitar motifs, acid psychedelic leads, wide sacred reverb",
        "avoid_cues": ["off-beat muddy vocals", "empty silent pauses"],
        "keywords": ("mantra", "shiva", "om", "shamanic", "spiritual", "sufi", "sanatani", "bhakti", "psytrance", "temple", "tandav"),
        "dsp_thresholds": {
            "max_silence_sec": 1.8,
            "min_sub_bass_ratio": 0.12,
            "min_onset_density": 2.0,
            "max_onset_density": 14.0,
            "loudness_floor_offset_db": 5.5,
        },
        "build_steps": [
            {
                "step": 1,
                "section": "[Intro]",
                "goal": "Create sacred hypnotic atmosphere immediately",
                "music_cue": "Deep tanpura/sub drone + distant temple bell + organic dhol/frame drum pulse",
                "script_cue": "Slow resonant opening mantra invocation (echoed chorus in parentheses)",
            },
            {
                "step": 2,
                "section": "[Verse 1]",
                "goal": "Lock vocal chant syllables tightly to the rolling bass",
                "music_cue": "Introduce crisp 16th-note rolling psy bass + tight tabla/shaker groove",
                "script_cue": "Short 4–6 syllable Sanskrit/Hinglish chant lines in hypnotic repetition",
            },
            {
                "step": 3,
                "section": "[Build-up 1]",
                "goal": "Build ecstatic trance energy",
                "music_cue": "Rising psychedelic acid synth + accelerating tribal percussion rolls",
                "script_cue": "Layered call-and-response chant building pitch and intensity",
            },
            {
                "step": 4,
                "section": "[Drop 1]",
                "goal": "Full ecstatic shamanic psytrance release",
                "music_cue": "Punchy psy kick + rolling sub bass + hypnotic lead hook + chopped mantra accents",
                "script_cue": "[Instrumental] with brief rhythmic chant stabs",
            },
            {
                "step": 5,
                "section": "[Breakdown] -> [Drop 2]",
                "goal": "Mystical flute/sitar breathe then peak climax",
                "music_cue": "Keep low drone active under bansuri/sitar lead, surge into heavier Drop 2",
                "script_cue": "Sacred centerpiece chant followed by full chorus drop",
            },
            {
                "step": 6,
                "section": "[Outro]",
                "goal": "Resolve back into grounded temple resonance",
                "music_cue": "Strip rolling bass to frame drum + lingering tanpura drone",
                "script_cue": "[Instrumental]",
            },
        ],
    },
    "club_party": {
        "id": "club_party",
        "label": "Club / Desi DJ / Phonk",
        "description": "High-bounce dancefloor groove, punchy 808/cowbell/dhol hooks, instant replayability.",
        "default_style": "desi_dj_club",
        "alt_styles": ["drift_phonk_aggressive", "desi_bass_trap", "phonk_house", "brazilian_phonk_slowed"],
        "bpm_range": (124, 142),
        "default_bpm": 132,
        "default_key": "F minor",
        "target_lufs": -8.0,
        "recommended_video_mode": "neon_wave",
        "voice_type": "duet",
        "voice_cue": "energetic rhythmic club hook vocals with punchy call-and-response crowd chants",
        "sound_palette": "punchy club kick, bouncy sub-bass groove, bright lead riff, crisp claps and desi percussion fills, wide festival stereo master",
        "avoid_cues": ["long dead air", "thin low end"],
        "keywords": ("club", "dj", "party", "dance", "desi", "banger", "bollywood", "bass", "trap", "car", "drive"),
        "dsp_thresholds": {
            "max_silence_sec": 1.75,
            "min_sub_bass_ratio": 0.13,
            "min_onset_density": 2.0,
            "max_onset_density": 14.0,
            "loudness_floor_offset_db": 5.5,
        },
        "build_steps": [
            {
                "step": 1,
                "section": "[Intro]",
                "goal": "Hook the listener in the first 4 seconds",
                "music_cue": "Signature melodic/cowbell/dhol hook + punchy kick tease",
                "script_cue": "Short signature vocal tag or hype callout",
            },
            {
                "step": 2,
                "section": "[Verse 1]",
                "goal": "Build swagger and bounce",
                "music_cue": "Tight bass groove + crisp claps and syncopated percussion",
                "script_cue": "Catchy rhythmic Hinglish/English lines with strong end rhymes",
            },
            {
                "step": 3,
                "section": "[Build-up 1]",
                "goal": "Lift the dancefloor together",
                "music_cue": "Snare build + pitched vocal chops + riser sweep",
                "script_cue": "Pre-drop hook line everyone can shout back",
            },
            {
                "step": 4,
                "section": "[Drop 1]",
                "goal": "Maximum club bounce and sub-bass impact",
                "music_cue": "Heavy sub bass + lead hook + tight club kick",
                "script_cue": "Short memorable 2-word hook chant + [Instrumental] groove",
            },
            {
                "step": 5,
                "section": "[Verse 2] -> [Drop 2]",
                "goal": "Escalate energy with a fresh percussion/synth variation",
                "music_cue": "Add extra top-line counter-melody and harder percussion fills into Drop 2",
                "script_cue": "Fresh hype verse into biggest final chorus",
            },
            {
                "step": 6,
                "section": "[Outro]",
                "goal": "DJ-friendly clean mix-out",
                "music_cue": "4–8 bars of clean kick + bass groove",
                "script_cue": "[Instrumental]",
            },
        ],
    },
    "cinematic_motivation": {
        "id": "cinematic_motivation",
        "label": "Cinematic / Uplifting Anthem",
        "description": "Emotional orchestral/piano storytelling building into euphoric soaring trance/anthem peaks.",
        "default_style": "motivational_anthem",
        "alt_styles": ["uplifting_trance", "garrix_trance", "night_drive_synth"],
        "bpm_range": (128, 140),
        "default_bpm": 134,
        "default_key": "D minor",
        "target_lufs": -8.5,
        "recommended_video_mode": "eclipse_halo",
        "voice_type": "male",
        "voice_cue": "passionate soaring anthem vocals with emotional depth and wide stadium backing harmonies",
        "sound_palette": "expressive grand piano, sweeping cinematic strings, warm pulsing bassline, euphoric supersaw lead, triumphant festival percussion, clean wide master",
        "avoid_cues": ["abrupt silent gaps", "harsh distortion"],
        "keywords": ("uplifting", "trance", "euphoric", "epic", "anthem", "cinematic", "inspire", "dream", "garrix", "emotional", "triumph"),
        "dsp_thresholds": {
            "max_silence_sec": 2.0,
            "min_sub_bass_ratio": 0.10,
            "min_onset_density": 1.6,
            "max_onset_density": 13.0,
            "loudness_floor_offset_db": 5.5,
        },
        "build_steps": [
            {
                "step": 1,
                "section": "[Intro]",
                "goal": "Set an inspiring emotional story hook",
                "music_cue": "Warm grand piano chords + subtle atmospheric string pad",
                "script_cue": "Intimate 2-line opening thought",
            },
            {
                "step": 2,
                "section": "[Verse 1]",
                "goal": "Introduce gentle forward pulse",
                "music_cue": "Add soft pulsing bass + crisp plucks under the piano",
                "script_cue": "Relatable struggle-to-strength storytelling lines",
            },
            {
                "step": 3,
                "section": "[Build-up 1]",
                "goal": "Create goosebump tension",
                "music_cue": "Swelling orchestral strings + rising filter supersaw + snare build",
                "script_cue": "Rising triumphant pre-chorus anthem line",
            },
            {
                "step": 4,
                "section": "[Drop 1]",
                "goal": "Euphoric melodic payoff",
                "music_cue": "Massive soaring supersaw melody + tight driving kick and sub bass",
                "script_cue": "[Instrumental] or soaring vocal hook",
            },
            {
                "step": 5,
                "section": "[Breakdown] -> [Drop 2]",
                "goal": "Peak emotional lift with seamless energy bridge",
                "music_cue": "Piano + strings with warm continuous pad underneath, surging into final anthem drop",
                "script_cue": "Climactic unifying chorus refrain",
            },
            {
                "step": 6,
                "section": "[Outro]",
                "goal": "Memorable uplifting resolution",
                "music_cue": "Resolve on resonant piano chord and warm string tail",
                "script_cue": "[Instrumental]",
            },
        ],
    },
}


def list_categories() -> List[Dict[str, Any]]:
    """Returns UI-friendly metadata for all supported production categories."""
    return [
        {
            "id": bp["id"],
            "label": bp["label"],
            "description": bp["description"],
            "default_style": bp["default_style"],
            "bpm_range": list(bp["bpm_range"]),
            "default_bpm": bp["default_bpm"],
            "target_lufs": bp["target_lufs"],
            "recommended_video_mode": bp["recommended_video_mode"],
        }
        for bp in CATEGORY_BLUEPRINTS.values()
    ]


def detect_category(
    intent: str = "",
    style: str = "",
    explicit_category: Optional[str] = None,
) -> str:
    """Resolves the best-matching category id from explicit selection, style preset, or intent keywords."""
    if explicit_category and explicit_category.strip().lower() in CATEGORY_BLUEPRINTS:
        return explicit_category.strip().lower()

    style_norm = str(style or "").strip().lower()
    for cid, bp in CATEGORY_BLUEPRINTS.items():
        if style_norm and (style_norm == bp["default_style"] or style_norm in bp["alt_styles"]):
            return cid

    text = f"{intent or ''} {style or ''}".lower()
    scores: List[Tuple[int, str]] = []
    for cid, bp in CATEGORY_BLUEPRINTS.items():
        hits = sum(1 for kw in bp["keywords"] if kw in text)
        if hits > 0:
            scores.append((hits, cid))
    if scores:
        scores.sort(key=lambda pair: pair[0], reverse=True)
        return scores[0][1]

    return "cinematic_motivation"


def get_category_blueprint(
    category: Optional[str] = None,
    intent: str = "",
    style: str = "",
) -> Dict[str, Any]:
    cid = detect_category(intent=intent, style=style, explicit_category=category)
    return CATEGORY_BLUEPRINTS[cid]


def build_script_template_from_steps(
    blueprint: Dict[str, Any],
    title: str = "",
    custom_steps: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Converts a category's build steps into an ACE-Step 1.5 structured lyrics/script scaffold."""
    steps = custom_steps or blueprint["build_steps"]
    blocks: List[str] = []
    for st in steps:
        sec = str(st.get("section") or "[Section]").strip()
        if "->" in sec:
            parts = [p.strip() for p in sec.split("->")]
            for idx, part in enumerate(parts):
                cue = st.get("script_cue") if idx == 0 else "[Instrumental]"
                blocks.append(f"{part}\n{cue}")
        else:
            cue = str(st.get("script_cue") or "[Instrumental]").strip()
            blocks.append(f"{sec}\n{cue}")
    return "\n\n".join(blocks).strip() + "\n"
