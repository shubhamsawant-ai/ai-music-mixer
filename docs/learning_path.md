Here is a beginner-friendly, easy-to-grep learning guide for music fundamentals, lyrics flow, music prompts (`--prompt`), and voice input (`--voice` / `--voice-type` / `--lyrics-file`) tailored for original track creation (`main.py create`) and remixing (`main.py remix`).

---

## 1. Music Basics & Glossary (`TERM: ...`)

* **TERM: BPM (Beats Per Minute)** — How fast the pulse/beat is. `60–95 BPM` = slow/chill/lo-fi; `100–125 BPM` = slowed phonk, midtempo, deep house, synthwave; `126–145 BPM` = house, progressive/psy/sufi trance, trap, techno; `150–175+ BPM` = hardstyle, drum and bass.
* **TERM: Key & Scale (Major vs. Minor)** — The "home pitch" and mood color of a song. **Minor keys** (like `A minor`, `C# minor`, `D minor`, `E minor`, `F minor`, `F# minor`, `G minor`, `Eb minor`) sound dark, tense, emotional, driving, or heroic. **Major keys** sound bright, sunny, or triumphant.
* **TERM: Time Signature (`4/4` / `4`)** — How beats group into a bar. Most electronic, pop, hip-hop, and dance tracks use **4/4** (`4` beats per bar: `1 - 2 - 3 - 4`).
* **TERM: Groove & Rhythm** — The pattern of kick, snare/clap, hi-hats, and bass that makes the body move. **Four-on-the-floor (`4x4`)** puts a kick on every beat (`1, 2, 3, 4`); **half-time** feels slower and heavier even at higher BPMs (common in trap and midtempo).
* **TERM: Sub-Bass vs. Bassline** — **Sub-bass** is deep low frequencies (`~30–120 Hz`) felt in the chest (808s, sub drops); **bassline** is the rhythmic/melodic low pattern driving the groove (rolling 16th-note trance bass, reverse bass, slap-bass).
* **TERM: Supersaw, Arp & Pad** — **Supersaw** = wide, bright, layered synth chords/leads (big in trance and hardstyle); **Arp (Arpeggio)** = fast repeating note pattern; **Pad** = smooth, sustained background chords creating atmosphere.
* **TERM: Tension & Release (Build-up -> Drop)** — **Build-up** raises energy/pitch/drum rolls to create suspense; **Drop** releases that tension into the main beat, bass, or hook. **Breakdown** strips energy back down for emotion or breathing room.
* **TERM: Hook & Motif** — A **motif** is a short, memorable musical idea or melody; a **hook** is the catchiest vocal line, chant, or riff listeners remember immediately.
* **TERM: Dynamics, LUFS & Headroom** — **Dynamics** is loud-vs.-quiet contrast across a track. **LUFS** is perceived loudness (e.g., `-13.5 LUFS` is chill/relaxed; `-8.5` to `-7.5 LUFS` is high-energy club/gym). **Headroom** is safety space below `0 dBFS` (mastered at `-1.0 dBFS` ceiling) so peaks don't distort.

---

## 2. Music Styles & Keywords (`STYLE_MAP: ...`)

Use this quick lookup to see which styles exist, what they sound like, and which keywords to pair with them:

### Creation Styles (`main.py create --style <name>`)

