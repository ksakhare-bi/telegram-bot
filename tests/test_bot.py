"""Automated unit and integration tests for the Telegram Data Collection Assistant."""

from __future__ import annotations

import os
import unittest
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

os.environ["START_BOT"] = "false"

import bot  # noqa: E402
import db  # noqa: E402
import scraper  # noqa: E402
import server  # noqa: E402


class _InMemoryCursor:
    def __init__(self, docs: list[dict[str, Any]], projection: dict[str, int] | None = None):
        self._docs = docs
        self._projection = projection

    def sort(self, key: str, direction: int) -> "_InMemoryCursor":
        self._docs = sorted(self._docs, key=lambda d: d.get(key, 0), reverse=(direction < 0))
        return self

    def limit(self, n: int) -> "_InMemoryCursor":
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        for d in self._docs:
            yield dict(d)


class _InMemoryCollection:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []

    def create_index(self, *args: Any, **kwargs: Any) -> None:
        pass

    def _match(self, doc: dict[str, Any], filt: dict[str, Any]) -> bool:
        return all(doc.get(k) == v for k, v in filt.items())

    def find_one_and_update(
        self, filt: dict[str, Any], update: dict[str, Any], upsert: bool = False, **kwargs: Any
    ) -> dict[str, Any]:
        for d in self.docs:
            if self._match(d, filt):
                for k, v in update.get("$inc", {}).items():
                    d[k] = d.get(k, 0) + v
                return d
        new_doc = dict(filt)
        for k, v in update.get("$inc", {}).items():
            new_doc[k] = v
        self.docs.append(new_doc)
        return new_doc

    def insert_one(self, doc: dict[str, Any]) -> None:
        self.docs.append(dict(doc))

    def find_one(
        self, filt: dict[str, Any], projection: dict[str, int] | None = None, sort: list[tuple[str, int]] | None = None
    ) -> dict[str, Any] | None:
        matches = [d for d in self.docs if self._match(d, filt)]
        if sort:
            key, direction = sort[0]
            matches.sort(key=lambda d: d.get(key, 0), reverse=(direction < 0))
        return dict(matches[0]) if matches else None

    def find(self, filt: dict[str, Any], projection: dict[str, int] | None = None) -> _InMemoryCursor:
        matches = [d for d in self.docs if self._match(d, filt)]
        return _InMemoryCursor(matches, projection)

    def update_one(self, filt: dict[str, Any], update: dict[str, Any]) -> Any:
        count = 0
        for d in self.docs:
            if self._match(d, filt):
                d.update(update.get("$set", {}))
                count = 1
                break
        return type("Res", (), {"modified_count": count})()

    def update_many(self, filt: dict[str, Any], update: dict[str, Any]) -> Any:
        count = 0
        for d in self.docs:
            if self._match(d, filt):
                d.update(update.get("$set", {}))
                count += 1
        return type("Res", (), {"modified_count": count})()


class _InMemoryMongoDB:
    def __init__(self) -> None:
        self.counters = _InMemoryCollection()
        self.runs = _InMemoryCollection()
        self.schedules = _InMemoryCollection()
        self.watches = _InMemoryCollection()
        self.audit_logs = _InMemoryCollection()


class BotEnterpriseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake_db = _InMemoryMongoDB()
        self.patcher = patch.object(db, "_get_db", return_value=self.fake_db)
        self.patcher.start()
        db.init_db()

    def tearDown(self) -> None:
        self.patcher.stop()

    def test_db_runs_and_audit_logs(self) -> None:
        rid = db.save_run(
            "search",
            "enterprise test",
            [
                {
                    "title": "Sample",
                    "source": "Wikipedia",
                    "url": "https://example.com",
                    "summary": "Test summary",
                    "published": "2026",
                }
            ],
        )
        run = db.get_run_by_id(rid)
        self.assertIsNotNone(run)
        self.assertEqual(run["query"], "enterprise test")

        db.log_audit("search", "enterprise test", "ok", 42)
        logs = db.get_recent_audit_logs(limit=5)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["action"], "search")

    def test_ssrf_blocks_private_targets(self) -> None:
        blocked = [
            "http://localhost:8080",
            "http://127.0.0.1/admin",
            "http://192.168.1.1",
            "http://10.0.0.1",
            "http://169.254.169.254/latest/meta-data/",
            "file:///etc/passwd",
        ]
        for url in blocked:
            with self.assertRaises(scraper.UnsafeURLError, msg=url):
                scraper.validate_public_url(url)

    def test_export_csv_and_excel(self) -> None:
        run = {
            "id": 999,
            "kind": "search",
            "query": "export test",
            "created_at": "2026-12-25T00:00:00+00:00",
            "results": [
                {
                    "title": "Item 1",
                    "source": "HN",
                    "url": "https://news.ycombinator.com",
                    "summary": "Summary",
                    "published": "",
                }
            ],
        }
        for fmt in ("csv", "xlsx"):
            p = bot._write_export_file(run, fmt)
            try:
                self.assertTrue(p.exists())
                self.assertGreater(p.stat().st_size, 0)
            finally:
                p.unlink(missing_ok=True)

    def test_html_truncation_never_breaks_tags(self) -> None:
        many_results = [
            {
                "title": f"Article {i} with a reasonably long title",
                "url": f"https://example.com/article/{i}/very/long/path/to/test/truncation",
                "source": "Google News",
                "summary": "A" * 100,
            }
            for i in range(40)
        ]
        text = bot._format_search_reply("test", "<b>Direct Answer:</b> OK", many_results, [])
        self.assertLessEqual(len(text), 4096)
        self.assertEqual(text.count("<a "), text.count("</a>"))

    def test_scrape_html_truncation_never_breaks_tags(self) -> None:
        long_url = "https://example.com/" + ("a" * 300)
        data = {
            "url": long_url,
            "title": "Long Page Title",
            "engine": "playwright",
            "text_preview": "Word " * 400,
            "links": [{"label": f"Link {i}", "url": f"{long_url}/{i}"} for i in range(6)],
        }
        summary = "Summary: " + ("S" * 800)
        text = bot._format_scrape_reply(data, summary)
        self.assertLessEqual(len(text), 4096)
        self.assertEqual(text.count("<a "), text.count("</a>"))

    def test_scrape_reply_omits_empty_sections(self) -> None:
        data = {
            "url": "https://example.com/empty",
            "title": "YC Work at a Startup",
            "text_preview": "",
            "links": [],
        }
        text = bot._format_scrape_reply(data, "<b>Summary:</b> Find startup jobs.")
        self.assertIn("Summary:", text)
        self.assertNotIn("Text preview:", text)
        self.assertNotIn("Top links:", text)

        empty_text = bot._format_scrape_reply(data, "")
        self.assertIn("No readable body text", empty_text)

        auth_data = {
            "requested_url": "https://www.workatastartup.com/companies",
            "url": "https://www.workatastartup.com/",
            "title": "YC Work at a Startup",
            "text_preview": "",
            "links": [],
            "auth_required": True,
        }
        auth_text = bot._format_scrape_reply(auth_data, "<b>Summary:</b> Find startup jobs.")
        self.assertIn("Login may be required", auth_text)
        self.assertIn("/login", auth_text)

    def test_clear_and_restore_chat_data(self) -> None:
        rid = db.save_run("search", "clear-restore-test", [{"title": "X"}])
        self.assertIsNotNone(db.get_run_by_id(rid))

        cleared = db.clear_chat_data()
        self.assertEqual(cleared["runs"], 1)
        self.assertIsNone(db.get_run_by_id(rid))

        restored = db.restore_chat_data()
        self.assertEqual(restored["runs"], 1)
        self.assertIsNotNone(db.get_run_by_id(rid))

    def test_intent_classification(self) -> None:
        cases = [
            ("now tell how can I restore the chat", "restore"),
            ("list all the tool", "help"),
            ("list", "help"),
            ("options", "help"),
            ("list all options or task availbale to to do the task", "help"),
            ("hey I was wondering if you could do something else entirely", "unknown"),
            ("clear chat data", "clear"),
            ("show my history", "history"),
            ("what is running status", "status"),
            ("export excel", "export"),
            ("give me a digest", "digest"),
            ("test gmail", "linkgmail"),
            ("send email to a@b.com", "email"),
            ("https://example.com", "scrape"),
            ("watch https://example.com", "watch"),
            ("what is capital of india", "search"),
        ]
        for msg, expected_action in cases:
            action, _, _ = bot._classify_intent(msg)
            self.assertEqual(action, expected_action, msg=f"Failed for: {msg}")

    def test_fastapi_serves_health_and_dashboard(self) -> None:
        with TestClient(server.app) as client:
            r_health = client.get("/api/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertEqual(r_health.json()["db"], "mongodb")

            r_home = client.get("/")
            self.assertEqual(r_home.status_code, 200)
            self.assertIn("Data Collection Assistant", r_home.text)

    def test_multi_page_chunk_retrieval_finds_older_run(self) -> None:
        id1 = db.save_run(
            "scrape",
            "https://alpha.example.com",
            [{"title": "Alpha Pricing", "url": "https://alpha.example.com", "source": "Web Scrape", "summary": "Alpha plans"}],
            raw_text="Alpha Enterprise Plan costs $99 per month and includes unlimited webhooks.",
        )
        db.save_run(
            "scrape",
            "https://beta.example.com",
            [{"title": "Beta Docs", "url": "https://beta.example.com", "source": "Web Scrape", "summary": "Beta docs"}],
            raw_text="Beta is a note-taking workspace for students with markdown support.",
        )
        db.save_run(
            "scrape",
            "https://gamma.example.com",
            [{"title": "Gamma News", "url": "https://gamma.example.com", "source": "Web Scrape", "summary": "Gamma news"}],
            raw_text="Gamma launched a mobile weather widget for Android.",
        )
        runs = db.get_all_runs_for_qa()
        chunks = bot._retrieve_relevant_chunks("How much does Alpha Enterprise Plan cost?", runs)
        self.assertGreaterEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["run_id"], id1)
        self.assertIn("$99", chunks[0]["text"])


if __name__ == "__main__":
    unittest.main()
