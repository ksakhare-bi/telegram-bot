"""Unified FastAPI + Telegram Bot server for Render & Vercel-compatible deployments."""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask
from telegram import Update

import bot
import db
from mailer import send_results_email, test_gmail_connection
from scraper import UnsafeURLError, scrape_url
from sources import collect_all_sources

load_dotenv()
logger = logging.getLogger(__name__)

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


class SearchRequest(BaseModel):
    keyword: str


class ScrapeRequest(BaseModel):
    url: str
    force_js: bool = False


class EmailRequest(BaseModel):
    run_id: int
    recipient: str = ""


class ScheduleRequest(BaseModel):
    keyword: str
    interval_type: str = "daily"


class WatchRequest(BaseModel):
    url: str
    interval_seconds: int = 300


class AskRequest(BaseModel):
    question: str
    run_id: int | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    tg_app = None
    start_bot = os.getenv("START_BOT", "true").lower() != "false"
    if start_bot and os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        try:
            tg_app = bot.build_application()
            await tg_app.initialize()
            await bot._post_init(tg_app)
            await tg_app.start()
            await tg_app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
            logger.info("Telegram bot polling started inside FastAPI lifespan.")
        except Exception as exc:
            logger.warning("Telegram bot failed to start in lifespan: %s", exc)
            tg_app = None
    app.state.tg_app = tg_app
    try:
        yield
    finally:
        if tg_app is not None:
            try:
                if tg_app.updater.running:
                    await tg_app.updater.stop()
                await tg_app.stop()
                await tg_app.shutdown()
            except Exception as exc:
                logger.warning("Error shutting down Telegram bot: %s", exc)


app = FastAPI(title="Telegram Data Collection Assistant API", lifespan=lifespan)

origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _default_chat_id() -> int:
    raw = os.getenv("ALLOWED_TELEGRAM_USER_ID", "0").strip()
    return int(raw) if raw.isdigit() else 0


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "db": "mongodb",
        "bot_running": getattr(app.state, "tg_app", None) is not None,
    }


@app.get("/api/overview")
async def overview() -> dict[str, Any]:
    return {
        "last_run": db.get_last_run(),
        "history": db.get_history(limit=20),
        "schedules": db.get_active_schedules(),
        "watches": db.get_active_watches(),
        "audit_logs": db.get_recent_audit_logs(limit=20),
    }


@app.post("/api/search")
async def api_search(payload: SearchRequest) -> dict[str, Any]:
    keyword = payload.keyword.strip()
    if not keyword:
        raise HTTPException(status_code=400, detail="Keyword is required.")
    t0 = time.perf_counter()
    try:
        results, warnings = await collect_all_sources(keyword)
        if not results:
            raise HTTPException(status_code=404, detail=f"No results found for '{keyword}'.")
        run_id = db.save_run("search", keyword, results)
        answer = await bot._synthesize_search_answer(keyword, results)
        db.log_audit("web_search", keyword, "ok", int((time.perf_counter() - t0) * 1000))
        return {
            "run": db.get_run_by_id(run_id),
            "answer": answer,
            "warnings": warnings,
        }
    except HTTPException:
        raise
    except Exception as exc:
        db.log_audit("web_search", f"{keyword}: {exc}", "error", int((time.perf_counter() - t0) * 1000))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/scrape")
async def api_scrape(payload: ScrapeRequest) -> dict[str, Any]:
    url = payload.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL is required.")
    t0 = time.perf_counter()
    try:
        data = await scrape_url(url, force_js=payload.force_js)
        summary_block = await bot._summarize_scraped_page(data)
        items = [
            {
                "title": data["title"],
                "url": data["url"],
                "source": "Web Scrape",
                "summary": data["text_preview"][:400],
                "published": "",
            }
        ]
        for link in data["links"]:
            items.append(
                {
                    "title": link["label"],
                    "url": link["url"],
                    "source": "Page Link",
                    "summary": "",
                    "published": "",
                }
            )
        run_id = db.save_run("scrape", data["url"], items, raw_text=data.get("text", ""))
        db.log_audit("web_scrape", data["url"], "ok", int((time.perf_counter() - t0) * 1000))
        return {"run": db.get_run_by_id(run_id), "scraped": data, "summary": summary_block}
    except UnsafeURLError as exc:
        raise HTTPException(status_code=400, detail=f"Blocked URL: {exc}") from exc
    except Exception as exc:
        db.log_audit("web_scrape", f"{url}: {exc}", "error", int((time.perf_counter() - t0) * 1000))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/runs/{run_id}")
