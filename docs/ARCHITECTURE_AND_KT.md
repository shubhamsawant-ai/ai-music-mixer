# MFX AI Music Studio Cockpit — Architecture & Knowledge Transfer (KT)

> **Project:** `ai-music-mixer` (MFX / MFX Studio Cockpit)  
> **Target Environment:** macOS Apple Silicon (MacBook Air M4, 16 GB Unified RAM, Python 3.12 `.venv`)  
> **Current Baseline:** Milestones 1–6 Complete (LangGraph Orchestrator, Pre/Post HITL, Live LLM Router, History Regeneration, Modular Zero-Build Cockpit UI)

---

## 1. System Overview & Architectural Principles

MFX is a local-first AI music production, mastering, visualizer, and release cockpit built on top of an MVC Python studio CLI (`main.py`).

### Core Design Principles

1. **Strict Separation of Concerns:**
   - **Core Studio (MVC):** Audio generation (`ACE-Step 1.5`), vocal separation (`Demucs`), mastering (`Pedalboard` / `SciPy` / `librosa`), and beat-reactive video rendering (`FFmpeg`) remain independent of orchestration and web serving.
   - **Orchestration Layer (`studio/orchestrator/`):** Stateful 8-node `LangGraph` workflow with deterministic DSP judges, bounded self-healing retries, and SQLite checkpointing.
   - **Web Cockpit (`studio/cockpit/`):** Thin FastAPI + Server-Sent Events (SSE) layer and zero-build modular frontend (`index.html`, `static/css/style.css`, `static/js/cockpit.js`).
2. **Thread-Safe Runtime Model Switching:** `RuntimeLLMRouter` swaps between local Ollama models, Gemini Cloud API models, and Offline mode live without restarting FastAPI or recompiling the graph.
3. **16 GB Unified-Memory Stewardship:**
   - Heavy runs execute serially via `ThreadPoolExecutor(max_workers=1)` inside `RunManager`.
   - Before `render_audio_node` invokes ACE-Step 1.5 MPS diffusion, `llm_router.release_local_memory()` sends `keep_alive: 0` to Ollama to evict local LLM weights from unified RAM.
4. **No Silent Creative Fallbacks:** Live AI Assist endpoints (`/api/assist/spec`, `/api/assist/lyrics`) strictly require an active LLM and return HTTP `503` (no provider connected) or `502` (provider error) rather than substituting hardcoded lyrics.
5. **Non-Destructive Versioning & Lineage:** Regenerating any historical checkpoint or legacy `output/<slug>/track.json` defaults to creating a new versioned slug (`_v2`, `_v3`, ...) linked via `parent_thread_id`, keeping earlier masters intact for A/B comparison.

---

## 2. High-Level System Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│  Browser Cockpit UI  ([http://127.0.0.1:8765](http://127.0.0.1:8765))                                 │
│  studio/cockpit/static/index.html + css/style.css + js/cockpit.js            │
│  • Header Live AI Switcher (Ollama / Gemini / Offline + Model Refresh)       │
│  • Pre-Launch Composer + Override Drawer + AI Assist (Spec / Lyrics / Hooks) │
│  • Real-Time 8-Node Pipeline Tracker + SSE Console                           │
│  • Pre/Post HITL Approval Gates + Clickable AI Fix Suggestion Cards          │
│  • History & Disk Track Editor + Re-Generate Bar (Audio / Spec / Full)       │
│  • Studio A/B Audio Player (_master / _raw), MP4 Preview, Shorts, SEO Kit    │
└──────────────────────────┬─────────────────────────────┬─────────────────────┘
                           │ REST (JSON)                 │ SSE (text/event-stream)
                           ▼                             ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│  FastAPI Server  (studio/cockpit/api.py)                                     │
