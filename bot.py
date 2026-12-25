"""Telegram Data Collection Assistant Bot."""

from __future__ import annotations

import asyncio
import csv
import html
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from openpyxl import Workbook
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import db
from mailer import send_results_email, test_gmail_connection
from scraper import UnsafeURLError, open_login_browser, scrape_url
from sources import collect_all_sources

load_dotenv()

LOG_DIR = Path("logs")
LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            LOG_DIR / "bot.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        ),
    ],
)
logger = logging.getLogger(__name__)

URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

# Active one-off tasks (searches/scrapes) keyed by task ID for /status and /cancel
ACTIVE_TASKS: dict[str, dict[str, Any]] = {}
PENDING_CONFIRMATIONS: dict[str, dict[str, Any]] = {}


def _is_public_mode() -> bool:
    if os.getenv("ALLOW_PUBLIC_ACCESS", "").strip().lower() in {"true", "1", "yes"}:
        return True
    return os.getenv("ALLOWED_TELEGRAM_USER_ID", "").strip() == "*"


def _allowed_user_ids() -> set[int]:
    raw = os.getenv("ALLOWED_TELEGRAM_USER_ID", "").strip()
    ids: set[int] = set()
    for part in raw.split(","):
        p = part.strip()
        if p.isdigit():
            ids.add(int(p))
    return ids


async def _is_authorized(update: Update) -> bool:
    if _is_public_mode():
        return True
    allowed_ids = _allowed_user_ids()
    user = update.effective_user
    if not allowed_ids or user is None or user.id not in allowed_ids:
        if update.effective_message:
            await update.effective_message.reply_text(
                "Unauthorized. This bot is restricted to its owner."
            )
        elif update.callback_query:
            await update.callback_query.answer("Unauthorized.", show_alert=True)
        return False
    return True


def _result_buttons(run_id: int, watch_url: str | None = None) -> InlineKeyboardMarkup:
    row1 = [
        InlineKeyboardButton("Export CSV", callback_data=f"export:csv:{run_id}"),
        InlineKeyboardButton("Export Excel", callback_data=f"export:xlsx:{run_id}"),
    ]
    row2 = [
        InlineKeyboardButton("Email", callback_data=f"email:{run_id}"),
        InlineKeyboardButton("Digest", callback_data=f"digest:{run_id}"),
    ]
    if watch_url:
        row2.append(InlineKeyboardButton("Watch", callback_data=f"watch:{run_id}"))
    return InlineKeyboardMarkup([row1, row2])


def _trim_words(text: str, max_len: int) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= max_len:
        return clean
    cut = clean[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut or clean[:max_len]}…"


