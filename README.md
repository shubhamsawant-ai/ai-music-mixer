# MFX AI Music Studio

MFX is a local-first music production studio. It combines a Python CLI and audio pipeline with a FastAPI backend and a React cockpit. You can create tracks, remix audio, work with vocals and mashups, edit sessions with effects, review AI-assisted quality checks, and prepare versioned releases with visualizer videos and metadata.

## Get running quickly

### Requirements

- Python with support for the audio dependencies in `requirements.txt`
- Node.js and npm for building or developing the cockpit UI
- A running ACE-Step 1.5 API server for music generation (default: `http://127.0.0.1:8001`)
- FFmpeg; Rubber Band is also used by audio timing/synchronization features
- Optional: Ollama for local text models, or a Gemini API key for Gemini models

ACE-Step, Ollama, FFmpeg, and Rubber Band are external runtime dependencies; installing the Python requirements does not install or start them.

### Install

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

cd studio/cockpit/web
npm install
npm run build
cd ../../..
```

### Start the cockpit

Start the ACE-Step API server separately, then start the cockpit:

```bash
source .venv/bin/activate
python main.py cockpit
```

Open <http://127.0.0.1:8765>. The cockpit server also serves the built UI from `studio/cockpit/static/dist`.

For frontend development, leave the API running and start Vite in another terminal:

```bash
cd studio/cockpit/web
npm run dev
```

Open <http://127.0.0.1:5173>. Vite proxies `/api` requests to the cockpit on port `8765`.

## What you can do

- **Studio:** start a concept-driven track workflow, review/edit its specification and lyrics, run quality checks, and render or regenerate a version.
- **Arrange:** edit arrangement sections and layers, audition previews, apply and reorder effects, and adjust channel strips, buses, and aux sends.
- **Vocals:** browse and analyze vocal assets and prepare multi-vocal mashups.
- **Release:** select a track version, audition audio, render a visualizer, generate concept-aware thumbnail art direction, and manage release metadata and SEO.
- **Library:** browse catalogued tracks and versions, compare versions, and render video for a selected version.

The app has two related workflows:

1. **Run orchestration** uses LangGraph for trend/spec preparation, pre-render judging, approval, audio rendering, post-render judging, and release finalization. Run events are available to the UI as a stream.
2. **Studio sessions** use the Analyze → Judge → AI Update → Approve → Render loop. A session can include arrangement sections, audio layers, an FX rack, and DAW channel/bus settings.

Both workflows write track assets beneath `output/`; the cockpit can discover existing tracks and versions from disk.

## CLI

`main.py` is the unified command-line entry point:

```bash
python main.py --help
python main.py presets
python main.py create --help
python main.py remix --help
python main.py video --help
python main.py tag --help
```

Examples:

```bash
# Create a track using a built-in create preset.
python main.py create --style garrix_trance --duration 120 --name my_track

# Remix an input track using a built-in remix preset.
python main.py remix --input input/song.mp3 --style acoustic --name song_remix

# Render a visualizer from mastered audio. The CLI requires cover artwork.
python main.py video --audio output/my_track/my_track_master.wav \
  --cover cover_image/my_track.png --mode radial
```

Use `python main.py presets` to see the preset names available in the current checkout. The `create` and `remix` commands need a reachable ACE-Step server. The direct `video` command requires `--cover`; the cockpit release flow can generate fallback procedural artwork when no cover is available.

## AI model setup

The cockpit uses a live-switchable model router. Choose the active provider and model in the UI header; lyric drafting and other AI-assisted operations use that selected model.

Supported providers:

- **Ollama:** local models served by Ollama, normally at `http://127.0.0.1:11434`
- **Gemini:** requires `GEMINI_API_KEY`
- **Offline:** disables model-backed features; it does not replace the ACE-Step audio generation service

Optional environment settings can be placed in a local `.env` file or exported in the shell:

```dotenv
STUDIO_LLM_PROVIDER=ollama
STUDIO_OLLAMA_URL=http://127.0.0.1:11434
STUDIO_OLLAMA_MODEL=your-installed-model

# For Gemini instead:
# STUDIO_LLM_PROVIDER=gemini
# GEMINI_API_KEY=your-key
# STUDIO_GEMINI_MODEL=gemini-4-hydrogen
```

The UI can change models without restarting FastAPI. The selected model is persisted in `data/llm_settings.json`. Keep API keys and other secrets out of source control.

Thumbnail generation uses the selected text model to prepare concept-specific art direction and copy, then renders the thumbnail using the project's Pillow-based renderer. It does not generate background pixels with an image-generation model.

## How the code is organized

