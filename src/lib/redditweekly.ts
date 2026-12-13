import fs from "node:fs/promises";
import path from "node:path";

export const RW_CACHE_MAX_AGE = 1200; // 20 minutes

export interface WeeklyShow {
  show_title: string;
  imdb_id: string;
  network?: string | null;
  mentions: number;
  rank?: number;
}

export interface RedditWeeklyPayload {
  updated_at?: string;
  weeks: string[];
  shows_by_week: Record<string, WeeklyShow[]>;
}

export async function loadRedditWeekly(): Promise<RedditWeeklyPayload> {
  const remoteUrl = process.env.REDDITWEEKLY_DATA_URL?.trim();

  if (remoteUrl) {
    try {
      const res = await fetch(remoteUrl, {
        next: { revalidate: RW_CACHE_MAX_AGE },
        headers: { "User-Agent": "RedditWeekly-Amplify/1.0" },
      });
      if (res.ok) {
        const data = (await res.json()) as RedditWeeklyPayload;
        if (Array.isArray(data.weeks) && data.shows_by_week) {
          return data;
        }
      }
    } catch (err) {
      console.error("Failed to fetch REDDITWEEKLY_DATA_URL, falling back to local:", err);
    }
  }

  const localPath = path.join(process.cwd(), "data", "redditweekly.json");
  const raw = await fs.readFile(localPath, "utf-8");
  return JSON.parse(raw) as RedditWeeklyPayload;
}

export function handleRedditWeeklyManifest(data: RedditWeeklyPayload) {
  return {
    id: "org.reddit.weekly.tv.mentions",
    version: "1.1.0",
    name: "Reddit Weekly",
    description: "Weekly catalogs of the most discussed television series on r/television.",
    resources: ["catalog"],
    types: ["series"],
    idPrefixes: ["tt"],
    catalogs: [
      {
        id: "reddit_weekly",
        name: "Reddit Weekly",
        type: "series",
        extra: [
          {
            name: "genre",
            isRequired: true,
            options: data.weeks || [],
          },
        ],
      },
    ],
  };
}

export function handleRedditWeeklyCatalog(
  data: RedditWeeklyPayload,
  targetWeek?: string | null
) {
  const weeks = data.weeks || [];
  if (weeks.length === 0) {
    return { metas: [] };
  }

  const week = targetWeek || weeks[0];
  if (!weeks.includes(week)) {
    return { metas: [] };
  }

  const shows = data.shows_by_week[week] || [];
  const metas = shows.map((s) => {
    const genres = s.network ? [s.network, week] : [week];
    return {
      id: s.imdb_id,
      name: s.show_title,
      type: "series",
      poster: `https://images.metahub.space/poster/medium/${s.imdb_id}/img`,
      description: `Discussed on Reddit with ${s.mentions} mentions. Network: ${s.network || "Unknown"}.`,
      genres,
    };
  });

  return { metas };
}
