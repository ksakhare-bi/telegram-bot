# Telegram data collection assistant: architecture and delivery plan

Dec 25, 2026 · @Krushna

## Goal

Build one simple Python bot that runs on your laptop and demo it by 6:30 pm today. It covers every feature, using free sources that need no API key.

## Features

| Command | What it does | Simple way to build it |
| --- | --- | --- |
| `/start`, `/help` | Welcome and examples | Allow only your Telegram ID |
| `/search <keyword>` | Collects top results | Google News RSS, Wikipedia and Hacker News |
| `/scrape <url>` | Gets title, text and links | Plain page download and parsing |
| `/export` | Sends a CSV or Excel file | Last result from the database |
| `/status`, `/cancel` | Shows or stops running work | List of active tasks |
| `/linkgmail`, `/email <address>` | Tests the Gmail link, sends results | Gmail app password |
| `/schedule` | Repeats a search daily or weekly | Built-in bot timer |
| `/watch <url>` | Alerts when a page changes | Compare the page text on a timer |
| Plain message | Works without a command | Simple rules, then a Confirm button |
| `/digest` | Short summary of new items | Headlines and links; AI summary if you have a key |
| Result buttons (new) | Export, Email or Watch in one tap | Buttons under each result |
| `/history` (new) | Shows past searches and runs one again | Read from the database |

## How it works

*Diagram: One Python program handles every request (command flow from Telegram to delivery)*

+ You, in Telegram · commands and buttons
+ Python bot (highlighted) · commands and timers
+ SQLite · results, history, watches
+ Collect and clean · feeds, APIs, web pages
+ Telegram reply · with action buttons
+ File · CSV or Excel
+ Gmail · results by email
+ You, in Telegram ↔ Python bot
+ Python bot ↔ SQLite
+ Python bot → Collect and clean
+ Collect and clean → Telegram reply, File, Gmail

One program does everything, so there is no server, queue or webhook to set up.

## Tools and files

- **Bot:** Python with python-telegram-bot, including its job timer.
- **Data:** SQLite, a single file.
- **Collecting:** httpx, BeautifulSoup and feedparser.
- **Email:** Python’s built-in mail library with a [Gmail app password](https://support.google.com/accounts/answer/185833?hl=en), which needs 2-Step Verification.
- **Files:** `bot.py`, `sources.py`, `scraper.py`, `mailer.py`, `db.py`, plus `.env` for secrets.

## Timeline for today

| Time | Task | Check before moving on |
| --- | --- | --- |
| 12:00 to 12:30 | Bot token, Python setup, app password | Token and password are in `.env` |
| 12:30 to 1:15 | Bot basics and database | `/start` replies only to you |
| 1:15 to 2:45 | `/search`, `/scrape`, `/export` | A real search returns a file |
| 2:45 to 3:30 | Gmail | The result reaches your inbox |
| 3:30 to 4:15 | `/schedule`, `/watch` | A 1-minute test fires |
| 4:15 to 4:45 | Plain messages, `/digest` | A sentence asks to Confirm |
| 4:45 to 5:15 | Buttons, `/history`, `/status`, `/cancel` | Each button works |
| 5:15 to 6:00 | Testing, fixes, README | Every command run once |
| 6:00 to 6:30 | Demo recording and submission | Submitted |

If you fall behind, drop the AI summary first, then Excel (keep CSV), then weekly schedules (keep daily).

## Must not skip

- Only your Telegram ID can use the bot.
- Never type passwords in the chat or upload `.env`.
- Block `localhost` and private network addresses in `/scrape` and `/watch`.
- Reply with a clear error when a site fails or returns nothing.
- Scrape public pages only, and follow each site’s terms.

## Later

After the demo: cloud hosting, per-user Google sign-in, a job queue and a browser for JavaScript-heavy sites.