```text
main.py                         CLI entry point
studio/
  views/cli.py                  CLI argument parsing and command dispatch
  controllers/                  Create, remix, tag, and video workflows
  pipeline/                     Audio analysis, generation, separation, mixing, sync
  orchestrator/                 LangGraph runs, LLM router, judging, CLI adapter
  services/                     Session, FX, mashup, release, metadata, catalog logic
  services/session/             Session intake, judging, editing, FX, rendering
  services/fx/                  FX processing, recipes, validation, verification
  models/                       Pydantic and domain models
  config/                       Defaults, presets, and workspace configuration
  cockpit/
    api.py                      FastAPI application factory and route registration
    routes/                     HTTP endpoints grouped by feature
    web/src/                    React + TypeScript frontend
tests/                          Pytest suite
input/                          Source audio for remix workflows
vocal/                          Vocal uploads, extracted stems, and analysis assets
lyrics/                         Generated or supplied lyric text
cover_image/                    Uploaded/generated cover and thumbnail artwork
output/                         Track releases, session manifests, and versions
data/                           SQLite state/catalog and persisted model selection
```

### Main request and rendering paths

```text
Browser (React)
  └── FastAPI (studio/cockpit/api.py)
       ├── /api/sessions/* ──> StudioGateService ──> session services / render engine
       ├── /api/runs/* ──────> RunManager ──> MusicOrchestrator (LangGraph)
       │                                     └── StudioAdapter ──> main.py / audio pipeline
       ├── /api/llm/* ───────> RuntimeLLMRouter (Ollama / Gemini / offline)
       ├── /api/fx/* and DAW endpoints ──> FX and mixer services
       └── library, vocal, mashup, media, metadata, and release routes
```

- **Controllers** coordinate complete CLI operations; **services** contain application behavior; **pipeline** contains audio-focused processing stages.
- **`MusicOrchestrator`** stores run checkpoints in SQLite and supports full runs plus spec-only and audio-only regeneration.
- **`StudioAdapter`** translates orchestration requests into the existing CLI pipeline and resolves versioned audio/video artifacts.
- **`RunManager`** serializes heavy orchestrator runs and streams run events to clients.
- **`StudioGateService`** coordinates editable studio sessions and delegates specialized work to the `services/session/` modules.
- **`studio/cockpit/web/src/App.tsx`** provides the main page navigation and shared application state.

## HTTP API at a glance

FastAPI runs on port `8765` by default. Useful route groups include:

| Route group | Purpose |
|---|---|
| `/api/health`, `/api/options` | Service health and UI options |
| `/api/llm/*`, `/api/assist/*` | Model selection and AI assistance |
| `/api/runs/*` | Create, inspect, resume, regenerate, stream, and finalize runs |
| `/api/sessions/*` | Create, judge, approve, render, preview, and edit sessions |
| `/api/sessions/{id}/fx/*`, `/api/sessions/{id}/daw/*` | Session FX and mixer controls |
| `/api/vocals/*`, `/api/mashup/*`, `/api/registry/*` | Vocal assets, mashup planning/rendering, style/language registries |
| `/api/library/*`, `/api/catalog/*`, `/api/tracks/*` | Track discovery, version comparison, video rendering |
| `/api/thumbnail/*`, `/api/covers/*`, `/api/output-file/*` | Artwork and generated media |
| `/api/metadata/*`, `/api/runs/{id}/seo/*` | Release metadata and SEO |

The route implementation is organized by feature in `studio/cockpit/routes/`.

## Files and persistence

- `output/<slug>/` contains release assets. New runs use version subfolders such as `output/<slug>/<slug>_v2/`; older `v<N>` subfolders, sibling `<slug>_v<N>` folders, and flat legacy releases are also discovered.
- `track.json` stores release/run metadata and artifact information. `session.json` stores an editable studio-session manifest.
- `data/checkpoints.sqlite` stores LangGraph checkpoints. The catalog and model selection are also persisted under `data/`.
- `input/`, `vocal/`, `lyrics/`, and `cover_image/` are working asset directories. Back up any user-created assets you need to keep.

Generated audio, video, local databases, model files, and uploaded media are runtime data, not source code.

## Test and build

From the repository root with the Python environment activated:

```bash
python -m pytest -q
```

Build and type-check the frontend:

```bash
cd studio/cockpit/web
npm run build
```

The build writes the production bundle to `studio/cockpit/static/dist`. Tests are in `tests/` and cover API routes, session behavior, orchestration, audio utilities, FX/mixer behavior, registries, and release workflows.

## Troubleshooting

- **Audio creation fails / ACE-Step is offline:** start the ACE-Step 1.5 API server and verify it is reachable at the configured URL (default `http://127.0.0.1:8001`).
- **AI assistance is unavailable:** check the active provider in the cockpit header. For Ollama, make sure the server and selected model are available; for Gemini, verify `GEMINI_API_KEY`.
- **Video CLI says `--cover` is required:** pass an existing image with `--cover`. The cockpit can generate fallback artwork during release finalization.
- **Audio sync or video encoding fails:** verify FFmpeg and, for timing/synchronization features, Rubber Band are installed and on `PATH`.
- **Frontend changes do not appear in the served cockpit:** rebuild with `npm run build`, then refresh the page.
