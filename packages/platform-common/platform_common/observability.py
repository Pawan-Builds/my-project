"""Low-cardinality Prometheus metrics and structured request logging for BYOC APIs.

The middleware intentionally never records tenant IDs, user IDs, raw URLs, query
strings, request bodies, or authorization material. Metrics are exposed only on
an authenticated internal endpoint and are disabled when no metrics token exists.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_LOGGER = logging.getLogger("byoc.http")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "CONNECT", "TRACE"}
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _header(scope: Scope, key: bytes) -> str:
    for name, value in scope.get("headers", []):
        if name.lower() == key:
            try:
                return value.decode("latin-1")
            except UnicodeDecodeError:
                return ""
    return ""


class ObservabilityMiddleware:
    """Instrument HTTP requests and serve authenticated Prometheus exposition."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        service_name: str,
        version: str = "0.36.0",
        metrics_token: str | None = None,
    ) -> None:
        self.app = app
        self.service_name = re.sub(r"[^a-zA-Z0-9_.-]", "_", service_name)[:64] or "unknown"
        self.version = re.sub(r"[^a-zA-Z0-9_.+-]", "_", version)[:32] or "unknown"
        self.metrics_token = metrics_token if metrics_token is not None else (
            os.getenv("BYOC_METRICS_TOKEN") or ""
        )
        self.started_at = time.time()
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._durations: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0] * (len(_BUCKETS) + 1))
        self._duration_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._duration_count: dict[tuple[str, str], int] = defaultdict(int)
        self._in_flight = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        if path == "/internal/prometheus-metrics":
            await self._serve_metrics(scope, send)
            return

        request_id = _header(scope, b"x-request-id")
        if not _REQUEST_ID.fullmatch(request_id):
            request_id = uuid.uuid4().hex

        started = time.perf_counter()
        status_code = 500
        with self._lock:
            self._in_flight += 1

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message.get("type") == "http.response.start":
                status_code = int(message.get("status", 500))
                headers = list(message.get("headers", []))
                headers = [(key, value) for key, value in headers if key.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            status_code = 500
            raise
        finally:
            elapsed = max(0.0, time.perf_counter() - started)
            route_obj = scope.get("route")
            route = getattr(route_obj, "path", None)
            # Never use the raw URL as a label: it may contain IDs and has unbounded cardinality.
            route = route if isinstance(route, str) and route.startswith("/") else "unmatched"
            safe_method = method if method in _METHODS else "OTHER"
            status_code = status_code if 100 <= status_code <= 599 else 500
            with self._lock:
                self._in_flight = max(0, self._in_flight - 1)
                self._requests[(safe_method, route, status_code)] += 1
                hist_key = (safe_method, route)
                for index, bound in enumerate(_BUCKETS):
                    # Prometheus histogram buckets are cumulative: an observation
                    # contributes to every finite bucket whose upper bound contains it.
                    if elapsed <= bound:
                        self._durations[hist_key][index] += 1
                self._durations[hist_key][-1] += 1
                self._duration_sum[hist_key] += elapsed
                self._duration_count[hist_key] += 1

            # No query string, headers, payload, user identifier, or remote address is logged.
            _LOGGER.info(json.dumps({
                "event": "http_request",
                "service": self.service_name,
                "request_id": request_id,
                "method": safe_method,
                "route": route,
                "status_code": status_code,
                "duration_seconds": round(elapsed, 6),
            }, separators=(",", ":"), sort_keys=True))

    async def _serve_metrics(self, scope: Scope, send: Send) -> None:
        if scope.get("method", "GET").upper() != "GET":
            await self._response(send, 405, b"method not allowed\n")
            return
        if not self.metrics_token:
            await self._response(send, 404, b"not found\n")
            return
        authorization = _header(scope, b"authorization")
        supplied = authorization[7:] if authorization.lower().startswith("bearer ") else ""
        if not supplied:
            supplied = _header(scope, b"x-internal-service-key")
        if not secrets.compare_digest(supplied.encode("utf-8"), self.metrics_token.encode("utf-8")):
            await self._response(send, 404, b"not found\n")
            return
        body = self._render_metrics().encode("utf-8")
        headers = [
            (b"content-type", b"text/plain; version=0.0.4; charset=utf-8"),
            (b"cache-control", b"no-store"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    async def _response(send: Send, status_code: int, body: bytes) -> None:
        await send({"type": "http.response.start", "status": status_code, "headers": [
            (b"content-type", b"text/plain; charset=utf-8"),
            (b"cache-control", b"no-store"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]})
        await send({"type": "http.response.body", "body": body})

    def _render_metrics(self) -> str:
        service = _label(self.service_name)
        lines = [
            "# HELP byoc_service_info Static service build information.",
            "# TYPE byoc_service_info gauge",
            f'byoc_service_info{{service="{service}",version="{_label(self.version)}"}} 1',
            "# HELP byoc_process_start_time_seconds Unix time when this process started.",
            "# TYPE byoc_process_start_time_seconds gauge",
            f"byoc_process_start_time_seconds{{service=\"{service}\"}} {self.started_at:.6f}",
            "# HELP byoc_http_requests_in_flight Requests currently being handled by this process.",
            "# TYPE byoc_http_requests_in_flight gauge",
        ]
        with self._lock:
            in_flight = self._in_flight
            requests = sorted(self._requests.items())
            durations = sorted(self._durations.items())
            sums = dict(self._duration_sum)
            counts = dict(self._duration_count)
        lines.append(f'byoc_http_requests_in_flight{{service="{service}"}} {in_flight}')
        lines.extend([
            "# HELP byoc_http_requests_total Total HTTP requests handled by this service process.",
            "# TYPE byoc_http_requests_total counter",
        ])
        for (method, route, status_code), count in requests:
            lines.append(
                f'byoc_http_requests_total{{service="{service}",method="{_label(method)}",route="{_label(route)}",status="{status_code}"}} {count}'
            )
        lines.extend([
            "# HELP byoc_http_request_duration_seconds HTTP request duration in seconds.",
            "# TYPE byoc_http_request_duration_seconds histogram",
        ])
        for (method, route), buckets in durations:
            labels = f'service="{service}",method="{_label(method)}",route="{_label(route)}"'
            for index, bound in enumerate(_BUCKETS):
                lines.append(f'byoc_http_request_duration_seconds_bucket{{{labels},le="{bound:g}"}} {buckets[index]}')
            lines.append(f'byoc_http_request_duration_seconds_bucket{{{labels},le="+Inf"}} {buckets[-1]}')
            lines.append(f'byoc_http_request_duration_seconds_sum{{{labels}}} {sums[(method, route)]:.9f}')
            lines.append(f'byoc_http_request_duration_seconds_count{{{labels}}} {counts[(method, route)]}')
        return "\n".join(lines) + "\n"