async def api_get_run(run_id: int) -> dict[str, Any]:
    run = db.get_run_by_id(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    return run


@app.get("/api/export/{run_id}")
async def api_export(run_id: int, fmt: str = Query("csv")) -> FileResponse:
    fmt = "xlsx" if fmt.lower() in {"xlsx", "excel"} else "csv"
    run = db.get_run_by_id(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    path = bot._write_export_file(run, fmt)
    media_type = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if fmt == "xlsx"
        else "text/csv"
    )
    return FileResponse(
        path=path,
        filename=f"results_{run_id}.{fmt}",
        media_type=media_type,
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


@app.post("/api/digest/{run_id}")
async def api_digest(run_id: int) -> dict[str, str]:
    run = db.get_run_by_id(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    digest = await bot._build_digest_text(run)
    return {"digest": digest}


@app.post("/api/ask")
async def api_ask(payload: AskRequest) -> dict[str, Any]:
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question is required.")
    t0 = time.perf_counter()
    try:
        answer, sources = await bot._answer_question(question, run_id=payload.run_id)
        db.log_audit("web_ask", question, "ok", int((time.perf_counter() - t0) * 1000))
        return {"answer": answer, "sources": sources}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        db.log_audit("web_ask", f"{question}: {exc}", "error", int((time.perf_counter() - t0) * 1000))
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/email")
async def api_email(payload: EmailRequest) -> dict[str, str]:
    run = db.get_run_by_id(payload.run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found.")
    recipient = (payload.recipient or os.getenv("GMAIL_ADDRESS", "")).strip()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="Valid recipient email required.")
    csv_path = bot._write_export_file(run, "csv")
    try:
        await send_results_email(
            recipient, f"Telegram Bot Results: {run['query']}", run, csv_path
        )
        db.log_audit("web_email", recipient, "ok")
        return {"message": f"Emailed results to {recipient}"}
    except Exception as exc:
        db.log_audit("web_email", f"{recipient}: {exc}", "error")
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        csv_path.unlink(missing_ok=True)


@app.post("/api/linkgmail")
async def api_linkgmail() -> dict[str, str]:
    try:
        sender = await test_gmail_connection()
        return {"message": f"Gmail connected as {sender}"}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/schedules")
async def api_add_schedule(payload: ScheduleRequest) -> dict[str, Any]:
    interval = payload.interval_type.lower()
    if interval not in {"daily", "weekly", "test"} or not payload.keyword.strip():
        raise HTTPException(status_code=400, detail="Invalid keyword or interval_type.")
    chat_id = _default_chat_id()
    sched_id = db.add_schedule(chat_id, payload.keyword.strip(), interval)
    tg_app = getattr(app.state, "tg_app", None)
    if tg_app is not None:
        bot._register_schedule_job(tg_app, sched_id, chat_id, payload.keyword.strip(), interval)
    db.log_audit("web_schedule", f"{payload.keyword} ({interval})", "ok")
    return {"id": sched_id, "keyword": payload.keyword.strip(), "interval_type": interval}


@app.delete("/api/schedules/{schedule_id}")
async def api_delete_schedule(schedule_id: int) -> dict[str, bool]:
    ok = db.deactivate_schedule(schedule_id)
    tg_app = getattr(app.state, "tg_app", None)
    if tg_app is not None:
        for job in tg_app.job_queue.get_jobs_by_name(f"schedule_{schedule_id}"):
            job.schedule_removal()
    return {"deactivated": ok}


@app.post("/api/watches")
async def api_add_watch(payload: WatchRequest) -> dict[str, Any]:
    url = payload.url.strip()
    interval = max(30, payload.interval_seconds)
    try:
        scraped = await scrape_url(url)
    except UnsafeURLError as exc:
        raise HTTPException(status_code=400, detail=f"Blocked URL: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    chat_id = _default_chat_id()
    watch_id = db.add_watch(
        chat_id, scraped["url"], scraped["hash"], scraped["text_preview"], interval
    )
    tg_app = getattr(app.state, "tg_app", None)
    if tg_app is not None:
        bot._register_watch_job(tg_app, watch_id, chat_id, scraped["url"], interval)
    db.log_audit("web_watch", scraped["url"], "ok")
    return {"id": watch_id, "url": scraped["url"], "interval_seconds": interval}


@app.delete("/api/watches/{watch_id}")
async def api_delete_watch(watch_id: int) -> dict[str, bool]:
    ok = db.deactivate_watch(watch_id)
    tg_app = getattr(app.state, "tg_app", None)
    if tg_app is not None:
        for job in tg_app.job_queue.get_jobs_by_name(f"watch_{watch_id}"):
            job.schedule_removal()
    return {"deactivated": ok}


@app.post("/api/clear")
async def api_clear() -> dict[str, Any]:
    tg_app = getattr(app.state, "tg_app", None)
    if tg_app is not None:
        for job in tg_app.job_queue.jobs():
            if job.name and (job.name.startswith("schedule_") or job.name.startswith("watch_")):
                job.schedule_removal()
    counts = db.clear_chat_data()
    db.log_audit("web_clear", str(counts), "ok")
    return counts


@app.post("/api/restore")
async def api_restore() -> dict[str, str]:
    tg_app = getattr(app.state, "tg_app", None)
    if tg_app is not None:
        msg = await bot._perform_restore(tg_app)
        return {"message": msg}
    restored = db.restore_chat_data()
    msg = f"Restored {restored['runs']} runs, {len(restored['schedules'])} schedules, {len(restored['watches'])} watches."
    db.log_audit("web_restore", msg, "ok")
    return {"message": msg}


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        index_file = FRONTEND_DIST / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        raise HTTPException(status_code=404, detail="Frontend not built")
