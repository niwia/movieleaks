#!/usr/bin/env python3
"""
r/steamdeals watcher feed — JSON-backed Reddit scraper.
Designed for GitHub Actions cron execution, same pattern as scrape.py
(MovieLeaks): PRAW OAuth using the repo's existing REDDIT_* secrets,
writing data/steamdeals.json with the newest posts merged in.

Reddit's unauthenticated .json/.rss endpoints refuse datacenter IPs, so
this authenticated route is what keeps the feed working. Muse polls the
committed JSON via raw.githubusercontent.com and diffs post IDs.
"""

import datetime
import json
import logging
import os
import sys
from pathlib import Path

import praw

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "steamdeals.json"

SUBREDDIT = "steamdeals"
FETCH_LIMIT = 50
KEEP_COUNT = 100
DEFAULT_USER_AGENT = "SteamDeals-Watcher/1.0"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("steamdeals-scraper")


def load_posts():
    if not DATA_FILE.exists():
        return []
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            payload = json.load(f)
        return payload.get("posts", [])
    except Exception as e:
        log.warning("Could not read existing %s: %s", DATA_FILE, e)
        return []


def save_posts(posts):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "subreddit": SUBREDDIT,
        "posts": posts,
    }
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def fetch_posts():
    client_id = os.environ.get("REDDIT_CLIENT_ID")
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET")
    user_agent = os.environ.get("REDDIT_USER_AGENT") or DEFAULT_USER_AGENT

    if not client_id or not client_secret:
        log.error("Reddit OAuth credentials not set; cannot fetch.")
        return None

    try:
        reddit = praw.Reddit(
            client_id=client_id,
            client_secret=client_secret,
            user_agent=user_agent,
        )
        results = []
        for post in reddit.subreddit(SUBREDDIT).new(limit=FETCH_LIMIT):
            results.append(
                {
                    "id": post.id,
                    "title": post.title,
                    "flair": post.link_flair_text,
                    "url": post.url,
                    "permalink": "https://www.reddit.com" + post.permalink,
                    "created_utc": int(post.created_utc),
                    "score": post.score,
                    "stickied": bool(post.stickied),
                }
            )
        log.info("PRAW returned %d posts", len(results))
        return results
    except Exception as e:
        log.error("PRAW fetch failed: %s", e)
        return None


def main():
    fetched = fetch_posts()
    if not fetched:
        # Leave the existing data file untouched so the feed never goes
        # blank on a transient failure; fail the run so it is visible.
        log.error("No posts fetched; keeping existing data file.")
        return 1

    merged = {p["id"]: p for p in load_posts() if p.get("id")}
    for post in fetched:
        merged[post["id"]] = post

    posts = sorted(
        merged.values(), key=lambda p: p.get("created_utc") or 0, reverse=True
    )[:KEEP_COUNT]
    save_posts(posts)
    log.info("Wrote %d posts to %s", len(posts), DATA_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
