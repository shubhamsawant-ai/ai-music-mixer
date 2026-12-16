# MFX Studio Cockpit — Detailed README & System Architecture

**MFX Studio Cockpit** is an end-to-end music creation, arrangement, vocal/mashup engineering, quality-gating, video visualization, and release-packaging studio powered by **FastAPI**, **React + TypeScript**, **LangGraph**, **ACE-Step**, and **LLM agents** (Cloud Gemini / local Ollama).

---

## 1. Key Capabilities

* **Precision Gate Workflow (`Analyze -> Judge -> AI Update -> Human Approval -> Create / Mix`):**
  * Evaluates every session across **8 core quality dimensions**: `url_hygiene`, `prompt_richness`, `lyrics_prosody`, `emotional_arc`, `dynamic_headroom`, `duration_flow`, `harmonic_sync`, and `fx_safety`.
  * Supports **Skip Lyrics** (`skip_lyrics: true`) and **Instrumental** modes (`language = "instrumental"` or `voice_type = "instrumental"`), cleanly bypassing the `lyrics_prosody` vocal/lyric check so instrumental or lyric-less tracks are never blocked.
  * Generates targeted **AI Patch Proposals** with projected scores and supports operator overrides when needed.
* **Timeline, Partial Timeframe & Verified FX Chain:**
  * Section-level arrangement editing (Intro, Verse, Build-up, Drop, Breakdown, Outro), layer mixing, and 20-second section preview clips.
  * Verified DSP/FX node attachment, parameter tuning, chain reordering, and incremental DSP mixdowns.
* **Vocals & Mashup Studio (`vocal/`):**
  * Upload or browse tracks under `vocal/`, analyze BPM/key/stems, plan tempo/key-matched mashups, and render multi-source vocal/instrumental arrangements.
* **Multi-Version Discovery & Media Playback:**
  * Discovers both **versioned folders** (`output/<slug>/<slug>_v<N>/`, `output/<slug>/v<N>/`, `output/<slug>_v<N>/`) and **flat legacy folders** (`output/<slug>/` treated as `v1`).
  * Hydrates disk runs (`disk_<slug>`) from `track.json`, `session.json`, or discovered audio/video artifacts so tracks without a standalone `track.json` remain selectable, playable, and ready for video rendering.
  * Streams audio and video through `/api/output-file/...` and `/api/sessions/{session_id}/audio`, with `MediaVersionPlayer` and the persistent `AudioAuditionDock`.
* **Release Desk (Visualizer MP4, 16:9 Thumbnails, YouTube SEO & Embedded Metadata):**
  * Renders reactive visualizers (`psy_vortex`, `bass_quake`, `neon_wave`, `eclipse_halo`, `solar_pulse`, `radial`, `void_tunnel`, `cyber_bars`, `neon_rings`, plus 9:16 vertical Shorts mode).
  * Generates and edits 16:9 thumbnails (`cover_image/`), scored YouTube SEO kits (`seo_kit.json` / `*_youtube_seo.*`), and embedded audio/video metadata tags.

---

## 2. System Architecture

