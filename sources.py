"""Free, no-API-key data collectors: Google News RSS, Wikipedia, and Hacker News."""

from __future__ import annotations

import asyncio
import html
import re
from typing import Any
from urllib.parse import quote, quote_plus

import feedparser
import httpx

USER_AGENT = "TelegramDataCollectorBot/1.0 (https://example.org/bot; bot@example.org)"
TAG_RE = re.compile(r"<[^>]+>")
RETRY_STATUSES = {429, 502, 503, 504}


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any] | None = None,
    retries: int = 2,
) -> httpx.Response:
    """Perform an HTTP GET with exponential backoff on transient failures."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = await client.get(url, params=params)
            if resp.status_code in RETRY_STATUSES and attempt < retries:
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            resp.raise_for_status()
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < retries:
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            raise
    assert last_exc is not None
    raise last_exc


def _clean_html(raw: str) -> str:
    text = TAG_RE.sub("", raw or "")
    return html.unescape(text).strip()


async def search_google_news(
    client: httpx.AsyncClient, keyword: str, limit: int = 4
) -> list[dict[str, Any]]:
    """Fetch top Google News RSS results for a keyword."""
    url = f"https://news.google.com/rss/search?q={quote_plus(keyword)}&hl=en-US&gl=US&ceid=US:en"
    resp = await _get_with_retry(client, url)

    feed = feedparser.parse(resp.text)
    results: list[dict[str, Any]] = []
    for entry in feed.entries[:limit]:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue
        source_info = entry.get("source")
        publisher = source_info.get("title", "") if isinstance(source_info, dict) else ""
        summary = _clean_html(entry.get("summary") or "")
        if publisher and publisher not in summary:
            summary = f"{publisher} — {summary}" if summary else publisher
        results.append(
            {
                "title": title,
                "url": link,
                "source": "Google News",
                "summary": summary[:240],
                "published": entry.get("published", ""),
            }
        )
    return results


async def search_wikipedia(
    client: httpx.AsyncClient, keyword: str, limit: int = 4
) -> list[dict[str, Any]]:
    """Fetch top Wikipedia search results for a keyword."""
    url = "https://en.wikipedia.org/w/api.php"
    params = {
        "action": "query",
        "list": "search",
        "srsearch": keyword,
        "format": "json",
        "srlimit": limit,
    }
    resp = await _get_with_retry(client, url, params=params)
    data = resp.json()

    results: list[dict[str, Any]] = []
    for item in data.get("query", {}).get("search", [])[:limit]:
        title = (item.get("title") or "").strip()
        if not title:
            continue
        page_url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
        results.append(
            {
                "title": title,
                "url": page_url,
                "source": "Wikipedia",
                "summary": _clean_html(item.get("snippet", ""))[:240],
                "published": item.get("timestamp", ""),
            }
        )
    return results


async def search_hacker_news(
    client: httpx.AsyncClient, keyword: str, limit: int = 4
) -> list[dict[str, Any]]:
    """Fetch top Hacker News stories via Algolia's free search API."""
    url = "https://hn.algolia.com/api/v1/search"
    params = {"query": keyword, "tags": "story", "hitsPerPage": limit}
    resp = await _get_with_retry(client, url, params=params)
    data = resp.json()

    results: list[dict[str, Any]] = []
    for hit in data.get("hits", [])[:limit]:
        title = (hit.get("title") or hit.get("story_title") or "").strip()
        if not title:
            continue
        object_id = hit.get("objectID", "")
        link = (hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}").strip()
        points = hit.get("points") or 0
        comments = hit.get("num_comments") or 0
        results.append(
            {
                "title": title,
                "url": link,
                "source": "Hacker News",
                "summary": f"{points} points | {comments} comments",
                "published": hit.get("created_at", ""),
            }
        )
    return results


async def collect_all_sources(
    keyword: str, per_source: int = 4
) -> tuple[list[dict[str, Any]], list[str]]:
    """Query Google News, Wikipedia, and Hacker News concurrently."""
    headers = {"User-Agent": USER_AGENT}
    async with httpx.AsyncClient(
        timeout=15.0, follow_redirects=True, headers=headers
    ) as client:
        tasks = [
            search_google_news(client, keyword, per_source),
            search_wikipedia(client, keyword, per_source),
            search_hacker_news(client, keyword, per_source),
        ]
        source_names = ["Google News", "Wikipedia", "Hacker News"]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

    results: list[dict[str, Any]] = []
    warnings: list[str] = []
    for name, outcome in zip(source_names, outcomes):
        if isinstance(outcome, Exception):
            warnings.append(f"{name}: {outcome}")
        else:
            results.extend(outcome)
    return results, warnings