async def _call_gemini(prompt: str) -> str | None:
    """Call Gemini API with model fallback, joining all text parts cleanly."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    async with httpx.AsyncClient(timeout=30.0) as client:
        for model in ("gemini-3.5-flash-lite", "gemini-flash-latest"):
            try:
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": api_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "maxOutputTokens": 700,
                            "temperature": 0.2,
                        },
                    },
                )
                if resp.status_code in (404, 429, 503):
                    continue
                resp.raise_for_status()
                payload = resp.json()
                candidates = payload.get("candidates") or []
                if not candidates:
                    continue
                candidate = candidates[0]
                parts = candidate.get("content", {}).get("parts") or []
                text = "".join(
                    p.get("text", "") for p in parts if not p.get("thought")
                ).strip()
                if text:
                    if candidate.get("finishReason") == "MAX_TOKENS":
                        logger.warning("Gemini (%s) hit MAX_TOKENS", model)
                    return text
            except Exception as exc:
                logger.warning("Gemini (%s) failed: %s", model, exc)
    return None


async def _synthesize_search_answer(query: str, results: list[dict[str, Any]]) -> str:
    """Build a structured direct answer from collected results (Gemini if configured, else extractive)."""
    context_lines = "\n".join(
        f"- [{item.get('source', '')}] {item.get('title', '')}: {item.get('summary', '')}"
        for item in results[:12]
    )
    prompt = (
        f"User query: {query}\n\n"
        f"Collected sources:\n{context_lines}\n\n"
        "Write a clear, structured answer using ONLY the collected sources above. "
        "Do NOT invent facts or guess if the sources do not answer the query; if they don't, state: 'The collected sources do not directly answer this query.'\n"
        "Format as plain text (no markdown asterisks or hashtags):\n"
        "Answer: <1-2 clear sentences>\n"
        "Key Points:\n"
        "• <point 1>\n"
        "• <point 2>\n"
        "• <point 3>"
    )
    ai_text = await _call_gemini(prompt)
    if ai_text:
        return html.escape(ai_text)

    # Extractive fallback when GEMINI_API_KEY is not set
    query_words = {w.lower() for w in re.findall(r"\w+", query) if len(w) > 2}

    def _relevance(item: dict[str, Any]) -> tuple[int, int]:
        text_blob = f"{item.get('title', '')} {item.get('summary', '')}".lower()
        overlap = sum(1 for w in query_words if w in text_blob)
        wiki_bonus = 1 if item.get("source") == "Wikipedia" else 0
        return (wiki_bonus, overlap)

    ranked = sorted(results, key=_relevance, reverse=True)
    top = ranked[0]
    direct = top.get("summary") or top.get("title", "")
    bullets = []
    for item in ranked[:3]:
        snippet = item.get("summary") or item.get("title", "")
        if snippet:
            bullets.append(
                f"• <b>{html.escape(item.get('title', ''))}</b> ({html.escape(item.get('source', ''))}): {html.escape(snippet[:160])}"
            )
    return (
        f"<b>Answer:</b> {html.escape(direct[:280])}\n"
        f"<b>Key Points:</b>\n" + "\n".join(bullets)
    )


def _format_search_reply(
    query: str,
    answer_block: str,
    results: list[dict[str, Any]],
    warnings: list[str],
) -> str:
    lines = [
        f"<b>Query:</b> {html.escape(query)}\n",
        answer_block,
        f"\n<b>Sources ({len(results)} items):</b>",
    ]
    current_len = sum(len(line) + 1 for line in lines)
    for idx, item in enumerate(results[:12], start=1):
        raw_title = (item.get("title") or "Untitled").strip()
        raw_summary = (item.get("summary") or "").strip()
        # Avoid repeating the title verbatim as the summary (common in Google News RSS)
        if raw_summary and raw_summary.lower()[:40] == raw_title.lower()[:40]:
            raw_summary = ""
        title = html.escape(raw_title)
        url = html.escape(item.get("url", ""))
        source = html.escape(item.get("source", ""))
        summary = html.escape(_trim_words(raw_summary, 120))
        entry = f"{idx}. <a href=\"{url}\">{title}</a> <i>[{source}]</i>"
        if summary:
            entry += f"\n   {summary}"
        if current_len + len(entry) + 1 > 3850:
            lines.append(f"<i>...and {len(results) - idx + 1} more (use /export for all).</i>")
            break
        lines.append(entry)
        current_len += len(entry) + 1
    if warnings:
        lines.append("\n<i>Warnings:</i> " + html.escape("; ".join(warnings)))
    return "\n".join(lines)


async def _summarize_scraped_page(data: dict[str, Any]) -> str:
    """Create a grounded summary of a scraped webpage (Gemini if configured, else meta/excerpt)."""
    content = (data.get("text") or data.get("text_preview") or "")[:4000]
    meta = (data.get("meta_description") or "").strip()
    if content:
        prompt = (
            f"Page title: {data.get('title', '')}\n"
            f"Page URL: {data.get('url', '')}\n"
            f"Meta description: {meta}\n\n"
            f"Extracted page content:\n{content}\n\n"
            "Write a clear, concise summary using ONLY the extracted content above. "
            "Do NOT include navigation/menu text or invent facts.\n"
            "Format as plain text (no markdown asterisks or hashtags):\n"
            "Summary: <2 clear sentences explaining what this page is about>\n"
            "Key Points:\n"
            "• <point 1>\n"
            "• <point 2>\n"
            "• <point 3>"
        )
        ai_text = await _call_gemini(prompt)
        if ai_text:
            return html.escape(ai_text)

    if meta:
        return f"<b>Summary:</b> {html.escape(meta[:350])}"
    preview_first = (data.get("text_preview") or "").split("\n\n")[0]
    return f"<b>Summary:</b> {html.escape(preview_first[:350])}"


def _format_scrape_reply(data: dict[str, Any], summary_block: str = "") -> str:
    title = html.escape((data.get("title") or data.get("url") or "")[:200])
    url = html.escape(data.get("url") or "")
    parts = [
        f"<b>Scraped:</b> <a href=\"{url}\">{title}</a>",
    ]
    clean_summary = (summary_block or "").strip()
    if clean_summary:
        parts.append(f"\n{clean_summary}")

    base_len = sum(len(p) + 1 for p in parts)
    preview_budget = max(200, min(900, 3200 - base_len))
    raw_preview = (data.get("text_preview") or "").strip()
    plain_summary = re.sub(r"<[^>]+>", "", html.unescape(clean_summary)).strip().lower()
    is_duplicate_preview = bool(
        raw_preview and plain_summary and raw_preview.lower()[:80] in plain_summary
    )
    if raw_preview and not is_duplicate_preview:
        preview = html.escape(_trim_words(raw_preview, preview_budget))
        parts.append(f"\n<b>Text preview:</b>\n{preview}")

    current_len = sum(len(p) + 1 for p in parts)
    added_header = False
    for link in (data.get("links") or [])[:6]:
        line = f"• <a href=\"{html.escape(link['url'])}\">{html.escape(link['label'])}</a>"
        header_cost = len("\n<b>Top links:</b>") + 1 if not added_header else 0
        if current_len + header_cost + len(line) + 1 > 3850:
            break
        if not added_header:
            parts.append("\n<b>Top links:</b>")
            current_len += header_cost
            added_header = True
        parts.append(line)
        current_len += len(line) + 1

    if data.get("auth_required"):
        req_url = html.escape(data.get("requested_url") or data.get("url") or "")
        fin_url = html.escape(data.get("url") or "")
        note = (
            f"\n⚠️ <b>Login may be required:</b> This page redirected to "
            f"<a href=\"{fin_url}\">{fin_url}</a> or exposed no listing text.\n"
            f"Run <code>/login {req_url}</code> on your laptop to sign in in the browser window, "
            f"then retry <code>/scrape {req_url}</code>."
        )
        parts.append(note)
    elif len(parts) == 1:
        parts.append("\n<i>No readable body text was exposed by this page.</i>")
    else:
        parts.append("\n<i>You can ask anything about this page with /ask &lt;question&gt;</i>")
    return "\n".join(parts)


def _write_export_file(run: dict[str, Any], fmt: str) -> Path:
    suffix = ".xlsx" if fmt == "xlsx" else ".csv"
    fd, tmp_path = tempfile.mkstemp(prefix=f"run_{run['id']}_", suffix=suffix)
    os.close(fd)
    path = Path(tmp_path)

    rows = run["results"]
    headers = ["Title", "Source", "URL", "Summary", "Published"]

    if fmt == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Results"
        ws.append(headers)
        for item in rows:
            ws.append(
                [
                    item.get("title", ""),
                    item.get("source", ""),
                    item.get("url", ""),
                    item.get("summary", ""),
                    item.get("published", ""),
                ]
            )
        wb.save(path)
    else:
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for item in rows:
                writer.writerow(
                    [
                        item.get("title", ""),
                        item.get("source", ""),
                        item.get("url", ""),
                        item.get("summary", ""),
                        item.get("published", ""),
                    ]
                )
    return path


async def _run_search_flow(keyword: str) -> tuple[int, str, InlineKeyboardMarkup]:
    t0 = time.perf_counter()
    try:
        results, warnings = await collect_all_sources(keyword)
        if not results:
            raise ValueError(f"No results found for '{keyword}'.")
        run_id = db.save_run("search", keyword, results)
        answer_block = await _synthesize_search_answer(keyword, results)
        text = _format_search_reply(keyword, answer_block, results, warnings)
        db.log_audit("search", keyword, "ok", int((time.perf_counter() - t0) * 1000))
        return run_id, text, _result_buttons(run_id)
    except Exception as exc:
        db.log_audit("search", f"{keyword}: {exc}", "error", int((time.perf_counter() - t0) * 1000))
        raise


_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "about",
    "what", "which", "who", "whom", "where", "when", "why", "how",
    "does", "do", "did", "can", "could", "should", "would", "this", "that",
    "these", "those", "it", "its", "my", "me", "i", "we", "you", "your",
    "and", "or", "but", "if", "not", "tell", "give", "show", "saved",
    "page", "pages", "site", "website", "scraped", "earlier", "before",
}


def _chunk_text(text: str, chunk_size: int = 700, overlap: int = 120) -> list[str]:
    clean = (text or "").strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    chunks: list[str] = []
    step = max(100, chunk_size - overlap)
    for start in range(0, len(clean), step):
        piece = clean[start : start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        if start + chunk_size >= len(clean):
            break
    return chunks


def _retrieve_relevant_chunks(
    question: str, runs: list[dict[str, Any]], max_chunks: int = 5
) -> list[dict[str, Any]]:
    """Score chunks across all saved runs by keyword overlap against the question."""
    terms = [
        t for t in re.findall(r"[a-z0-9]+", question.lower())
        if len(t) > 1 and t not in _STOPWORDS
    ]
    scored: list[dict[str, Any]] = []
    for run in runs:
        first_item = (run.get("results") or [{}])[0]
        title = first_item.get("title") or run.get("query", "")
        url = first_item.get("url") or (
            run["query"] if str(run.get("query", "")).startswith("http") else ""
        )
        raw_text = (run.get("raw_text") or "").strip()
        if not raw_text:
            raw_text = "\n".join(
                f"{item.get('title', '')}: {item.get('summary', '')}"
                for item in (run.get("results") or [])
                if item.get("title") or item.get("summary")
            )
        if not raw_text:
            continue

        title_lower = f"{title} {run.get('query', '')}".lower()
        title_hits = sum(1 for t in terms if t in title_lower)

        for chunk in _chunk_text(raw_text):
            chunk_lower = chunk.lower()
            term_hits = sum(1 for t in terms if t in chunk_lower)
            freq_bonus = sum(chunk_lower.count(t) for t in terms)
            if terms and term_hits == 0 and title_hits == 0:
                continue
            score = (term_hits * 3.0) + (title_hits * 1.5) + min(freq_bonus, 6) * 0.25 + (run["id"] * 0.001)
            scored.append(
                {
                    "run_id": run["id"],
                    "kind": run.get("kind", "scrape"),
                    "query": run.get("query", ""),
                    "title": title,
                    "url": url,
                    "text": chunk,
                    "score": score,
                }
            )

    scored.sort(key=lambda c: c["score"], reverse=True)
    return scored[:max_chunks]


async def _answer_question(
    question: str, run_id: int | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """Answer a question strictly grounded on saved runs (one pinned run or all runs)."""
    if run_id is not None:
        run = db.get_run_by_id(run_id)
        if not run:
            raise ValueError(f"Saved run #{run_id} not found.")
        runs = [run]
    else:
        runs = db.get_all_runs_for_qa(limit=50)
        if not runs:
            raise ValueError("No saved pages yet. Run /scrape or /search first.")

    chunks = _retrieve_relevant_chunks(question, runs, max_chunks=5)
    if not chunks:
        return (
            "I couldn't find anything matching that question in your saved pages.",
            [],
        )

    excerpts = "\n\n".join(
        f"[Run #{c['run_id']} — {c['title']}]\n{c['text']}" for c in chunks
    )
    prompt = (
        f"Question: {question}\n\n"
        f"Saved page excerpts:\n{excerpts}\n\n"
        "Answer the question using ONLY the saved page excerpts above. "
        "Do NOT invent facts or use outside knowledge. "
        "If the excerpts do not contain the answer, respond with exactly: "
        "'I couldn't find that in your saved pages.'\n"
        "Format as plain text (no markdown asterisks or hashtags), concise and direct."
    )
    ai_answer = await _call_gemini(prompt)
    if not ai_answer:
        ai_answer = f"Most relevant excerpt (Run #{chunks[0]['run_id']}):\n{chunks[0]['text'][:500]}"

    unique_sources: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    for c in chunks:
        if c["run_id"] not in seen_ids:
            seen_ids.add(c["run_id"])
            unique_sources.append(
                {
                    "run_id": c["run_id"],
                    "title": c["title"],
                    "url": c["url"],
                    "query": c["query"],
                }
            )
    return ai_answer, unique_sources


async def _run_scrape_flow(url: str, force_js: bool = False) -> tuple[int, str, InlineKeyboardMarkup]:
    t0 = time.perf_counter()
    try:
        data = await scrape_url(url, force_js=force_js)
        summary_block = await _summarize_scraped_page(data)
        plain_summary = re.sub(r"<[^>]+>", "", html.unescape(summary_block)).strip()
        items = [
            {
                "title": data["title"],
                "url": data["url"],
                "source": "Web Scrape",
                "summary": plain_summary[:600] or data["text_preview"][:400],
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
        run_id = db.save_run(
            "scrape",
            data["url"],
            items,
            raw_text=data.get("text", ""),
        )
        text = _format_scrape_reply(data, summary_block)
        db.log_audit("scrape", data["url"], "ok", int((time.perf_counter() - t0) * 1000))
        return run_id, text, _result_buttons(run_id, watch_url=data["url"])
    except Exception as exc:
        db.log_audit("scrape", f"{url}: {exc}", "error", int((time.perf_counter() - t0) * 1000))
        raise


async def _track_task(label: str, coro: Any) -> Any:
    task_id = str(len(ACTIVE_TASKS) + 1)
    task = asyncio.create_task(coro)
    ACTIVE_TASKS[task_id] = {"label": label, "task": task}
    try:
        return await task
    finally:
        ACTIVE_TASKS.pop(task_id, None)


# --- Command Handlers ---


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    await update.effective_message.reply_text(
        "<b>Telegram Data Collection Assistant</b>\n\n"
        "Available commands:\n"
        "• /search &lt;keyword&gt; — Google News, Wikipedia &amp; Hacker News\n"
        "• /scrape &lt;url&gt; — Extract title, text &amp; links\n"
        "• /login &lt;url&gt; — Open browser window to save a site login\n"
        "• /ask [#id] &lt;question&gt; — Ask questions about saved pages\n"
        "• /export [csv|xlsx] — Download last results\n"
        "• /digest — Short summary of last results\n"
        "• /linkgmail — Test Gmail SMTP connection\n"
        "• /email &lt;address&gt; — Email last results + CSV\n"
        "• /schedule &lt;daily|weekly|test&gt; &lt;keyword&gt; — Recurring search\n"
        "• /watch &lt;url&gt; [seconds] — Alert when a page changes\n"
        "• /history — Past searches &amp; one-tap re-run\n"
        "• /status — View active tasks, schedules &amp; watches\n"
        "• /cancel — Stop running tasks\n"
        "• /clear — Clear chat-level data (recoverable)\n"
        "• /restore — Recover cleared chat data\n\n"
        "You can also send a plain message or URL and tap <b>Confirm</b>.",
        parse_mode=ParseMode.HTML,
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    keyword = " ".join(context.args).strip()
    if not keyword:
        await update.effective_message.reply_text("Usage: /search <keyword>")
        return
    status_msg = await update.effective_message.reply_text(
        f"Searching for '{keyword}'..."
    )
    try:
        _, text, markup = await _track_task(
            f"search: {keyword}", _run_search_flow(keyword)
        )
        await status_msg.edit_text(
            text,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=markup,
        )
    except asyncio.CancelledError:
        await status_msg.edit_text(f"Search '{keyword}' was cancelled.")
    except Exception as exc:
        await status_msg.edit_text(f"Search failed: {exc}")


async def cmd_scrape(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    if not context.args:
        await update.effective_message.reply_text("Usage: /scrape <url> [js]")
        return
    url = context.args[0].strip()
    force_js = len(context.args) >= 2 and context.args[1].lower() == "js"
    status_msg = await update.effective_message.reply_text(
        f"Scraping {url}..."
    )
    try:
        _, text, markup = await _track_task(
            f"scrape: {url}", _run_scrape_flow(url, force_js=force_js)
        )
        await status_msg.edit_text(
            text,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=markup,
        )
    except asyncio.CancelledError:
        await status_msg.edit_text(f"Scrape of {url} was cancelled.")
    except UnsafeURLError as exc:
        await status_msg.edit_text(f"Blocked URL: {exc}")
    except Exception as exc:
        await status_msg.edit_text(f"Scrape failed: {exc}")


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    fmt = (context.args[0].lower() if context.args else "csv").strip()
    if fmt in {"excel", "xlsx"}:
        fmt = "xlsx"
    elif fmt != "csv":
        await update.effective_message.reply_text("Usage: /export [csv|xlsx]")
        return

    run = db.get_last_run()
    if not run:
        await update.effective_message.reply_text(
            "No results yet. Run /search or /scrape first."
        )
        return

    path = _write_export_file(run, fmt)
    try:
        with path.open("rb") as f:
            await update.effective_message.reply_document(
                document=f,
                filename=f"results_{run['id']}.{fmt}",
                caption=f"Export for {run['kind']}: {run['query']}",
            )
    finally:
        path.unlink(missing_ok=True)


async def cmd_linkgmail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    try:
        sender = await test_gmail_connection()
        await update.effective_message.reply_text(
            f"Gmail connected successfully as {sender}."
        )
    except Exception as exc:
        await update.effective_message.reply_text(f"Gmail link failed: {exc}")


async def cmd_email(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    recipient = (
        context.args[0].strip()
        if context.args
        else os.getenv("GMAIL_ADDRESS", "").strip()
    )
    if not recipient or "@" not in recipient:
        await update.effective_message.reply_text("Usage: /email <address>")
        return

    run = db.get_last_run()
    if not run:
        await update.effective_message.reply_text(
            "No results to email. Run /search or /scrape first."
        )
        return

    csv_path = _write_export_file(run, "csv")
    try:
        await send_results_email(
            recipient=recipient,
            subject=f"Telegram Bot Results: {run['query']}",
            run=run,
            attachment_path=csv_path,
        )
        await update.effective_message.reply_text(f"Results emailed to {recipient}.")
    except Exception as exc:
        await update.effective_message.reply_text(f"Email failed: {exc}")
    finally:
        csv_path.unlink(missing_ok=True)


async def _build_digest_text(run: dict[str, Any]) -> str:
    items = run["results"][:8]
    bullets = "\n".join(
        f"- {i.get('title')} ({i.get('source')}): {i.get('summary', '')}"
        for i in items
    )
    prompt = (
        "Summarize these collected items in 4-5 concise bullet points (plain text, no markdown asterisks):\n\n"
        + bullets
    )
    ai_text = await _call_gemini(prompt)
    if ai_text:
        return (
            f"<b>AI Digest for {html.escape(run['query'])}:</b>\n\n"
            f"{html.escape(ai_text)}"
        )

    lines = [f"<b>Digest for {html.escape(run['query'])}:</b>\n"]
    for idx, item in enumerate(items, start=1):
        title = html.escape(item.get("title", "Untitled"))
        url = html.escape(item.get("url", ""))
        lines.append(f"{idx}. <a href=\"{url}\">{title}</a>")
    return "\n".join(lines)[:4000]


async def cmd_digest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    run = db.get_last_run()
    if not run:
        await update.effective_message.reply_text(
            "No results yet. Run /search or /scrape first."
        )
        return
    text = await _build_digest_text(run)
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, disable_web_page_preview=True
    )


# --- Scheduled Jobs & Watches ---


async def _scheduled_search_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    chat_id = data["chat_id"]
    keyword = data["keyword"]
    try:
        _, text, markup = await _run_search_flow(keyword)
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"<b>Scheduled Search</b>\n{text}",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=markup,
        )
    except Exception as exc:
        await context.bot.send_message(
            chat_id=chat_id, text=f"Scheduled search '{keyword}' failed: {exc}"
        )


async def _watch_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data
    watch_id = data["watch_id"]
    chat_id = data["chat_id"]
    url = data["url"]
    watches = {w["id"]: w for w in db.get_active_watches()}
    watch = watches.get(watch_id)
    if not watch:
        context.job.schedule_removal()
        return
    try:
        scraped = await scrape_url(url)
        if scraped["hash"] != watch["last_hash"]:
            db.update_watch_hash(watch_id, scraped["hash"], scraped["text_preview"])
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    f"<b>Page Changed!</b>\n"
                    f"<a href=\"{html.escape(url)}\">{html.escape(scraped['title'])}</a>\n\n"
                    f"{html.escape(scraped['text_preview'][:500])}"
                ),
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
    except Exception as exc:
        logger.warning("Watch %s error: %s", watch_id, exc)


def _register_schedule_job(
    app: Application, schedule_id: int, chat_id: int, keyword: str, interval_type: str
) -> None:
    seconds = {"test": 60, "daily": 86400, "weekly": 604800}.get(interval_type, 86400)
    app.job_queue.run_repeating(
        _scheduled_search_job,
        interval=seconds,
        first=seconds,
        name=f"schedule_{schedule_id}",
        data={"schedule_id": schedule_id, "chat_id": chat_id, "keyword": keyword},
    )


def _register_watch_job(
    app: Application, watch_id: int, chat_id: int, url: str, interval_seconds: int
) -> None:
    app.job_queue.run_repeating(
        _watch_job,
        interval=interval_seconds,
        first=interval_seconds,
        name=f"watch_{watch_id}",
        data={"watch_id": watch_id, "chat_id": chat_id, "url": url},
    )


async def cmd_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    if len(context.args) < 2 or context.args[0].lower() not in {"daily", "weekly", "test"}:
        await update.effective_message.reply_text(
            "Usage: /schedule <daily|weekly|test> <keyword>\n"
            "(Use 'test' for a 1-minute demo interval.)"
        )
        return
    interval_type = context.args[0].lower()
    keyword = " ".join(context.args[1:]).strip()
    chat_id = update.effective_chat.id

    schedule_id = db.add_schedule(chat_id, keyword, interval_type)
    _register_schedule_job(
        context.application, schedule_id, chat_id, keyword, interval_type
    )
    await update.effective_message.reply_text(
        f"Scheduled #{schedule_id}: '{keyword}' ({interval_type})."
    )


async def cmd_watch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    if not context.args:
        await update.effective_message.reply_text("Usage: /watch <url> [seconds]")
        return
    url = context.args[0].strip()
    interval = 300
    if len(context.args) >= 2 and context.args[1].isdigit():
        interval = max(30, int(context.args[1]))

    try:
        scraped = await scrape_url(url)
    except UnsafeURLError as exc:
        await update.effective_message.reply_text(f"Blocked URL: {exc}")
        return
    except Exception as exc:
        await update.effective_message.reply_text(f"Could not watch URL: {exc}")
        return

    chat_id = update.effective_chat.id
    watch_id = db.add_watch(
        chat_id, scraped["url"], scraped["hash"], scraped["text_preview"], interval
    )
    _register_watch_job(context.application, watch_id, chat_id, scraped["url"], interval)
    await update.effective_message.reply_text(
        f"Watching #{watch_id}: {scraped['url']} every {interval}s."
    )


async def cmd_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    rows = db.get_history(limit=8)
    if not rows:
        await update.effective_message.reply_text("No past runs yet.")
        return

    lines = ["<b>Recent History:</b>\n"]
    buttons: list[list[InlineKeyboardButton]] = []
    for row in rows:
        lines.append(
            f"#{row['id']} [{row['kind']}] {html.escape(row['query'])} ({row['count']} items)"
        )
        buttons.append(
            [
                InlineKeyboardButton(
                    f"Re-run #{row['id']}: {row['query'][:24]}",
                    callback_data=f"rerun:{row['id']}",
                )
            ]
        )
    await update.effective_message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    schedules = db.get_active_schedules()
    watches = db.get_active_watches()

    lines = [
        f"<b>Active tasks:</b> {len(ACTIVE_TASKS)}",
    ]
    for tid, info in ACTIVE_TASKS.items():
        lines.append(f"• Task #{tid}: {html.escape(info['label'])}")

    buttons: list[list[InlineKeyboardButton]] = []
    lines.append(f"\n<b>Active schedules:</b> {len(schedules)}")
    for s in schedules:
        lines.append(f"• #{s['id']} ({s['interval_type']}): {html.escape(s['keyword'])}")
        buttons.append(
            [
                InlineKeyboardButton(
                    f"Stop schedule #{s['id']}",
                    callback_data=f"stop_sched:{s['id']}",
                )
            ]
        )

    lines.append(f"\n<b>Active watches:</b> {len(watches)}")
    for w in watches:
        lines.append(f"• #{w['id']} ({w['interval_seconds']}s): {html.escape(w['url'])}")
        buttons.append(
            [
                InlineKeyboardButton(
                    f"Stop watch #{w['id']}",
                    callback_data=f"stop_watch:{w['id']}",
                )
            ]
        )

    markup = InlineKeyboardMarkup(buttons) if buttons else None
    await update.effective_message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
        reply_markup=markup,
    )


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    cancelled = 0
    for info in list(ACTIVE_TASKS.values()):
        task = info["task"]
        if not task.done():
            task.cancel()
            cancelled += 1
    await update.effective_message.reply_text(
        f"Cancelled {cancelled} running task(s). Use /status to stop schedules or watches."
    )


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    for job in context.job_queue.jobs():
        if job.name and (job.name.startswith("schedule_") or job.name.startswith("watch_")):
            job.schedule_removal()
    PENDING_CONFIRMATIONS.clear()
    counts = db.clear_chat_data()
    db.log_audit(
        "clear",
        f"Archived runs={counts['runs']}, schedules={counts['schedules']}, watches={counts['watches']}",
    )
    markup = InlineKeyboardMarkup(
        [[InlineKeyboardButton("Restore Data", callback_data="restore_chat")]]
    )
    await update.effective_message.reply_text(
        f"✅ Cleared chat data ({counts['runs']} runs, {counts['schedules']} schedules, {counts['watches']} watches).\n"
        "You can recover it anytime with /restore or the button below.",
        reply_markup=markup,
    )


async def _perform_restore(app: Application) -> str:
    restored = db.restore_chat_data()
    for sched in restored["schedules"]:
        _register_schedule_job(
            app,
            sched["id"],
            sched["chat_id"],
            sched["keyword"],
            sched["interval_type"],
        )
    for watch in restored["watches"]:
        _register_watch_job(
            app,
            watch["id"],
            watch["chat_id"],
            watch["url"],
            watch["interval_seconds"],
        )
    s_count = len(restored["schedules"])
    w_count = len(restored["watches"])
    r_count = restored["runs"]
    db.log_audit(
        "restore",
        f"Restored runs={r_count}, schedules={s_count}, watches={w_count}",
    )
    return f"✅ Restored {r_count} runs, {s_count} schedules, and {w_count} watches."


async def cmd_restore(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    msg = await _perform_restore(context.application)
    await update.effective_message.reply_text(msg)


# --- Plain Message & Inline Button Handlers ---


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _classify_intent(text: str) -> tuple[str, str, str]:
    """Classify a plain-text user message into (action, target, human_label)."""
    clean = text.strip()
    lower = clean.lower()

    url_match = URL_RE.search(clean)
    if url_match:
        url = url_match.group(0)
        if re.search(r"\bwatch\b", lower):
            return ("watch", url, f"Watch {url}")
        return ("scrape", url, f"Scrape {url}")

    if re.search(r"\b(restore|recover|undo\s+clear)\b", lower):
        return ("restore", "", "Restore cleared chat data (/restore)")

    if re.search(r"\b(clear\s+(chat|data|history)|reset\s+(chat|data)|wipe\s+chat)\b", lower):
        return ("clear", "", "Clear chat data (/clear)")

    if re.search(
        r"^(list|options?|tasks?|tools?|features?|cmds?)$|\b(list\s+(all\s+)?(the\s+)?(tools?|options?|tasks?|features?|commands?)|show\s+(tools?|options?|commands?)|what\s+(tools?|options?|tasks?|can\s+you\s+do)|commands?|capabilities|menu|help)\b",
        lower,
    ):
        return ("help", "", "Show all bot commands & tools (/help)")

    if re.search(r"\b(history|past\s+search|recent\s+runs?)\b", lower):
        return ("history", "", "Show past searches (/history)")

    if re.search(r"\b(status|running\s+tasks?|active\s+(jobs?|watches?|schedules?))\b", lower):
        return ("status", "", "Show active tasks & jobs (/status)")

    if re.search(r"\b(export|download\s+(csv|excel|xlsx)|xlsx)\b", lower):
        fmt = "xlsx" if ("excel" in lower or "xlsx" in lower) else "csv"
        return ("export", fmt, f"Export last results as {fmt.upper()} (/export {fmt})")

    if re.search(r"\b(digest|summarize\s+last)\b", lower):
        return ("digest", "", "Build digest of last results (/digest)")

    if re.search(r"\b(linkgmail|test\s+gmail|check\s+gmail)\b", lower):
        return ("linkgmail", "", "Test Gmail connection (/linkgmail)")

    email_match = EMAIL_RE.search(clean)
    if email_match or re.search(r"\b(email\s+last|send\s+email)\b", lower):
        addr = email_match.group(0) if email_match else os.getenv("GMAIL_ADDRESS", "").strip()
        return ("email", addr, f"Email last results to {addr or 'default Gmail'}")

    if re.search(r"\b(cancel|stop\s+tasks?)\b", lower):
        return ("cancel", "", "Cancel running tasks (/cancel)")

    keyword = re.sub(
        r"^(search|find|lookup|news)\s+(for\s+)?", "", clean, flags=re.IGNORECASE
    ).strip()
    is_explicit_search = bool(
        re.match(r"^(search|find|lookup|news|what\s+is|who\s+is|where\s+is|when\s+is|why\s+|how\s+to)\b", lower)
    )
    if is_explicit_search or len(keyword.split()) <= 4:
        return ("search", keyword, f"Search '{keyword}'")

    return ("unknown", clean, "")


async def _call_gemini_json(prompt: str) -> dict[str, Any] | None:
    """Call Gemini expecting a JSON object response."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    async with httpx.AsyncClient(timeout=15.0) as client:
        for model in ("gemini-3.5-flash-lite", "gemini-flash-latest"):
            try:
                resp = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": api_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "maxOutputTokens": 220,
                            "temperature": 0.0,
                            "responseMimeType": "application/json",
                        },
                    },
                )
                if resp.status_code in (404, 429, 503):
                    continue
                resp.raise_for_status()
                parts = (resp.json().get("candidates") or [{}])[0].get("content", {}).get("parts") or []
                raw = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                if raw:
                    return json.loads(raw)
            except Exception as exc:
                logger.warning("Gemini JSON (%s) failed: %s", model, exc)
    return None


