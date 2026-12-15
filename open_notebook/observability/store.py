"""Read side of the usage log and the privacy ledger.

Both views read the same ``usage_event`` table: the usage endpoints look at
model calls (tokens, latency, outcome), the privacy endpoints at egress
(destination, size). Aggregation is done in one grouped query per view and
folded in Python, which keeps the SurrealQL simple and the row count small
(days x providers x models x features).
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from open_notebook.database.repository import repo_query

from .recorder import USAGE_TABLE

# Kinds of model call counted in the usage summary: language models,
# embeddings, speech, image generation (Studio outputs, ADR-033) and
# reranking (chat, ADR-031).
MODEL_KINDS = ("llm", "embedding", "tts", "stt", "image", "reranker")

_EVENT_FIELDS = (
    "id",
    "created",
    "kind",
    "feature",
    "provider",
    "model",
    "input_tokens",
    "output_tokens",
    "tokens_estimated",
    "latency_ms",
    "success",
    "blocked",
    "error_class",
    "dest_host",
    "dest_is_local",
    "egress",
    "chars_sent",
    "bytes_sent",
    "content_hash",
    "notebook_id",
    "source_id",
    "note_id",
)


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _event(row: Dict[str, Any]) -> Dict[str, Any]:
    event = {name: row.get(name) for name in _EVENT_FIELDS}
    event["id"] = str(event["id"]) if event["id"] is not None else None
    event["created"] = _iso(event["created"])
    return event


def _empty_totals() -> Dict[str, Any]:
    return {
        "calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "errors": 0,
        "estimated_calls": 0,
        "latency_ms_total": 0.0,
    }


def _add(target: Dict[str, Any], row: Dict[str, Any]) -> None:
    target["calls"] += int(row.get("calls") or 0)
    target["input_tokens"] += int(row.get("input_tokens") or 0)
    target["output_tokens"] += int(row.get("output_tokens") or 0)
    target["errors"] += int(row.get("errors") or 0)
    target["estimated_calls"] += int(row.get("estimated_calls") or 0)
    target["latency_ms_total"] += float(row.get("latency_ms_total") or 0.0)


def _finish(totals: Dict[str, Any]) -> Dict[str, Any]:
    calls = totals["calls"]
    latency_total = totals.pop("latency_ms_total")
    totals["avg_latency_ms"] = round(latency_total / calls, 1) if calls else 0.0
    return totals


async def usage_summary(
    start: datetime, end: datetime, user_id: Optional[str] = None
) -> Dict[str, Any]:
    """Model-call totals for ``[start, end)``, overall and per day / model / feature.

    Days are UTC calendar days. Calls refused by local-only mode never
    happened, so they are left out here; the privacy ledger lists them.
    """
    rows = await repo_query(
        f"""
        SELECT
            time::format(created, '%Y-%m-%d') AS day,
            provider, model, feature, kind,
            count() AS calls,
            math::sum(input_tokens) AS input_tokens,
            math::sum(output_tokens) AS output_tokens,
            math::sum(latency_ms) AS latency_ms_total,
            count(success = false) AS errors,
            count(tokens_estimated = true) AS estimated_calls
        FROM {USAGE_TABLE}
        WHERE created >= $start AND created < $end AND kind IN $kinds
            AND blocked = false AND ($user = NONE OR user_id = $user)
        GROUP BY day, provider, model, feature, kind
        """,
        {"start": start, "end": end, "kinds": list(MODEL_KINDS), "user": user_id},
    )

    totals = _empty_totals()
    by_day: Dict[str, Dict[str, Any]] = {}
    by_model: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    by_feature: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        _add(totals, row)
        _add(by_day.setdefault(str(row.get("day")), _empty_totals()), row)
        model_key = (
            str(row.get("provider") or ""),
            str(row.get("model") or ""),
            str(row.get("kind") or ""),
        )
        _add(by_model.setdefault(model_key, _empty_totals()), row)
        _add(by_feature.setdefault(str(row.get("feature") or ""), _empty_totals()), row)

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "totals": _finish(totals),
        "by_day": [
            {"day": day, **_finish(values)} for day, values in sorted(by_day.items())
        ],
        "by_model": sorted(
            (
                {"provider": p, "model": m, "kind": k, **_finish(values)}
                for (p, m, k), values in by_model.items()
            ),
            key=lambda item: (-item["calls"], item["provider"], item["model"]),
        ),
        "by_feature": sorted(
            (
                {"feature": feature, **_finish(values)}
                for feature, values in by_feature.items()
            ),
            key=lambda item: (-item["calls"], item["feature"]),
        ),
    }


def _event_filter(
    *,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    kinds: Optional[List[str]] = None,
    provider: Optional[str] = None,
    feature: Optional[str] = None,
    is_local: Optional[bool] = None,
    egress_only: bool = False,
    user_id: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Build a WHERE clause from fixed fragments; every value is bound."""
    clauses: List[str] = []
    params: Dict[str, Any] = {}
    if start is not None:
        clauses.append("created >= $start")
        params["start"] = start
    if end is not None:
        clauses.append("created < $end")
        params["end"] = end
    if kinds:
        clauses.append("kind IN $kinds")
        params["kinds"] = list(kinds)
    if provider:
        clauses.append("provider = $provider")
        params["provider"] = provider
    if feature:
        clauses.append("feature = $feature")
        params["feature"] = feature
    if is_local is not None:
        clauses.append("dest_is_local = $is_local")
        params["is_local"] = is_local
    if user_id:
        clauses.append("user_id = $user_id")
        params["user_id"] = user_id
    if egress_only:
        # Blocked attempts are part of the ledger: they show what was refused.
        clauses.append("(egress = true OR blocked = true)")
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


