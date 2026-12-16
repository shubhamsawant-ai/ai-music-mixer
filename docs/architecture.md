# AI Music Studio — MVC Architecture Reference

```text
ai-music-mixer/
├── main.py                              # Unified CLI entry point (create, remix, video, tag, presets)
├── tagger.py                            # Standalone ID3 CLI wrapper -> TagController / tagger_service
├── visualizer.py                        # Standalone Visualizer CLI wrapper -> VideoController / visualizer_service
├── requirements.txt                     # Python dependencies
├── README.md                            # Usage guide & command reference
│
├── studio/                              # Core MVC Application Package
│   ├── __init__.py                      # Clean package marker (no sys.path hacks)
│   ├── config/
│   │   ├── __init__.py
│   │   ├── settings.py                  # Global defaults, VALID_VIDEO_MODES, sample rate, FPS, paths
│   │   └── presets.py                   # 19 Create presets, 20 Remix presets, 3 Voice presets
│   ├── models/
│   │   ├── __init__.py
│   │   ├── track.py                     # TrackMetadata, VideoOptions, TrackArtifacts.for_track()
│   │   └── requests.py                  # Typed CLI request dataclasses
│   ├── views/
│   │   ├── __init__.py
│   │   └── cli.py                       # Argparse router, preset table & artifact printer
│   ├── controllers/
│   │   ├── __init__.py
│   │   ├── create_controller.py         # Text-to-music -> AI cleanup & master -> tag -> video -> track.json
│   │   ├── remix_controller.py          # Step 1 -> Step 2 -> Step 3 -> video -> track.json
│   │   ├── video_controller.py          # Standalone visualizer (+ optional --clean-audio) -> output/<name>/
│   │   └── tag_controller.py            # Standalone ID3 & cover embedding
│   ├── services/
│   │   ├── __init__.py
│   │   ├── acestep_client.py            # Canonical ACE-Step 1.5 HTTP client & health checker
│   │   ├── mastering_service.py         # ACE-Step cleanup DSP, Pedalboard LUFS mastering, -1.0 dBFS ceiling
│   │   ├── tagger_service.py            # Mutagen ID3v2 + APIC cover art embedding
│   │   └── visualizer_service.py        # 8 beat-reactive modes (Librosa + Pillow + FFmpeg VideoToolbox)
│   ├── pipeline/                        # Consolidated 3-step remix DSP engine
│   │   ├── __init__.py
│   │   ├── audio_io.py                  # Unified audio load/sanitize/WAV/MP3 I/O
│   │   ├── analyzer.py                  # BPM, key, LUFS & spectral AudioDNA
│   │   ├── stems.py                     # Demucs 4-stem extractor
│   │   ├── timing_sync.py               # Rubberband R3 beat micro-lock & clash ducking
│   │   ├── step1_vocal_studio.py        # BS-RoFormer vocal split, de-reverb, Whisper lyrics & QA Gate 1
│   │   ├── step2_instruments.py         # ACE-Step band generation & QA Gate 2
│   │   └── step3_producer_mix.py        # Producer AI mix, mastering & ID3 tagging
│   └── utils/
│       ├── __init__.py
│       ├── system.py                    # macOS caffeinate keep-awake, logging, cover validator
│       └── prompt_builder.py            # Lyrics loader, instrumental stripping & voice resolver
│
├── tests/                               # Fast unit test suite (`pytest`)
├── docs/                                # Architecture notes & guides
├── cover_image/                         # 16:9 / square album artwork (.png / .jpg)
├── input/                               # Source songs for remixing
├── lyrics/                              # Plain-text .txt lyrics & [Section] scripts
├── output/
│   └── <track_name>/                    # Co-located release folder:
│       ├── <track_name>_raw.wav         #   Raw ACE-Step audio (create)
│       ├── <track_name>_master.wav      #   24-bit mastered WAV (ID3 tagged)
│       ├── <track_name>_master.mp3      #   320 kbps mastered MP3 (ID3 tagged)
│       ├── <track_name>_<mode>.mp4      #   Beat-reactive visualizer video
│       └── track.json                   #   Reproducible manifest & AI disclosure metadata
└── vocal/                               # Extracted vocals, vocal_map.json & cached Step 2 stems
```
