"""Local live HTTP server implementing Anaplan Integration API v2.0 Data Hub & Spoke endpoints."""

from __future__ import annotations

import io
import json
import socket
import threading
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import pandas as pd
import requests
from requests.adapters import BaseAdapter


@dataclass
class MockAnaplanState:
    """In-memory Data Hub + FP&A Spoke model state hosted over HTTP."""

    simulate_spoke_drift: bool = True
    simulate_access_drift: bool = True
    valid_token: str = field(default_factory=lambda: f"tok_{uuid.uuid4().hex[:16]}")
    files: dict[tuple[str, str], bytes] = field(default_factory=dict)
    tasks: dict[str, dict] = field(default_factory=dict)
    dumps: dict[str, str] = field(default_factory=dict)
    hub_gl_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    hub_cc_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    hub_hr_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    spoke_rollup_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    spoke_access_df: pd.DataFrame = field(default_factory=pd.DataFrame)

    def execute_hub_process(self, task_id: str) -> None:
        cc_bytes = self.files.get(("model-data-hub", "113000000001"), b"")
        gl_bytes = self.files.get(("model-data-hub", "113000000002"), b"")
        hr_bytes = self.files.get(("model-data-hub", "113000000003"), b"")

        self.hub_cc_df = pd.read_csv(io.BytesIO(cc_bytes), keep_default_na=False) if cc_bytes else pd.DataFrame()
        self.hub_gl_df = pd.read_csv(io.BytesIO(gl_bytes), keep_default_na=False) if gl_bytes else pd.DataFrame()
        self.hub_hr_df = pd.read_csv(io.BytesIO(hr_bytes), keep_default_na=False) if hr_bytes else pd.DataFrame()

        if self.simulate_spoke_drift:
            self.dumps[task_id] = (
                "Line,Item,Dimension,Error_Code,Message\n"
                "17,TX-EXT-404,Cost Center: CC-404-UNMAPPED,ITEM_NOT_FOUND,"
                "Item 'CC-404-UNMAPPED' skipped during external staging lookup\n"
            )
        else:
            self.dumps[task_id] = ""

        self.tasks[task_id] = {
            "taskId": task_id,
            "taskState": "COMPLETE",
            "currentStep": "Data Hub Import Completed",
            "progress": 1.0,
            "result": {
                "failureDumpAvailable": bool(self.dumps[task_id]),
                "successful": True,
            },
        }

    def execute_spoke_sync(self, task_id: str) -> None:
        if self.hub_gl_df.empty:
            self.spoke_rollup_df = pd.DataFrame(
                columns=["region_code", "fiscal_month", "account_code", "anaplan_amount_usd", "total_fte"]
            )
        else:
            gl_agg = (
                self.hub_gl_df.groupby(["region_code", "fiscal_month", "account_code"], as_index=False)[
                    "amount_usd"
                ]
                .sum()
                .rename(columns={"amount_usd": "anaplan_amount_usd"})
            )
            gl_agg["anaplan_amount_usd"] = gl_agg["anaplan_amount_usd"].round(2)

            if not self.hub_hr_df.empty:
                hr_agg = (
                    self.hub_hr_df.groupby(["region_code", "fiscal_month"], as_index=False)["total_fte"]
                    .sum()
                )
                merged = gl_agg.merge(hr_agg, on=["region_code", "fiscal_month"], how="left")
            else:
                merged = gl_agg.assign(total_fte=0.0)

            if self.simulate_spoke_drift:
                mask = (
                    (merged["region_code"] == "EMEA")
                    & (merged["fiscal_month"] == "2026-11")
                    & (merged["account_code"] == "OPEX-INFRA")
                )
                merged.loc[mask, "anaplan_amount_usd"] = (
                    merged.loc[mask, "anaplan_amount_usd"] - 340.50
                ).round(2)

                drop_mask = (
                    (merged["region_code"] == "APAC")
                    & (merged["fiscal_month"] == "2026-11")
                    & (merged["account_code"] == "OPEX-PAYROLL")
                )
                merged = merged.loc[~drop_mask].reset_index(drop=True)

            self.spoke_rollup_df = merged

        access_rows = [
            {"user_email": "lead.na@enterprise.com", "role_name": "Regional_Planner", "allowed_region_code": "NA", "can_write": 1},
            {"user_email": "lead.emea@enterprise.com", "role_name": "Regional_Planner", "allowed_region_code": "EMEA", "can_write": 1},
            {"user_email": "lead.apac@enterprise.com", "role_name": "Regional_Planner", "allowed_region_code": "APAC", "can_write": 1},
            {"user_email": "exec.cfo@enterprise.com", "role_name": "Full_Access", "allowed_region_code": "NA", "can_write": 1},
            {"user_email": "exec.cfo@enterprise.com", "role_name": "Full_Access", "allowed_region_code": "EMEA", "can_write": 1},
            {"user_email": "exec.cfo@enterprise.com", "role_name": "Full_Access", "allowed_region_code": "APAC", "can_write": 1},
        ]
        if self.simulate_access_drift:
            access_rows.append(
                {"user_email": "lead.emea@enterprise.com", "role_name": "Regional_Planner", "allowed_region_code": "NA", "can_write": 1}
            )
            access_rows = [
                r
                for r in access_rows
                if not (r["user_email"] == "lead.apac@enterprise.com" and r["allowed_region_code"] == "APAC")
            ]
        self.spoke_access_df = pd.DataFrame(access_rows)

        self.tasks[task_id] = {
            "taskId": task_id,
            "taskState": "COMPLETE",
            "currentStep": "Spoke Model-to-Model Sync Completed",
            "progress": 1.0,
            "result": {"failureDumpAvailable": False, "successful": True},
        }

    def dispatch(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes = b"",
    ) -> tuple[int, str, bytes]:
        """Handle Anaplan API v2 HTTP requests identically for TCP and in-process transport."""
        norm_headers = {k.lower(): v for k, v in headers.items()}

        def json_resp(status: int, payload: dict) -> tuple[int, str, bytes]:
            return int(status), "application/json", json.dumps(payload).encode("utf-8")

        def text_resp(status: int, text: str) -> tuple[int, str, bytes]:
            return int(status), "text/csv; charset=utf-8", text.encode("utf-8")

        if method == "POST" and path == "/token/authenticate":
            auth = norm_headers.get("authorization", "")
            if not auth.startswith("Basic "):
                return json_resp(HTTPStatus.UNAUTHORIZED, {"error": "Basic auth required"})
            return json_resp(
                HTTPStatus.OK,
                {"status": "SUCCESS", "tokenInfo": {"tokenValue": self.valid_token}},
            )

        if norm_headers.get("authorization", "") != f"AnaplanAuthToken {self.valid_token}":
            return json_resp(HTTPStatus.UNAUTHORIZED, {"error": "Invalid AnaplanAuthToken"})

        parts = [p for p in path.split("/") if p]

        if method == "POST":
            if len(parts) == 9 and parts[6] == "processes" and parts[8] == "tasks":
                model_id = parts[5]
                task_id = f"task_{uuid.uuid4().hex[:10]}"
                if model_id == "model-data-hub":
                    self.execute_hub_process(task_id)
                else:
                    self.execute_spoke_sync(task_id)
                return json_resp(HTTPStatus.CREATED, {"task": {"taskId": task_id, "taskState": "IN_PROGRESS"}})

            if len(parts) == 9 and parts[6] == "exports" and parts[8] == "tasks":
                export_id = parts[7]
                task_id = f"exp_{uuid.uuid4().hex[:10]}"
                if export_id == "116000000001":
                    csv_text = self.spoke_rollup_df.to_csv(index=False)
                    self.files[("model-fpa-spoke", "113000000010")] = csv_text.encode("utf-8")
                else:
                    csv_text = self.spoke_access_df.to_csv(index=False)
                    self.files[("model-fpa-spoke", "113000000011")] = csv_text.encode("utf-8")
                self.tasks[task_id] = {
                    "taskId": task_id,
                    "taskState": "COMPLETE",
                    "result": {"successful": True},
                }
                return json_resp(HTTPStatus.CREATED, {"task": {"taskId": task_id, "taskState": "IN_PROGRESS"}})

            return json_resp(HTTPStatus.NOT_FOUND, {"error": f"Unknown POST path: {path}"})

        if method == "PUT":
            if len(parts) == 8 and parts[6] == "files":
                self.files[(parts[5], parts[7])] = body
                return json_resp(HTTPStatus.OK, {"status": "UPLOADED", "bytes": len(body)})
            return json_resp(HTTPStatus.NOT_FOUND, {"error": f"Unknown PUT path: {path}"})

        if method == "GET":
            if len(parts) == 10 and parts[8] == "tasks":
                task = self.tasks.get(parts[9])
                if not task:
                    return json_resp(HTTPStatus.NOT_FOUND, {"error": "Task not found"})
                return json_resp(HTTPStatus.OK, {"task": task})

            if len(parts) == 11 and parts[8] == "tasks" and parts[10] == "dumps":
                return text_resp(HTTPStatus.OK, self.dumps.get(parts[9], ""))

            if len(parts) == 10 and parts[6] == "files" and parts[8] == "chunks":
                data = self.files.get((parts[5], parts[7]), b"")
                return text_resp(HTTPStatus.OK, data.decode("utf-8"))

            return json_resp(HTTPStatus.NOT_FOUND, {"error": f"Unknown GET path: {path}"})

        return json_resp(HTTPStatus.METHOD_NOT_ALLOWED, {"error": f"Unsupported method: {method}"})


