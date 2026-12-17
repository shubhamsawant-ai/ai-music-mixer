# Studio

Music production package: a CLI, a FastAPI cockpit with a React UI, and the audio pipeline behind them.

## Run
This folder is the `studio` Python package. Run from the folder that contains it.

    pip install -r studio/requirements.txt
    python -c "from studio.cockpit.api import run_cockpit_server; run_cockpit_server()"

The CLI entry point is still `studio.views.cli.run_cli`. The web UI source is in `cockpit/web` (`npm install && npm run build`).
FFmpeg and rubberband are external programs used by parts of the audio pipeline.

## Where code goes
| Folder | Put here |
|---|---|
| `views/` | Command-line interface |
| `controllers/` | Coordination of one user workflow |
| `cockpit/api.py` | App creation and route registration only |
| `cockpit/routes/` | HTTP endpoints, one file per topic |
| `services/` | Business logic. `services/session/` and `services/fx/` hold the parts of the two largest services |
| `pipeline/` | Audio processing stages |
| `orchestrator/` | LangGraph workflow and LLM access |
| `models/` | Data classes and Pydantic models |
| `constants/` | Fixed values and catalogues |
| `helpers/` | Small functions that support one module |
| `utils/` | Utilities shared across the package |
| `config/` | Settings and presets |

Files are named after the module they support: `services/fx_engine.py` uses `constants/fx_constants.py`,
`models/fx_models.py` and `helpers/fx_helpers.py` where those exist.

## Lint
    ruff check . && ruff format .
