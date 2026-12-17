# What moved

Update any code outside this folder that imports these old names.

## Files

| Old | New |
|---|---|
| `cockpit/creation_routes.py` | `cockpit/routes/creation.py` |
| `cockpit/daw_mixer_routes.py` | `cockpit/routes/daw_mixer.py` |
| `cockpit/mashup_routes.py` | `cockpit/routes/mashup.py` |
| `cockpit/remix_routes.py` | `cockpit/routes/remix.py` |
| `cockpit/seo_metadata_routes.py` | `cockpit/routes/seo_metadata.py` |
| `configs/studio_config.py` | `config/studio_config.py` |
| `pipeline/step1_vocal_studio.py` | `pipeline/vocal_extraction.py` |
| `pipeline/step2_instruments.py` | `pipeline/instrument_generation.py` |
| `pipeline/step3_producer_mix.py` | `pipeline/producer_mix.py` |
| `pipeline/analyzer.py` | `pipeline/audio_analysis.py` |
| `pipeline/stems.py` | `pipeline/stem_separation.py` |
| `orchestrator/assist.py` | `orchestrator/ai_assistant.py` |
| `orchestrator/nodes.py` | `orchestrator/workflow_nodes.py` |
| `orchestrator/graph.py` | `orchestrator/workflow_graph.py` |
| `orchestrator/evaluators.py` | `orchestrator/quality_evaluators.py` |
| `orchestrator/studio_adapter.py` | `orchestrator/pipeline_adapter.py` |
| `orchestrator/style_utils.py` | `orchestrator/style_normalizer.py` |
| `orchestrator/version_utils.py` | `utils/track_versions.py` |
| `orchestrator/metadata_service.py` | `services/music_metadata_service.py` |
| `orchestrator/seo_service.py` | `services/youtube_seo_kit_service.py` |
| `services/seo_service.py` | `services/release_seo_service.py` |
| `services/studio_gate_service.py` | `services/session_gate_service.py` |
| `services/seamless_flow_engine.py` | `services/session_render_engine.py` |
| `services/intake_service.py` | `services/reference_intake_service.py` |
| `services/catalog_service.py` | `services/track_catalog_service.py` |
| `services/tagger_service.py` | `services/audio_tagging_service.py` |
| `services/visualizer_service.py` | `services/video_visualizer_service.py` |
| `services/trend_service.py` | `services/trend_research_service.py` |
| `services/permanent_delete_service.py` | `services/track_deletion_service.py` |
| `services/music_registry.py` | `services/language_style_registry.py` |
| `cockpit/fx_routes.py` | `cockpit/routes/fx.py` |
| `cockpit/metadata_routes.py` | `cockpit/routes/metadata.py` |
| `cockpit/mashup_and_registry_routes.py` | `cockpit/routes/mashup_registry.py` |
| `cockpit/seo_finalize_routes.py` | `cockpit/routes/release.py` |
| `cockpit/permanent_delete_routes.py` | `cockpit/routes/deletion.py` |
| `cockpit/session_routes.py` | `cockpit/routes/sessions.py` |

## Functions

| Old | New |
|---|---|
| `run_step1` | `extract_vocals` |
| `run_step2` | `generate_instrumentals` |
| `run_step3` | `mix_and_master_track` |
| `seoSearch` | `fetch_youtube_keyword_suggestions` |
| `tag_audio` | `embed_audio_tags` |
| `tag_with_metadata` | `embed_track_metadata` |
| `maybe_render_video` | `render_video_if_requested` |
| `hydrate_run_seo_and_finalize` | `attach_release_data_to_run` |
| `hydrate_runs_list` | `attach_release_data_to_runs` |
| `register_session_v2_routes` | `register_session_routes` |
| `register_seo_and_finalize_routes` | `register_release_routes` |
| `register_registry_and_mashup_routes` | `register_mashup_registry_routes` |
| `register_permanent_delete_routes` | `register_deletion_routes` |
| `_studio_options_orig` | `_build_studio_options` |
| `_list_runs_orig` | `_collect_runs` |
| `_get_run_orig` | `_load_run_detail` |
| `_db_to_lin` | `_db_to_linear_gain` |

Constants, models and private helpers moved to `constants/`, `models/` and `helpers/`. Import them from there.
`configs/` was merged into `config/`.
