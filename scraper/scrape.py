#!/usr/bin/env python3
"""
MovieLeaks v4 — JSON-backed Reddit Scraper + Cinemeta Enrichment
Designed for GitHub Actions cron execution.
Reads/writes data/movies.json (keeping the newest 50 movies).
"""

import datetime
import html
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from xml.etree import ElementTree as ET

import praw

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT_DIR / "data" / "movies.json"

RSS_URL = "https://www.reddit.com/r/movieleaks/new/.rss?limit=25"
CINEMETA_BASE = "https://v3-cinemeta.strem.io/meta/movie"
CINEMETA_DELAY = 0.5
CINEMETA_TIMEOUT = 10
RSS_TIMEOUT = 15
MAX_RETRIES = 2
KEEP_COUNT = 50
DEFAULT_USER_AGENT = "MovieLeaks-Stremio-Addon/4.0"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("scraper")


def load_movies():
    if not DATA_FILE.exists():
        return []
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        payload = json.load(f)
    return payload.get("movies", [])


def save_movies(movies):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "movies": movies,
    }
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
        f.write("\n")


def fetch_praw():
    client_id = os.environ.get("REDDIT_CLIENT_ID")
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET") or os.environ.get("REDDIT_SECRET")
    user_agent = os.environ.get("REDDIT_USER_AGENT") or DEFAULT_USER_AGENT

    if not client_id or not client_secret:
        log.warning("Reddit OAuth credentials not set; skipping PRAW.")
        return None

    try:
        reddit = praw.Reddit(
            client_id=client_id,
            client_secret=client_secret,
            user_agent=user_agent,
        )
        results = []
        for post in reddit.subreddit("movieleaks").new(limit=25):
            body = (post.selftext or "") + " " + (post.url or "")
            imdb_ids = list(set(re.findall(r"tt\d{7,}", body)))
            year_match = re.search(r"\((\d{4})\)", post.title)
            year = int(year_match.group(1)) if year_match else None
            clean_title = re.sub(r"\s*\(\d{4}\)\s*$", "", post.title).strip()
            published = datetime.datetime.fromtimestamp(
                post.created_utc, tz=datetime.timezone.utc
            ).isoformat()

            if imdb_ids:
                results.append(
                    {
                        "title": clean_title,
                        "year": year,
                        "imdb_ids": imdb_ids,
                        "published": published,
                    }
                )
        log.info("PRAW returned %d entries", len(results))
        return results
    except Exception as e:
        log.error("PRAW fetch failed: %s", e)
        return None


def fetch_rss():
    log.info("Fetching RSS feed: %s", RSS_URL)
    req = urllib.request.Request(
        RSS_URL,
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "application/atom+xml, application/xml, text/xml",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=RSS_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8")
    except Exception as e:
        log.error("RSS fetch failed: %s", e)
        return None

    ns = {"atom": "http://www.w3.org/2005/Atom"}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        log.error("RSS XML parse failed: %s", e)
        return None

    results = []
    for entry in root.findall("atom:entry", ns):
        title_el = entry.find("atom:title", ns)
        content_el = entry.find("atom:content", ns)
        published_el = entry.find("atom:published", ns)
        if title_el is None:
            continue

        raw_title = title_el.text or ""
        content_html = html.unescape(content_el.text or "") if content_el is not None else ""
        published = published_el.text if published_el is not None else ""
        imdb_ids = list(set(re.findall(r"tt\d{7,}", content_html)))
        year_match = re.search(r"\((\d{4})\)", raw_title)
        year = int(year_match.group(1)) if year_match else None
        clean_title = re.sub(r"\s*\(\d{4}\)\s*$", "", raw_title).strip()

        if imdb_ids:
            results.append(
                {
                    "title": clean_title,
                    "year": year,
                    "imdb_ids": imdb_ids,
                    "published": published,
                }
            )
    log.info("RSS returned %d entries", len(results))
    return results


def _parse_rating(val):
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def fetch_cinemeta(imdb_id):
    url = f"{CINEMETA_BASE}/{imdb_id}.json"
    for attempt in range(MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
            with urllib.request.urlopen(req, timeout=CINEMETA_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            meta = data.get("meta", {})
            if not meta:
                return None
            return {
                "imdb_id": imdb_id,
                "title": meta.get("name", "Unknown"),
                "year": meta.get("year") or meta.get("releaseInfo"),
                "poster": meta.get("poster"),
                "background": meta.get("background"),
                "genres": meta.get("genres", []),
                "rating": _parse_rating(meta.get("imdbRating")),
                "description": meta.get("description", ""),
                "runtime": meta.get("runtime"),
                "cast_list": meta.get("cast", [])[:10],
                "director": meta.get("director", [])[:3],
            }
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            log.warning("Cinemeta HTTP %d for %s (attempt %d)", e.code, imdb_id, attempt + 1)
        except Exception as e:
            log.warning("Cinemeta error for %s (attempt %d): %s", imdb_id, attempt + 1, e)

        if attempt < MAX_RETRIES:
            time.sleep(1 * (attempt + 1))
    return None


def run_scrape():
    log.info("Starting MovieLeaks JSON scrape...")
    existing = load_movies()
    known_ids = {m["imdb_id"] for m in existing if "imdb_id" in m}

    posts = fetch_praw()
    if not posts:
        posts = fetch_rss()
    if not posts:
        log.warning("No posts retrieved from any source. Exiting.")
        return

    all_ids = []
    id_to_post = {}
    for post in posts:
        for imdb_id in post["imdb_ids"]:
            if imdb_id not in id_to_post:
                all_ids.append(imdb_id)
                id_to_post[imdb_id] = post

    new_ids = [imdb_id for imdb_id in all_ids if imdb_id not in known_ids]
    log.info("Found %d unique IMDb IDs (%d new, %d already known)", len(all_ids), len(new_ids), len(all_ids) - len(new_ids))

    if not new_ids:
        log.info("No new movies to process. Done.")
        return

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    added = []

    for i, imdb_id in enumerate(new_ids):
        post = id_to_post[imdb_id]
        log.info("[%d/%d] Enriching %s (%s)...", i + 1, len(new_ids), imdb_id, post["title"])
        meta = fetch_cinemeta(imdb_id)

        if meta:
            if meta.get("year") is None and post.get("year"):
                meta["year"] = post["year"]
            meta["published_at"] = post.get("published") or now_iso
            meta["discovered_at"] = now_iso
            added.append(meta)
        else:
            added.append(
                {
                    "imdb_id": imdb_id,
                    "title": post["title"],
                    "year": post.get("year"),
                    "poster": None,
                    "background": None,
                    "genres": [],
                    "rating": None,
                    "description": "",
                    "runtime": None,
                    "cast_list": [],
                    "director": [],
                    "published_at": post.get("published") or now_iso,
                    "discovered_at": now_iso,
                }
            )

        if i < len(new_ids) - 1:
            time.sleep(CINEMETA_DELAY)

    merged = added + existing
    merged.sort(
        key=lambda m: (m.get("published_at") or "", m.get("discovered_at") or ""),
        reverse=True,
    )
    trimmed = merged[:KEEP_COUNT]
    save_movies(trimmed)
    log.info("Saved %d movies to %s (%d newly added)", len(trimmed), DATA_FILE, len(added))


if __name__ == "__main__":
    run_scrape()
