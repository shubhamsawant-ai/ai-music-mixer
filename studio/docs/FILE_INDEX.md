# File index


## cockpit

- `api.py`: FastAPI application factory for the studio cockpit.
- `cover_overrides.py`: Persisted cover and thumbnail overrides per run and track.
- `disk_runs.py`: Rebuild run details from track folders on disk.
- `run_manager.py`: Background execution of orchestration runs and SSE event fan-out.
- `schemas.py`
- `serialization.py`: JSON serialisation helpers for API payloads.

## cockpit/routes

- `assistant.py`: Studio options, LLM selection and AI assist endpoints.
- `creation.py`
- `daw_mixer.py`
- `deletion.py`
- `fx.py`
- `library.py`: Track library, versions, catalog and video rendering endpoints.
- `mashup.py`
- `mashup_registry.py`
- `media.py`: Cover art, thumbnails and output file endpoints.
- `metadata.py`
- `release.py`
- `remix.py`
- `runs.py`: Run lifecycle endpoints: create, inspect, judge, resume, stream, delete.
- `seo_metadata.py`
- `sessions.py`
- `system.py`: Static UI, favicon and health endpoints.

## controllers

- `create_controller.py`
- `remix_controller.py`
- `studio_workflow_controller.py`
- `tag_controller.py`
- `video_controller.py`

## services

- `acestep_client.py`
- `ai_metadata_seo_service.py`
- `audio_tagging_service.py`
- `daw_mixer_engine.py`
- `fx_engine.py`
- `language_style_registry.py`
- `mashup_service.py`
- `mastering_service.py`
- `multi_track_mashup_service.py`
- `music_metadata_service.py`
- `reference_intake_service.py`
- `release_seo_service.py`
- `session_gate_service.py`
- `session_render_engine.py`
- `session_store.py`
- `style_remix_service.py`
- `thumbnail_service.py`
- `track_catalog_service.py`
- `track_creation_service.py`
- `track_deletion_service.py`
- `trend_research_service.py`
- `video_visualizer_service.py`
- `workflow_facade.py`
- `youtube_seo_kit_service.py`

## services/session

- `editing.py`: Manual edits, director commands and approval.
- `fx_rack.py`: Attach, update, remove and reorder session effects.
- `intake.py`: Preview, create and analyse sessions.
- `judging.py`: Score a session and propose AI changes.
- `rendering.py`: Render sessions and previews and locate their audio.

## services/fx

- `processing.py`: Apply effect chains to audio.
- `recipes.py`: Plugin and recipe catalogue, including saved custom recipes.
- `validation.py`: Validate effect scopes and parameters.
- `verification.py`: Verify effect steps and match director requests.

## pipeline

- `audio_analysis.py`
- `audio_io.py`
- `instrument_generation.py`
- `producer_mix.py`
- `stem_separation.py`
- `timing_sync.py`
- `vocal_extraction.py`

## orchestrator

- `ai_assistant.py`
- `category_blueprints.py`
- `llm_client.py`
- `pipeline_adapter.py`
- `quality_evaluators.py`
- `style_normalizer.py`
- `workflow_graph.py`
- `workflow_nodes.py`

## models

- `agent_state.py`
- `ai_assistant_models.py`: Data models used by studio.orchestrator.ai_assistant.
- `audio_analysis_models.py`: Data models used by studio.pipeline.audio_analysis.
- `creation_models.py`: Data models used by studio.cockpit.routes.creation.
- `daw_mixer_models.py`: Data models used by studio.cockpit.routes.daw_mixer.
- `fx_models.py`: Data models used by studio.cockpit.routes.fx.
- `language_style_registry_models.py`: Data models used by studio.services.language_style_registry.
- `mastering_models.py`: Data models used by studio.services.mastering_service.
- `multi_track_mashup_models.py`: Data models used by studio.services.multi_track_mashup_service.
- `music_metadata_models.py`: Data models used by studio.services.music_metadata_service.
- `producer_mix_models.py`: Data models used by studio.pipeline.producer_mix.
- `remix_models.py`: Data models used by studio.cockpit.routes.remix.
- `requests.py`
- `schemas_models.py`: Data models used by studio.cockpit.schemas.
- `services_fx_models.py`: Data models used by studio.services.fx_engine.
- `session.py`
- `track.py`
- `youtube_seo_kit_models.py`: Data models used by studio.services.youtube_seo_kit_service.

## constants

