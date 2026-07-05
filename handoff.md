# Handoff: MovieLeaks v4 Stremio Addon & VM Architecture

This document serves as a complete handoff for the next AI agent to catch up on the architecture we built, the current setup, and how to create future addons using the same domain and Caddy proxy structure.

---

## 🚀 Overview of MovieLeaks Addon v4

We rebuilt the MovieLeaks Stremio Addon from scratch under a custom vanilla Python stack with **zero external dependencies**.

- **Addon Name**: Movie Leaks
- **Version**: `1.0.0`
- **Configure Page**: `https://steamddon.dedyn.io/movieleaks/configure`
- **Manifest URL**: `https://steamddon.dedyn.io/movieleaks/manifest.json`
- **GitHub Repository**: `git@github.com:niwia/movieleaks.git`

---

## 🖥️ GCP VM & Environment Info

- **Public IP**: `34.30.78.40`
- **SSH Command**: `ssh -i ~/.ssh/gcp_vm lbttabt@34.30.78.40`
- **Code Directory**: `/home/lbttabt/movieleaks/`
- **Database**: SQLite database at `/home/lbttabt/movieleaks/data/movieleaks.db`
- **Systemd Service**: `movieleaks.service` (running on port `7000`)
- **Scraper Cron Job**: `*/20 * * * * python3 /home/lbttabt/movieleaks/scrape.py >> /home/lbttabt/movieleaks/data/cron.log 2>&1`

---

## 🛠️ Code Architecture

The addon consists of:
1. `database.py`: Handles SQLite queries. Utilizes WAL mode for concurrent server reads + cron scraper writes. Features an auto-purging database trim function (`trim_old_movies(50)`) that keeps database footprint under **~150KB** to conserve VM disk space.
2. `scrape.py`: Scrapes the `r/movieleaks` RSS Atom feed, extracts IMDb IDs, enriches them via Cinemeta API, and upserts them with their exact Reddit `published_at` timestamp. Runs via cron every 20 minutes (uses 0 RAM between runs). Falls back to Reddit OAuth (PRAW) if RSS fails.
3. `server.py`: Always-on Stremio HTTP server using Python's stdlib `http.server` (uses only **~8MB RAM**). Serves manifest, catalog, meta, configure web UI, and the background image asset.
4. `kirby-fanart-11047.webp`: Renamed to `background.webp` on the VM and served directly as the blurred background for the configure portal.
5. `install.sh`: Deploy script that copies files over, sets up the systemd service, registers the cron job, updates Caddyfile, and restarts services.

---

## 🌐 How to Add a New Addon (Caddy Path-Based Subdomains)

The user wants to reuse the same domain (`steamddon.dedyn.io`) for future addons. The routing configuration handles this by mapping subpaths to different local ports.

### Current Caddy Configuration (`/etc/caddy/Caddyfile`):
```caddy
steamddon.dedyn.io {
    handle_path /movieleaks* {
        reverse_proxy localhost:7000
    }
}
```

### Steps to add a new addon (e.g. `nuvio-provider`):
1. **Assign a New Port**: Run the new addon on a different port (e.g., `7001`).
2. **Update Caddyfile**: Append a new `handle_path` rule inside the `steamddon.dedyn.io` block:
   ```caddy
   steamddon.dedyn.io {
       handle_path /movieleaks* {
           reverse_proxy localhost:7000
       }

       handle_path /nuvio-provider* {
           reverse_proxy localhost:7001
       }
   }
   ```
3. **Caddy Prefix Stripping**: Using `handle_path` automatically strips the prefix. So:
   - Client requests `https://steamddon.dedyn.io/nuvio-provider/manifest.json`
   - Caddy forwards it as `/manifest.json` to `localhost:7001`.
   This allows the new addon code to remain completely unaware of its subpath routing!
4. **Reload Caddy**: Run `sudo systemctl reload caddy` to apply changes.
