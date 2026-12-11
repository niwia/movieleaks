# MovieLeaks Stremio Addon (AWS Amplify + GitHub Actions)

Serverless Stremio addon for `r/movieleaks` designed to run on the **AWS Amplify Basic ($0/month)** plan with **GitHub Actions** handling the 2-hour scrape.

## Setup Steps

### 1. Push to GitHub
Create a new GitHub repository (public or private—public is easiest for `MOVIES_DATA_URL`) and push this folder:
```bash
git init
git add .
git commit -m "Initial MovieLeaks Amplify migration"
git branch -M main
git remote add origin https://github.com/<YOUR_USER>/<YOUR_REPO>.git
git push -u origin main
```

### 2. Add GitHub Secrets (for the 2-hour scraper)
In your GitHub repo go to **Settings → Secrets and variables → Actions → New repository secret** and add:
- `REDDIT_CLIENT_ID`
- `REDDIT_CLIENT_SECRET`
- `REDDIT_USER_AGENT` *(optional)*

Test it manually under **Actions → Scrape r/movieleaks → Run workflow**.

### 3. Deploy to AWS Amplify
1. Open **AWS Amplify Console** → **Create new app** → **GitHub** → select your repo & `main` branch.
2. Amplify will auto-detect `amplify.yml` and Next.js SSR.
3. Under **Hosting → Environment variables**, add:
   - `MOVIES_DATA_URL` = `https://raw.githubusercontent.com/niwia/movieleaks/main/data/movies.json`
   *(This lets Amplify fetch fresh movies every 20 minutes without needing a rebuild!)*
4. **Important (to save Amplify build minutes):**
   In **App settings → Build settings → Edit**, or **Branch settings**, disable auto-build on `data/movies.json` commits (or rely on `[skip ci]` in `.github/workflows/scrape.yml`, which Amplify respects).
5. Deploy! Once live, your Stremio addon URL is:
   - Configure page: `https://<your-amplify-domain>/configure`
   - Manifest: `https://<your-amplify-domain>/manifest.json`