* **STYLE_MAP: `brazilian_phonk_slowed**` — `100 BPM` · `C# minor` · Slowed/reverbed dark phonk, round 808 sub, metallic cowbell, night-drive groove. *Keywords:* `slowed and reverbed, 808 sub bass, metallic cowbell, cavernous reverb, night drive`.
* **STYLE_MAP: `drift_phonk_aggressive**` — `130 BPM` · `F minor` · Fast, gritty drift/gym phonk with sharp cowbell leads, 808 slides, rapid hi-hats. *Keywords:* `aggressive, distorted 808 slides, fast hi-hat rolls, cowbell lead, high adrenaline`.
* **STYLE_MAP: `cyber_ronin**` — `108 BPM` · `D minor` · Dark cyberpunk midtempo with heavy industrial kicks, pulsing saw bass, shakuhachi/koto accents. *Keywords:* `cyberpunk midtempo, industrial kick, gritty saw bass, neon synth arp, dark futuristic`.
* **STYLE_MAP: `hardstyle_pr**` — `150 BPM` · `G minor` · Euphoric gym hardstyle with emotional piano/strings, soaring supersaws, reverse bass, gated kicks. *Keywords:* `euphoric hardstyle, gated kick, reverse bass, soaring supersaw, anthemic, high energy`.
* **STYLE_MAP: `hard_techno_rave**` — `145 BPM` · `F# minor` · Dark underground warehouse techno with pounding rumble kick, 303 acid stabs, driving percussion. *Keywords:* `hard techno, warehouse rumble kick, acid 303, offbeat hi-hat, dark rave`.
* **STYLE_MAP: `desi_bass_trap**` — `140 BPM` · `E minor` · Indian festival trap blending tumbi/sitar/dhol energy with deep gliding 808s and brass stabs. *Keywords:* `desi trap, gliding 808, dhol percussion, tumbi, sitar, cinematic brass`.
* **STYLE_MAP: `sufi_deep_trance**` — `124 BPM` · `A minor` · Soulful Sufi progressive trance with bansuri flute, sarangi, organic tabla, warm pads, rolling bass. *Keywords:* `sufi progressive trance, bansuri flute, sarangi, tabla, warm pads, mystical`.
* **STYLE_MAP: `shamanic_psy_mantra**` — `144 BPM` · `Eb minor` · High-speed shamanic psytrance with galloping 16th-note bass, tanpura drone, tribal drums, acid sweeps. *Keywords:* `shamanic psytrance, galloping bassline, tanpura drone, tribal percussion, hypnotic`.
* **STYLE_MAP: `neuro_dnb_focus**` — `174 BPM` · `F minor` · Fast crisp breakbeats with deep rolling sub-bass and sleek sci-fi/glass pads for focus. *Keywords:* `drum and bass, crisp breakbeats, rolling sub, atmospheric pads, focused flow`.
* **STYLE_MAP: `phonk_house**` — `126 BPM` · `C minor` · Four-on-the-floor house beat mixed with bouncy slap-bass/sub and metallic phonk cowbell hooks. *Keywords:* `phonk house, four-on-the-floor, slap bass, cowbell hook, late-night groove`.
* **STYLE_MAP: Other `create` presets** — `garrix_trance` (`130 BPM`), `uplifting_trance` (`138 BPM`), `chill_deep_house` (`125 BPM`), `motivational_anthem` (`142 BPM`), `workout_hype` (`134 BPM`), `melodic_techno` (`126 BPM`), `psytrance_drive` (`140 BPM`), `desi_trance` (`128 BPM`), `night_drive_synth` (`118 BPM`).

### Remix Styles (`main.py remix --style <name>`)

* **STYLE_MAP: Remix presets** — `acoustic`, `deep_house`, `lofi`, `cinematic`, `garrix_trance`, `uplifting_trance`, `motivational_anthem`, `workout_hype`, `psytrance_drive`, `melodic_techno`, `desi_trance`, `night_drive_synth`, `brazilian_phonk_slowed`, `hardstyle_gym`, `desi_trap_bass`, `afro_house`, `liquid_dnb`, `cyberpunk_midtempo`, `hard_techno`, `sufi_ambient_chill`.

---

## 3. How Lyrics Flow & Structure Tags Work (`LYRICS_FLOW: ...`)

* **LYRICS_FLOW: Section Tags (`[Section]`)** — Bracketed tags act as a timeline map telling the model how energy and arrangement evolve (e.g., `[Intro]`, `[Verse 1]`, `[Pre-Chorus]`, `[Chorus]`, `[Build-up]`, `[Drop 1]`, `[Breakdown]`, `[Bridge]`, `[Outro]`). Put a blank line between sections.
* **LYRICS_FLOW: Instrumental vs. Vocal Control** — Put `[Instrumental]` inside sections (or omit lyrics/voice) when you want purely instrumental music or beat drops without singing. Add `--lyrics-file <path.txt>` (or `--lyrics`) when you want sung/chanted vocals.
* **LYRICS_FLOW: Line Length & Syllable Cadence** — Keep each sung line short (`~4–8` words / ~`5–9` syllables) so it matches the beat cleanly without sounding rushed or tongue-tied.
* **LYRICS_FLOW: Rhyme & Repetition** — Simple end rhymes (`AABB` or `ABAB`) and repeating a short core phrase in the chorus/hook help melodies lock in and stay memorable.
* **LYRICS_FLOW: Energy Arc** — Keep `[Verse]` focused on story/setup, use `[Pre-Chorus]` or `[Build-up]` to rise in tension, save the biggest payoff/hook for `[Chorus]` or `[Drop]`, and let `[Breakdown]` or `[Outro]` cool down or fade out.

