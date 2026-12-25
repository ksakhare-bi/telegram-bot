"""MongoDB persistence for search/scrape runs, schedules, watches, and audit logs."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument
from pymongo.database import Database

_client: MongoClient | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get_db() -> Database:
    global _client
    uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017").strip()
    db_name = os.getenv("MONGODB_DB", "telegram_bot").strip() or "telegram_bot"
    if _client is None:
        _client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    return _client[db_name]


def _next_id(name: str) -> int:
    db = _get_db()
    doc = db.counters.find_one_and_update(
        {"_id": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(doc["seq"])


def init_db() -> None:
    """Ensure MongoDB indexes exist."""
    db = _get_db()
    db.runs.create_index([("id", DESCENDING)], unique=True)
    db.runs.create_index([("archived", ASCENDING), ("id", DESCENDING)])
    db.schedules.create_index([("id", ASCENDING)], unique=True)
    db.schedules.create_index([("active", ASCENDING), ("archived", ASCENDING)])
    db.watches.create_index([("id", ASCENDING)], unique=True)
    db.watches.create_index([("active", ASCENDING), ("archived", ASCENDING)])
    db.audit_logs.create_index([("id", DESCENDING)], unique=True)


def save_run(
    kind: str, query: str, results: list[dict[str, Any]], raw_text: str = ""
) -> int:
    """Persist a search or scrape run and return its integer ID."""
    run_id = _next_id("runs")
    _get_db().runs.insert_one(
        {
            "id": run_id,
            "kind": kind,
            "query": query,
            "results": results,
            "raw_text": raw_text[:20000],
            "archived": 0,
            "created_at": _utc_now(),
        }
    )
    return run_id


def _doc_to_run(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": doc["id"],
        "kind": doc["kind"],
        "query": doc["query"],
        "results": doc.get("results", []),
        "raw_text": doc.get("raw_text", ""),
        "created_at": doc["created_at"],
    }


def get_all_runs_for_qa(limit: int = 50) -> list[dict[str, Any]]:
    """Return recent non-archived runs including raw_text for multi-page Q&A."""
    cursor = (
        _get_db()
        .runs.find({"archived": 0}, {"_id": 0})
        .sort("id", DESCENDING)
        .limit(limit)
    )
    return [_doc_to_run(doc) for doc in cursor if doc is not None]


def get_last_run() -> dict[str, Any] | None:
    """Return the most recent non-archived search or scrape run."""
    doc = _get_db().runs.find_one(
        {"archived": 0}, sort=[("id", DESCENDING)]
    )
    return _doc_to_run(doc)


def get_run_by_id(run_id: int) -> dict[str, Any] | None:
    """Return a specific non-archived run by ID."""
    doc = _get_db().runs.find_one({"id": run_id, "archived": 0})
    return _doc_to_run(doc)


def get_history(limit: int = 10) -> list[dict[str, Any]]:
    """Return recent non-archived runs."""
    cursor = (
        _get_db()
        .runs.find({"archived": 0}, {"_id": 0, "id": 1, "kind": 1, "query": 1, "results": 1, "created_at": 1})
        .sort("id", DESCENDING)
        .limit(limit)
    )
    history: list[dict[str, Any]] = []
    for doc in cursor:
        history.append(
            {
                "id": doc["id"],
                "kind": doc["kind"],
                "query": doc["query"],
                "count": len(doc.get("results", [])),
                "created_at": doc["created_at"],
            }
        )
    return history


def add_schedule(chat_id: int, keyword: str, interval_type: str) -> int:
    """Save an active recurring search schedule."""
    sched_id = _next_id("schedules")
    _get_db().schedules.insert_one(
        {
            "id": sched_id,
            "chat_id": chat_id,
            "keyword": keyword,
            "interval_type": interval_type,
            "active": 1,
            "archived": 0,
            "created_at": _utc_now(),
        }
    )
    return sched_id


def get_active_schedules() -> list[dict[str, Any]]:
    """Return all active recurring schedules."""
    cursor = (
        _get_db()
        .schedules.find({"active": 1, "archived": 0}, {"_id": 0})
        .sort("id", ASCENDING)
    )
    return list(cursor)


def deactivate_schedule(schedule_id: int) -> bool:
    """Mark a schedule inactive."""
    res = _get_db().schedules.update_one(
        {"id": schedule_id, "active": 1}, {"$set": {"active": 0}}
    )
    return res.modified_count > 0


def add_watch(
    chat_id: int,
    url: str,
    last_hash: str,
    last_text_preview: str,
    interval_seconds: int = 300,
) -> int:
    """Save an active webpage watch."""
    watch_id = _next_id("watches")
    _get_db().watches.insert_one(
        {
            "id": watch_id,
            "chat_id": chat_id,
            "url": url,
            "last_hash": last_hash,
            "last_text_preview": last_text_preview,
            "interval_seconds": interval_seconds,
            "active": 1,
            "archived": 0,
            "created_at": _utc_now(),
        }
    )
    return watch_id


def get_active_watches() -> list[dict[str, Any]]:
    """Return all active webpage watches."""
    cursor = (
        _get_db()
        .watches.find({"active": 1, "archived": 0}, {"_id": 0})
        .sort("id", ASCENDING)
    )
    return list(cursor)


def update_watch_hash(watch_id: int, new_hash: str, new_preview: str) -> None:
    """Update the stored content hash and preview for a watch."""
    _get_db().watches.update_one(
        {"id": watch_id},
        {"$set": {"last_hash": new_hash, "last_text_preview": new_preview}},
    )


def deactivate_watch(watch_id: int) -> bool:
    """Mark a watch inactive."""
    res = _get_db().watches.update_one(
        {"id": watch_id, "active": 1}, {"$set": {"active": 0}}
    )
    return res.modified_count > 0


def has_active_watch(url: str) -> bool:
    """Check if an active watch already exists for a URL."""
    doc = _get_db().watches.find_one(
        {"url": url, "active": 1, "archived": 0}, {"_id": 1}
    )
    return doc is not None


def clear_chat_data() -> dict[str, int]:
    """Soft-delete (archive) runs, schedules, and watches so they can be recovered."""
    db = _get_db()
    r_res = db.runs.update_many({"archived": 0}, {"$set": {"archived": 1}})
    s_res = db.schedules.update_many(
        {"archived": 0}, {"$set": {"archived": 1, "active": 0}}
    )
    w_res = db.watches.update_many(
        {"archived": 0}, {"$set": {"archived": 1, "active": 0}}
    )
    return {
        "runs": r_res.modified_count,
        "schedules": s_res.modified_count,
        "watches": w_res.modified_count,
    }


def restore_chat_data() -> dict[str, Any]:
    """Recover previously archived runs, schedules, and watches."""
    db = _get_db()
    r_res = db.runs.update_many({"archived": 1}, {"$set": {"archived": 0}})
    s_docs = list(db.schedules.find({"archived": 1}, {"_id": 0}))
    db.schedules.update_many(
        {"archived": 1}, {"$set": {"archived": 0, "active": 1}}
    )
    w_docs = list(db.watches.find({"archived": 1}, {"_id": 0}))
    db.watches.update_many(
        {"archived": 1}, {"$set": {"archived": 0, "active": 1}}
    )
    return {
        "runs": r_res.modified_count,
        "schedules": s_docs,
        "watches": w_docs,
    }


def log_audit(
    action: str, detail: str, status: str = "ok", duration_ms: int = 0
) -> None:
    """Record an enterprise audit log entry."""
    audit_id = _next_id("audit_logs")
    _get_db().audit_logs.insert_one(
        {
            "id": audit_id,
            "action": action,
            "detail": detail[:300],
            "status": status,
            "duration_ms": duration_ms,
            "created_at": _utc_now(),
        }
    )


def get_recent_audit_logs(limit: int = 10) -> list[dict[str, Any]]:
    """Return the most recent audit log entries."""
    cursor = (
        _get_db()
        .audit_logs.find({}, {"_id": 0})
        .sort("id", DESCENDING)
        .limit(limit)
    )
    return list(cursor)
