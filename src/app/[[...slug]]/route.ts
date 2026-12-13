import fs from "node:fs/promises";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";
import {
  CACHE_MAX_AGE,
  HTML_CONFIGURE,
  MANIFEST,
  handleCatalog,
  handleMeta,
  loadMovies,
  parseConfig,
} from "@/lib/movieleaks";
import {
  handleRedditWeeklyCatalog,
  handleRedditWeeklyManifest,
  loadRedditWeekly,
} from "@/lib/redditweekly";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const ROUTE_CONFIGURE = /^\/(?:configure)?$/;
const ROUTE_BACKGROUND = /^\/background\.webp$/;
const ROUTE_MANIFEST = /^\/manifest\.json$/;
const ROUTE_CATALOG = /^\/catalog\/movie\/movieleaks(?:\/(.+))?\.json$/;
const ROUTE_META = /^\/meta\/movie\/(tt\d+)\.json$/;

function jsonResponse(data: unknown, status = 200) {
  return new NextResponse(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json",
      "Cache-Control": `public, max-age=${CACHE_MAX_AGE}`,
      ...CORS_HEADERS,
    },
  });
}

export async function OPTIONS() {
  return new NextResponse(null, { status: 200, headers: CORS_HEADERS });
}

export async function GET(request: NextRequest) {
  try {
    const rawPath = request.nextUrl.pathname;

    // Subpath routing for Reddit Weekly TV addon (/redditweekly/...)
    if (rawPath === "/redditweekly" || rawPath.startsWith("/redditweekly/")) {
      const rwPath = rawPath.slice("/redditweekly".length) || "/";
      if (rwPath === "/manifest.json") {
        const data = await loadRedditWeekly();
        return jsonResponse(handleRedditWeeklyManifest(data));
      }
      if (rwPath === "/catalog/series/reddit_weekly.json") {
        const data = await loadRedditWeekly();
        return jsonResponse(handleRedditWeeklyCatalog(data, null));
      }
      const rwGenreMatch = rwPath.match(/^\/catalog\/series\/reddit_weekly\/genre=(.+)\.json$/);
      if (rwGenreMatch) {
        const data = await loadRedditWeekly();
        const weekTitle = decodeURIComponent(rwGenreMatch[1]);
        return jsonResponse(handleRedditWeeklyCatalog(data, weekTitle));
      }
      return jsonResponse({ error: "Not found" }, 404);
    }

    const { config, cleanPath } = parseConfig(rawPath);

    if (ROUTE_CONFIGURE.test(cleanPath)) {
      return new NextResponse(HTML_CONFIGURE, {
        status: 200,
        headers: {
          "Content-Type": "text/html; charset=utf-8",
          "Cache-Control": "no-cache, no-store, must-revalidate",
          ...CORS_HEADERS,
        },
      });
    }

    if (ROUTE_BACKGROUND.test(cleanPath)) {
      const imgPath = path.join(process.cwd(), "public", "background.webp");
      const img = await fs.readFile(imgPath);
      return new NextResponse(img, {
        status: 200,
        headers: {
          "Content-Type": "image/webp",
          "Cache-Control": "public, max-age=86400",
          ...CORS_HEADERS,
        },
      });
    }

    if (ROUTE_MANIFEST.test(cleanPath)) {
      return jsonResponse(MANIFEST);
    }

    const catalogMatch = cleanPath.match(ROUTE_CATALOG);
    if (catalogMatch) {
      const movies = await loadMovies();
      return jsonResponse(handleCatalog(movies, config, catalogMatch[1]));
    }

    const metaMatch = cleanPath.match(ROUTE_META);
    if (metaMatch) {
      const movies = await loadMovies();
      return jsonResponse(handleMeta(movies, config, metaMatch[1]));
    }

    return jsonResponse({ error: "Not found" }, 404);
  } catch (err) {
    console.error("Request error:", err);
    return jsonResponse({ error: "Internal server error" }, 500);
  }
}
