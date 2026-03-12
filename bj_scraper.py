"""
Biblioteka Jagiellońska — Weekly News Scraper
Designed to run in GitHub Actions (or locally).
Config via environment variables / GitHub Secrets.
"""

import json
import logging
import os
import smtplib
import sys
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from ddgs import DDGS

# ── Configuration (from environment variables) ────────────────────────────────

SEARCH_QUERIES = [
    # Biblioteka Jagiellońska — all declension cases
    "Biblioteka Jagiellońska",
    "Biblioteki Jagiellońskiej",
    "Bibliotece Jagiellońskiej",
    "Bibliotekę Jagiellońską",
    "Biblioteką Jagiellońską",
    # Jagiellonka — all declension cases
    "Jagiellonka biblioteka",
    "Jagiellonki biblioteka",
    "Jagiellonce biblioteka",
    "Jagiellonkę biblioteka",
    "Jagiellonką biblioteka",
]

LOOKBACK_DAYS   = 7
MAX_RESULTS     = 15

# Email — set these as GitHub Secrets
SMTP_HOST       = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT       = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER       = os.environ.get("SMTP_USER")        # sending address
SMTP_PASSWORD   = os.environ.get("SMTP_PASSWORD")    # app password
EMAIL_TO        = os.environ.get("EMAIL_TO")         # semicolon-separated list
EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "BJ News Digest")

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)s  %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def parse_date(date_str: str | None) -> datetime | None:
    if not date_str:
        return None
    for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"]:
        try:
            return datetime.strptime(date_str[:19], fmt)
        except ValueError:
            continue
    return None


def deduplicate(results: list[dict]) -> list[dict]:
    seen, unique = set(), []
    for r in results:
        url = r.get("url", "")
        if url not in seen:
            seen.add(url)
            unique.append(r)
    return unique


# ── Scraping ──────────────────────────────────────────────────────────────────

def fetch_news() -> list[dict]:
    cutoff = datetime.now() - timedelta(days=LOOKBACK_DAYS)
    raw_all = []

    with DDGS() as ddgs:
        for query in SEARCH_QUERIES:
            log.info("Searching: %s", query)
            try:
                results = list(ddgs.news(query, max_results=MAX_RESULTS, region="pl-pl", safesearch="off"))
                log.info("  -> %d raw results", len(results))
                raw_all.extend(results)
            except Exception as exc:
                log.warning("Query failed (%s): %s", query, exc)

    raw_all = deduplicate(raw_all)

    recent = []
    for item in raw_all:
        pub_date = parse_date(item.get("date"))
        if pub_date is None or pub_date >= cutoff:
            recent.append({
                "title":   item.get("title", "").strip(),
                "url":     item.get("url", "").strip(),
                "source":  item.get("source", "").strip(),
                "date":    item.get("date", "unknown"),
                "summary": item.get("body", "").strip(),
            })

    recent.sort(key=lambda x: x["date"] if x["date"] != "unknown" else "", reverse=True)
    log.info("Found %d recent articles", len(recent))
    return recent


# ── Email ─────────────────────────────────────────────────────────────────────

def build_email_body(results: list[dict]) -> tuple[str, str]:
    """Returns (plain_text, html) tuple. Always sends — empty or not."""

    if not results:
        plain = "Nie znaleziono wiadomości o Bibliotece Jagiellońskiej z ubiegłego tygodnia."
        html  = """<html><body style="font-family:Arial,sans-serif;max-width:700px;margin:auto;padding:24px;">
            <h2 style="color:#333;">Biblioteka Jagiellońska — przegląd prasy</h2>
            <p style="color:#555;">Nie znaleziono wiadomości o Bibliotece Jagiellońskiej z ubiegłego tygodnia.</p>
            <p style="color:#aaa;font-size:11px;margin-top:32px;">Wiadomość wygenerowana automatycznie (GitHub Actions)</p>
        </body></html>"""
        return plain, html

    # There are results
    lines = ["Znaleziono następujące wiadomości o Bibliotece Jagiellońskiej z ubiegłego tygodnia:", ""]
    for a in results:
        lines += [a["title"], a["url"], ""]
    plain = "\n".join(lines)

    articles_html = ""
    for a in results:
        articles_html += f"""
        <div style="margin-bottom:20px;border-bottom:1px solid #e0e0e0;padding-bottom:16px;">
            <a href="{a['url']}" style="font-size:16px;font-weight:bold;color:#1a0dab;text-decoration:none;">{a['title']}</a>
            <div style="color:#666;font-size:12px;margin:4px 0;">{a['source']} &nbsp;·&nbsp; {a['date']}</div>
            <div style="font-size:14px;color:#333;margin-top:6px;">{a['summary']}</div>
        </div>"""

    html = f"""<html><body style="font-family:Arial,sans-serif;max-width:700px;margin:auto;padding:24px;">
        <h2 style="color:#333;">Biblioteka Jagiellońska — przegląd prasy</h2>
        <p style="color:#555;">Znaleziono następujące wiadomości o Bibliotece Jagiellońskiej z ubiegłego tygodnia:</p>
        <hr style="border:none;border-top:2px solid #eee;margin:16px 0;">
        {articles_html}
        <p style="color:#aaa;font-size:11px;margin-top:32px;">Wiadomość wygenerowana automatycznie (GitHub Actions)</p>
    </body></html>"""

    return plain, html


def send_email(results: list[dict]) -> None:
    if not all([SMTP_USER, SMTP_PASSWORD, EMAIL_TO]):
        log.error("Email config missing — set SMTP_USER, SMTP_PASSWORD, EMAIL_TO secrets.")
        sys.exit(1)

    recipients = [addr.strip() for addr in EMAIL_TO.split(";") if addr.strip()]
    plain, html = build_email_body(results)

    if results:
        subject = f"[BJ News] Znaleziono {len(results)} wiadomości — {datetime.now().strftime('%Y-%m-%d')}"
    else:
        subject = f"[BJ News] Brak wiadomości — {datetime.now().strftime('%Y-%m-%d')}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"{EMAIL_FROM_NAME} <{SMTP_USER}>"
    msg["To"]      = ", ".join(recipients)
    msg.attach(MIMEText(plain, "plain", "utf-8"))
    msg.attach(MIMEText(html,  "html",  "utf-8"))

    log.info("Sending email to: %s", recipients)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.sendmail(SMTP_USER, recipients, msg.as_string())
    log.info("Email sent successfully.")


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    log.info("── BJ scraper starting ──")
    results = fetch_news()
    send_email(results)
    log.info("── Done ──")


if __name__ == "__main__":
    main()
