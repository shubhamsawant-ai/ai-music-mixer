from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests

logger = logging.getLogger("studio.services.acestep")


class AceStepClient:
    """REST API client for the local ACE-Step 1.5 server."""

    def __init__(self, base_url: str, poll_interval_sec: float = 2.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.poll_interval_sec = poll_interval_sec

    def check_models(self) -> Tuple[bool, List[str]]:
        """Checks ACE-Step health and returns loaded model names from /v1/models."""
        try:
            h = requests.get(f"{self.base_url}/health", timeout=5)
            if h.status_code != 200:
                return False, []
        except requests.RequestException:
            return False, []

        loaded: List[str] = []
        try:
            m = requests.get(f"{self.base_url}/v1/models", timeout=5)
            if m.status_code == 200:
                data = m.json()
                items = data.get("data", data) if isinstance(data, dict) else data
                if isinstance(items, dict):
                    items = items.get("models", [])
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            name = item.get("name") or item.get("id")
                            if name and item.get("is_loaded", True):
                                loaded.append(str(name))
                        elif isinstance(item, str):
                            loaded.append(item)
        except Exception:
            pass
        return True, loaded

    def require_healthy(self) -> List[str]:
        healthy, models = self.check_models()
        if not healthy:
            raise RuntimeError(
                f"ACE-Step 1.5 server is offline at {self.base_url}. "
                "Start it in Terminal 1 (`./start_api_server_macos.sh`)."
            )
        return models

    def submit_task(self, payload: Dict[str, Any]) -> str:
        resp = requests.post(f"{self.base_url}/release_task", json=payload, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        task_id = (
            (body.get("data") or {}).get("task_id")
            if isinstance(body.get("data"), dict)
            else body.get("task_id")
        )
        if not task_id:
            raise RuntimeError(f"ACE-Step failed to return task_id: {body}")
        return str(task_id)

    def wait_and_download(self, task_id: str, dest_path: Path, log_every_sec: float = 10.0) -> Path:
        t0 = time.time()
        last_log = t0

        while True:
            q = requests.post(
                f"{self.base_url}/query_result",
                json={"task_id_list": [task_id]},
                timeout=30,
            )
            q.raise_for_status()
            items = q.json().get("data") or []
            if items:
                info = items[0]
                status = int(info.get("status", 0))
                if status == 2:
                    raise RuntimeError(f"ACE-Step generation failed: {info}")
                if status == 1:
                    res = info.get("result")
                    res_list = json.loads(res) if isinstance(res, str) else (res or [])
                    rel_url = res_list[0]["file"]
                    dl_url = rel_url if rel_url.startswith("http") else f"{self.base_url}{rel_url}"
                    return self._download_file(dl_url, dest_path)

            if time.time() - last_log >= log_every_sec:
                logger.info("ACE-Step generating (%ds elapsed)...", int(time.time() - t0))
                last_log = time.time()
            time.sleep(self.poll_interval_sec)

    def _download_file(self, url: str, dest_path: Path) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dl = requests.get(url, timeout=120)
        dl.raise_for_status()
        dest_path.write_bytes(dl.content)
        return dest_path
