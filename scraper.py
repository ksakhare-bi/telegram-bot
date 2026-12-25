"""SSRF-safe public webpage scraper with Playwright JS-rendering fallback."""

from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import socket
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "TelegramDataCollectorBot/1.0 (https://example.org/bot; bot@example.org)"
MAX_REDIRECTS = 5
MAX_BYTES = 2_000_000  # 2 MB cap to avoid huge downloads
MIN_STATIC_TEXT_LEN = 80
PROFILE_DIR = Path(os.getenv("PLAYWRIGHT_PROFILE_DIR", ".browser_profile"))
AUTH_PATH_RE = re.compile(r"/(login|signin|sign-in|log-in|auth|sso|account)(/|$|\?)", re.IGNORECASE)


class UnsafeURLError(ValueError):
    """Raised when a URL points to localhost, a private network, or an invalid scheme."""


def validate_public_url(url: str) -> str:
    """Validate that a URL uses http/https and resolves only to public IP addresses."""
    raw = url.strip()
    if raw and "://" not in raw and not raw.startswith("file:"):
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeURLError("Only http:// and https:// URLs are allowed.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise UnsafeURLError("URL is missing a hostname.")
    if host in {"localhost", "ip6-localhost"} or host.endswith((".local", ".internal")):
        raise UnsafeURLError("Local and internal hostnames are blocked.")

    try:
        addr_infos = socket.getaddrinfo(
            host, parsed.port or (443 if parsed.scheme == "https" else 80)
        )
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Could not resolve hostname '{host}': {exc}") from exc

    if not addr_infos:
        raise UnsafeURLError(f"No IP addresses found for '{host}'.")

    for info in addr_infos:
        ip_str = info[4][0].split("%")[0]
        ip_obj = ipaddress.ip_address(ip_str)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise UnsafeURLError(
                f"Blocked non-public IP address ({ip_obj}) for '{host}'."
            )

    return parsed.geturl()


async def _fetch_public_html(url: str) -> tuple[str, str]:
    """Fetch a public URL via httpx while validating every redirect hop."""
    current_url = validate_public_url(url)
    headers = {"User-Agent": USER_AGENT}

    async with httpx.AsyncClient(
        timeout=15.0, follow_redirects=False, headers=headers
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            resp = await client.get(current_url)
            if resp.is_redirect and "location" in resp.headers:
                next_url = urljoin(current_url, resp.headers["location"])
                current_url = validate_public_url(next_url)
                continue
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "").lower()
            if (
                "text/html" not in content_type
                and "application/xhtml" not in content_type
                and "text/plain" not in content_type
            ):
                raise ValueError(
                    f"Unsupported content type: {content_type or 'unknown'}"
                )
            raw_bytes = resp.content[:MAX_BYTES]
            encoding = resp.encoding or "utf-8"
            return current_url, raw_bytes.decode(encoding, errors="replace")

    raise ValueError("Too many redirects.")


async def _fetch_playwright_html(url: str) -> tuple[str, str, str]:
    """Render a JS-heavy public URL using headless Chromium (with saved login profile if present)."""
    from playwright.async_api import async_playwright

    safe_url = validate_public_url(url)
    async with async_playwright() as p:
        use_profile = PROFILE_DIR.exists()
        browser = None
        if use_profile:
            context = await p.chromium.launch_persistent_context(
                str(PROFILE_DIR), headless=True
            )
        else:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context()
        try:
            page = context.pages[0] if (use_profile and context.pages) else await context.new_page()

            async def _guard_route(route: Any) -> None:
                req = route.request
                if req.resource_type == "document" and req.url.startswith(("http://", "https://")):
                    try:
                        validate_public_url(req.url)
                    except UnsafeURLError:
                        await route.abort()
                        return
                await route.continue_()

            await page.route("**/*", _guard_route)
            try:
                await page.goto(safe_url, wait_until="domcontentloaded", timeout=25000)
                await page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            await page.wait_for_timeout(2000)

            final_url = validate_public_url(page.url)
            content = await page.content()
            try:
                rendered_text = await page.inner_text("body")
            except Exception:
                rendered_text = ""
            return final_url, content, rendered_text
        finally:
            await context.close()
            if browser is not None:
                await browser.close()


async def open_login_browser(url: str) -> str:
    """Open a visible Chromium window with the persistent profile so the user can log in manually."""
    from playwright.async_api import async_playwright

    safe_url = validate_public_url(url)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            str(PROFILE_DIR), headless=False
        )
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(safe_url, wait_until="domcontentloaded", timeout=30000)
            # Wait until the user closes the browser window (up to 5 minutes)
            await page.wait_for_event("close", timeout=300000)
        except Exception:
            pass
        finally:
            try:
                await context.close()
            except Exception:
                pass
    return safe_url


_ICON_LABEL_RE = re.compile(r"^[a-z]+(_[a-z]+)+$")


def _is_junk_label(label: str) -> bool:
    clean = label.strip().lower()
    if not clean or len(clean) < 2:
        return True
    if _ICON_LABEL_RE.match(clean):
        return True
    return clean in {"skip to main content", "close", "menu", "search", "share"}


