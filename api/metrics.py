"""Prometheus endpoint and the request-timing middleware behind it.

Off unless ``OPEN_NOTEBOOK_METRICS_ENABLED`` is true: the route answers 404 and
the middleware is not installed. Read once at startup; changing it needs a
restart. ``/metrics`` sits behind the same password middleware as the API.
"""

import time
from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from loguru import logger

from open_notebook.observability import metrics, store

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_RECENT_WINDOW = timedelta(hours=24)


class MetricsMiddleware:
    """Counts requests and times them, labelled by route template."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: Any) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            try:
                # The route template ("/api/notes/{note_id}"), never the raw
                # path, so ids do not become label values.
                route = scope.get("route")
                path = getattr(route, "path", None) or "unmatched"
                metrics.observe_http_request(
                    scope.get("method", "GET"),
                    path,
                    status,
                    time.perf_counter() - started,
                )
            except Exception as e:  # pragma: no cover - never break a request
                logger.debug(f"Could not record request metrics: {e}")


async def _database_metrics() -> List[str]:
    """Gauges read from the database at scrape time (all processes)."""
    lines: List[str] = []
    try:
        jobs = await store.job_counts_by_status()
        lines += metrics.render_gauge(
            "open_notebook_jobs",
            "Background jobs in the queue table, by status.",
            [({"status": status}, total) for status, total in sorted(jobs.items())],
        )
    except Exception as e:
        logger.debug(f"Could not read job counts for /metrics: {e}")

    try:
        since = datetime.now(timezone.utc) - _RECENT_WINDOW
        rows = await store.recent_event_counts(since)
        samples = []
        for row in rows:
            status = (
                "blocked"
                if row.get("blocked")
                else ("ok" if row.get("success") else "error")
            )
            samples.append(
                (
                    {
                        "kind": row.get("kind") or "unknown",
                        "provider": row.get("provider") or "unknown",
                        "local": "true" if row.get("dest_is_local") else "false",
                        "status": status,
                    },
                    float(row.get("total") or 0),
                )
            )
        lines += metrics.render_gauge(
            "open_notebook_usage_events",
            "Model calls and outbound requests recorded in the last 24 hours "
            "by the API and the worker.",
            sorted(samples, key=lambda sample: sorted(sample[0].items())),
        )
    except Exception as e:
        logger.debug(f"Could not read usage events for /metrics: {e}")
    return lines


def install_metrics(app: FastAPI, enabled: Optional[bool] = None) -> None:
    """Register ``GET /metrics`` and, when enabled, the timing middleware."""
    is_enabled = metrics.metrics_enabled() if enabled is None else enabled

    if is_enabled:
        app.add_middleware(MetricsMiddleware)
        logger.info("Prometheus metrics enabled at /metrics")

    @app.get("/metrics", include_in_schema=False)
    async def prometheus_metrics() -> PlainTextResponse:
        if not is_enabled:
            raise HTTPException(status_code=404, detail="Not Found")
        body = metrics.render_metrics(await _database_metrics())
        return PlainTextResponse(body, media_type=CONTENT_TYPE)
