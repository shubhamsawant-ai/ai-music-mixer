from __future__ import annotations

import copy
from typing import Any, Dict

# --- Voice Shortcuts (Male / Female / Duet, auto-adapted for Hindi vs. General) ---
VOICE_PRESETS: Dict[str, Dict[str, str]] = {
    "male": {
        "default": "deep powerful male EDM vocal, energetic and anthemic",
        "hi": "deep powerful Indian male playback EDM vocal with clear Hindi pronunciation",
    },
    "female": {
        "default": "soaring powerful female EDM vocal, bright and emotional",
        "hi": "soaring modern Indian female playback EDM vocal with clear Hindi pronunciation",
    },
    "duet": {
        "default": (
            "male and female duet vocals, deep baritone male vocal and high bright female vocal, "
            "alternating verses and layered harmonies on the chorus"
        ),
        "hi": (
            "male and female Indian playback duet vocals, deep powerful Indian male vocal and soaring bright "
            "Indian female vocal with clear Hindi pronunciation, alternating verses and layered harmonies on the chorus"
        ),
    },
}

# --- Remix Presets (Vocal Extraction -> New Band -> Producer Mix) ---
# Every entry conforms to: instruments, step2_prompt, step3_prompt, cover_strength, genre, target_lufs, de_hiss_cutoff
REMIX_PRESETS: Dict[str, Dict[str, Any]] = {
    "acoustic": {
        "genre": "Acoustic Chill",
        "target_lufs": -13.5,
        "de_hiss_cutoff": 15000.0,
        "instruments": "acoustic guitar, soft cajon drums, warm sub bass, Rhodes piano",
        "step2_prompt": (
            "warm calming unplugged acoustic chill arrangement, fingerpicked nylon guitar chords, "
            "crisp solid kick and soft rimshot, deep warm sub bass, relaxing studio feel"
        ),
        "step3_prompt": "warm calming acoustic chill studio master, deep smooth sub bass, crisp solid kick, intimate glued vocal",
        "cover_strength": 0.68,
    },
    "deep_house": {
        "genre": "Deep House",
        "target_lufs": -11.5,
        "de_hiss_cutoff": 14500.0,
        "instruments": "deep house drums, warm sub bass, analog synth pads, plucked guitar",
        "step2_prompt": (
            "smooth organic deep house groove, solid four-on-the-floor kick, rolling deep sub bass, "
            "lush sunset pads, crisp subtle shakers"
        ),
        "step3_prompt": "solid punchy organic deep house master, tight kick-to-bass sidechain, lush pads, clear glued vocal",
        "cover_strength": 0.62,
    },
    "lofi": {
        "genre": "Lo-Fi Chill",
        "target_lufs": -13.5,
        "de_hiss_cutoff": 14000.0,
        "instruments": "warm lo-fi drums, deep smooth sub bass, dusty Rhodes piano, mellow guitar",
        "step2_prompt": (
            "stress-relieving chill lo-fi R&B arrangement, crisp kick and soft snap, "
            "deep smooth sub bass, warm Rhodes chords, relaxing studio feel"
        ),
        "step3_prompt": "warm calming lo-fi studio master, round sub bass, crisp kick, smooth cozy room glue",
        "cover_strength": 0.65,
    },
    "cinematic": {
        "genre": "Cinematic Ballad",
        "target_lufs": -14.0,
        "de_hiss_cutoff": 15500.0,
        "instruments": "felt grand piano, warm cello, soft orchestral strings, minimal brushed percussion",
        "step2_prompt": (
            "calming cinematic neo-classical ballad, warm felt grand piano arpeggios, "
            "lush slow cello and strings, subtle heartbeat kick"
        ),
        "step3_prompt": "warm intimate cinematic master, lush wide strings, gentle breathing dynamics, emotional vocal glue",
        "cover_strength": 0.70,
    },
    "garrix_trance": {
        "genre": "Progressive Trance",
        "target_lufs": -10.5,
        "de_hiss_cutoff": 14500.0,
        "instruments": "festival four-on-the-floor kick, sidechained supersaw synth leads, driving trance bassline, emotional piano chords, snare risers",
        "step2_prompt": (
            "euphoric festival progressive house and melodic trance in the style of Martin Garrix, "
            "anthemic bright supersaw lead melody, emotional piano breakdown, driving sidechained bass, massive festival energy"
        ),
        "step3_prompt": "punchy festival EDM progressive trance master, tight kick-bass sidechain, crisp soaring synths, clear upfront vocal",
        "cover_strength": 0.56,
    },
    "uplifting_trance": {
        "genre": "Uplifting Trance",
        "target_lufs": -10.5,
        "de_hiss_cutoff": 14500.0,
        "instruments": "punchy trance kick, rolling 16th-note driving bassline, crystalline synth arpeggios, soaring supersaw lead, lush piano and strings",
        "step2_prompt": (
            "euphoric uplifting trance arrangement, rolling 16th-note driving bassline, crystalline synth arpeggios, "
            "soaring emotional supersaw lead, lush reverberated piano and string breakdown, festival anthem energy"
        ),
        "step3_prompt": "crisp wide uplifting trance master, tight rolling low end, shimmering euphoric leads, clear soaring vocal",
        "cover_strength": 0.56,
    },
    "motivational_anthem": {
        "genre": "Dark Psytrance / Mantra Techno",
        "target_lufs": -8.5,
        "de_hiss_cutoff": 13500.0,
        "instruments": (
            "hard-hitting 4x4 techno kick, relentless galloping 16th-note psytrance bassline, "
            "gritty resonant 303 acid synth stabs, hypnotic metallic arpeggios, tight tabla and dholak fills, dark drone"
        ),
        "step2_prompt": (
            "aggressive dark progressive psytrance and driving mantra techno arrangement, "
            "punchy hard-hitting four-on-the-floor techno kick, relentless galloping 16th-note rolling psytrance bassline, "
            "gritty resonant 303 acid synth stabs and metallic arpeggios, tight energetic tabla and dholak percussive fills, "
            "intense riser build-ups, dark hypnotic warehouse energy, explosive driving drops"
        ),
        "step3_prompt": (
            "loud aggressive dark psytrance and mantra techno master, tight sub-bass locked to punchy kick, "
            "sharp acid synth transients, clear upfront vocal cutting cleanly through heavy rolling bass"
        ),
        "cover_strength": 0.52,
    },
    "workout_hype": {
        "genre": "Big Room EDM",
        "target_lufs": -8.0,
        "de_hiss_cutoff": 13500.0,
        "instruments": "hard aggressive 4x4 kick, heavy bass-boosted saturated sub drop, gritty layered saw leads, rapid snare risers, energetic percussion",
        "step2_prompt": (
            "high-octane workout big-room EDM and hard-hitting bass trance arrangement, heavy bass-boosted saturated sub drop, "
            "punchy aggressive four-on-the-floor kick, gritty layered lead synths, rapid snare roll tension risers, adrenaline-pumping club drop"
        ),
        "step3_prompt": "extremely loud punchy big-room workout master, heavy controlled sub impact, aggressive crisp synths, upfront hype vocal",
        "cover_strength": 0.52,
    },
    "psytrance_drive": {
        "genre": "Psytrance",
        "target_lufs": -8.5,
        "de_hiss_cutoff": 13500.0,
        "instruments": "tight psytrance kick, relentless rolling 16th-note galloping bassline, acid 303 synth squelches, futuristic laser arpeggios, cosmic pads",
        "step2_prompt": (
            "high-energy melodic psytrance arrangement, tight punchy kick locked to a relentless rolling 16th-note galloping bassline, "
            "hypnotic acid 303 synth squelches, futuristic laser arpeggios, wide cosmic pads, gated synth build-ups"
        ),
        "step3_prompt": "tight relentless psytrance club master, locked kick-bass transient punch, crisp futuristic acid leads, clean glued vocal",
        "cover_strength": 0.54,
    },
    "melodic_techno": {
        "genre": "Melodic Techno",
        "target_lufs": -9.5,
        "de_hiss_cutoff": 14000.0,
        "instruments": "punchy dark club kick, analog Moog rolling bass, hypnotic resonant synth arps, wide dark atmospheric pads",
        "step2_prompt": (
            "dark cinematic melodic techno in the style of Afterlife and Anyma, deep analog Moog bassline, "
            "hypnotic synth arpeggio, tense atmospheric breakdown, warehouse club groove"
        ),
        "step3_prompt": "wide modern dark melodic techno master, tight sub low end, crisp atmospheric vocal glue",
        "cover_strength": 0.60,
    },
    "desi_trance": {
        "genre": "Indian Progressive Trance",
        "target_lufs": -9.0,
        "de_hiss_cutoff": 14500.0,
        "instruments": "festival 4x4 kick, heavy sidechained sub bass, bright supersaw leads, emotional piano, subtle dholak and tabla fills",
        "step2_prompt": (
            "euphoric Indian progressive trance and Bollywood festival EDM arrangement, soaring supersaw leads, "
            "driving sidechained sub bass, emotional piano and subtle tabla grooves, massive drop energy"
        ),
        "step3_prompt": "loud punchy Indian festival progressive trance master, deep controlled sub bass, crisp upfront vocal",
        "cover_strength": 0.58,
    },
    "night_drive_synth": {
        "genre": "Synthwave",
        "target_lufs": -10.0,
        "de_hiss_cutoff": 14500.0,
        "instruments": "pulsing analog 80s bassline, crisp punchy gated snare drum, shimmering neon synth arpeggios, wide analog pads, electric lead synth",
        "step2_prompt": (
            "cinematic cyberpunk synthwave and dark outrun arrangement, pulsing analog 80s bassline, punchy gated snare, "
            "shimmering neon synth arpeggios, wide nostalgic analog pads, soaring electric lead synth melody"
        ),
        "step3_prompt": "warm wide retro-futuristic synthwave master, punchy gated drums, lush analog low end, smooth upfront vocal",
        "cover_strength": 0.60,
    },
    "brazilian_phonk_slowed": {
        "genre": "Slowed Brazilian Phonk",
        "target_lufs": -8.5,
        "de_hiss_cutoff": 13000.0,
        "instruments": "slowed Brazilian funk phonk kick, crisp claps, deep bouncy 808 sub bass, dark metallic cowbell hook, dark atmospheric pads",
        "step2_prompt": (
            "slowed and reverbed dark Brazilian phonk backing track, heavy bouncy 808 sub bass, "
            "minimal dark metallic cowbell hook, steady slowed funk phonk kick and crisp claps, "
            "cavernous hall reverb, spacious mix leaving clear room for lead vocals"
        ),
        "step3_prompt": "dark atmospheric slowed Brazilian phonk master, deep mono-locked 808 sub bass, crisp claps, clean upfront vocal pocket",
        "cover_strength": 0.65,
    },
    "hardstyle_gym": {
        "genre": "Euphoric Hardstyle",
        "target_lufs": -7.5,
        "de_hiss_cutoff": 13500.0,
        "instruments": "hardstyle reverse bass, crunchy gated kick, soaring detuned supersaw leads, emotional grand piano, orchestral strings",
        "step2_prompt": (
            "euphoric gym hardstyle remix backing track, emotional piano and lush synth pad verses, "
            "massive soaring detuned supersaw chord leads, punchy hardstyle reverse bass and gated kick drops, "
            "high-adrenaline workout anthem mix supporting lead vocals"
        ),
        "step3_prompt": "loud high-impact euphoric hardstyle gym master, tight distorted kick-bass punch, soaring supersaws, clear lead vocal",
        "cover_strength": 0.60,
    },
    "desi_trap_bass": {
        "genre": "Desi Trap Bass",
        "target_lufs": -8.0,
        "de_hiss_cutoff": 13500.0,
        "instruments": "deep gliding 808 sub bass, punchy trap drums, fast hi-hat rolls, Punjabi dhol percussion fills, dark cinematic brass stabs, tumbi plucks",
        "step2_prompt": (
            "modern Desi festival trap remix backing track, deep gliding 808 sub bass, "
            "punchy trap drums and fast hi-hat rolls, subtle Punjabi dhol percussion fills, "
            "dark cinematic brass stabs and atmospheric plucks supporting lead vocals"
        ),
        "step3_prompt": "hard-hitting Desi trap club master, heavy gliding 808 sub bass, crisp rattling hats, upfront lead vocal",
        "cover_strength": 0.65,
    },
    "afro_house": {
        "genre": "Afro House",
        "target_lufs": -10.5,
        "de_hiss_cutoff": 15000.0,
        "instruments": "four-on-the-floor house kick, bouncy log-drum bassline, wooden shakers, organic congas, sunset Rhodes chords, plucked melodies",
        "step2_prompt": (
            "warm organic Afro house remix backing track, hypnotic wooden shaker percussion and congas, "
            "bouncy deep log-drum bassline, smooth four-on-the-floor house kick, "
            "lush sunset Rhodes chords and subtle plucked melodies, clean warm vocal pocket"
        ),
        "step3_prompt": "warm organic Afro house club master, groovy deep log-drum low end, crisp natural shakers, intimate glued vocal",
        "cover_strength": 0.55,
    },
    "liquid_dnb": {
        "genre": "Liquid Drum and Bass",
        "target_lufs": -9.5,
        "de_hiss_cutoff": 14500.0,
        "instruments": "fast crisp rolling breakbeat drums, smooth deep sub bassline, shimmering atmospheric synth pads, gentle emotional piano chords",
        "step2_prompt": (
            "emotional liquid drum and bass remix backing track, fast crisp rolling breakbeats, "
            "warm smooth sub-bassline, shimmering atmospheric synth pads and gentle piano chords, "
            "uplifting cinematic flow supporting clean lead vocals"
        ),
        "step3_prompt": "clean shimmering liquid DnB master, tight crisp snare transients, smooth deep sub bass, floating glued vocal",
        "cover_strength": 0.60,
    },
    "cyberpunk_midtempo": {
        "genre": "Cyberpunk Midtempo",
        "target_lufs": -8.5,
        "de_hiss_cutoff": 13500.0,
        "instruments": "stomping industrial 4x4 kick, pulsing analog saw bassline, dark neon synth arpeggios, cinematic sci-fi risers, metallic percussion",
        "step2_prompt": (
            "dark cyberpunk midtempo electro remix backing track, stomping industrial four-on-the-floor kick, "
            "pulsing analog saw bassline, dark neon synth arpeggios and cinematic sci-fi risers, "
            "heavy moody atmosphere leaving space for dramatic lead vocals"
        ),
        "step3_prompt": "heavy wide cyberpunk midtempo master, stomping industrial kick, controlled gritty saw bass, dramatic upfront vocal",
        "cover_strength": 0.65,
    },
    "hard_techno": {
        "genre": "Hard Techno",
        "target_lufs": -8.0,
        "de_hiss_cutoff": 13500.0,
        "instruments": "industrial warehouse rumble kick, driving 16th-note percussion, acid 303 synth stabs, offbeat open hi-hats, dark rave risers",
        "step2_prompt": (
            "dark warehouse hard techno remix backing track, heavy distorted industrial rumble kick, "
            "driving 16th-note percussion, acid 303 stabs and dark rave tension risers, "
            "high-impact club mix built for energetic vocal hooks"
        ),
        "step3_prompt": "pounding warehouse hard techno master, tight controlled sub rumble, sharp 303 stabs, cutting upfront vocal",
        "cover_strength": 0.70,
    },
    "sufi_ambient_chill": {
        "genre": "Sufi Chillout",
        "target_lufs": -12.5,
        "de_hiss_cutoff": 15500.0,
        "instruments": "warm atmospheric synth pads, soft acoustic guitar arpeggios, gentle bansuri flute echoes, subtle soft tabla pulse, deep warm sub swell",
        "step2_prompt": (
            "intimate late-night Sufi ambient chillout backing track, warm atmospheric pads, "
            "soft acoustic guitar arpeggios, gentle bansuri flute echoes, subtle soft tabla pulse, "
            "deep warm sub-bass swell, ultra-clean spacious mix showcasing emotional vocals"
        ),
        "step3_prompt": "spacious intimate Sufi chillout master, velvety warm low end, organic acoustic air, deeply expressive lead vocal",
        "cover_strength": 0.50,
    },
    "desi_dj_club": {
        "genre": "Desi DJ Club",
        "bpm": 132,
        "target_lufs": -8.0,
        "de_hiss_cutoff": 16000.0,
        "instruments": (
            "festival four-on-the-floor kick, heavy rolling sub bass, dholak and dhol rolls, "
            "desi brass synth stabs, trance supersaw leads, club risers"
        ),
        "step2_prompt": (
            "high-energy Indian club DJ remix, 132 bpm punchy four-on-the-floor festival kick, "
            "heavy rolling sub bassline, crisp dholak and tasha roll build-ups, bright desi brass "
            "synth stabs, euphoric trance supersaw drop chords, white noise risers and club filter sweeps"
        ),
        "step3_prompt": (
            "loud polished mainstage Indian DJ club master, tight kick-to-bass sidechain, "
            "punchy sub low-end, crisp dholak transients, wide stereo bounce, clear open midrange vocal pocket"
        ),
        "cover_strength": 0.68,
    },
    "bhojpuri_dj_hype": {
        "label": "Bhojpuri DJ Hype Trap",
        "bpm": 132,
        "key": "F minor",
        "target_lufs": -9.5,
        "de_hiss_cutoff": 14000,
        "cover_strength": 0.55,
        "instruments": (
            "hard distorted 808 sub bass, punchy trap kick, dholak, snappy claps, "
            "trap hi-hat rolls, metallic percussion, bold synth brass stabs, "
            "banjo plucks, shehnai accents"
        ),
        "prompt": (
            "aggressive desi hype trap Bhojpuri DJ remix, 132 BPM, F minor, "
            "hard distorted 808 sub bass, punchy trap kick, crisp dholak and snappy clap groove, "
            "sharp metallic percussion, bold synth brass stabs, high-energy festival drop, "
            "upfront clear Bhojpuri vocal presence, clean low-end separation, "
            "no muddiness, no harsh screeching"
        ),
        "mix_prompt": (
            "crisp clear Bhojpuri vocals centered upfront in the mix, "
            "punchy tight 808 and kick impact with clean sidechain room, "
            "sharp percussive transients, wide stereo synth stabs, "
            "controlled headroom with -1 dBTP ceiling, no clipping or pumping"
        ),
    },
    "bhojpuri_bass_quake": {
        "label": "Bhojpuri Heavy Bass Trap",
        "bpm": 128,
        "key": "D minor",
        "target_lufs": -9.8,
        "de_hiss_cutoff": 13500,
        "cover_strength": 0.50,
        "instruments": (
            "deep rumbling 808 sub bass, tight punchy kick, dhol, tabla accents, "
            "trap hi-hat rolls, crisp snare, dark gritty synth leads, "
            "low brass hits, muted banjo riffs"
        ),
        "prompt": (
            "heavy desi bass trap Bhojpuri DJ mix, 128 BPM, D minor, "
            "deep rumbling 808 sub bass, tight punchy kick, crisp dhol and tabla accents "
            "blended with trap hi-hat rolls, dark gritty synth leads, aggressive street dance bounce, "
            "clear upfront Bhojpuri vocals, clean bass separation, no muddiness"
        ),
        "mix_prompt": (
            "upfront clear Bhojpuri lead vocal with crisp articulation, "
            "heavy controlled 808 sub bass locked to kick transient, clean mid-bass clarity, "
            "sharp hi-hats and claps, balanced loud club mix without distortion or pumping"
        ),
    },
    "bhojpuri_club_dhol": {
        "label": "Bhojpuri Aggressive Club Dhol",
        "bpm": 128,
        "key": "E minor",
        "target_lufs": -9.5,
        "de_hiss_cutoff": 14500,
        "cover_strength": 0.55,
        "instruments": (
            "four-on-the-floor club kick, energetic dhol, dholak groove, "
            "tight rolling sub bassline, crisp claps, open hi-hats, "
            "bright festival synth leads, tumbi riffs, brassy stabs, sweep risers"
        ),
        "prompt": (
            "aggressive desi DJ club Bhojpuri remix, 128 BPM, E minor, "
            "driving four-on-the-floor club kick, energetic dhol and dholak groove, "
            "tight rolling bassline, crisp claps and risers, bright festival synth hooks, "
            "high-voltage dancefloor energy, crisp upfront Bhojpuri vocal clarity, clean mix"
        ),
        "mix_prompt": (
            "clear upfront Bhojpuri vocals cutting cleanly over the beat, "
            "punchy club kick and dhol transient with tight bass control, bright crisp percussion, "
            "wide energetic stereo mix, clean headroom, no harshness"
        ),
    },
    "bhojpuri_phonk_rave": {
        "label": "Bhojpuri Phonk Rave",
        "bpm": 136,
        "key": "C# minor",
        "target_lufs": -10.0,
        "de_hiss_cutoff": 14000,
        "cover_strength": 0.48,
        "instruments": (
            "hard distorted bassline, punchy rave kick, gritty metallic cowbell melody, "
            "sharp metallic percussion stabs, distorted 808, crisp hi-hats, "
            "dark rave synth pads, aggressive dholak accents"
        ),
        "prompt": (
            "aggressive phonk rave Bhojpuri DJ flip, 136 BPM, C# minor, "
            "hard distorted bassline and punchy rave kick, gritty cowbell and metallic percussive stabs, "
            "intense dark rave energy, crisp upfront Bhojpuri vocals, tight rhythmic drive, "
            "clean low-end control, no muddiness"
        ),
        "mix_prompt": (
            "crisp clear Bhojpuri vocals prominent in the mix, "
            "heavy controlled bass and punchy kick without clipping, sharp rhythmic transients, "
            "dark wide stereo energy, clean headroom, no harsh pumping"
        ),
    },
}

