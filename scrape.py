#!/usr/bin/env python3
"""
MovieLeaks v4 — Reddit RSS Scraper + Cinemeta Enrichment
Fetches new movie posts from r/movieleaks via RSS, extracts IMDb IDs,
enriches with metadata from Cinemeta, and stores in SQLite.

Designed to run via cron every 20 minutes, then exit (zero RAM between runs).
Falls back to Reddit OAuth (PRAW) if RSS fails.
"""

import html
import json
import logging
import os
import re
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from xml.etree import ElementTree as ET

# Add project directory to path
sys.path.insert(0, str(Path(__file__).parent))
import database

# ─── Configuration ───────────────────────────────────────────────────────────

RSS_URL = "https://www.reddit.com/r/movieleaks/new/.rss?limit=25"
CINEMETA_BASE = "https://v3-cinemeta.strem.io/meta/movie"
CINEMETA_DELAY = 0.5  # seconds between Cinemeta requests (be nice to the API)
CINEMETA_TIMEOUT = 10  # seconds
RSS_TIMEOUT = 15  # seconds
MAX_RETRIES = 2  # retries for Cinemeta per movie
USER_AGENT = "MovieLeaks-Stremio-Addon/4.0 (RSS Reader)"

# PRAW backup config (reads from existing scraper's .env)
PRAW_ENV_PATH = Path("/home/lbttabt/rscrape/.env")

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("scraper")

# ─── RSS Fetcher ─────────────────────────────────────────────────────────────


def fetch_rss():
    """
    Fetch and parse the r/movieleaks RSS feed.
    Returns a list of dicts: {title, year, imdb_ids, published}
    """
    log.info("Fetching RSS feed: %s", RSS_URL)

    req = urllib.request.Request(RSS_URL, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/atom+xml, application/xml, text/xml",
    })

    try:
        with urllib.request.urlopen(req, timeout=RSS_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.URLError as e:
        log.error("RSS fetch failed: %s", e)
        return None

    # Parse Atom XML
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        log.error("RSS XML parse failed: %s", e)
        return None

    entries = root.findall("atom:entry", ns)
    log.info("RSS returned %d entries", len(entries))

    results = []
    for entry in entries:
        title_el = entry.find("atom:title", ns)
        content_el = entry.find("atom:content", ns)
        published_el = entry.find("atom:published", ns)

        if title_el is None:
            continue

        raw_title = title_el.text or ""
        content_html = html.unescape(content_el.text or "") if content_el is not None else ""
        published = published_el.text if published_el is not None else ""

        # Extract IMDb IDs from post content
        imdb_ids = list(set(re.findall(r"tt\d{7,}", content_html)))

        # Extract year from title like "Movie Name (2025)"
        year_match = re.search(r"\((\d{4})\)", raw_title)
        year = int(year_match.group(1)) if year_match else None

        # Clean title (remove year suffix)
        clean_title = re.sub(r"\s*\(\d{4}\)\s*$", "", raw_title).strip()

        if imdb_ids:
            results.append({
                "title": clean_title,
                "year": year,
                "imdb_ids": imdb_ids,
                "published": published,
            })
        else:
            log.warning("No IMDb ID found in post: %s", raw_title)

    return results


# ─── PRAW Backup Fetcher ────────────────────────────────────────────────────


def fetch_praw_backup():
    """
    Fallback: use PRAW (Reddit OAuth) to fetch r/movieleaks posts.
    Only used if RSS fails. Reads credentials from existing scraper's .env.
    """
    log.info("RSS failed — attempting PRAW backup...")

    # Load credentials from the existing scraper's .env
    creds = _load_env(PRAW_ENV_PATH)
    client_id = creds.get("REDDIT_CLIENT_ID")
    client_secret = creds.get("REDDIT_SECRET")
    user_agent = creds.get("REDDIT_USER_AGENT", USER_AGENT)

    if not client_id or not client_secret:
        log.error("PRAW backup: no Reddit credentials found in %s", PRAW_ENV_PATH)
        return None

    try:
        # Try importing praw from the existing venv
        praw_venv = Path("/home/lbttabt/rscrape/venv/lib")
        praw_paths = list(praw_venv.glob("python*/site-packages"))
        for p in praw_paths:
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))

        import praw  # noqa: E402

        reddit = praw.Reddit(
            client_id=client_id,
            client_secret=client_secret,
            user_agent=user_agent,
        )

        subreddit = reddit.subreddit("movieleaks")
        results = []

        for post in subreddit.new(limit=25):
            body = post.selftext or ""
            imdb_ids = list(set(re.findall(r"tt\d{7,}", body)))
            year_match = re.search(r"\((\d{4})\)", post.title)
            year = int(year_match.group(1)) if year_match else None
            clean_title = re.sub(r"\s*\(\d{4})\s*$", "", post.title).strip()

            if imdb_ids:
                results.append({
                    "title": clean_title,
                    "year": year,
                    "imdb_ids": imdb_ids,
                    "published": "",
                })

        log.info("PRAW backup returned %d entries", len(results))
        return results

    except Exception as e:
        log.error("PRAW backup failed: %s", e)
        return None