│  • RunManager (max_workers=1, Condition-based SSE event fan-out)             │
│  • /api/health  • /api/options  • /api/llm/*  • /api/assist/*                │
│  • /api/runs/*  • /api/tracks/{slug}/video  • /api/media/*  • /api/covers/*  │
└───────────┬───────────────────────────────┬──────────────────────────────────┘
            │                               │
            ▼                               ▼
┌────────────────────────────┐   ┌─────────────────────────────────────────────┐
│ RuntimeLLMRouter           │   │ MusicOrchestrator (LangGraph StateGraph)    │
│ (llm_client.py)            │◄──┤ (graph.py + nodes.py + evaluators.py)       │
│ • data/llm_settings.json   │   │ • Checkpointer: data/checkpoints.sqlite     │
│ • Ollama (127.0.0.1:11434) │   │ • Pre/Post HITL via langgraph interrupt()   │
│   └─ keep_alive=0 unload   │   │ • Start router: full / spec_only / audio    │
│ • Gemini (google-genai)    │   └──────────────────────┬──────────────────────┘
└────────────────────────────┘                          │
                                                        ▼
                                 ┌─────────────────────────────────────────────┐
                                 │ StudioAdapter (studio_adapter.py)           │
                                 │ Bridges TrackSpec -> main.py CLI / MVC      │
                                 └──────┬───────────────────┬──────────────────┘
                                        │                   │
                  ┌─────────────────────▼───┐       ┌───────▼──────────────────┐
                  │ Audio & Mastering Core  │       │ Video, Tagging & SEO     │
                  │ • ACE-Step 1.5 (:8001)  │       │ • FFmpeg Visualizers     │
                  │ • Demucs Vocal Sep      │       │ • 9:16 Shorts Renderer   │
                  │ • Pedalboard / SciPy    │       │ • SeoService / track.json│
                  │ • Librosa DSP Metrics   │       │ • Cover Art Assets       │
                  └─────────────────────────┘       └──────────────────────────┘

3. Repository & Module InventoryPathLayerResponsibilitymain.pyCLI EntryCore CLI commands (create, remix, video, tag, presets, optional cockpit).studio/config/settings.pyConfigGlobal constants (VALID_VIDEO_MODES, style presets, studio defaults).studio/models/agent_state.pyData ContractsPydantic models (TrendBrief, TrackSpec, AudioMetrics, JudgeVerdict) and LangGraph MusicState TypedDict.studio/orchestrator/llm_client.pyLLM LayerRuntimeLLMRouter, .env loader, Ollama /api/tags discovery, unload_ollama_model (keep_alive=0), Gemini google-genai client, data/llm_settings.json persistence.studio/orchestrator/assist.pyAI AssistLive LLM generators suggest_spec_from_mood(), suggest_lyrics(), <think>-safe _extract_json(), _normalize_spec_data(), and build_post_render_suggestions().studio/orchestrator/evaluators.pyQuality GatesDeterministic + LLM Pre-Render Judge (forbidden negative phrases, voice/prompt duplication, BPM sync, syllable density, section spacing) and Post-Render librosa DSP analyzer.studio/orchestrator/nodes.pyGraph NodesOrchestratorDeps and all 8 LangGraph node callables.studio/orchestrator/graph.pyState MachineMusicOrchestrator compiling StateGraph(MusicState) with SqliteSaver and conditional edges.studio/orchestrator/studio_adapter.pyAdapterMaps TrackSpec to CLI commands (build_audio_command, render_audio, render_video, finalize_release).studio/services/trend_service.pyServiceTrendResearchService resolving live RuntimeLLMRouter with local JSON caching.studio/cockpit/schemas.pyAPI SchemasFastAPI Pydantic request/response contracts (CreateRunRequest, RegenerateRunRequest, SelectLLMRequest, ResumeRunRequest, AssistSpecRequest, AssistLyricsRequest, RenderVideoRequest, RunSummary, RunDetail).studio/cockpit/api.pyWeb Backendcreate_app(), RunManager worker + SSE fan-out, /static mount, /favicon.ico, _load_disk_run(), _next_version_slug(), _probe_acestep().studio/cockpit/static/Web Frontendindex.html, css/style.css, js/cockpit.js, favicon.svg. Zero Node/npm dependencies.tests/test_milestone1..6*.pyQA SuiteAutomated pytest suite verifying evaluators, graph loops/HITL, API/SSE/media, UI assets, AI assist, live switching, Ollama unload, regeneration, and duration propagation.4. Core Data Contracts (studio/models/agent_state.py)TrackSpec (Validated Contract Passed to Audio/Video Rendering)Identity: mode (create | remix), slug, title, artist, albumMusical & Synthesis: style, bpm (60–220), key, duration (30–300 sec, default 135), steps (5–100, default 20)Mastering: target_lufs (-24.0 to -5.0, default -8.0), bitrate (default 320k)Vocals & Lyrics: lang (en | hi), voice_type (male | female | duet), voice, prompt, lyrics_textAssets & Video: input_audio_path, cover_path, video_mode, vertical, fpsAudioMetrics (Extracted via librosa After Render)duration_sec, detected_bpm, bpm_delta, onset_density_per_secSpectral balance: sub_bass_ratio, vocal_mid_ratio, high_air_ratioDynamics & continuity: rms_db, crest_factor_db, max_silence_gap_sec, drop_to_verse_sub_contrastMusicState (LangGraph Checkpointed State)Control & Lineage: thread_id, parent_thread_id, regen_scope (full | spec_only | audio_only), regen_instruction, auto_approve, pause_after_render, statusInputs: user_intent, reference_query, mode, input_audio_pathArtifacts & Judges: trend_brief, spec, pre_verdict, spec_retries, audio_metrics, post_verdict, post_suggestions, audio_retries, artifacts, seo_report, events

5.1 LangGraph 8-Node State Machine (graph.py + nodes.py)

START
  ├── regen_scope == "audio_only" (with spec) ───────────────────────────┐
  ├── regen_scope == "spec_only" (with trend_brief) ────────┐            │
  └── default ("full")                                      │            │
        ▼                                                   ▼            │
 [1] trend_scout ───────────────────────────────────► [2] spec_drafter   │
                                                            ▲   │        │
                                       retry (< max_spec)   │   ▼        │
                                                      [3] pre_render_judge
                                                            │ pass / max retries
                                                            ▼
                                                      [4] hitl_approval_gate
                                                        │ (interrupt: spec_review)
                                                        ├── cancel ──► END
                                                        ▼ approve / edit
                                                      [5] render_audio ◄─┘
                                                        │ 1. Unload Ollama (keep_alive=0)
                                                        │ 2. Write lyrics/<slug>.txt
                                                        │ 3. Run ACE-Step + Mastering
                                                        ▼
                                                      [6] post_render_judge
                                                        │ librosa DSP + post_suggestions
                                                        ├── pause_after_render=True
                                                        │     ▼
                                                        │  [7] post_hitl_approval_gate
                                                        │    │ (interrupt: post_render_review)
                                                        │    ├── cancel   ──► END
                                                        │    ├── rerender ──► [5] render_audio
                                                        │    ▼ approve
                                                        ├── auto retry (<= max_audio) ──► [5]
                                                        ▼ pass
                                                      [8] finalize_release ──► END
                                                        Writes output/<slug>/track.json + SEO
```
Launch Drawer (#ovDuration) ──► initial_spec.duration ──► TrackSpec.duration (30..300s)
Run/History Editor (#specDuration) ──► resume / regenerate spec.duration ──► TrackSpec.duration
TrackSpec.duration ──► StudioAdapter.build_audio_command() ──► --duration <sec> ──► main.py create ──► ACE-Step 1.5
track.json (duration) ──► _load_disk_run() ──► #specDuration (History reload)