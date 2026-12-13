"""Anaplan Integration REST API v2.0 client with task polling, dump parsing, and audit logs."""

from __future__ import annotations

import base64
import io
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
import requests


@dataclass(frozen=True)
class AnaplanConfig:
    """Connection and model identifiers for Anaplan API v2.0."""

    base_url: str
    auth_url: str
    username: str
    password: str
    workspace_id: str
    hub_model_id: str
    spoke_model_id: str
    hub_cost_center_file_id: str = "113000000001"
    hub_gl_file_id: str = "113000000002"
    hub_headcount_file_id: str = "113000000003"
    hub_process_id: str = "112000000001"
    spoke_process_id: str = "112000000002"
    spoke_export_id: str = "116000000001"
    spoke_export_file_id: str = "113000000010"
    spoke_security_export_id: str = "116000000002"
    spoke_security_file_id: str = "113000000011"


@dataclass(frozen=True)
class APICallEvent:
    """Structured audit record for every Anaplan REST API v2 HTTP call."""

    step: str
    method: str
    endpoint: str
    status_code: int
    summary: str

    def to_dict(self) -> dict:
        return asdict(self)


class AnaplanClient:
    """HTTP client implementing Anaplan Integration API v2.0 Hub -> Spoke orchestration."""

    def __init__(self, config: AnaplanConfig, timeout_seconds: float = 15.0) -> None:
        self.config = config
        self.timeout_seconds = timeout_seconds
        self.session = requests.Session()
        self.token: str | None = None
        self.call_log: list[APICallEvent] = []

    def _auth_headers(self, content_type: str = "application/json") -> dict[str, str]:
        if not self.token:
            raise RuntimeError("Client is not authenticated; call authenticate() first.")
        return {
            "Authorization": f"AnaplanAuthToken {self.token}",
            "Content-Type": content_type,
        }

    def authenticate(self) -> str:
        """Obtain an AnaplanAuthToken via Basic auth."""
        raw = f"{self.config.username}:{self.config.password}".encode("utf-8")
        encoded = base64.b64encode(raw).decode("ascii")
        resp = self.session.post(
            self.config.auth_url,
            headers={"Authorization": f"Basic {encoded}", "Content-Type": "application/json"},
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        payload = resp.json()
        self.token = payload["tokenInfo"]["tokenValue"]
        self.call_log.append(
            APICallEvent("Authenticate", "POST", "/token/authenticate", resp.status_code, "Acquired AnaplanAuthToken")
        )
        return self.token

    def upload_file(self, model_id: str, file_id: str, csv_path: Path, step_label: str) -> None:
        """Upload a CSV file payload to an Anaplan model file slot."""
        endpoint = f"/workspaces/{self.config.workspace_id}/models/{model_id}/files/{file_id}"
        url = f"{self.config.base_url}{endpoint}"
        data = csv_path.read_bytes()
        resp = self.session.put(
            url,
            headers=self._auth_headers(content_type="application/octet-stream"),
            data=data,
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        self.call_log.append(
            APICallEvent(step_label, "PUT", endpoint, resp.status_code, f"Uploaded {csv_path.name} ({len(data)} bytes)")
        )

    def run_process(self, model_id: str, process_id: str, step_label: str) -> dict:
        """Trigger an Anaplan Process and poll until COMPLETE."""
        endpoint = f"/workspaces/{self.config.workspace_id}/models/{model_id}/processes/{process_id}/tasks"
        url = f"{self.config.base_url}{endpoint}"
        resp = self.session.post(
            url,
            headers=self._auth_headers(),
            json={"localeName": "en_US"},
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        task_id = resp.json()["task"]["taskId"]
        self.call_log.append(
            APICallEvent(step_label, "POST", endpoint, resp.status_code, f"Started task {task_id}")
        )
        return self._poll_task(f"{endpoint}/{task_id}", step_label=f"{step_label} Poll")

    def run_export(self, model_id: str, export_id: str, step_label: str) -> dict:
        """Trigger an Anaplan Export action and poll until COMPLETE."""
        endpoint = f"/workspaces/{self.config.workspace_id}/models/{model_id}/exports/{export_id}/tasks"
        url = f"{self.config.base_url}{endpoint}"
        resp = self.session.post(
            url,
            headers=self._auth_headers(),
            json={"localeName": "en_US"},
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        task_id = resp.json()["task"]["taskId"]
        self.call_log.append(
            APICallEvent(step_label, "POST", endpoint, resp.status_code, f"Triggered export task {task_id}")
        )
        return self._poll_task(f"{endpoint}/{task_id}", step_label=f"{step_label} Poll")

    def _poll_task(self, task_endpoint: str, step_label: str, max_attempts: int = 20) -> dict:
        url = f"{self.config.base_url}{task_endpoint}"
        for _ in range(max_attempts):
            resp = self.session.get(url, headers=self._auth_headers(), timeout=self.timeout_seconds)
            resp.raise_for_status()
            task = resp.json()["task"]
            if task["taskState"] == "COMPLETE":
                self.call_log.append(
                    APICallEvent(
                        step_label,
                        "GET",
                        task_endpoint,
                        resp.status_code,
                        f"Task COMPLETE (successful={task.get('result', {}).get('successful', True)})",
                    )
                )
                return task
            time.sleep(0.05)
        raise TimeoutError(f"Anaplan task at {task_endpoint} did not complete in time")

    def get_process_error_dump(self, model_id: str, process_id: str, task_id: str) -> pd.DataFrame:
        """Fetch rejected-row error dump CSV from an Anaplan process task."""
        endpoint = (
            f"/workspaces/{self.config.workspace_id}/models/{model_id}"
            f"/processes/{process_id}/tasks/{task_id}/dumps"
        )
        url = f"{self.config.base_url}{endpoint}"
        resp = self.session.get(url, headers=self._auth_headers(), timeout=self.timeout_seconds)
        if resp.status_code == 404 or not resp.text.strip():
            self.call_log.append(
                APICallEvent("Fetch Error Dump", "GET", endpoint, resp.status_code, "No dump rows returned")
            )
            return pd.DataFrame()
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text), keep_default_na=False)
        self.call_log.append(
            APICallEvent("Fetch Error Dump", "GET", endpoint, resp.status_code, f"Extracted {len(df)} dump row(s)")
        )
        return df

    def download_export_csv(self, model_id: str, file_id: str, step_label: str) -> pd.DataFrame:
        """Download chunk 0 of an exported CSV file from Anaplan."""
        endpoint = f"/workspaces/{self.config.workspace_id}/models/{model_id}/files/{file_id}/chunks/0"
        url = f"{self.config.base_url}{endpoint}"
        resp = self.session.get(url, headers=self._auth_headers(), timeout=self.timeout_seconds)
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text), keep_default_na=False)
        self.call_log.append(
            APICallEvent(step_label, "GET", endpoint, resp.status_code, f"Downloaded {len(df)} exported row(s)")
        )
        return df