# --- Zero-Input Creator Presets (Text-to-Music from Scratch) ---
# Every entry conforms to: bpm, key, target_lufs, genre, default_voice, de_hiss_cutoff, prompt, structure
CREATE_PRESETS: Dict[str, Dict[str, Any]] = {
    "relaxing_ambient": {
        "bpm": 76,
        "key": "C major",
        "target_lufs": -13.0,
        "genre": "Deep House",
        "default_voice": "smooth warm soulful deep house vocal",
        "de_hiss_cutoff": 15000.0,
        "prompt": "soothing relaxing ambient chill, 76 BPM, C major, warm analog synth pads, gentle felt grand piano arpeggios, soft bamboo flute textures, subtle rain ambience, smooth warm sub bass, airy spacious stereo mix, calm restorative master",
        "structure": "[Intro - soft kick, crisp shakers, warm atmospheric pad]\n\n[Groove 1 - rolling sub bass, mellow Rhodes chords, clean guitar plucks]\n\n[Breakdown - lush sunset chords and airy ambience]\n\n[Groove 2 - full warm deep house beat, smooth melodic progression]\n\n[Outro - gentle rhythmic fade]",
    },
    "garrix_trance": {
        "bpm": 130,
        "key": "F# minor",
        "target_lufs": -10.5,
        "genre": "Progressive Trance",
        "default_voice": "soaring emotional EDM lead vocal",
        "de_hiss_cutoff": 14500.0,
        "prompt": (
            "euphoric festival progressive house and melodic big-room trance, Martin Garrix STMPD style, "
            "anthemic soaring supersaw synth lead melody, crisp punchy four-on-the-floor kick drum, "
            "heavy sidechained rolling sub bass, emotional grand piano breakdown with lush atmospheric pads, "
            "accelerating snare roll build-up with white noise riser, explosive high-energy festival drop, "
            "clean modern club mix, instrumental"
        ),
        "structure": (
            "[Intro - punchy 4x4 kick, filtered plucked synth, rhythmic hi-hats]\n\n"
            "[Breakdown - emotional grand piano chords, wide warm atmospheric trance pads, soaring melodic motif]\n\n"
            "[Build-up - rising supersaw filter sweep, accelerating snare roll, white noise sweep, brief 1-beat silence]\n\n"
            "[Drop 1 - massive anthemic supersaw lead melody, heavy sidechained bassline, punchy festival kick and claps]\n\n"
            "[Bridge - stripped emotional piano and bright arpeggio plucks]\n\n"
            "[Build-up 2 - huge layered snare build, pitched synth riser, tension peak]\n\n"
            "[Drop 2 - full euphoric climax, wider harmonies, driving trance energy]\n\n"
            "[Outro - smooth DJ-friendly beat fade out]"
        ),
    },
    "uplifting_trance": {
        "bpm": 138,
        "key": "A minor",
        "target_lufs": -10.5,
        "genre": "Uplifting Trance",
        "default_voice": "soaring ethereal uplifting trance vocal",
        "de_hiss_cutoff": 14500.0,
        "prompt": (
            "euphoric uplifting trance, 138 BPM, rolling 16th-note driving bassline, crystalline synth arpeggios, "
            "soaring emotional supersaw lead, huge lush reverberated breakdown with soft piano and strings, "
            "crisp hi-hats and punchy kick, festival anthem energy, instrumental"
        ),
        "structure": (
            "[Intro - driving kick and rolling 16th-note trance bassline]\n\n"
            "[Breakdown - lush ethereal pads, delicate piano melody, soaring string swell]\n\n"
            "[Build-up - opening lowpass filter on supersaw arp, snare roll crescendo]\n\n"
            "[Drop - euphoric uplifting trance climax, soaring lead synth, full driving bass]\n\n"
            "[Outro - rolling bass and kick DJ outro]"
        ),
    },
    "chill_deep_house": {
        "bpm": 125,
        "key": "E minor",
        "target_lufs": -13.5,
        "genre": "Deep House",
        "default_voice": "smooth warm soulful deep house vocal",
        "de_hiss_cutoff": 15000.0,
        "prompt": (
            "warm organic sunset deep house, smooth rolling sub bass, crisp tight four-on-the-floor kick, "
            "mellow Rhodes chords, airy muted guitar plucks, relaxing stress-relieving lounge vibe, instrumental"
        ),
        "structure": (
            "[Intro - soft kick, crisp shakers, warm atmospheric pad]\n\n"
            "[Groove 1 - rolling sub bass, mellow Rhodes chords, clean guitar plucks]\n\n"
            "[Breakdown - lush sunset chords and airy ambience]\n\n"
            "[Groove 2 - full warm deep house beat, smooth melodic progression]\n\n"
            "[Outro - gentle rhythmic fade]"
        ),
    },
    "motivational_anthem": {
        "bpm": 142,
        "key": "Eb minor",
        "target_lufs": -8.0,
        "genre": "Dark Psytrance / Mantra Techno",
        "default_voice": "hypnotic rhythmic Indian mantra vocal chops, deep baritone male chant and soaring classical female vocal hooks",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "aggressive dark progressive psytrance and driving mantra techno, 142 BPM, Eb minor Phrygian tension, "
            "punchy hard-hitting four-on-the-floor techno kick, relentless galloping 16th-note rolling psytrance bassline, "
            "gritty resonant 303 acid synth stabs and hypnotic metallic arpeggios, haunting Indian classical vocal alaap, "
            "rapid staccato rhythmic tribal mantra vocal chops, deep baritone male chant, tight energetic tabla and dholak fills, "
            "intense accelerating riser build-ups, explosive dark warehouse psy-techno drops, relentless hyper-focused adrenaline master"
        ),
        "structure": (
            "[Intro - dark hypnotic drone, haunting Indian classical vocal alaap, plucked sitar motif, rising sub pulse]\n\n"
            "[Build-up 1 - rolling 16th-note psy bass filtering up, rapid staccato vocal chops, tight tabla fill, pitch riser]\n\n"
            "[Drop 1 - hard pounding 4x4 kick, relentless galloping bassline, gritty squelchy 303 acid synth stabs, tribal mantra hooks]\n\n"
            "[Groove - deep baritone rhythmic male chant, sharp off-beat hi-hats, metallic acid arpeggios, nonstop forward drive]\n\n"
            "[Breakdown - stripped pounding bass pulse, soaring emotional Indian vocal riff, accelerating rhythmic chant]\n\n"
            "[Build-up 2 - rapid-fire staccato mantra cadence, double-time dholak and snare roll, explosive tension peak]\n\n"
            "[Drop 2 - maximum aggression dark psy-techno climax, heavy distorted sub bass, piercing acid lead, rhythmic vocal cuts]\n\n"
            "[Outro - relentless rolling psy bass and punchy techno kick DJ outro]"
        ),
    },
    "workout_hype": {
        "bpm": 134,
        "key": "G minor",
        "target_lufs": -8.0,
        "genre": "Big Room EDM",
        "default_voice": "high-energy aggressive hype EDM vocal",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "high-octane workout big-room EDM and hard-hitting bass trance, heavy bass-boosted saturated sub drop, "
            "punchy aggressive four-on-the-floor kick, gritty layered lead synths, relentless energetic percussion, "
            "rapid snare roll tension risers, explosive adrenaline-pumping club drop, extremely loud festival master, instrumental"
        ),
        "structure": (
            "[Intro - hard punchy kick, gritty filtered bass pulse, crisp hi-hats]\n\n"
            "[Build-up 1 - aggressive pitch riser, tight accelerating snare roll, impact hit]\n\n"
            "[Drop 1 - heavy bass-boosted big-room drop, gritty lead stabs, massive sidechained sub]\n\n"
            "[Breakdown - dark tense synth chords, rhythmic vocal chop texture, heartbeat kick]\n\n"
            "[Build-up 2 - relentless double-time snare build, loud white noise sweep]\n\n"
            "[Drop 2 - maximum intensity bass drop, wide distorted supersaws, full driving energy]\n\n"
            "[Outro - hard DJ beat out]"
        ),
    },
    "psytrance_drive": {
        "bpm": 140,
        "key": "F minor",
        "target_lufs": -8.5,
        "genre": "Psytrance",
        "default_voice": "ethereal atmospheric trance vocal chops",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "high-energy melodic psytrance, 140 BPM, tight punchy kick locked to a relentless rolling 16th-note galloping bassline, "
            "hypnotic acid 303 synth squelches, futuristic laser arpeggios, wide atmospheric cosmic pads, "
            "intense rhythmic build-up with gated synth sweeps, unstoppable forward-momentum club mix, instrumental"
        ),
        "structure": (
            "[Intro - cosmic atmospheric sweep, tight kick and rolling 16th-note psy bass]\n\n"
            "[Groove 1 - galloping bassline, hypnotic acid arpeggios, crisp off-beat hi-hats]\n\n"
            "[Breakdown - spacious futuristic synth pads, rising filtered acid melody]\n\n"
            "[Build-up - rapid snare triplets, opening resonance filter sweep, tension peak]\n\n"
            "[Drop - full relentless psytrance drive, soaring lead arp, heavy rolling low end]\n\n"
            "[Outro - hypnotic rolling bass and kick fade]"
        ),
    },
    "melodic_techno": {
        "bpm": 126,
        "key": "C minor",
        "target_lufs": -9.5,
        "genre": "Melodic Techno",
        "default_voice": "haunting ethereal dark melodic techno vocal",
        "de_hiss_cutoff": 14000.0,
        "prompt": (
            "dark cinematic melodic techno in the style of Afterlife and Anyma, deep analog Moog rolling bassline, "
            "hypnotic resonant synth arpeggio, punchy tight club kick, massive reverberated brass-like synth stabs, "
            "emotional brooding atmospheric breakdown, clean wide modern warehouse mix, instrumental"
        ),
        "structure": (
            "[Intro - punchy dark kick, deep analog bass pulse, subtle metallic percussion]\n\n"
            "[Groove 1 - hypnotic resonant arpeggio slowly opening, wide dark pads]\n\n"
            "[Breakdown - massive cinematic synth brass swell, haunting atmospheric ambience]\n\n"
            "[Build-up - rising filter cutoff on lead arp, tight tension snare, sub drop]\n\n"
            "[Drop - driving dark melodic techno climax, heavy Moog bass, soaring lead synth]\n\n"
            "[Outro - minimal pulsing bass and kick fade]"
        ),
    },
    "desi_trance": {
        "bpm": 128,
        "key": "F# minor",
        "target_lufs": -9.0,
        "genre": "Indian Progressive Trance",
        "default_voice": "powerful modern Indian playback EDM vocal with clear Hindi pronunciation",
        "de_hiss_cutoff": 14500.0,
        "prompt": (
            "euphoric Indian progressive trance and modern Bollywood festival EDM, soaring bright supersaw leads, "
            "heavy sidechained rolling sub bass, punchy four-on-the-floor kick, emotional grand piano and bansuri flute atmosphere in breakdown, "
            "subtle energetic dholak and tabla percussive fills in build-up, explosive stadium trance drop, clean loud mix, instrumental"
        ),
        "structure": (
            "[Intro - atmospheric bansuri flute motif, warm pads, rising filtered kick]\n\n"
            "[Verse - deep pulsing bassline, crisp 4x4 beat, subtle modern tabla groove]\n\n"
            "[Build-up - energetic dholak and snare roll build, rising bright supersaw sweep]\n\n"
            "[Drop 1 - explosive festival supersaw lead, heavy bass-boosted drop, stadium energy]\n\n"
            "[Breakdown - emotional piano chords, wide strings, melodic Indian motif]\n\n"
            "[Build-up 2 - huge layered percussion and synth riser, tension peak]\n\n"
            "[Drop 2 - massive euphoric climax, full driving bass and soaring harmonies]\n\n"
            "[Outro - smooth rhythmic fade with soft flute echo]"
        ),
    },
    "night_drive_synth": {
        "bpm": 118,
        "key": "D minor",
        "target_lufs": -10.0,
        "genre": "Synthwave",
        "default_voice": "smooth nostalgic retro-futuristic synthwave vocal",
        "de_hiss_cutoff": 14500.0,
        "prompt": (
            "cinematic cyberpunk synthwave and dark outrun, pulsing analog 80s bassline, crisp punchy gated snare drum, "
            "shimmering neon synth arpeggios, wide nostalgic analog pads, soaring electric lead synth melody, "
            "smooth driving midnight highway energy, warm modern mastered mix, instrumental"
        ),
        "structure": (
            "[Intro - pulsing analog bass, neon synth arp, atmospheric rain-night pad]\n\n"
            "[Verse - driving 80s kick and punchy gated snare, rhythmic retro bass]\n\n"
            "[Build-up - rising analog synth swell, tom drum fill]\n\n"
            "[Drop - soaring nostalgic lead synth melody, full wide retro-futuristic groove]\n\n"
            "[Bridge - shimmering arpeggios and warm lush pads]\n\n"
            "[Drop 2 - climactic synth solo and driving bassline]\n\n"
            "[Outro - fading neon arpeggios]"
        ),
    },
    "brazilian_phonk_slowed": {
        "bpm": 100,
        "key": "C# minor",
        "target_lufs": -8.5,
        "genre": "Slowed Brazilian Phonk",
        "default_voice": "deep pitched-down dark phonk rhythmic vocal chops with cavernous reverb",
        "de_hiss_cutoff": 13000.0,
        "prompt": (
            "slowed and reverbed dark Brazilian phonk and atmospheric drift phonk, "
            "100 BPM, C# minor, clean hypnotic dark metallic cowbell melody, "
            "deep round 808 sub bass, steady bouncy Brazilian funk phonk kick and crisp clap groove, "
            "cavernous hall reverb, dark atmospheric night drive vibe, clean minimal club mix, "
            "no dubstep, no screeching synths, instrumental"
        ),
        "structure": (
            "[Intro - cavernous hall pad, distant metallic cowbell motif, deep sub swell]\n\n"
            "[Build-up 1 - slowed funk kick pulse, crisp clap snaps, rising dark reverb tension]\n\n"
            "[Drop 1 - hypnotic dark metallic cowbell hook, heavy round 808 sub bass, bouncy Brazilian phonk groove]\n\n"
            "[Breakdown - slowed atmospheric reverb space, filtered cowbell echo, minimal sub rumble]\n\n"
            "[Build-up 2 - tight rhythmic clap fill, deep bass drop pause]\n\n"
            "[Drop 2 - full slowed nocturnal phonk stomp, deep clean 808 glide, crisp percussion]\n\n"
            "[Outro - echoing cowbell fade into dark hall ambience]"
        ),
    },
    "drift_phonk_aggressive": {
        "bpm": 130,
        "key": "F minor",
        "target_lufs": -7.5,
        "genre": "Drift Phonk",
        "default_voice": "aggressive gritty Memphis-style rhythmic phonk vocal chops",
        "de_hiss_cutoff": 13000.0,
        "prompt": (
            "aggressive high-energy drift phonk and gym workout phonk, 130 BPM, F minor, "
            "sharp hypnotic Memphis cowbell lead melody, heavy saturated 808 sub bass slides, "
            "punchy trap kick and rapid hi-hat rolls, dark street racing adrenaline, "
            "wide stereo punch, ultra-loud club master, instrumental"
        ),
        "structure": (
            "[Intro - sharp Memphis cowbell riff, dark street ambience, revving bass swell]\n\n"
            "[Build-up 1 - rapid hi-hat rolls, pitched snare fill, 1-beat drop silence]\n\n"
            "[Drop 1 - aggressive cowbell lead, heavy saturated 808 slides, hard punchy trap kick]\n\n"
            "[Bridge - dark brooding bass pulse, metallic percussion cuts, rising tension]\n\n"
            "[Build-up 2 - double-time hi-hats and aggressive riser]\n\n"
            "[Drop 2 - maximum-intensity drift phonk climax, relentless cowbell and distorted 808 stomp]\n\n"
            "[Outro - hard cutting beat out]"
        ),
    },
    "cyber_ronin": {
        "bpm": 108,
        "key": "D minor",
        "target_lufs": -8.5,
        "genre": "Cyberpunk Midtempo",
        "default_voice": "dark futuristic vocoder-tinged cyberpunk lead vocal",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "dark cyberpunk midtempo bass and futuristic electro-industrial, 108 BPM, D minor, "
            "stomping heavy four-on-the-floor industrial kick, gritty analog saw bass pulses, "
            "subtle haunting Japanese shakuhachi flute and dark koto plucks, "
            "shimmering neon synth arpeggios, cinematic dystopian warrior atmosphere, clean punchy master, instrumental"
        ),
        "structure": (
            "[Intro - rain-drenched neon drone, haunting shakuhachi flute phrase, dark koto pluck]\n\n"
            "[Build-up 1 - rising gritty saw bass filter, industrial metallic percussion hits, sci-fi riser]\n\n"
            "[Drop 1 - stomping heavy 108 BPM industrial kick, pulsing gritty analog saw bass, neon synth arps]\n\n"
            "[Breakdown - dystopian dark pads, koto arpeggio, tense cinematic heartbeat pulse]\n\n"
            "[Build-up 2 - distorted bass swell, accelerating industrial snares, razor silence]\n\n"
            "[Drop 2 - full cybernetic warrior climax, wide layered midtempo bass and soaring neon leads]\n\n"
            "[Outro - fading neon arpeggios and distant shakuhachi echo]"
        ),
    },
    "hardstyle_pr": {
        "bpm": 150,
        "key": "G minor",
        "target_lufs": -7.5,
        "genre": "Euphoric Hardstyle",
        "default_voice": "soaring emotional anthemic hardstyle male or female lead vocal",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "euphoric gym motivation hardstyle anthem, 150 BPM, G minor, "
            "emotional orchestral strings and grand piano breakdown building into explosive festival drop, "
            "massive soaring detuned supersaw melody, punchy distorted hardstyle reverse bass and crunchy gated kick, "
            "relentless peak-performance energy, loud crisp master, instrumental"
        ),
        "structure": (
            "[Intro - punchy reverse-bass kick groove, crisp off-beat claps, dark atmospheric sweep]\n\n"
            "[Breakdown - emotional grand piano motif, soaring cinematic strings, motivational lift]\n\n"
            "[Build-up 1 - supersaw melody filtering in, rapid hardstyle snare roll, pitched riser]\n\n"
            "[Drop 1 - explosive euphoric supersaw anthem lead, crunchy gated hardstyle kick, massive energy]\n\n"
            "[Bridge - triumphant orchestral brass and stripped emotional chords]\n\n"
            "[Build-up 2 - relentless double-time kick-roll build, maximum stadium tension]\n\n"
            "[Drop 2 - ultimate PR climax, full soaring supersaw harmonies and pounding distorted bass]\n\n"
            "[Outro - hard reverse-bass DJ beat out]"
        ),
    },
    "hard_techno_rave": {
        "bpm": 145,
        "key": "F# minor",
        "target_lufs": -8.0,
        "genre": "Hard Techno",
        "default_voice": "dark reverberated warehouse techno spoken vocal chops",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "dark underground warehouse hard techno, 145 BPM, F# minor, "
            "pounding industrial rumble kick, hypnotic 303 acid synth stabs, "
            "crisp offbeat open hi-hats, relentless driving percussion, "
            "dark warehouse reverb atmosphere, high-energy rave climax, tight sub-bass master, instrumental"
        ),
        "structure": (
            "[Intro - cavernous warehouse reverb, pounding industrial rumble kick, crisp offbeat hats]\n\n"
            "[Groove 1 - driving 16th-note percussion, dark hypnotic 303 acid line opening up]\n\n"
            "[Breakdown - dark industrial drones, echoing metallic clangs, rising acid resonance]\n\n"
            "[Build-up - rapid industrial snare loop, screeching filtered 303 tension peak]\n\n"
            "[Drop - full 145 BPM warehouse rave assault, relentless rumble kick and razor-sharp acid stabs]\n\n"
            "[Outro - hypnotic rumble kick and open hi-hat DJ fade]"
        ),
    },
    "desi_bass_trap": {
        "bpm": 140,
        "key": "E minor",
        "target_lufs": -8.0,
        "genre": "Desi Trap Bass",
        "default_voice": "bold modern Punjabi and Hindi festival trap vocal",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "modern Indian festival trap and Desi bass anthem, 140 BPM half-time bounce, E minor, "
            "catchy dark tumbi and sitar riff layered with energetic Punjabi dhol fills, "
            "booming deep 808 bass glides, epic cinematic brass stabs, crisp rattling trap hi-hats, "
            "hard-hitting club drop, ultra-clean loud mix, instrumental"
        ),
        "structure": (
            "[Intro - catchy dark tumbi and sitar hook, atmospheric sub swell, distant dhol roll]\n\n"
            "[Build-up 1 - energetic Punjabi dhol fill, rattling trap hi-hats, epic brass riser]\n\n"
            "[Drop 1 - booming gliding 808 sub bass, punchy half-time trap kick, dark tumbi and brass stabs]\n\n"
            "[Breakdown - atmospheric sitar melody, spacious dark pads, rhythmic dhol pulse]\n\n"
            "[Build-up 2 - rapid snare and dhol crescendo, brief drop pause]\n\n"
            "[Drop 2 - massive Desi festival trap climax, heavy 808 glides and full rhythmic bounce]\n\n"
            "[Outro - echoing tumbi pluck and deep 808 fade]"
        ),
    },
    "sufi_deep_trance": {
        "bpm": 124,
        "key": "A minor",
        "target_lufs": -10.0,
        "genre": "Sufi Progressive Trance",
        "default_voice": "soulful expressive Indian Sufi male vocal with rich classical emotion",
        "de_hiss_cutoff": 15000.0,
        "prompt": (
            "soulful Sufi organic progressive trance, 124 BPM, A minor, "
            "expressive Indian sarangi and bansuri flute phrases over warm acoustic tabla grooves, "
            "lush emotional atmospheric synth pads, deep rolling progressive bassline, "
            "smooth hypnotic four-on-the-floor kick, mystical sunset festival vibe, instrumental"
        ),
        "structure": (
            "[Intro - mystical desert dusk pad, expressive bansuri flute and warm sarangi motif]\n\n"
            "[Groove 1 - smooth 124 BPM kick, organic acoustic tabla groove, deep rolling progressive bass]\n\n"
            "[Breakdown - soulful sarangi solo, lush wide emotional pads, gentle atmospheric chimes]\n\n"
            "[Build-up - rising warm synth arpeggio, rhythmic tabla crescendo, soft filter sweep]\n\n"
            "[Drop - hypnotic mystical Sufi trance climax, rolling bassline, soaring flute and pad harmonies]\n\n"
            "[Outro - tranquil bansuri echo and warm fading bass pulse]"
        ),
    },
    "shamanic_psy_mantra": {
        "bpm": 144,
        "key": "Eb minor",
        "target_lufs": -8.5,
        "genre": "Shamanic Psytrance",
        "default_voice": "deep resonant tribal shamanic mantra chant and ethereal female overtones",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "high-energy dark shamanic psytrance and tribal mantra trance, 144 BPM, Eb minor Phrygian, "
            "pounding tight four-on-the-floor psy kick, relentless galloping 16th-note rolling bassline, "
            "resonant tanpura drone, tribal hand drums and tabla build-ups, "
            "hypnotic resonant acid filter sweeps, wide psychedelic stereo space, instrumental"
        ),
        "structure": (
            "[Intro - resonant tanpura drone, tribal hand drum pulse, psychedelic stereo sweeps]\n\n"
            "[Build-up 1 - tight psy kick entering, galloping 16th-note rolling bass filtering up, tabla roll]\n\n"
            "[Drop 1 - pounding 144 BPM shamanic psytrance groove, hypnotic acid filter sweeps, relentless bass]\n\n"
            "[Breakdown - mystical tanpura resonance, deep tribal percussion ritual, cosmic pads]\n\n"
            "[Build-up 2 - accelerating triplet snares, spiraling acid resonance peak]\n\n"
            "[Drop 2 - transcendent psychedelic climax, wide stereo arps and locked rolling sub-bass]\n\n"
            "[Outro - hypnotic galloping bass and tanpura fade]"
        ),
    },
    "neuro_dnb_focus": {
        "bpm": 174,
        "key": "F minor",
        "target_lufs": -8.5,
        "genre": "Drum and Bass",
        "default_voice": "sleek ethereal futuristic liquid DnB vocal",
        "de_hiss_cutoff": 14500.0,
        "prompt": (
            "futuristic dark liquid and neuro drum and bass for deep focus, 174 BPM, F minor, "
            "tight crisp high-speed breakbeat drums, rolling deep sub-bass, "
            "sleek atmospheric sci-fi synth pads and crystalline arpeggios, "
            "relentless forward flow state momentum, clean balanced master, instrumental"
        ),
        "structure": (
            "[Intro - sleek sci-fi glass pads, crystalline synth arpeggios, filtered breakbeat shimmer]\n\n"
            "[Build-up 1 - rising neuro bass pulse, crisp snare roll acceleration]\n\n"
            "[Drop 1 - tight 174 BPM crisp breakbeats, deep rolling sub-bass, focused forward momentum]\n\n"
            "[Breakdown - weightless futuristic pads, delicate crystalline arps, clean breathing room]\n\n"
            "[Build-up 2 - precision drum fill, clean sub sweep]\n\n"
            "[Drop 2 - peak flow-state neuro-liquid drive, layered rolling drums and atmospheric synth leads]\n\n"
            "[Outro - crisp breakbeat and sub-bass fade]"
        ),
    },
    "phonk_house": {
        "bpm": 126,
        "key": "C minor",
        "target_lufs": -8.5,
        "genre": "Phonk House",
        "default_voice": "hypnotic pitched-down dark house and phonk vocal hook",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "driving dark phonk house and bass house, 126 BPM, C minor, "
            "punchy four-on-the-floor house kick, bouncy dark slap-bass and sub-bass groove, "
            "catchy metallic phonk cowbell hook, crisp house claps and shuffling hi-hats, "
            "modern late-night club and viral Reels bounce, polished loud master, instrumental"
        ),
        "structure": (
            "[Intro - punchy 126 BPM house kick, shuffling hi-hats, filtered metallic cowbell tease]\n\n"
            "[Build-up 1 - rising slap-bass pulse, crisp house claps, snappy snare riser]\n\n"
            "[Drop 1 - bouncy dark slap-bass and sub groove, catchy phonk cowbell lead, driving house beat]\n\n"
            "[Breakdown - atmospheric midnight synth chords, echoing cowbell melody, rhythmic clap groove]\n\n"
            "[Build-up 2 - tight accelerating snare roll, white-noise sweep]\n\n"
            "[Drop 2 - high-energy late-night club climax, full slap-bass bounce and metallic cowbell hook]\n\n"
            "[Outro - DJ-friendly house kick and bass fade]"
        ),
    },
    "desi_dj_club": {
        "bpm": 132,
        "key": "F# minor",
        "target_lufs": -8.0,
        "video_mode": "bass_quake",
        "genre": "Desi DJ Club",
        "default_voice": "energetic Desi DJ club vocal and hype chops",
        "de_hiss_cutoff": 14000.0,
        "prompt": (
            "high-energy Indian club DJ remix, 132 bpm punchy four-on-the-floor "
            "festival kick, heavy rolling sub bassline, crisp dholak and dhol roll "
            "build-ups, bright desi brass synth stabs, trance supersaw drop chords, "
            "white noise risers and club filter sweeps, wide stereo bounce, "
            "clean open midrange vocal pocket, loud polished mainstage DJ mix"
        ),
        "structure": (
            "[Intro]\n"
            "[Instrumental - DJ beat-match 4-on-the-floor kick, crisp hi-hats, subtle dholak groove, rising filter sweep]\n\n"
            "[Verse 1]\n"
            "[Open midrange vocal pocket, tight rolling sub bass, light percussion bounce]\n\n"
            "[Pre-Chorus]\n"
            "[Layered desi brass synth stabs, claps on off-beats, rising tension]\n\n"
            "[Build-up 1]\n"
            "[Fast dholak and tasha snare rolls, pitch-rising trance synth, white noise sweep, bass cut before drop]\n\n"
            "[Drop 1]\n"
            "[Instrumental - Massive 132 bpm festival kick, heavy rolling sub bassline, euphoric supersaw trance lead, desi brass accents]\n\n"
            "[Breakdown]\n"
            "[Atmospheric pads, emotional vocal hook spotlight, warm melodic synth arp, filtered heartbeat kick]\n\n"
            "[Build-up 2]\n"
            "[Double-time dhol rolls, intense club riser, chopped synth stabs, peak mainstage anticipation]\n\n"
            "[Drop 2]\n"
            "[Instrumental - Full peak-energy club climax, layered supersaw chords, heavy sidechained bass bounce, driving dhol percussion]\n\n"
            "[Outro]\n"
            "[Instrumental - DJ mix-out groove, steady 4-on-the-floor kick, fading synth echo, clean percussion tail]"
        ),
    },
    "bhojpuri_dj_hype": {
        "bpm": 132,
        "key": "F minor",
        "target_lufs": -9.5,
        "genre": "Bhojpuri DJ Hype Trap",
        "default_voice": "upfront clear Bhojpuri vocal with energetic hype delivery",
        "de_hiss_cutoff": 14000.0,
        "prompt": (
            "aggressive desi hype trap Bhojpuri DJ mix, 132 BPM, F minor, hard distorted 808 sub bass, "
            "punchy trap kick, crisp dholak and snappy clap groove, sharp metallic percussion, "
            "bold synth brass stabs, high-energy festival drop, upfront clear Bhojpuri vocal presence, "
            "clean low-end separation, no muddiness, no harsh screeching"
        ),
        "structure": (
            "[Intro - punchy dholak pulse and rising trap hi-hats]\n\n"
            "[Verse - upfront Bhojpuri vocal over tight 808 sub and crisp clap groove]\n\n"
            "[Build-up - accelerating snare roll, synth brass tension, and rising filter sweep]\n\n"
            "[Drop - hard distorted 808 bass drop, heavy trap kick, and aggressive desi groove]\n\n"
            "[Outro - fading 808 tail and crisp DJ percussion outro]"
        ),
    },
    "bhojpuri_bass_quake": {
        "bpm": 128,
        "key": "D minor",
        "target_lufs": -9.8,
        "genre": "Bhojpuri Heavy Bass Trap",
        "default_voice": "clear upfront Bhojpuri lead vocal with punchy articulation",
        "de_hiss_cutoff": 13500.0,
        "prompt": (
            "heavy desi bass trap Bhojpuri DJ mix, 128 BPM, D minor, deep rumbling 808 sub bass, "
            "tight punchy kick, crisp dhol and tabla accents blended with trap hi-hat rolls, "
            "dark gritty synth leads, aggressive street dance bounce, clear upfront Bhojpuri vocals, "
            "clean bass separation, no muddiness"
        ),
        "structure": (
            "[Intro - deep rumbling 808 sub pulse and dark tabla hit]\n\n"
            "[Verse - clear Bhojpuri vocal delivery with street trap bounce and crisp hats]\n\n"
            "[Build-up - tense synth riser, dhol roll buildup, and low-end swell]\n\n"
            "[Drop - heavy bass quake drop, punchy kick, and gritty synth hook]\n\n"
            "[Outro - sub-bass decay and clean DJ outro]"
        ),
    },
    "bhojpuri_club_dhol": {
        "bpm": 128,
        "key": "E minor",
        "target_lufs": -9.5,
        "genre": "Bhojpuri Aggressive Club Dhol",
        "default_voice": "crisp upfront Bhojpuri vocal cutting cleanly over club groove",
        "de_hiss_cutoff": 14500.0,
        "prompt": (
            "aggressive desi DJ club Bhojpuri remix, 128 BPM, E minor, driving four-on-the-floor club kick, "
            "energetic dhol and dholak groove, tight rolling bassline, crisp claps and risers, "
            "bright festival synth hooks, high-voltage dancefloor energy, crisp upfront Bhojpuri vocal clarity, "
            "clean mix"
        ),
        "structure": (
            "[Intro - energetic dholak groove and four-on-the-floor club kick]\n\n"
            "[Verse - crisp Bhojpuri vocal over driving bassline and sharp claps]\n\n"
            "[Build-up - bright festival synth chords, snare build, and riser swell]\n\n"
            "[Drop - high-voltage club dhol drop, punchy kick, and synth lead hook]\n\n"
            "[Outro - rolling bass and dhol groove DJ outro]"
        ),
    },
    "bhojpuri_phonk_rave": {
        "bpm": 136,
        "key": "C# minor",
        "target_lufs": -10.0,
        "genre": "Bhojpuri Phonk Rave",
        "default_voice": "crisp clear Bhojpuri vocal with raw rave presence",
        "de_hiss_cutoff": 14000.0,
        "prompt": (
            "aggressive phonk rave Bhojpuri DJ flip, 136 BPM, C# minor, hard distorted bassline "
            "and punchy rave kick, gritty cowbell and metallic percussive stabs, intense dark rave energy, "
            "crisp upfront Bhojpuri vocals, tight rhythmic drive, clean low-end control, no muddiness"
        ),
        "structure": (
            "[Intro - metallic cowbell motif and dark rave sub pulse]\n\n"
            "[Verse - clear Bhojpuri vocal over distorted bass groove and crisp percussion]\n\n"
            "[Build-up - filtered rave synth tension, rising percussion roll, and dark swell]\n\n"
            "[Drop - aggressive phonk rave drop, hard kick, and driving low-end]\n\n"
            "[Outro - distorted sub tail and rhythmic rave fade]"
        ),
    },
}