---

## 4. Prompt & Voice Controls Reference (`CTRL: ...`)

* **CTRL: `--prompt` (Style Caption)** — Overrides the preset's style description. Keep it focused on **genre, key instruments, mood/vibe, and mix character**, and avoid stacking conflicting adjectives (like `"calm"` + `"aggressive"`) or repeating the exact same phrase in both `--prompt` and `--voice`.
* **CTRL: `--voice-type` (`male`, `female`, `duet`)** — Quick vocal shortcut that adapts automatically when `--lang hi` is set (selecting Indian playback phrasing) vs. general/English (`--lang en` or `auto`).
* **CTRL: `--voice` (Custom Vocal Texture)** — Overrides or refines vocal delivery (e.g., `"powerful anthemic male hardstyle lead vocal, confident and energetic"` or `"wordless ghostly vocal chops with cavernous reverb"`). Passing a voice or lyrics automatically strips `"instrumental"` from the base prompt.
* **CTRL: `--lang` (`auto`, `en`, `hi`, etc.)** — Sets or auto-detects vocal language (`hi` works well with Devanagari lyrics files; `en` for English lyrics).
* **CTRL: `--bpm`, `--key`, `--duration`, `--steps`, `--seed**` — Fine-tune tempo, musical key, track length (`15–600s`), diffusion quality/speed (`steps`), and reproducible melody seeds (`--seed`).
* **CTRL: `--target-lufs`, `--no-clean-ai`, `--comment`, `--video**` — Control target loudness, toggle adaptive AI cleanup (`--no-clean-ai` disables it; ON by default), set ID3 comment tags, and render a visualizer `.mp4` (`--video --video-mode <mode>`).

---

## 5. Step-by-Step Learning Path (`PATH: ...`)

1. **PATH Step 1 — Learn the Core Vocabulary (Day 1, 20 mins):** Read the `TERM:` list above and test `python3 main.py presets` to see each style's `BPM`, `Key`, and `LUFS`.
2. **PATH Step 2 — Run Pure Instrumentals First (Days 1–2):** Generate 2–3 short instrumental tracks (`--duration 60` or `90`, `--steps 12`–`20`) across contrasting styles (e.g., `sufi_deep_trance` vs. `hardstyle_pr`) to hear how BPM, minor keys, and drops shape mood.
3. **PATH Step 3 — Practice One-Variable Prompt Tweaks (Days 2–3):** Keep `--seed` or style fixed and change **one** element at a time in `--prompt` (e.g., add `"warm analog pads"` or `"heavy 808 sub"`) so you hear what each keyword actually changes.
4. **PATH Step 4 — Master `[Section]` Lyrics & Syllable Flow (Days 3–5):** Write a short 4-section lyric file (`[Intro] [Instrumental]`, `[Verse 1]`, `[Build-up]`, `[Drop 1] [Instrumental]`) with 5–8 word lines, then test `--voice-type` (`male`, `female`, `duet`) and `--lang`.
5. **PATH Step 5 — Invent Original Genre Blends & Remix (Week 2+):** Combine two compatible ideas in `--prompt` (for example, dark atmospheric night drive + subtle Indian flute/percussion or crisp breakbeats + warm pads) and experiment with `main.py remix` on vocals you have rights to use.

---

### Starter Practice Template (`lyrics/starter_practice.txt`)

```text
[Intro]
[Instrumental]

[Verse 1]
Step on the line and feel the spark
Steady breath in the quiet dark
Every small win builds something real
Turning the weight into pure steel

[Build-up]
Rise a little higher, lock the beat
Nothing holds back when the rhythm meets

[Drop 1]
[Instrumental]

[Outro]
[Instrumental]

```

To try a fresh creative direction with this template, what kind of mood or fusion do you want to explore first—for example, high-energy gym/focus, late-night chill/drive, or a Desi/fusion sound?