def _parse_html(
    final_url: str,
    html_text: str,
    max_links: int,
    engine: str,
    rendered_text: str = "",
) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")

    title = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())

    meta_description = ""
    meta_tag = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    if meta_tag and meta_tag.get("content"):
        meta_description = " ".join(str(meta_tag["content"]).split())

    for tag in soup(
        [
            "script",
            "style",
            "noscript",
            "svg",
            "nav",
            "footer",
        ]
    ):
        tag.decompose()

    for icon in soup.select(
        '[aria-hidden="true"], .material-icons, .material-symbols-outlined, .google-symbols'
    ):
        icon.decompose()

    main_root = (
        soup.find("main")
        or soup.find("article")
        or soup.find(attrs={"role": "main"})
        or soup.body
        or soup
    )

    blocks: list[str] = []
    seen_blocks: set[str] = set()
    for el in main_root.find_all(["h1", "h2", "h3", "p", "li"]):
        txt = " ".join(el.get_text(" ", strip=True).split())
        if len(txt) < 20 or txt in seen_blocks or _is_junk_label(txt):
            continue
        seen_blocks.add(txt)
        blocks.append(txt)

    if sum(len(b) for b in blocks) < 200:
        # Fallback for JS directories/cards that use <div>/<span> instead of <p>/<li>
        fallback_root = soup.body or soup
        for raw_line in fallback_root.get_text("\n", strip=True).splitlines():
            txt = " ".join(raw_line.split())
            if len(txt) < 3 or txt in seen_blocks or _is_junk_label(txt):
                continue
            seen_blocks.add(txt)
            blocks.append(txt)

    if blocks:
        clean_text = "\n\n".join(blocks)
        preview = "\n\n".join(blocks[:10])[:1200]
    elif rendered_text.strip():
        clean_text = rendered_text.strip()
        preview = clean_text[:1200]
    else:
        clean_text = " ".join(main_root.get_text(" ", strip=True).split())
        if len(clean_text) < 40 and soup.body:
            clean_text = " ".join(soup.body.get_text(" ", strip=True).split())
        preview = clean_text[:1000]

    if len(clean_text.strip()) < 200 and len(rendered_text.strip()) > len(clean_text.strip()):
        clean_text = rendered_text.strip()
        preview = clean_text[:1200]

    links: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    for container in (main_root, soup):
        for a_tag in container.find_all("a", href=True):
            href = urljoin(final_url, a_tag["href"].strip())
            parsed = urlparse(href)
            if parsed.scheme not in {"http", "https"} or href in seen_urls:
                continue
            label = " ".join(a_tag.get_text(" ", strip=True).split())
            if _is_junk_label(label):
                continue
            seen_urls.add(href)
            links.append({"label": label[:80], "url": href})
            if len(links) >= max_links:
                break
        if len(links) >= max_links:
            break

    text_hash = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
    return {
        "url": final_url,
        "title": title or final_url,
        "meta_description": meta_description,
        "text": clean_text,
        "text_preview": preview,
        "links": links,
        "hash": text_hash,
        "engine": engine,
    }


def _detect_auth_required(
    requested_url: str,
    final_url: str,
    clean_text: str,
    soup: BeautifulSoup,
    session_used: bool = False,
) -> bool:
    req_path = urlparse(requested_url).path.rstrip("/")
    fin_path = urlparse(final_url).path.rstrip("/")
    if AUTH_PATH_RE.search(fin_path):
        return True
    if req_path and req_path != fin_path and fin_path == "":
        return True
    if soup.find("input", attrs={"type": "password"}) and len(clean_text.strip()) < 300:
        return True
    if not session_used and len(clean_text.strip()) < 40:
        return True
    return False


async def scrape_url(
    url: str, max_links: int = 15, force_js: bool = False
) -> dict[str, Any]:
    """Download and parse a public webpage, falling back to Playwright for JS-heavy pages."""
    safe_url = validate_public_url(url)

    # If a saved login profile exists, prefer Playwright so authenticated cookies apply.
    session_used = PROFILE_DIR.exists()
    prefer_playwright = force_js or session_used

    if not prefer_playwright:
        try:
            final_url, html_text = await _fetch_public_html(safe_url)
            parsed = _parse_html(final_url, html_text, max_links, engine="httpx")
            if len(parsed["text"]) >= MIN_STATIC_TEXT_LEN:
                parsed["requested_url"] = safe_url
                parsed["session_used"] = False
                parsed["auth_required"] = _detect_auth_required(
                    safe_url, final_url, parsed["text"], BeautifulSoup(html_text, "html.parser"), False
                )
                return parsed
        except UnsafeURLError:
            raise
        except Exception:
            pass

    final_url, html_text, rendered_text = await _fetch_playwright_html(safe_url)
    parsed = _parse_html(
        final_url, html_text, max_links, engine="playwright", rendered_text=rendered_text
    )
    parsed["requested_url"] = safe_url
    parsed["session_used"] = session_used
    parsed["auth_required"] = _detect_auth_required(
        safe_url, final_url, parsed["text"], BeautifulSoup(html_text, "html.parser"), session_used
    )
    if not parsed["text"] and not parsed["title"]:
        raise ValueError("The page returned no readable text.")
    return parsed