_ALLOWED_INTENTS = {
    "help", "history", "status", "clear", "restore", "cancel",
    "export_csv", "export_xlsx", "digest", "linkgmail", "email",
    "schedule", "watch", "scrape", "login", "ask", "search", "unknown",
}
_INSTANT_INTENTS = {"help", "history", "status"}

_INTENT_LABELS = {
    "help": "Show all bot commands (/help)",
    "history": "Show past searches (/history)",
    "status": "Show active tasks & jobs (/status)",
    "clear": "Clear chat data (/clear)",
    "restore": "Restore cleared chat data (/restore)",
    "cancel": "Cancel running tasks (/cancel)",
    "export_csv": "Export last results as CSV (/export csv)",
    "export_xlsx": "Export last results as Excel (/export xlsx)",
    "digest": "Summarize last results (/digest)",
    "linkgmail": "Test Gmail connection (/linkgmail)",
}


async def _classify_intent_llm(text: str) -> tuple[str, str, str, float]:
    """Layer 2: Use Gemini JSON classifier to map ambiguous text to a real bot command."""
    prompt = (
        "Classify the user's message into ONE of these exact bot intents:\n"
        "- help: asking what the bot can do, list commands/options/tools/features\n"
        "- history: viewing past searches/scrapes\n"
        "- status: checking active tasks, schedules, or watches\n"
        "- clear: clearing/deleting/resetting saved chat data\n"
        "- restore: recovering/restoring cleared chat data\n"
        "- cancel: stopping running tasks\n"
        "- export_csv: downloading/exporting results as CSV\n"
        "- export_xlsx: downloading/exporting results as Excel/xlsx\n"
        "- digest: summarizing the last search/scrape result\n"
        "- linkgmail: testing Gmail connection\n"
        "- email: emailing results (put recipient email in target if provided)\n"
        "- ask: asking a question about previously scraped/saved pages\n"
        "- scrape: extracting content from a URL (put URL in target)\n"
        "- login: opening a browser to log into a website (put URL in target)\n"
        "- watch: monitoring a URL for changes (put URL in target)\n"
        "- search: searching the web/news/Wikipedia/HN (put keyword in target)\n"
        "- unknown: anything ambiguous, casual chat, or not supported\n\n"
        f"User message: {text}\n\n"
        'Respond with JSON only: {"intent": "<one allowed intent>", "target": "<string>", "confidence": <0.0 to 1.0>}'
    )
    data = await _call_gemini_json(prompt)
    if not isinstance(data, dict):
        return ("unknown", text, "", 0.0)

    raw_intent = str(data.get("intent", "unknown")).strip().lower()
    if raw_intent not in _ALLOWED_INTENTS:
        return ("unknown", text, "", 0.0)

    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence", 0.0))))
    except (TypeError, ValueError):
        confidence = 0.0

    target = str(data.get("target") or "").strip()
    if raw_intent == "export_csv":
        return ("export", "csv", _INTENT_LABELS["export_csv"], confidence)
    if raw_intent == "export_xlsx":
        return ("export", "xlsx", _INTENT_LABELS["export_xlsx"], confidence)
    if raw_intent in _INTENT_LABELS:
        return (raw_intent, "", _INTENT_LABELS[raw_intent], confidence)
    if raw_intent == "email":
        return ("email", target or os.getenv("GMAIL_ADDRESS", "").strip(), f"Email last results to {target or 'default Gmail'}", confidence)
    if raw_intent == "ask":
        return ("ask", target or text, f"Ask saved pages: '{(target or text)[:60]}'", confidence)
    if raw_intent == "scrape" and target:
        return ("scrape", target, f"Scrape {target}", confidence)
    if raw_intent == "login" and target:
        return ("login", target, f"Login to {target}", confidence)
    if raw_intent == "watch" and target:
        return ("watch", target, f"Watch {target}", confidence)
    if raw_intent == "search" and target:
        return ("search", target, f"Search '{target}'", confidence)
    return ("unknown", text, "", 0.0)