- `ai_assistant_constants.py`: Constants used by studio.orchestrator.ai_assistant.
- `assistant_constants.py`: Constants used by studio.cockpit.routes.assistant.
- `audio_analysis_constants.py`: Constants used by studio.pipeline.audio_analysis.
- `category_blueprints_constants.py`: Constants used by studio.orchestrator.category_blueprints.
- `fx_constants.py`: Constants used by studio.services.fx_engine.
- `language_style_registry_constants.py`: Constants used by studio.services.language_style_registry.
- `llm_client_constants.py`: Constants used by studio.orchestrator.llm_client.
- `multi_track_mashup_constants.py`: Constants used by studio.services.multi_track_mashup_service.
- `music_metadata_constants.py`: Constants used by studio.services.music_metadata_service.
- `quality_evaluators_constants.py`: Constants used by studio.orchestrator.quality_evaluators.
- `reference_intake_constants.py`: Constants used by studio.services.reference_intake_service.
- `release_seo_constants.py`: Constants used by studio.services.release_seo_service.
- `session_gate_constants.py`: Constants used by studio.services.session_gate_service.
- `stem_separation_constants.py`: Constants used by studio.pipeline.stem_separation.
- `studio_constants.py`
- `style_normalizer_constants.py`: Constants used by studio.orchestrator.style_normalizer.
- `thumbnail_constants.py`: Constants used by studio.services.thumbnail_service.
- `track_creation_constants.py`: Constants used by studio.services.track_creation_service.
- `track_deletion_constants.py`: Constants used by studio.services.track_deletion_service.
- `track_versions_constants.py`: Constants used by studio.utils.track_versions.
- `video_visualizer_constants.py`: Constants used by studio.services.video_visualizer_service.
- `vocal_extraction_constants.py`: Constants used by studio.pipeline.vocal_extraction.
- `youtube_seo_kit_constants.py`: Constants used by studio.services.youtube_seo_kit_service.

## helpers

- `ai_assistant_helpers.py`: Helper functions used by studio.orchestrator.ai_assistant.
- `audio_helpers.py`
- `cli_helpers.py`: Helper functions used by studio.views.cli.
- `daw_mixer_helpers.py`: Helper functions used by studio.services.daw_mixer_engine.
- `duration_helpers.py`
- `fx_helpers.py`: Helper functions used by studio.services.fx_engine.
- `instrument_generation_helpers.py`: Helper functions used by studio.pipeline.instrument_generation.
- `language_style_registry_helpers.py`: Helper functions used by studio.services.language_style_registry.
- `llm_client_helpers.py`: Helper functions used by studio.orchestrator.llm_client.
- `mastering_helpers.py`: Helper functions used by studio.services.mastering_service.
- `metadata_helpers.py`: Helper functions used by studio.cockpit.routes.metadata.
- `multi_track_mashup_helpers.py`: Helper functions used by studio.services.multi_track_mashup_service.
- `music_metadata_helpers.py`: Helper functions used by studio.services.music_metadata_service.
- `pipeline_adapter_helpers.py`: Helper functions used by studio.orchestrator.pipeline_adapter.
- `producer_mix_helpers.py`: Helper functions used by studio.pipeline.producer_mix.
- `quality_evaluators_helpers.py`: Helper functions used by studio.orchestrator.quality_evaluators.
- `reference_intake_helpers.py`: Helper functions used by studio.services.reference_intake_service.
- `release_helpers.py`: Helper functions used by studio.cockpit.routes.release.
- `session_gate_helpers.py`: Helper functions used by studio.services.session_gate_service.
- `session_render_helpers.py`: Helper functions used by studio.services.session_render_engine.
- `sessions_helpers.py`: Helper functions used by studio.cockpit.routes.sessions.
- `stem_separation_helpers.py`: Helper functions used by studio.pipeline.stem_separation.
- `style_normalizer_helpers.py`: Helper functions used by studio.orchestrator.style_normalizer.
- `text_helpers.py`
- `thumbnail_helpers.py`: Helper functions used by studio.services.thumbnail_service.
- `timing_sync_helpers.py`: Helper functions used by studio.pipeline.timing_sync.
- `track_catalog_helpers.py`: Helper functions used by studio.services.track_catalog_service.
- `track_creation_helpers.py`: Helper functions used by studio.services.track_creation_service.
- `track_deletion_helpers.py`: Helper functions used by studio.services.track_deletion_service.
- `trend_research_helpers.py`: Helper functions used by studio.services.trend_research_service.
- `video_controller_helpers.py`: Helper functions used by studio.controllers.video_controller.
- `video_visualizer_helpers.py`: Helper functions used by studio.services.video_visualizer_service.
- `vocal_extraction_helpers.py`: Helper functions used by studio.pipeline.vocal_extraction.
- `workflow_nodes_helpers.py`: Helper functions used by studio.orchestrator.workflow_nodes.
- `youtube_seo_kit_helpers.py`: Helper functions used by studio.services.youtube_seo_kit_service.

## utils

- `prompt_builder.py`
- `system.py`
- `track_versions.py`

## config

- `presets.py`
- `settings.py`
- `studio_config.py`

## views

- `cli.py`

## interfaces

- `workflow_interfaces.py`