def sync_registry_presets() -> None:
    """Dynamically merges MusicRegistryService styles into CREATE_PRESETS / REMIX_PRESETS / STYLE_PRESETS."""
    try:
        from studio.services.language_style_registry import get_default_registry
    except Exception:
        return

    reg = get_default_registry()
    g = globals()

    for dict_name, mode in (
        ("CREATE_PRESETS", "create"),
        ("REMIX_PRESETS", "remix"),
        ("STYLE_PRESETS", "remix"),
    ):
        target = g.get(dict_name)
        if not isinstance(target, dict) or not target:
            continue
        template = next(iter(target.values()))
        if not isinstance(template, dict):
            continue

        for st in reg.list_styles(mode=mode):
            if st.id in target and not st.is_custom:
                continue
            entry = copy.deepcopy(template)
            for k in ("prompt", "style_prompt", "base_prompt", "music_prompt", "tags"):
                if k in entry:
                    entry[k] = st.acestep_tags
            for k in ("bpm", "default_bpm"):
                if k in entry:
                    entry[k] = st.default_bpm
            for k in ("target_lufs", "lufs"):
                if k in entry:
                    entry[k] = st.target_lufs
            for k in ("description", "desc"):
                if k in entry:
                    entry[k] = st.description or st.label
            for k in ("label", "name", "title"):
                if k in entry:
                    entry[k] = st.label
            for k in ("video_mode", "default_video_mode"):
                if k in entry:
                    entry[k] = st.default_video_mode
            target[st.id] = entry


sync_registry_presets()
