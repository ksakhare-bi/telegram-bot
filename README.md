# Telegram Data Collection Assistant

A single-process Python Telegram bot that collects news/web data, scrapes public pages, exports CSV/Excel files, sends Gmail digests, and runs scheduled searches and page-change watches.

## Setup

1. Create and activate the virtual environment (already created if you used the setup script):
   ```powershell
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in your credentials:
   - `TELEGRAM_BOT_TOKEN`: From `@BotFather` in Telegram
   - `ALLOWED_TELEGRAM_USER_ID`: Your numeric Telegram user ID (from `@userinfobot`)
   - `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD`: Your Gmail address and a 16-character [Gmail App Password](https://support.google.com/accounts/answer/185833?hl=en) (requires 2-Step Verification)
3. Run the bot:
   ```powershell
   .\.venv\Scripts\python.exe bot.py
   ```

## Commands

- `/start`, `/help` — Show welcome message and commands
- `/search <keyword>` — Collect top results from Google News RSS, Wikipedia, and Hacker News
- `/scrape <url>` — Extract title, readable text, and links from a public webpage
- `/export [csv|xlsx]` — Export the most recent result as CSV or Excel
- `/digest` — Generate a short summary of the last result
- `/linkgmail` — Test your Gmail SMTP connection
- `/email <address>` — Email the last result with a CSV attachment
- `/schedule <daily|weekly|test> <keyword>` — Run a recurring search (`test` runs every 60s)
- `/watch <url> [seconds]` — Alert when a public webpage changes
- `/history` — View past searches/scrapes and re-run them in one tap
- `/status` — View active tasks, schedules, and watches (with Stop buttons)
- `/cancel` — Cancel running tasks
- **Plain message** — Send any keyword or URL to get a one-tap **Confirm** button
