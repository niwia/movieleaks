#!/usr/bin/env python3
"""
Reddit Weekly TV Mentions Scraper (JSON-backed for GitHub Actions)
Fetches weekly recap comments from u/zrhodes3 via Reddit OAuth API
and updates data/redditweekly.json.
"""

import datetime
import json
import logging
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "redditweekly.json"
DEFAULT_USER_AGENT = "RedditWeekly-Stremio-Addon/1.1"
KEEP_WEEKS = 5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("redditweekly")


def load_data():
    if not DATA_FILE.exists():
        return {"weeks": [], "shows_by_week": {}}
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {
        "weeks": data.get("weeks", []),
        "shows_by_week": data.get("shows_by_week", {}),
    }


def save_data(weeks, shows_by_week):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "weeks": weeks,
        "shows_by_week": shows_by_week,
    }
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def parse_week_date(week_title):
    match = re.search(r"Week of ([a-zA-Z]+) (\d+), (\d+)", week_title)
    if not match:
        return datetime.datetime.min
    try:
        return datetime.datetime.strptime(
            f"{match.group(1)} {match.group(2)} {match.group(3)}", "%B %d %Y"
        )
    except ValueError:
        return datetime.datetime.min


def get_adjusted_week_title(link_title):
    match = re.search(r"Week of ([a-zA-Z]+) (\d+), (\d+)", link_title)
    if not match:
        return None
    try:
        dt = datetime.datetime.strptime(
            f"{match.group(1)} {match.group(2)} {match.group(3)}", "%B %d %Y"
        )
        prev_dt = dt - datetime.timedelta(days=7)
        return f"Week of {prev_dt.strftime('%B')} {prev_dt.day}, {prev_dt.strftime('%Y')}"
    except ValueError:
        return None


def get_oauth_token(client_id, client_secret, user_agent):
    password_mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    password_mgr.add_password(
        None, "https://www.reddit.com/api/v1/access_token", client_id, client_secret
    )
    handler = urllib.request.HTTPBasicAuthHandler(password_mgr)
    opener = urllib.request.build_opener(handler)

    data = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode("utf-8")
    req = urllib.request.Request(
        "https://www.reddit.com/api/v1/access_token",
        data=data,
        headers={"User-Agent": user_agent},
    )
    with opener.open(req, timeout=20) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    return res["access_token"]


def parse_markdown_table(body_text):
    shows = []
    rank = 1
    for line in body_text.split("\n"):
        if "imdb.com/title/tt" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 4:
            continue

        show_col = parts[1]
        network = parts[2]
        mentions_str = parts[3]

        show_match = re.search(r"\[\*\*?(.*?)\*\*?\]", show_col)
        show_title = show_match.group(1) if show_match else "Unknown Show"

        imdb_match = re.search(r"tt\d+", show_col)
        imdb_id = imdb_match.group(0) if imdb_match else ""

        try:
            mentions = int(mentions_str)
        except ValueError:
            mentions = 0

        if imdb_id:
            shows.append(
                {
                    "show_title": show_title,
                    "imdb_id": imdb_id,
                    "network": network,
                    "mentions": mentions,
                    "rank": rank,
                }
            )
            rank += 1
    return shows


def run_scrape():
    client_id = os.environ.get("REDDIT_CLIENT_ID")
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET") or os.environ.get("REDDIT_SECRET")
    user_agent = os.environ.get("REDDIT_USER_AGENT") or DEFAULT_USER_AGENT

    if not client_id or not client_secret:
        raise RuntimeError("Missing REDDIT_CLIENT_ID or REDDIT_CLIENT_SECRET environment variables.")

    log.info("Obtaining Reddit OAuth token...")
    token = get_oauth_token(client_id, client_secret, user_agent)

    req = urllib.request.Request(
        "https://oauth.reddit.com/user/zrhodes3/comments.json?limit=25",
        headers={
            "User-Agent": user_agent,
            "Authorization": f"Bearer {token}",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    children = res.get("data", {}).get("children", [])
    existing = load_data()
    shows_by_week = dict(existing["shows_by_week"])
    changed = False

    found_count = 0
    for c in children:
        data = c.get("data", {})
        body = data.get("body", "")
        link_title = data.get("link_title", "")

        if "Shows from last week" not in body or "imdb.com/title/tt" not in body:
            continue

        week_title = get_adjusted_week_title(link_title)
        if not week_title:
            continue

        shows = parse_markdown_table(body)
        if not shows:
            continue

        found_count += 1
        if shows_by_week.get(week_title) != shows:
            shows_by_week[week_title] = shows
            changed = True
            log.info("Updated '%s' (%d shows)", week_title, len(shows))

    log.info("Parsed %d recap comments.", found_count)

    sorted_weeks = sorted(shows_by_week.keys(), key=parse_week_date, reverse=True)
    kept_weeks = sorted_weeks[:KEEP_WEEKS]
    kept_shows = {w: shows_by_week[w] for w in kept_weeks}

    if not changed and kept_weeks == existing["weeks"]:
        log.info("No changes to data/redditweekly.json.")
        return

    save_data(kept_weeks, kept_shows)
    log.info("Saved %d weeks to %s (latest: %s)", len(kept_weeks), DATA_FILE, kept_weeks[0] if kept_weeks else "none")


if __name__ == "__main__":
    run_scrape()
