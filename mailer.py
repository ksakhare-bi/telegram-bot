"""Gmail SMTP helper using Python's built-in smtplib and a Gmail App Password."""

from __future__ import annotations

import asyncio
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any


def _get_gmail_creds() -> tuple[str, str]:
    address = os.getenv("GMAIL_ADDRESS", "").strip()
    password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not address or not password:
        raise ValueError(
            "Gmail credentials are missing. Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env."
        )
    return address, password


def _send_smtp_message(msg: EmailMessage, address: str, password: str) -> None:
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
        smtp.login(address, password)
        smtp.send_message(msg)


async def test_gmail_connection() -> str:
    """Verify Gmail SMTP login and return the configured sender address."""
    address, password = _get_gmail_creds()

    def _verify() -> None:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
            smtp.login(address, password)

    await asyncio.to_thread(_verify)
    return address


async def send_results_email(
    recipient: str,
    subject: str,
    run: dict[str, Any],
    attachment_path: Path | None = None,
) -> str:
    """Send formatted collection results (and optional attachment) via Gmail."""
    address, password = _get_gmail_creds()

    lines = [
        f"Query: {run['query']} ({run['kind']})",
        f"Collected at: {run['created_at']}",
        f"Total items: {len(run['results'])}",
        "",
    ]
    for idx, item in enumerate(run["results"], start=1):
        lines.append(f"{idx}. {item.get('title', 'Untitled')} [{item.get('source', '')}]")
        if item.get("url"):
            lines.append(f"   URL: {item['url']}")
        if item.get("summary"):
            lines.append(f"   {item['summary']}")
        lines.append("")

    msg = EmailMessage()
    msg["From"] = address
    msg["To"] = recipient.strip()
    msg["Subject"] = subject
    msg.set_content("\n".join(lines))

    if attachment_path and attachment_path.exists():
        data = attachment_path.read_bytes()
        maintype = "text" if attachment_path.suffix == ".csv" else "application"
        subtype = (
            "csv"
            if attachment_path.suffix == ".csv"
            else "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        msg.add_attachment(
            data,
            maintype=maintype,
            subtype=subtype,
            filename=attachment_path.name,
        )

    await asyncio.to_thread(_send_smtp_message, msg, address, password)
    return address
