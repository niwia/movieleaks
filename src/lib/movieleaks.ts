import fs from "node:fs/promises";
import path from "node:path";

export const CATALOG_PAGE_SIZE = 25;
export const CACHE_MAX_AGE = 1200; // 20 minutes

const RPDB_POSTER_URL =
  "https://api.ratingposterdb.com/{key}/imdb/poster-default/{imdb_id}.jpg?fallback=true";

export const GENRES = [
  "Action",
  "Adventure",
  "Animation",
  "Comedy",
  "Crime",
  "Documentary",
  "Drama",
  "Family",
  "Fantasy",
  "History",
  "Horror",
  "Music",
  "Mystery",
  "Romance",
  "Science Fiction",
  "Thriller",
  "War",
  "Western",
];

export const MANIFEST = {
  id: "community.movieleaks.v4",
  version: "1.1.0",
  name: "Movie Leaks",
  description: "HD Movies — Latest Releases from r/movieleaks",
  logo: "https://i.imgur.com/hovSkIN.png",
  resources: ["catalog", "meta"],
  types: ["movie"],
  catalogs: [
    {
      type: "movie",
      id: "movieleaks",
      name: "Latest Releases",
      posterShape: "poster",
      extra: [
        {
          name: "genre",
          isRequired: false,
          options: GENRES,
          optionsLimit: 1,
        },
        {
          name: "skip",
          isRequired: false,
        },
      ],
    },
  ],
  config: [
    {
      key: "rpdb_api_key",
      type: "text",
      title: "\u{1f3a8} RPDB API Key (Optional)",
      required: false,
      default: "",
    },
  ],
  behaviorHints: {
    configurable: true,
    configurationRequired: false,
  },
  idPrefixes: ["tt"],
  stremioAddonsConfig: {
    issuer: "https://stremio-addons.net",
    signature:
      "eyJhbGciOiJkaXIiLCJlbmMiOiJBMTI4Q0JDLUhTMjU2In0..a6wKwmnOzPj4HfFyB8Y6SQ.Pb2wFQDMuBDGSYFeagkAb55u1Z6lE8xmKO6RHYYOucJwXFXJ5Pw7u3MozCDtpxFLuGY_qUjfU_7vbwbJi12TvkJFemmiQ1ogV_om_g9sm-DyFM9CjmF4HvWHavAGB8Z6.JJiGCpj6FED2ZZqNAs2tCQ",
  },
};

export interface MovieRecord {
  imdb_id: string;
  title: string;
  year?: number | string | null;
  poster?: string | null;
  background?: string | null;
  genres?: string[];
  rating?: number | null;
  description?: string | null;
  runtime?: string | null;
  cast_list?: string[];
  director?: string[];
  published_at?: string | null;
  discovered_at?: string | null;
}

interface MoviesPayload {
  updated_at?: string;
  movies: MovieRecord[];
}

export async function loadMovies(): Promise<MovieRecord[]> {
  const remoteUrl = process.env.MOVIES_DATA_URL?.trim();

  if (remoteUrl) {
    try {
      const res = await fetch(remoteUrl, {
        next: { revalidate: CACHE_MAX_AGE },
        headers: { "User-Agent": "MovieLeaks-Amplify/4.0" },
      });
      if (res.ok) {
        const data = (await res.json()) as MoviesPayload;
        if (Array.isArray(data.movies)) {
          return data.movies;
        }
      }
    } catch (err) {
      console.error("Failed to fetch remote MOVIES_DATA_URL, falling back to local file:", err);
    }
  }

  const localPath = path.join(process.cwd(), "data", "movies.json");
  const raw = await fs.readFile(localPath, "utf-8");
  const data = JSON.parse(raw) as MoviesPayload;
  return Array.isArray(data.movies) ? data.movies : [];
}