def _load_env(path):
    """Simple .env file parser. Returns dict of key=value pairs."""
    env = {}
    if not path.exists():
        return env
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                env[key.strip()] = value.strip()
    return env


# ─── Cinemeta Enrichment ─────────────────────────────────────────────────────


def fetch_cinemeta(imdb_id):
    """
    Fetch movie metadata from Cinemeta.
    Returns a dict with metadata fields, or None on failure.
    """
    url = f"{CINEMETA_BASE}/{imdb_id}.json"

    for attempt in range(MAX_RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=CINEMETA_TIMEOUT) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            meta = data.get("meta", {})
            if not meta:
                log.warning("Cinemeta returned empty meta for %s", imdb_id)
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
                "cast_list": meta.get("cast", [])[:10],  # limit cast size
                "director": meta.get("director", [])[:3],
            }

        except urllib.error.HTTPError as e:
            if e.code == 404:
                log.warning("Cinemeta 404 for %s — movie not in database", imdb_id)
                return None
            log.warning("Cinemeta HTTP %d for %s (attempt %d)", e.code, imdb_id, attempt + 1)
        except Exception as e:
            log.warning("Cinemeta error for %s (attempt %d): %s", imdb_id, attempt + 1, e)

        if attempt < MAX_RETRIES:
            time.sleep(1 * (attempt + 1))  # backoff: 1s, 2s

    log.error("Cinemeta failed for %s after %d attempts", imdb_id, MAX_RETRIES + 1)
    return None


def _parse_rating(val):
    """Safely parse IMDb rating to float."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


# ─── Main Scrape Orchestrator ────────────────────────────────────────────────


def run_scrape():
    """
    Main scrape function:
    1. Fetch RSS (or PRAW backup)
    2. Filter out already-known movies
    3. Enrich new ones via Cinemeta
    4. Store in SQLite
    """
    log.info("=" * 60)
    log.info("Starting MovieLeaks scrape...")
    log.info("=" * 60)

    # Initialize database
    database.init_db()

    # Step 1: Fetch posts
    posts = fetch_rss()
    if posts is None or len(posts) == 0:
        posts = fetch_praw_backup()
    if posts is None or len(posts) == 0:
        log.warning("No posts retrieved from any source. Exiting.")
        return

    # Step 2: Collect all unique IMDb IDs
    all_ids = []
    id_to_post = {}
    for post in posts:
        for imdb_id in post["imdb_ids"]:
            if imdb_id not in id_to_post:
                all_ids.append(imdb_id)
                id_to_post[imdb_id] = post

    # Step 3: Filter out known movies
    new_ids = [imdb_id for imdb_id in all_ids if not database.exists(imdb_id)]
    skipped = len(all_ids) - len(new_ids)

    log.info("Found %d unique IMDb IDs (%d new, %d already known)",
             len(all_ids), len(new_ids), skipped)

    if not new_ids:
        log.info("No new movies to process. Done.")
        return

    # Step 4: Enrich via Cinemeta and store
    success_count = 0
    fail_count = 0

    for i, imdb_id in enumerate(new_ids):
        post = id_to_post[imdb_id]
        log.info("[%d/%d] Enriching %s (%s)...", i + 1, len(new_ids), imdb_id, post["title"])

        meta = fetch_cinemeta(imdb_id)

        if meta:
            # Use Cinemeta data, but keep RSS year if Cinemeta doesn't have one
            if meta.get("year") is None and post.get("year"):
                meta["year"] = post["year"]
            meta["published_at"] = post.get("published")
            database.upsert(meta)
            success_count += 1
            log.info("  ✅ Stored: %s (%s) — Rating: %s",
                     meta["title"], meta.get("year", "?"), meta.get("rating", "N/A"))
        else:
            # Store minimal data from RSS if Cinemeta fails
            fallback = {
                "imdb_id": imdb_id,
                "title": post["title"],
                "year": post.get("year"),
                "genres": [],
                "cast_list": [],
                "director": [],
                "published_at": post.get("published"),
            }
            database.upsert(fallback)
            fail_count += 1
            log.warning("  ⚠️ Stored with minimal data: %s", post["title"])

        # Rate limit Cinemeta requests
        if i < len(new_ids) - 1:
            time.sleep(CINEMETA_DELAY)

    # Trim old movies to keep the database footprint extremely light
    try:
        database.trim_old_movies(50)
        log.info("Trimmed database to keep only the newest 50 movies")
    except Exception as e:
        log.error("Failed to trim database: %s", e)

    # Summary
    log.info("=" * 60)
    log.info("Scrape complete: %d new movies (%d enriched, %d minimal), %d skipped",
             len(new_ids), success_count, fail_count, skipped)
    total = database.get_count()
    log.info("Total movies in database: %d", total)
    log.info("=" * 60)


# ─── Entry Point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    run_scrape()