async def handle_plain_message(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if not await _is_authorized(update):
        return
    text = (update.effective_message.text or "").strip()
    if not text:
        return

    conf_id = str(update.effective_message.message_id)

    # Layer 1: Instant deterministic rules
    action, target, label = _classify_intent(text)
    confidence = 1.0 if action != "unknown" else 0.0

    # Layer 2: Gemini JSON router when rules aren't sure
    if action == "unknown":
        action, target, label, confidence = await _classify_intent_llm(text)
        db.log_audit("intent_router", f"{text[:80]} -> {action} ({confidence:.2f})", "ok")

    # Layer 3: Confidence gate
    # Safe "just look" commands (help, history, status) run instantly at >= 0.85 confidence
    if action in _INSTANT_INTENTS and confidence >= 0.85:
        if action == "help":
            await cmd_start(update, context)
        elif action == "history":
            await cmd_history(update, context)
        elif action == "status":
            await cmd_status(update, context)
        return

    if action == "unknown" or confidence < 0.75:
        PENDING_CONFIRMATIONS[conf_id] = {"action": "search", "target": text}
        PENDING_CONFIRMATIONS[f"ask_{conf_id}"] = {"action": "ask", "target": text}
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("Search Web", callback_data=f"confirm:{conf_id}"),
                    InlineKeyboardButton("Ask Saved Pages", callback_data=f"confirm:ask_{conf_id}"),
                ],
                [
                    InlineKeyboardButton("Show Commands", callback_data="show_help"),
                    InlineKeyboardButton("Cancel", callback_data=f"dismiss:{conf_id}"),
                ],
            ]
        )
        await update.effective_message.reply_text(
            "I'm not sure which bot action you want for that message.\n"
            "Choose an option below or send /help to see all commands:",
            reply_markup=markup,
        )
        return

    PENDING_CONFIRMATIONS[conf_id] = {"action": action, "target": target}
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Confirm", callback_data=f"confirm:{conf_id}"),
                InlineKeyboardButton("Cancel", callback_data=f"dismiss:{conf_id}"),
            ],
            [InlineKeyboardButton("Show Commands", callback_data="show_help")],
        ]
    )
    await update.effective_message.reply_text(
        f"Run: <b>{html.escape(label)}</b>?",
        parse_mode=ParseMode.HTML,
        reply_markup=markup,
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    query = update.callback_query
    data = query.data or ""

    if data.startswith("export:"):
        _, fmt, run_id_str = data.split(":", 2)
        run = db.get_run_by_id(int(run_id_str))
        if not run:
            await query.answer("Run not found.", show_alert=True)
            return
        await query.answer(f"Generating {fmt.upper()}...")
        status = await query.message.reply_text(
            f"⏳ Generating {fmt.upper()} for '{run['query']}'..."
        )
        path = _write_export_file(run, fmt)
        try:
            with path.open("rb") as f:
                await query.message.reply_document(
                    document=f,
                    filename=f"results_{run['id']}.{fmt}",
                    caption=f"✅ Exported {fmt.upper()} for '{run['query']}'",
                )
            await status.delete()
        except Exception as exc:
            await status.edit_text(f"❌ Export failed: {exc}")
        finally:
            path.unlink(missing_ok=True)

    elif data.startswith("email:"):
        _, run_id_str = data.split(":", 1)
        run = db.get_run_by_id(int(run_id_str))
        recipient = os.getenv("GMAIL_ADDRESS", "").strip()
        if not run or not recipient:
            await query.answer("Missing run or GMAIL_ADDRESS in .env.", show_alert=True)
            await query.message.reply_text(
                "Missing run or GMAIL_ADDRESS in .env. Use /email <address>."
            )
            return
        await query.answer(f"Sending email to {recipient}...")
        status = await query.message.reply_text(
            f"⏳ Sending email for '{run['query']}' to {recipient}..."
        )
        csv_path = _write_export_file(run, "csv")
        try:
            await send_results_email(
                recipient, f"Telegram Bot Results: {run['query']}", run, csv_path
            )
            await status.edit_text(
                f"✅ Emailed results for '{run['query']}' (with CSV) to {recipient}."
            )
        except Exception as exc:
            await status.edit_text(f"❌ Email failed: {exc}")
        finally:
            csv_path.unlink(missing_ok=True)

    elif data.startswith("digest:"):
        _, run_id_str = data.split(":", 1)
        run = db.get_run_by_id(int(run_id_str))
        if not run:
            await query.answer("Run not found.", show_alert=True)
            return
        await query.answer("Building digest...")
        status = await query.message.reply_text(
            f"⏳ Building digest for '{run['query']}'..."
        )
        try:
            text = await _build_digest_text(run)
            await status.edit_text(
                f"✅ {text}",
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
        except Exception as exc:
            await status.edit_text(f"❌ Digest failed: {exc}")

    elif data.startswith("watch:"):
        _, run_id_str = data.split(":", 1)
        run = db.get_run_by_id(int(run_id_str))
        if not run:
            await query.answer("Run not found.", show_alert=True)
            return
        await query.answer("Starting watch...")
        status = await query.message.reply_text(
            f"⏳ Setting up page watch for {run['query']}..."
        )
        try:
            scraped = await scrape_url(run["query"])
            chat_id = query.message.chat_id
            watch_id = db.add_watch(
                chat_id, scraped["url"], scraped["hash"], scraped["text_preview"], 300
            )
            _register_watch_job(
                context.application, watch_id, chat_id, scraped["url"], 300
            )
            await status.edit_text(
                f"✅ Watching #{watch_id}: {scraped['url']} every 300s."
            )
        except Exception as exc:
            await status.edit_text(f"❌ Could not start watch: {exc}")

    elif data.startswith("rerun:"):
        await query.answer("Re-running...")
        _, run_id_str = data.split(":", 1)
        run = db.get_run_by_id(int(run_id_str))
        if not run:
            await query.message.reply_text("Run not found.")
            return
        await query.message.reply_text(f"Re-running {run['kind']}: {run['query']}...")
        try:
            if run["kind"] == "scrape":
                _, text, markup = await _run_scrape_flow(run["query"])
            else:
                _, text, markup = await _run_search_flow(run["query"])
            await query.message.reply_text(
                text,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
                reply_markup=markup,
            )
        except Exception as exc:
            await query.message.reply_text(f"Re-run failed: {exc}")

    elif data.startswith("stop_sched:"):
        sched_id = int(data.split(":", 1)[1])
        db.deactivate_schedule(sched_id)
        for job in context.job_queue.get_jobs_by_name(f"schedule_{sched_id}"):
            job.schedule_removal()
        await query.message.reply_text(f"Stopped schedule #{sched_id}.")

    elif data.startswith("stop_watch:"):
        watch_id = int(data.split(":", 1)[1])
        db.deactivate_watch(watch_id)
        for job in context.job_queue.get_jobs_by_name(f"watch_{watch_id}"):
            job.schedule_removal()
        await query.message.reply_text(f"Stopped watch #{watch_id}.")

    elif data.startswith("confirm:"):
        conf_id = data.split(":", 1)[1]
        pending = PENDING_CONFIRMATIONS.pop(conf_id, None)
        if not pending:
            await query.answer("Confirmation expired.", show_alert=True)
            await query.message.edit_text("Confirmation expired.")
            return
        action, target = pending["action"], pending["target"]
        await query.answer(f"Running {action}...")
        await query.message.edit_text(
            f"⏳ Running {action}{f': {target}' if target else ''}..."
        )
        try:
            if action == "help":
                await query.message.delete()
                await cmd_start(update, context)
            elif action == "restore":
                msg = await _perform_restore(context.application)
                await query.message.edit_text(msg)
            elif action == "clear":
                await query.message.delete()
                await cmd_clear(update, context)
            elif action == "history":
                await query.message.delete()
                await cmd_history(update, context)
            elif action == "status":
                await query.message.delete()
                await cmd_status(update, context)
            elif action == "cancel":
                await query.message.delete()
                await cmd_cancel(update, context)
            elif action == "linkgmail":
                sender = await test_gmail_connection()
                await query.message.edit_text(f"✅ Gmail connected successfully as {sender}.")
            elif action == "digest":
                run = db.get_last_run()
                if not run:
                    await query.message.edit_text("No results yet. Run /search or /scrape first.")
                else:
                    text = await _build_digest_text(run)
                    await query.message.edit_text(
                        text, parse_mode=ParseMode.HTML, disable_web_page_preview=True
                    )
            elif action == "export":
                run = db.get_last_run()
                if not run:
                    await query.message.edit_text("No results yet. Run /search or /scrape first.")
                else:
                    fmt = target or "csv"
                    path = _write_export_file(run, fmt)
                    try:
                        with path.open("rb") as f:
                            await query.message.reply_document(
                                document=f,
                                filename=f"results_{run['id']}.{fmt}",
                                caption=f"✅ Exported {fmt.upper()} for '{run['query']}'",
                            )
                        await query.message.delete()
                    finally:
                        path.unlink(missing_ok=True)
            elif action == "email":
                run = db.get_last_run()
                if not run or not target or "@" not in target:
                    await query.message.edit_text(
                        "Missing last run or valid email address. Use /email <address>."
                    )
                else:
                    csv_path = _write_export_file(run, "csv")
                    try:
                        await send_results_email(
                            target, f"Telegram Bot Results: {run['query']}", run, csv_path
                        )
                        await query.message.edit_text(
                            f"✅ Emailed results for '{run['query']}' (with CSV) to {target}."
                        )
                    finally:
                        csv_path.unlink(missing_ok=True)
            elif action == "scrape":
                _, text, markup = await _run_scrape_flow(target)
                await query.message.edit_text(
                    text,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                    reply_markup=markup,
                )
            elif action == "ask":
                answer, sources = await _answer_question(target)
                lines = [f"<b>Q:</b> {html.escape(target)}\n", html.escape(answer)]
                if sources:
                    lines.append("\n<b>Sources used:</b>")
                    for s in sources[:5]:
                        s_label = html.escape(f"#{s['run_id']} {s['title'][:60]}")
                        lines.append(
                            f"• <a href=\"{html.escape(s['url'])}\">{s_label}</a>"
                            if s.get("url")
                            else f"• {s_label}"
                        )
                await query.message.edit_text(
                    "\n".join(lines)[:3900],
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
            elif action == "login":
                safe_url = await open_login_browser(target)
                await query.message.edit_text(
                    f"✅ Browser session saved for {safe_url}. You can now run /scrape {safe_url}"
                )
            elif action == "watch":
                scraped = await scrape_url(target)
                chat_id = query.message.chat_id
                watch_id = db.add_watch(
                    chat_id, scraped["url"], scraped["hash"], scraped["text_preview"], 300
                )
                _register_watch_job(
                    context.application, watch_id, chat_id, scraped["url"], 300
                )
                await query.message.edit_text(
                    f"✅ Watching #{watch_id}: {scraped['url']} every 300s."
                )
            else:
                _, text, markup = await _run_search_flow(target)
                await query.message.edit_text(
                    text,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                    reply_markup=markup,
                )
        except Exception as exc:
            await query.message.edit_text(f"❌ Failed: {exc}")

    elif data.startswith("dismiss:"):
        conf_id = data.split(":", 1)[1]
        PENDING_CONFIRMATIONS.pop(conf_id, None)
        await query.message.edit_text("Cancelled.")

    elif data == "restore_chat":
        await query.answer("Restoring chat data...")
        msg = await _perform_restore(context.application)
        await query.message.edit_text(msg)

    elif data == "show_help":
        await query.answer()
        await query.message.delete()
        await cmd_start(update, context)


async def _error_handler(
    update: object, context: ContextTypes.DEFAULT_TYPE
) -> None:
    logger.exception("Unhandled exception while processing update", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "An unexpected error occurred. Details were logged to logs/bot.log."
            )
        except Exception:
            pass


async def _post_init(app: Application) -> None:
    db.init_db()
    try:
        await app.bot.set_my_commands(
            [
                BotCommand("start", "Show welcome & commands"),
                BotCommand("help", "List all commands"),
                BotCommand("list", "List all commands"),
                BotCommand("search", "Search News, Wikipedia & HN"),
                BotCommand("scrape", "Scrape a webpage URL"),
                BotCommand("login", "Save a site login session"),
                BotCommand("ask", "Ask questions about saved pages"),
                BotCommand("export", "Export last results (csv/xlsx)"),
                BotCommand("digest", "Summarize last results"),
                BotCommand("linkgmail", "Test Gmail connection"),
                BotCommand("email", "Email last results + CSV"),
                BotCommand("schedule", "Add recurring search"),
                BotCommand("watch", "Watch a page for changes"),
                BotCommand("history", "View & re-run past searches"),
                BotCommand("status", "Active tasks, schedules & watches"),
                BotCommand("cancel", "Stop running tasks"),
                BotCommand("clear", "Clear chat data (recoverable)"),
                BotCommand("restore", "Restore cleared chat data"),
            ]
        )
    except Exception as exc:
        logger.warning("Could not set bot commands menu: %s", exc)
    for sched in db.get_active_schedules():
        _register_schedule_job(
            app,
            sched["id"],
            sched["chat_id"],
            sched["keyword"],
            sched["interval_type"],
        )
    for watch in db.get_active_watches():
        _register_watch_job(
            app,
            watch["id"],
            watch["chat_id"],
            watch["url"],
            watch["interval_seconds"],
        )


async def cmd_login(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    if not context.args:
        await update.effective_message.reply_text("Usage: /login <url>")
        return
    url = context.args[0].strip()
    status_msg = await update.effective_message.reply_text(
        f"Opening a browser window on your laptop for {url}.\n"
        "Sign in manually, then close the window to save your session."
    )
    try:
        safe_url = await open_login_browser(url)
        db.log_audit("login_session", safe_url, "ok")
        await status_msg.edit_text(
            f"✅ Browser session saved for {safe_url}. You can now run /scrape {safe_url}"
        )
    except UnsafeURLError as exc:
        await status_msg.edit_text(f"Blocked URL: {exc}")
    except Exception as exc:
        await status_msg.edit_text(f"Could not open login window: {exc}")


async def cmd_ask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_authorized(update):
        return
    raw_query = " ".join(context.args).strip()
    if not raw_query:
        await update.effective_message.reply_text(
            "Usage:\n"
            "• /ask <question> — Search across all saved pages\n"
            "• /ask #2 <question> — Ask about a specific run from /history"
        )
        return

    run_id: int | None = None
    match = re.match(r"^#(\d+)\s+(.+)$", raw_query)
    if match:
        run_id = int(match.group(1))
        question = match.group(2).strip()
    else:
        question = raw_query

    status_msg = await update.effective_message.reply_text(
        f"Searching saved pages{f' (#{run_id})' if run_id else ''}..."
    )
    t0 = time.perf_counter()
    try:
        answer, sources = await _answer_question(question, run_id=run_id)
        db.log_audit("ask", f"{raw_query}", "ok", int((time.perf_counter() - t0) * 1000))
        lines = [
            f"<b>Q:</b> {html.escape(question)}\n",
            html.escape(answer),
        ]
        if sources:
            lines.append("\n<b>Sources used:</b>")
            for s in sources[:5]:
                label = html.escape(f"#{s['run_id']} {s['title'][:60]}")
                if s.get("url"):
                    lines.append(f"• <a href=\"{html.escape(s['url'])}\">{label}</a>")
                else:
                    lines.append(f"• {label}")
        await status_msg.edit_text(
            "\n".join(lines)[:3900],
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        db.log_audit("ask", f"{raw_query}: {exc}", "error", int((time.perf_counter() - t0) * 1000))
        await status_msg.edit_text(f"Ask failed: {exc}")


async def handle_unknown_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    if not await _is_authorized(update):
        return
    cmd = (update.effective_message.text or "").split()[0]
    markup = InlineKeyboardMarkup(
        [[InlineKeyboardButton("Show Commands", callback_data="show_help")]]
    )
    await update.effective_message.reply_text(
        f"Unknown command: <code>{html.escape(cmd)}</code>\n"
        "Send /help or tap below to see all available commands.",
        parse_mode=ParseMode.HTML,
        reply_markup=markup,
    )


def build_application() -> Application:
    """Build and configure the Telegram bot Application."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in .env")
    if not _is_public_mode() and not _allowed_user_ids():
        raise SystemExit(
            "Set ALLOWED_TELEGRAM_USER_ID (single ID, comma-separated IDs, or '*') in .env"
        )

    app = Application.builder().token(token).post_init(_post_init).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("list", cmd_help))
    app.add_handler(CommandHandler("search", cmd_search))
    app.add_handler(CommandHandler("scrape", cmd_scrape))
    app.add_handler(CommandHandler("login", cmd_login))
    app.add_handler(CommandHandler("ask", cmd_ask))
    app.add_handler(CommandHandler("export", cmd_export))
    app.add_handler(CommandHandler("linkgmail", cmd_linkgmail))
    app.add_handler(CommandHandler("email", cmd_email))
    app.add_handler(CommandHandler("digest", cmd_digest))
    app.add_handler(CommandHandler("schedule", cmd_schedule))
    app.add_handler(CommandHandler("watch", cmd_watch))
    app.add_handler(CommandHandler("history", cmd_history))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(CommandHandler("restore", cmd_restore))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_plain_message)
    )
    app.add_handler(MessageHandler(filters.COMMAND, handle_unknown_command))
    app.add_error_handler(_error_handler)
    return app


def main() -> None:
    db.init_db()
    app = build_application()
    logger.info("Bot starting with long polling...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
