"""
MovieLeaks v4 — SQLite Database Manager
Handles all persistent storage for the addon.
Uses WAL mode for concurrent read (server) + write (scraper) access.
"""

import json
import os
import sqlite3
from pathlib import Path

# Database file location
DB_DIR = Path(__file__).parent / "data"
DB_PATH = DB_DIR / "movieleaks.db"


def get_connection(readonly=False):
    """Get a database connection with proper settings."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    uri = f"file:{DB_PATH}"
    if readonly:
        uri += "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db():
    """Create tables if they don't exist."""
    conn = get_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS movies (
            imdb_id     TEXT PRIMARY KEY,
            title       TEXT NOT NULL,
            year        INTEGER,
            poster      TEXT,
            background  TEXT,
            genres      TEXT DEFAULT '[]',
            rating      REAL,
            description TEXT,
            runtime     TEXT,
            cast_list   TEXT DEFAULT '[]',
            director    TEXT DEFAULT '[]',
            published_at TEXT,
            discovered_at TEXT DEFAULT (datetime('now')),
            updated_at  TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_movies_published
        ON movies(published_at DESC, discovered_at DESC)
    """)
    conn.commit()
    conn.close()


def exists(imdb_id):
    """Check if a movie already exists in the database."""
    conn = get_connection(readonly=True)
    try:
        row = conn.execute(
            "SELECT 1 FROM movies WHERE imdb_id = ?", (imdb_id,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def upsert(movie):
    """
    Insert or update a movie record.
    movie should be a dict with keys matching column names.
    Lists (genres, cast_list, director) are stored as JSON strings.
    """
    conn = get_connection()
    try:
        # Serialize list fields to JSON
        genres = json.dumps(movie.get("genres", []))
        cast_list = json.dumps(movie.get("cast_list", []))
        director = json.dumps(movie.get("director", []))

        conn.execute("""
            INSERT INTO movies (imdb_id, title, year, poster, background, genres,
                                rating, description, runtime, cast_list, director, published_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(imdb_id) DO UPDATE SET
                title = excluded.title,
                year = excluded.year,
                poster = COALESCE(excluded.poster, movies.poster),
                background = COALESCE(excluded.background, movies.background),
                genres = excluded.genres,
                rating = COALESCE(excluded.rating, movies.rating),
                description = COALESCE(excluded.description, movies.description),
                runtime = COALESCE(excluded.runtime, movies.runtime),
                cast_list = excluded.cast_list,
                director = excluded.director,
                published_at = COALESCE(excluded.published_at, movies.published_at),
                updated_at = datetime('now')
        """, (
            movie["imdb_id"],
            movie["title"],
            movie.get("year"),
            movie.get("poster"),
            movie.get("background"),
            genres,
            movie.get("rating"),
            movie.get("description"),
            movie.get("runtime"),
            cast_list,
            director,
            movie.get("published_at"),
        ))
        conn.commit()
    finally:
        conn.close()


def get_latest(skip=0, limit=25, genre=None):
    """
    Get movies ordered by publish date (newest first) with discovery fallback.
    Supports pagination via skip/limit and genre filtering.
    Returns a list of dicts.
    """
    conn = get_connection(readonly=True)
    try:
        if genre:
            # Filter by genre (genres is a JSON array stored as text)
            rows = conn.execute("""
                SELECT * FROM movies
                WHERE genres LIKE ?
                ORDER BY published_at DESC, discovered_at DESC
                LIMIT ? OFFSET ?
            """, (f'%"{genre}"%', limit, skip)).fetchall()
        else:
            rows = conn.execute("""
                SELECT * FROM movies
                ORDER BY published_at DESC, discovered_at DESC
                LIMIT ? OFFSET ?
            """, (limit, skip)).fetchall()

        return [_row_to_dict(row) for row in rows]
    finally:
        conn.close()


def get_by_id(imdb_id):
    """Get a single movie by IMDb ID. Returns dict or None."""
    conn = get_connection(readonly=True)
    try:
        row = conn.execute(
            "SELECT * FROM movies WHERE imdb_id = ?", (imdb_id,)
        ).fetchone()
        return _row_to_dict(row) if row else None
    finally:
        conn.close()


def get_count(genre=None):
    """Get total count of movies, optionally filtered by genre."""
    conn = get_connection(readonly=True)
    try:
        if genre:
            row = conn.execute(
                "SELECT COUNT(*) FROM movies WHERE genres LIKE ?",
                (f'%"{genre}"%',)
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) FROM movies").fetchone()
        return row[0] if row else 0
    finally:
        conn.close()


def _row_to_dict(row):
    """Convert a sqlite3.Row to a plain dict with JSON fields parsed."""
    if row is None:
        return None
    d = dict(row)
    # Parse JSON fields back to lists
    for field in ("genres", "cast_list", "director"):
        val = d.get(field)
        if isinstance(val, str):
            try:
                d[field] = json.loads(val)
            except (json.JSONDecodeError, TypeError):
                d[field] = []
    return d


def trim_old_movies(keep_count=50):
    """
    Trim the database to only keep the newest N movies based on published_at/discovered_at.
    Prevents the database from growing indefinitely.
    """
    conn = get_connection()
    try:
        # Delete movies that are not in the top N
        conn.execute("""
            DELETE FROM movies
            WHERE imdb_id NOT IN (
                SELECT imdb_id FROM movies
                ORDER BY published_at DESC, discovered_at DESC
                LIMIT ?
            )
        """, (keep_count,))
        conn.commit()
    finally:
        conn.close()