```text
+-----------------------------------------------------------------------+
|                        Browser / Cockpit UI                           |
|  React + TypeScript (Vite Dev Server :5173 or Built Bundle :8765/app)  |
|                                                                       |
|  Pages:                                                               |
|   - Studio & Gate (StudioCommandPage + ApprovalGateCard + DirectorBar)  |
|   - Arrange & FX  (ArrangeFxPage + Section/Layer/FX Controls)         |
|   - Vocals & Mashup (VocalsMashupPage)                                |
|   - Release Desk  (ReleaseDeskPage + MediaVersionPlayer + Visualizer)  |
|   - Library & Registries (LibraryRegistriesPage)                      |
|  Persistent Dock: AudioAuditionDock (Session / Rev / Preview / Lib)   |
+-----------------------------------+-----------------------------------+
                                    | HTTP / JSON & Media Streams
                                    v
+-----------------------------------------------------------------------+
|                     FastAPI Cockpit & Session API                     |
|  studio/cockpit/api.py  &  studio/cockpit/session_routes.py           |
|                                                                       |
|  - /api/health, /api/options, /api/llm/*                               |
|  - /api/sessions/* (create, director, patch, approve, render, preview) |
|  - /api/runs/* & /api/library/tracks & /api/output-file/*             |
|  - /api/vocals/*, /api/mashup/*, /api/tracks/{slug}/video, /seo/*    |
+-------+-------------------+-------------------+---------------+-------+
        |                   |                   |               |
        v                   v                   v               v
+---------------+   +---------------+   +---------------+   +-----------+
| Gate & Flow   |   | Vocal/Mashup  |   | LangGraph &   |   | Disk &    |
| Services      |   | Service       |   | LLM / ACE     |   | Media     |
|               |   |               |   |               |   | Stores    |
| studio_gate_  |   | mashup_       |   | orchestrator/ |   |           |
| service.py    |   | service.py    |   | nodes.py &    |   | output/   |
| seamless_flow_|   | intake_       |   | evaluators.py |   | vocal/    |
| engine.py     |   | service.py    |   |               |   | cover_    |
+---------------+   +---------------+   +---------------+   | image/    |
                                                            +-----------+
```

### Core Repository Modules

* **`studio/models/session.py` & `studio/models/requests.py`:** Pydantic schemas and request models (`SessionSpec`, `SessionCreateRequest`, `SessionApprovalRequest`, `SessionRenderRequest`, `RemixTrackRequest`, etc.), including `skip_lyrics`.
* **`studio/services/studio_gate_service.py`:** Session lifecycle (`analyze_session`, `judge_session`, `propose_ai_update`, `approve_session`, `render_session`, `_default_render`). Bypasses `lyrics_prosody` when `skip_lyrics` or instrumental mode is active.
* **`studio/services/seamless_flow_engine.py`:** Incremental and full rendering pipeline (`render_incremental_session`), base WAV generation, DSP chain execution, versioned output writing, SEO generation, and metadata embedding.
* **`studio/services/mashup_service.py` & `studio/services/intake_service.py`:** Intake parsing (original concept, YouTube reference/stems, local audio), stem discovery (`vocals.wav`, `no_vocals.wav`, `instrumental.wav`), BPM/key analysis, and mashup rendering.
* **`studio/cockpit/api.py` & `studio/cockpit/session_routes.py`:** REST and media streaming endpoints, version discovery (`discover_versions`, `discover_all_library_tracks`), and disk run hydration (`_load_disk_run`).
* **`studio/cockpit/web/src/`:**
  * `App.tsx`: Top-level state orchestration, routing (`#/studio`, `#/arrange`, `#/vocals`, `#/release`, `#/library`), notifications, and `AudioAuditionDock`.
  * `pages/StudioCommandPage.tsx`: Track creation intake (with **Skip Lyrics**), Free-Hand Director Bar, Precision Gate, Pro Spec & Lyrics Inspector, and always-available **Render Audio / New Version** & **Create Video & Finalize Release** CTAs.
  * `pages/ReleaseDeskPage.tsx`: Track/version selection (`disk_<slug>`, runs, and all `libraryTracks`), `MediaVersionPlayer`, `VisualizerCard` (`Render Visualizer MP4`), `SeoAndLogCards`, and `MusicMetadataCard`.

---

## 3. Setup, Build, Test & Run

### Backend (FastAPI)

```bash
cd ~/Documents/ai-music-mixer
source .venv/bin/activate

# Syntax check & test suite
python3 -m py_compile studio/models/session.py studio/services/mashup_service.py studio/services/studio_gate_service.py studio/cockpit/api.py
python3 -m pytest tests/test_milestone*.py -v

# Start API server on port 8765
python3 -m studio.cockpit.api
```

### Frontend (React + TypeScript)

```bash
cd ~/Documents/ai-music-mixer/studio/cockpit/web

# Typecheck and build production bundle
npx tsc --noEmit && npm run build

# Or run Vite dev server (proxies /api to 127.0.0.1:8765)
npm run dev
```