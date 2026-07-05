#!/usr/bin/env python3
"""
MovieLeaks v4 — Stremio Addon HTTP Server
Lightweight HTTP server implementing the Stremio addon protocol.
Uses Python's built-in http.server (~8MB RAM).

Endpoints:
  GET /manifest.json
  GET /{config}/manifest.json
  GET /catalog/movie/movieleaks.json
  GET /catalog/movie/movieleaks/genre={genre}.json
  GET /catalog/movie/movieleaks/skip={n}.json
  GET /{config}/catalog/movie/movieleaks.json
  GET /meta/movie/{imdb_id}.json
  GET /{config}/meta/movie/{imdb_id}.json
"""

import json
import logging
import os
import re
import signal
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import unquote

# Add project directory to path
sys.path.insert(0, str(Path(__file__).parent))
import database

# ─── Configuration ───────────────────────────────────────────────────────────

PORT = int(os.environ.get("MOVIELEAKS_PORT", 7000))
CATALOG_PAGE_SIZE = 25
CACHE_MAX_AGE = 1200  # 20 minutes in seconds

RPDB_POSTER_URL = "https://api.ratingposterdb.com/{key}/imdb/poster-default/{imdb_id}.jpg?fallback=true"

# Genre list (matches what Cinemeta returns)
GENRES = [
    "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary",
    "Drama", "Family", "Fantasy", "History", "Horror", "Music", "Mystery",
    "Romance", "Science Fiction", "Thriller", "War", "Western",
]

# Addon manifest
MANIFEST = {
    "id": "community.movieleaks.v4",
    "version": "1.0.0",
    "name": "Movie Leaks",
    "description": "HD Movies — Latest Releases from r/movieleaks",
    "logo": "https://i.imgur.com/hovSkIN.png",
    "resources": ["catalog", "meta"],
    "types": ["movie"],
    "catalogs": [
        {
            "type": "movie",
            "id": "movieleaks",
            "name": "Latest Releases",
            "posterShape": "poster",
            "extra": [
                {
                    "name": "genre",
                    "isRequired": False,
                    "options": GENRES,
                    "optionsLimit": 1,
                },
                {
                    "name": "skip",
                    "isRequired": False,
                },
            ],
        }
    ],
    "config": [
        {
            "key": "rpdb_api_key",
            "type": "text",
            "title": "\U0001f3a8 RPDB API Key (Optional)",
            "required": False,
            "default": "",
        }
    ],
    "behaviorHints": {
        "configurable": True,
        "configurationRequired": False,
    },
    "idPrefixes": ["tt"],
    "stremioAddonsConfig": {
        "issuer": "https://stremio-addons.net",
        "signature": "eyJhbGciOiJkaXIiLCJlbmMiOiJBMTI4Q0JDLUhTMjU2In0..a6wKwmnOzPj4HfFyB8Y6SQ.Pb2wFQDMuBDGSYFeagkAb55u1Z6lE8xmKO6RHYYOucJwXFXJ5Pw7u3MozCDtpxFLuGY_qUjfU_7vbwbJi12TvkJFemmiQ1ogV_om_g9sm-DyFM9CjmF4HvWHavAGB8Z6.JJiGCpj6FED2ZZqNAs2tCQ"
    }
}

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("server")

# ─── Route Handling ──────────────────────────────────────────────────────────