export function parseConfig(pathname: string): {
  config: Record<string, string>;
  cleanPath: string;
} {
  const config: Record<string, string> = {};
  const trimmed = pathname.replace(/^\/+/, "");
  const slashIdx = trimmed.indexOf("/");
  const firstSegment = slashIdx === -1 ? trimmed : trimmed.slice(0, slashIdx);
  const rest = slashIdx === -1 ? "" : trimmed.slice(slashIdx + 1);

  if (
    firstSegment &&
    firstSegment.includes("=") &&
    !firstSegment.startsWith("catalog") &&
    !firstSegment.startsWith("meta") &&
    !firstSegment.startsWith("manifest")
  ) {
    const configStr = decodeURIComponent(firstSegment);
    if (configStr.startsWith("{")) {
      try {
        const parsed = JSON.parse(configStr) as Record<string, string>;
        Object.assign(config, parsed);
      } catch {
        // Ignore malformed JSON config
      }
    } else {
      for (const pair of configStr.split("&")) {
        const eqIdx = pair.indexOf("=");
        if (eqIdx !== -1) {
          const k = pair.slice(0, eqIdx).trim();
          const v = pair.slice(eqIdx + 1).trim();
          if (k) config[k] = v;
        }
      }
    }
    return { config, cleanPath: rest ? `/${rest}` : "/" };
  }

  return { config, cleanPath: pathname || "/" };
}

function rpdbPoster(rpdbKey: string | undefined, imdbId: string, fallback?: string | null): string {
  if (rpdbKey && imdbId) {
    return RPDB_POSTER_URL.replace("{key}", encodeURIComponent(rpdbKey)).replace(
      "{imdb_id}",
      imdbId
    );
  }
  return fallback || "";
}

export function handleCatalog(
  movies: MovieRecord[],
  config: Record<string, string>,
  extraStr?: string
) {
  let genre: string | null = null;
  let skip = 0;

  if (extraStr) {
    for (const part of extraStr.split("&")) {
      if (part.startsWith("genre=")) {
        genre = decodeURIComponent(part.slice(6));
      } else if (part.startsWith("skip=")) {
        const parsed = parseInt(part.slice(5), 10);
        skip = Number.isNaN(parsed) || parsed < 0 ? 0 : parsed;
      }
    }
  }

  const filtered = genre
    ? movies.filter((m) => Array.isArray(m.genres) && m.genres.includes(genre!))
    : movies;

  const page = filtered.slice(skip, skip + CATALOG_PAGE_SIZE);
  const rpdbKey = config.rpdb_api_key;

  const metas = page.map((movie) => {
    const meta: Record<string, unknown> = {
      id: movie.imdb_id,
      type: "movie",
      name: movie.title,
      poster: rpdbPoster(rpdbKey, movie.imdb_id, movie.poster),
      posterShape: "poster",
    };

    if (movie.year) meta.releaseInfo = String(movie.year);
    if (movie.rating !== null && movie.rating !== undefined) {
      meta.imdbRating = String(movie.rating);
    }
    if (movie.description) meta.description = movie.description;

    return meta;
  });

  return { metas };
}

export function handleMeta(
  movies: MovieRecord[],
  config: Record<string, string>,
  imdbId: string
) {
  const movie = movies.find((m) => m.imdb_id === imdbId);
  if (!movie) {
    return { meta: null };
  }

  const rpdbKey = config.rpdb_api_key;
  const meta: Record<string, unknown> = {
    id: movie.imdb_id,
    type: "movie",
    name: movie.title,
    poster: rpdbPoster(rpdbKey, movie.imdb_id, movie.poster),
    description: movie.description || "",
    genres: movie.genres || [],
    cast: movie.cast_list || [],
    director: movie.director || [],
  };

  if (movie.rating !== null && movie.rating !== undefined) {
    meta.imdbRating = String(movie.rating);
  }
  if (movie.runtime) meta.runtime = movie.runtime;
  if (movie.year) meta.releaseInfo = String(movie.year);
  if (movie.background) meta.background = movie.background;

  return { meta };
}

export const HTML_CONFIGURE = `<!DOCTYPE html>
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
            --accent-color: #e50914;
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
            const match = path.match(/^(\\/(?:movieleaks|configure)+)/i);
            const prefix = match ? match[1].replace(/\\/configure$/i, '').replace(/\\/$/, '') : '';

            const key = rpdbInput.value.trim();
            const configPart = key ? \`/rpdb_api_key=\${encodeURIComponent(key)}\` : '';

            const schema = protocol === 'stremio' ? 'stremio://' : 'https://';
            return \`\${schema}\${host}\${prefix}\${configPart}/manifest.json\`;
        }

        installBtn.addEventListener('click', () => {
            const stremioUrl = getManifestUrl('stremio');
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
</html>`;