class InProcessAnaplanAdapter(BaseAdapter):
    """Requests transport adapter routing HTTP calls directly to MockAnaplanState when loopback TCP is blocked."""

    def __init__(self, state: MockAnaplanState) -> None:
        super().__init__()
        self.state = state

    def send(self, request: requests.PreparedRequest, **kwargs: object) -> requests.Response:
        parsed = urlparse(request.url or "")
        body = request.body or b""
        if isinstance(body, str):
            body = body.encode("utf-8")

        status, content_type, resp_bytes = self.state.dispatch(
            method=request.method or "GET",
            path=parsed.path,
            headers=dict(request.headers),
            body=body,
        )
        response = requests.Response()
        response.status_code = status
        response.url = request.url or ""
        response.headers["Content-Type"] = content_type
        response._content = resp_bytes
        response.encoding = "utf-8"
        response.request = request
        return response

    def close(self) -> None:
        return


def _make_handler(state: MockAnaplanState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _handle(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length) if length > 0 else b""
            status, content_type, resp_bytes = state.dispatch(
                method=method,
                path=self.path,
                headers=dict(self.headers.items()),
                body=body,
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(resp_bytes)))
            self.end_headers()
            self.wfile.write(resp_bytes)

        def do_POST(self) -> None:
            self._handle("POST")

        def do_PUT(self) -> None:
            self._handle("PUT")

        def do_GET(self) -> None:
            self._handle("GET")

    return Handler


class MockAnaplanV2Server:
    """Context-managed local HTTP server implementing Anaplan API v2 endpoints."""

    def __init__(self, simulate_spoke_drift: bool = True, simulate_access_drift: bool = True) -> None:
        self.state = MockAnaplanState(
            simulate_spoke_drift=simulate_spoke_drift,
            simulate_access_drift=simulate_access_drift,
        )
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._host = "127.0.0.1"
        self._port = 0

    @property
    def base_url(self) -> str:
        port = self._port or 8000
        return f"http://{self._host}:{port}/2/0"

    @property
    def auth_url(self) -> str:
        port = self._port or 8000
        return f"http://{self._host}:{port}/token/authenticate"

    def configure_session(self, session: requests.Session) -> None:
        """Use real TCP HTTP when loopback sockets are allowed; otherwise mount in-process adapter."""
        if self._server is not None:
            try:
                with socket.create_connection((self._host, self._port), timeout=0.5):
                    return
            except OSError:
                pass
        session.mount("http://", InProcessAnaplanAdapter(self.state))

    def __enter__(self) -> MockAnaplanV2Server:
        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))
            self._host, self._port = self._server.server_address
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
        except OSError:
            self._server = None
        return self

    def __exit__(self, *args: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)
