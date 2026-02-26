# Daily News Podcast

Generates a ~20-minute daily podcast episode in European Portuguese (pt-PT) with two hosts discussing the previous day's main news. News is fetched from the **Portugal edition** of Google News (worldwide + local), then turned into audio with [notebooklm-py](https://github.com/teng-lin/notebooklm-py). Episodes are uploaded to **Archive.org** (free, unlimited storage and bandwidth) and the podcast RSS feed is served from GitHub Pages at **news-podcast.goncaloraposo.com**.

**News source:** The app fetches from **nine** Google News RSS feeds (Portugal edition): the [main top-stories feed](https://news.google.com/rss?hl=pt-PT&gl=PT&ceid=PT:pt), a **Portugal** topic (search), plus World, Business, Technology, Science, Health, Entertainment, and **Sports** (last; same locale). Items are filtered to the previous calendar day in Lisbon time, merged and deduplicated by URL. The text sent to NotebookLM is **plain Markdown** (HTML stripped from RSS descriptions) with one `## N. Title` + summary + source per story, which works better for audio overviews than raw HTML.

## Schedule

- Runs **daily at 1am Lisbon time** (Europe/Lisbon) via GitHub Actions.
- **Cron note**: GitHub Actions uses UTC. The workflow is set to `0 1 * * *` (1am UTC), which is 1am Lisbon in winter and **2am Lisbon in summer** (DST). Adjust the cron if you need strict 1am year-round (e.g. use a timezone-aware scheduler like cron-job.org).

## Environment and secrets

| Variable / Secret        | Required | Description |
|--------------------------|----------|-------------|
| `NOTEBOOKLM_AUTH_JSON`   | Yes (CI) | JSON with cookies from a one-time `notebooklm login`; used in GitHub Actions. |
| `ARCHIVE_ACCESS_KEY`      | Yes      | Internet Archive S3 access key ([get at archive.org/account/s3.php](https://archive.org/account/s3.php)). |
| `ARCHIVE_SECRET_KEY`      | Yes      | Internet Archive S3 secret key. |
| `ARCHIVE_ITEM_ID`        | No       | Archive.org item identifier for the podcast (default: `news-podcast-goncaloraposo`). One item = one show; each episode is a file. |
| `FEED_EMAIL`             | No       | Email added to the RSS feed (e.g. for Spotify/Apple verification). Set if you plan to submit to Spotify. |
| `EPISODE_DURATION`       | No       | NotebookLM episode length: `short` or `5` (~5 min), `default`/`medium`, `long` or `20` (~20 min, default). |
| `NEWS_MAX_ARTICLES_PER_FEED` | No  | Max articles per topic after dedup (default: 10). Up to this many from each feed (Main, World, …). |
| `GITHUB_TOKEN`           | Yes (CI) | Default workflow token; needs repo write to push `feed.xml` and `episodes.json`. |

No GNews or other news API key is required; news comes from the public Google News RSS (Portugal edition).

**Article count and order:** We pull from nine feeds (main + Portugal + seven topics), then deduplicate by URL. Articles are ordered **main news first, then topics**; within each feed we keep **Google’s RSS order** (relevance-based, not chronological — Google doesn’t document the exact algorithm). We cap at **10 articles per topic by default** (so up to 90 total); set `NEWS_MAX_ARTICLES_PER_FEED` to change the per-topic cap. The generated Markdown lists each article with its **topic** (e.g. **Tópico:** Main). Results are limited to **pubDate on the previous calendar day in Lisbon**.

**Summaries:** Google News RSS often provides no real summary or only a list of related headlines. When the feed has no usable description we insert “(Resumo não disponível no feed.)”. For richer summaries you’d need a different source (e.g. a paid news API with full snippets).

For **GitHub Actions**, add these as repository secrets: `NOTEBOOKLM_AUTH_JSON`, `ARCHIVE_ACCESS_KEY`, `ARCHIVE_SECRET_KEY`, and optionally `ARCHIVE_ITEM_ID`. The workflow uses the default `GITHUB_TOKEN` to push updated `docs/` (feed and episodes) after each run.

## Quick start (local)

The project uses **pip + setuptools** (no Poetry). Create a virtual environment with the standard library, then install in editable mode.

1. **Create virtual environment and install**

   ```bash
   cd news-podcast
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -e .
   ```

2. **Local env variables (secrets)**
   Copy the example file and fill in your values. The app loads `.env` automatically when you run it.

   ```bash
   cp .env.example .env
   # Edit .env and set ARCHIVE_ACCESS_KEY, ARCHIVE_SECRET_KEY (and optionally NOTEBOOKLM_AUTH_JSON)
   ```

   Do not commit `.env`.

3. **One-time NotebookLM login** (for local runs without `NOTEBOOKLM_AUTH_JSON`)

   ```bash
   pip install "notebooklm-py[browser]"
   playwright install chromium
   notebooklm login
   ```

   This stores auth in `~/.notebooklm/storage_state.json`.

4. **Export NotebookLM cookies for CI (optional)**  
   For GitHub Actions (or any headless run) you need to set `NOTEBOOKLM_AUTH_JSON` with a JSON string of your Google/NotebookLM session.

   **Easiest:** After running `notebooklm login` once locally, copy the contents of `~/.notebooklm/storage_state.json`. That file is the exact format needed. Set the repo secret `NOTEBOOKLM_AUTH_JSON` to that JSON (as a single line; no newlines). In `.env` you can put the same JSON on one line for local use.

   **Manual export from the browser:** Log in to [NotebookLM](https://notebooklm.google.com) in Chrome, then export cookies for `notebooklm.google.com` and `.google.com`. The JSON must match [notebooklm-py’s expected shape](https://github.com/teng-lin/notebooklm-py): a root object with a `"cookies"` array; each cookie has `name`, `value`, `domain`, `path`, `expires`, `httpOnly`, `secure`, `sameSite`. Required Google cookies include `SID`, `HSID`, `SSID`, `APISID`, `SAPISID`, `__Secure-1PSID`, `__Secure-3PSID`. Extensions like “Export cookie JSON file for Puppeteer” or “Cookies Transfer” can export in JSON; you may need to wrap or rename fields to match the format above. Cookies expire (often after days/weeks), so re-export periodically.

5. **Run**

   ```bash
   python -m news_podcast.main
   # or, after pip install -e .
   news-podcast
   ```

   With `.env` in place, the app loads it automatically. It fetches news for the previous day (Lisbon), writes the aggregated news text to `episodes/news-YYYY-MM-DD.md` (for inspection; same content fed to NotebookLM), generates the episode with NotebookLM, uploads to Archive.org, and updates the RSS feed in `docs/`. In GitHub Actions, a separate workflow step commits and pushes `docs/feed.xml` and `docs/episodes.json`.

## Upload a local file to the feed

To add an existing MP3 (e.g. one you generated or edited locally) to Archive.org and the podcast feed without running the full pipeline:

```bash
news-podcast upload path/to/episode.mp3
```

- **Episode date:** Inferred from the filename if it is `YYYY-MM-DD.mp3`; otherwise today. Override with `--date YYYY-MM-DD`.
- **Title / description:** Default to "Notícias de YYYY-MM-DD" and the standard description. Override with `--title "..."` and `--description "..."`.
- **Docs directory:** Default is `docs/` in the repo root. Override with `--docs-dir /path/to/docs`.

Example with options:

```bash
news-podcast upload episodes/2026-02-24.mp3 --date 2026-02-24 --title "Notícias de 24 de fevereiro"
```

Requires `ARCHIVE_ACCESS_KEY` and `ARCHIVE_SECRET_KEY` (e.g. in `.env`).

## RSS and GitHub Pages

- The podcast RSS feed is at **<https://news-podcast.goncaloraposo.com/feed.xml>** (or the path you set in `docs/`).
- Article links in episode descriptions are decoded from Google News redirect URLs to the original publisher URLs using [googlenewsdecoder](https://github.com/SSujitX/google-news-url-decoder).
- GitHub Pages is enabled from the `docs/` folder. The custom domain `news-podcast.goncaloraposo.com` is set in repo Settings → Pages; add a CNAME record in your DNS pointing to `goncaloraposo.github.io`. A `CNAME` file in `docs/` keeps the domain across builds.

## Spotify

1. **Add your email to the feed** (required for Spotify to verify ownership). Set `FEED_EMAIL` in `.env` (e.g. the same email as your Spotify account), then regenerate the feed (run the pipeline or upload a file so `docs/feed.xml` is rewritten). Commit and push so GitHub Pages serves the updated feed. Wait at least 15 minutes after the feed is live.
2. **Submit the podcast**: Go to [Spotify for Podcasters → Submit](https://podcasters.spotify.com/dash/submit), sign in, and paste your feed URL: **https://news-podcast.goncaloraposo.com/feed.xml**
3. **Verify**: Spotify will email you an 8-digit code; enter it in the submission form.
4. **Complete**: Choose category (e.g. News), language (Portuguese), country, then Submit. New episodes will appear on Spotify automatically; no need to resubmit.

## License

GPL-3.0 (see [LICENSE](LICENSE)).