# HTML Configuration Page (Zero external dependencies, ultra-lightweight)
HTML_CONFIGURE = r"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Movie Leaks - Configuration</title>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;800&display=swap" rel="stylesheet">
    <style>
        :root {
            --bg-color: #0c0d14;
            --container-bg: rgba(19, 21, 36, 0.82);
            --accent-color: #e50914; /* Stremio red */
            --accent-glow: rgba(229, 9, 20, 0.4);
            --text-color: #f5f6fa;
            --text-muted: #8b8ea8;
            --input-bg: rgba(28, 31, 54, 0.6);
            --input-border: rgba(46, 51, 90, 0.5);
        }
        body {
            margin: 0;
            padding: 0;
            background-color: var(--bg-color);
            color: var(--text-color);
            font-family: 'Outfit', sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            background-image: url('background.webp');
            background-size: cover;
            background-position: center;
            background-repeat: no-repeat;
            background-attachment: fixed;
        }
        /* Fallback overlay in case image loads slow */
        body::before {
            content: '';
            position: absolute;
            top: 0; left: 0; right: 0; bottom: 0;
            background: rgba(12, 13, 20, 0.6);
            z-index: -1;
        }
        .container {
            width: 100%;
            max-width: 460px;
            background: var(--container-bg);
            padding: 40px 30px;
            border-radius: 20px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5), 0 0 1px 1px rgba(255, 255, 255, 0.05);
            text-align: center;
            box-sizing: border-box;
            backdrop-filter: blur(15px);
            -webkit-backdrop-filter: blur(15px);
            transition: transform 0.3s ease, box-shadow 0.3s ease;
        }
        .container:hover {
            transform: translateY(-2px);
            box-shadow: 0 12px 35px rgba(0, 0, 0, 0.6), 0 0 2px 2px rgba(255, 255, 255, 0.08);
        }
        .logo {
            width: 90px;
            height: 90px;
            border-radius: 20px;
            box-shadow: 0 4px 15px rgba(0, 0, 0, 0.3);
            margin-bottom: 20px;
        }
        h1 {
            font-size: 28px;
            font-weight: 800;
            margin: 0 0 10px 0;
            background: linear-gradient(135deg, #fff 0%, #a5a9d4 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        p.subtitle {
            color: var(--text-muted);
            font-size: 14px;
            margin: 0 0 30px 0;
            line-height: 1.5;
        }
        .form-group {
            text-align: left;
            margin-bottom: 25px;
        }
        label {
            display: block;
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 1px;
            color: var(--text-muted);
            margin-bottom: 8px;
        }
        input {
            width: 100%;
            padding: 14px 16px;
            background: var(--input-bg);
            border: 1px solid var(--input-border);
            border-radius: 12px;
            color: var(--text-color);
            font-family: inherit;
            font-size: 15px;
            box-sizing: border-box;
            transition: all 0.3s ease;
        }
        input:focus {
            outline: none;
            border-color: var(--accent-color);
            box-shadow: 0 0 0 3px var(--accent-glow);
            background: rgba(30, 34, 60, 0.8);
        }
        .button-group {
            display: flex;
            gap: 12px;
            margin-top: 10px;
        }
        .btn {
            padding: 16px;
            border: none;
            border-radius: 12px;
            font-family: inherit;
            font-size: 15px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s ease;
            box-sizing: border-box;
        }
        .btn-install {
            flex: 2;
            background: var(--accent-color);
            color: white;
            box-shadow: 0 4px 15px var(--accent-glow);
        }
        .btn-install:hover {
            background: #f71722;
            transform: translateY(-1px);
            box-shadow: 0 6px 20px var(--accent-glow);
        }
        .btn-install:active {
            transform: translateY(1px);
        }
        .btn-copy {
            flex: 1.2;
            background: #2e335a;
            color: #f5f6fa;
            border: 1px solid var(--input-border);
        }
        .btn-copy:hover {
            background: #3f457a;
            transform: translateY(-1px);
        }
        .btn-copy:active {
            transform: translateY(1px);
        }
        .kofi-container {
            margin-top: 25px;
            display: flex;
            justify-content: center;
        }
        .kofi-button {
            display: flex;
            align-items: center;
            gap: 8px;
            background-color: #29abe0;
            color: white;
            padding: 10px 16px;
            border-radius: 10px;
            text-decoration: none;
            font-size: 13px;
            font-weight: 600;
            transition: all 0.3s ease;
            box-shadow: 0 4px 12px rgba(41, 171, 224, 0.3);
        }
        .kofi-button:hover {
            background-color: #3cbff5;
            transform: translateY(-1px);
            box-shadow: 0 6px 16px rgba(41, 171, 224, 0.4);
        }
        .kofi-icon {
            width: 18px;
            height: 18px;
            fill: white;
        }
        .footer {
            margin-top: 30px;
            font-size: 12px;
            color: var(--text-muted);
        }
        .footer a {
            color: var(--text-color);
            text-decoration: none;
        }
        .footer a:hover {
            text-decoration: underline;
        }
    </style>
</head>
<body>
    <div class="container">
        <img class="logo" src="https://i.imgur.com/hovSkIN.png" alt="MovieLeaks Logo">
        <h1>Movie Leaks</h1>
        <p class="subtitle">Latest releases and leaks directly from r/movieleaks. Lightweight, fast, and secure.</p>
        
        <div class="form-group">
            <label for="rpdb_key">RPDB API Key (Optional)</label>
            <input type="text" id="rpdb_key" placeholder="Enter your Rating Poster DB key">
        </div>
        
        <div class="button-group">
            <button class="btn btn-install" id="install_btn">Install Addon</button>
            <button class="btn btn-copy" id="copy_btn">Copy URL</button>
        </div>

        <div class="kofi-container">
            <a href="https://ko-fi.com/badniwia" class="kofi-button" target="_blank">
                <svg class="kofi-icon" viewBox="0 0 24 24">
                    <path d="M23.881 8.948c-.773-4.085-4.859-4.593-4.859-4.593H.723c-.604 0-.679.798-.679.798s-.082 7.324-.022 11.822c.164 2.424 2.586 2.672 2.586 2.672s8.267.023 11.966-.049c2.438-.426 2.683-2.566 2.658-3.734 4.352.24 6.862-2.824 6.649-6.916zm-11.062 3.511c-1.246 1.253-4.018 3.567-4.018 3.567s-.182.164-.391.164-.373-.182-.373-.182-2.772-2.314-4.018-3.567c-1.463-1.47-1.391-3.957.182-5.353 1.545-1.371 4.228-.476 4.228-.476s2.683-.895 4.228.476c1.573 1.396 1.645 3.883.182 5.353zm8.225-2.025c-.214.391-.482.723-.804.996.115-.815.115-1.782-.016-2.859.323.273.59.605.804.996.213.391.246.671.016.867z"/>
                </svg>
                Support on Ko-fi
            </a>
        </div>
        
        <div class="footer">
            Movie Leaks Addon v1.0.0 | <a href="https://github.com/Zerr0-C00L/MovieLeaks-Issues/issues" target="_blank">Report Bug</a>
        </div>
    </div>

    <script>
        const rpdbInput = document.getElementById('rpdb_key');
        const installBtn = document.getElementById('install_btn');
        const copyBtn = document.getElementById('copy_btn');

        function getManifestUrl(protocol = 'stremio') {
            const host = window.location.host;
            const path = window.location.pathname;
            // Extract path prefix if served under subpath
            const match = path.match(/^(\/(?:movieleaks|configure)+)/i);
            const prefix = match ? match[1].replace(/\/configure$/i, '').replace(/\/$/, '') : '';
            
            const key = rpdbInput.value.trim();
            const configPart = key ? `/rpdb_api_key=${encodeURIComponent(key)}` : '';
            
            const schema = protocol === 'stremio' ? 'stremio://' : 'https://';
            return `${schema}${host}${prefix}${configPart}/manifest.json`;
        }

        installBtn.addEventListener('click', () => {
            const stremioUrl = getManifestUrl('stremio');
            console.log('Redirecting to Stremio:', stremioUrl);
            window.location.href = stremioUrl;
        });

        copyBtn.addEventListener('click', () => {
            const publicUrl = getManifestUrl('https');
            navigator.clipboard.writeText(publicUrl).then(() => {
                const originalText = copyBtn.innerText;
                copyBtn.innerText = 'Copied!';
                copyBtn.style.background = '#27ae60';
                setTimeout(() => {
                    copyBtn.innerText = originalText;
                    copyBtn.style.background = '';
                }, 2000);
            }).catch(err => {
                alert('Failed to copy link: ' + err);
            });
        });
    </script>
</body>
</html>"""

# Route patterns (path after config prefix is stripped)
ROUTE_MANIFEST = re.compile(r"^/manifest\.json$")
ROUTE_CATALOG = re.compile(r"^/catalog/movie/movieleaks(?:/(.+))?\.json$")
ROUTE_META = re.compile(r"^/meta/movie/(tt\d+)\.json$")
ROUTE_CONFIGURE = re.compile(r"^/(?:configure)?$")
ROUTE_BACKGROUND = re.compile(r"^/background\.webp$")


def parse_config(path):
    """
    Parse addon config from the URL path.
    Stremio sends config as the first path segment, e.g.:
      /rpdb_api_key=abc123/manifest.json

    Returns (config_dict, remaining_path).
    """
    config = {}

    # Check if the first segment looks like a config (contains '=')
    parts = path.strip("/").split("/", 1)
    if len(parts) >= 1 and "=" in parts[0] and not parts[0].startswith(("catalog", "meta", "manifest")):
        config_str = unquote(parts[0])

        # Try JSON-encoded config first: {"rpdb_api_key":"abc123"}
        if config_str.startswith("{"):
            try:
                config = json.loads(config_str)
            except json.JSONDecodeError:
                pass
        else:
            # Simple key=value format, possibly multiple separated by &
            for pair in config_str.split("&"):
                if "=" in pair:
                    k, _, v = pair.partition("=")
                    config[k.strip()] = v.strip()

        remaining = "/" + parts[1] if len(parts) > 1 else "/"
        return config, remaining

    return config, path


def handle_manifest(config):
    """Return the addon manifest."""
    return MANIFEST


def handle_catalog(config, extra_str):
    """
    Handle catalog requests.
    extra_str can be: None, "genre=Comedy", "skip=20", "genre=Comedy&skip=20"
    """
    genre = None
    skip = 0

    if extra_str:
        # Parse extra parameters from the path segment
        for part in extra_str.split("&"):
            if part.startswith("genre="):
                genre = unquote(part[6:])
            elif part.startswith("skip="):
                try:
                    skip = int(part[5:])
                except ValueError:
                    skip = 0

    rpdb_key = config.get("rpdb_api_key", "")

    movies = database.get_latest(skip=skip, limit=CATALOG_PAGE_SIZE, genre=genre)

    metas = []
    for movie in movies:
        poster = movie.get("poster", "")

        # RPDB poster swap if user provided API key
        if rpdb_key and movie.get("imdb_id"):
            poster = RPDB_POSTER_URL.format(key=rpdb_key, imdb_id=movie["imdb_id"])

        meta = {
            "id": movie["imdb_id"],
            "type": "movie",
            "name": movie["title"],
            "poster": poster,
            "posterShape": "poster",
        }

        # Add optional fields if present
        if movie.get("year"):
            meta["releaseInfo"] = str(movie["year"])
        if movie.get("rating"):
            meta["imdbRating"] = str(movie["rating"])
        if movie.get("description"):
            meta["description"] = movie["description"]

        metas.append(meta)

    return {"metas": metas}


def handle_meta(config, imdb_id):
    """Handle meta requests for a specific movie."""
    movie = database.get_by_id(imdb_id)

    if not movie:
        return {"meta": None}

    rpdb_key = config.get("rpdb_api_key", "")
    poster = movie.get("poster", "")
    if rpdb_key and movie.get("imdb_id"):
        poster = RPDB_POSTER_URL.format(key=rpdb_key, imdb_id=movie["imdb_id"])

    meta = {
        "id": movie["imdb_id"],
        "type": "movie",
        "name": movie["title"],
        "poster": poster,
        "description": movie.get("description", ""),
        "genres": movie.get("genres", []),
        "imdbRating": str(movie["rating"]) if movie.get("rating") else None,
        "runtime": movie.get("runtime"),
        "cast": movie.get("cast_list", []),
        "director": movie.get("director", []),
    }

    if movie.get("year"):
        meta["releaseInfo"] = str(movie["year"])
    if movie.get("background"):
        meta["background"] = movie["background"]

    # Remove None values
    meta = {k: v for k, v in meta.items() if v is not None}

    return {"meta": meta}


# ─── HTTP Server ─────────────────────────────────────────────────────────────


class StremioHandler(BaseHTTPRequestHandler):
    """HTTP request handler for the Stremio addon."""

    def do_GET(self):
        """Handle GET requests."""
        try:
            # Parse config from URL path
            config, clean_path = parse_config(self.path)

            # Route matching
            result = None

            m = ROUTE_CONFIGURE.match(clean_path)
            if m:
                self._send_html(200, HTML_CONFIGURE)
                return

            m = ROUTE_BACKGROUND.match(clean_path)
            if m:
                self._send_file("background.webp", "image/webp")
                return

            m = ROUTE_MANIFEST.match(clean_path)
            if m:
                result = handle_manifest(config)

            if result is None:
                m = ROUTE_CATALOG.match(clean_path)
                if m:
                    result = handle_catalog(config, m.group(1))

            if result is None:
                m = ROUTE_META.match(clean_path)
                if m:
                    result = handle_meta(config, m.group(1))

            if result is not None:
                self._send_json(200, result)
            else:
                self._send_json(404, {"error": "Not found"})

        except Exception as e:
            log.error("Request error: %s", e, exc_info=False)
            # Sanitized error — no stack traces, no paths
            self._send_json(500, {"error": "Internal server error"})

    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(200)
        self._set_cors_headers()
        self.end_headers()

    def _send_file(self, filename, content_type):
        """Send a static file from the working directory."""
        filepath = Path(__file__).parent / filename
        if filepath.exists() and filepath.is_file():
            try:
                with open(filepath, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self._set_cors_headers()
                self.end_headers()
                self.wfile.write(body)
                return
            except Exception as e:
                log.error("Failed to read file %s: %s", filename, e)
        self._send_json(404, {"error": "File not found"})

    def _send_html(self, status, html_content):
        """Send an HTML response."""
        body = html_content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self._set_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, data):
        """Send a JSON response with proper headers."""
        body = json.dumps(data, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", f"public, max-age={CACHE_MAX_AGE}")
        self._set_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _set_cors_headers(self):
        """Set CORS headers required by Stremio."""
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def log_message(self, fmt, *args):
        """Override default logging to use our logger."""
        log.info("HTTP %s", fmt % args)


# ─── Main ────────────────────────────────────────────────────────────────────


def main():
    """Start the HTTP server."""
    # Initialize database (creates tables if needed)
    database.init_db()

    total = database.get_count()
    log.info("Database has %d movies", total)

    server = HTTPServer(("0.0.0.0", PORT), StremioHandler)
    log.info("MovieLeaks addon server starting on port %d", PORT)
    log.info("Manifest: http://localhost:%d/manifest.json", PORT)

    # Graceful shutdown
    def shutdown(signum, frame):
        log.info("Shutting down...")
        server.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Interrupted — shutting down")
        server.shutdown()


if __name__ == "__main__":
    main()