async def list_events(
    *,
    limit: int = 50,
    offset: int = 0,
    **filters: Any,
) -> Dict[str, Any]:
    """One page of events, newest first, with the total that matches."""
    where, params = _event_filter(**filters)
    counted = await repo_query(
        f"SELECT count() AS total FROM {USAGE_TABLE}{where} GROUP ALL", params
    )
    total = int(counted[0].get("total") or 0) if counted else 0
    rows = await repo_query(
        f"SELECT * FROM {USAGE_TABLE}{where} "
        "ORDER BY created DESC LIMIT $limit START $offset",
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "events": [_event(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def egress_summary(start: datetime, end: datetime) -> Dict[str, Any]:
    """Who was sent how much in ``[start, end)``, per destination host."""
    rows = await repo_query(
        f"""
        SELECT
            dest_host, provider, dest_is_local,
            count() AS requests,
            math::sum(bytes_sent) AS bytes_sent,
            time::max(created) AS last_seen
        FROM {USAGE_TABLE}
        WHERE created >= $start AND created < $end AND egress = true
        GROUP BY dest_host, provider, dest_is_local
        """,
        {"start": start, "end": end},
    )
    blocked_rows = await repo_query(
        f"SELECT count() AS total FROM {USAGE_TABLE} "
        "WHERE created >= $start AND created < $end AND blocked = true GROUP ALL",
        {"start": start, "end": end},
    )

    hosts: Dict[str, Dict[str, Any]] = {}
    summary = {
        "requests": 0,
        "bytes_sent": 0,
        "local_requests": 0,
        "local_bytes_sent": 0,
        "external_requests": 0,
        "external_bytes_sent": 0,
    }
    for row in rows:
        requests = int(row.get("requests") or 0)
        sent = int(row.get("bytes_sent") or 0)
        is_local = bool(row.get("dest_is_local"))
        scope = "local" if is_local else "external"
        summary["requests"] += requests
        summary["bytes_sent"] += sent
        summary[f"{scope}_requests"] += requests
        summary[f"{scope}_bytes_sent"] += sent

        host = str(row.get("dest_host") or "unknown")
        entry = hosts.setdefault(
            host,
            {
                "host": host,
                "is_local": is_local,
                "providers": [],
                "requests": 0,
                "bytes_sent": 0,
                "last_seen": None,
            },
        )
        entry["requests"] += requests
        entry["bytes_sent"] += sent
        # A host seen as external even once is listed as external.
        entry["is_local"] = entry["is_local"] and is_local
        provider = str(row.get("provider") or "")
        if provider and provider not in entry["providers"]:
            entry["providers"].append(provider)
        last_seen = _iso(row.get("last_seen"))
        if last_seen and (entry["last_seen"] is None or last_seen > entry["last_seen"]):
            entry["last_seen"] = last_seen

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        **summary,
        "blocked_requests": (
            int(blocked_rows[0].get("total") or 0) if blocked_rows else 0
        ),
        "hosts": sorted(
            hosts.values(),
            key=lambda item: (item["is_local"], -item["bytes_sent"], item["host"]),
        ),
    }


async def job_counts_by_status() -> Dict[str, int]:
    """Background jobs per status (surreal-commands' ``command`` table)."""
    rows = await repo_query(
        "SELECT status, count() AS total FROM command GROUP BY status"
    )
    return {
        str(row.get("status") or "unknown"): int(row.get("total") or 0) for row in rows
    }


async def recent_event_counts(since: datetime) -> List[Dict[str, Any]]:
    """Recorded events since ``since`` by kind, provider, locality and outcome.

    Covers every process (API and worker), unlike the in-process counters.
    """
    return await repo_query(
        f"""
        SELECT kind, provider, dest_is_local, success, blocked, count() AS total
        FROM {USAGE_TABLE}
        WHERE created >= $since
        GROUP BY kind, provider, dest_is_local, success, blocked
        """,
        {"since": since},
    )
