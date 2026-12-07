# Daily News Podcast

Generates a ~20-minute daily podcast episode in European Portuguese (pt-PT) with two hosts discussing the previous day's main news. News is fetched from the **Portugal edition** of Google News (worldwide + local), then turned into audio with [notebooklm-py](https://github.com/teng-lin/notebooklm-py). Episodes and the RSS feed files are stored on **Internet Archive**; the public site at **news-podcast.goncaloraposo.com** lists episodes by loading `episodes.json` from Archive in the browser. Use a **Cloudflare redirect** (or similar) from `https://news-podcast.goncaloraposo.com/feed.xml` to the Archive `feed.xml` URL so subscribers use your branded link while `atom:link rel="self"` stays on that same branded URL.

**News source:** The app fetches from **nine** Google News RSS feeds (Portugal edition): the [main top-stories feed](https://news.google.com/rss?hl=pt-PT&gl=PT&ceid=PT:pt), a **Portugal** topic (search), plus World, Business, Technology, Science, Health, Entertainment, and **Sports** (last; same locale). Items are filtered to the previous calendar day in Lisbon time, merged and deduplicated by URL. The text sent to NotebookLM is **plain Markdown** (HTML stripped from RSS descriptions) with one `## N. Title` + summary + source per story, which works better for audio overviews than raw HTML.

## Schedule

- Runs **daily shortly after midnight UTC** via GitHub Actions (see `.github/workflows/daily-podcast.yml` cron). **Cron note**: GitHub Actions uses UTC, not Lisbon time; adjust the schedule if you need a fixed local time year-round (DST shifts the Lisbon offset).

## Environment and secrets

| Variable / Secret | Required | Description |
| --- | --- | --- |
| `NOTEBOOKLM_AUTH_JSON` | Yes (CI) | JSON with cookies from a one-time `notebooklm login`; used in GitHub Actions. |
| `ARCHIVE_ACCESS_KEY` | Yes | Internet Archive S3 access key ([get at archive.org/account/s3.php](https://archive.org/account/s3.php)). |
| `ARCHIVE_SECRET_KEY` | Yes | Internet Archive S3 secret key. |
| `ARCHIVE_ITEM_ID` | No | Archive.org item identifier for the podcast (default: `news-podcast-gonced8`). One item = one show; each episode is a file. |
| `FEED_EMAIL` | No | Email added to the RSS feed (e.g. for Spotify/Apple verification). Set if you plan to submit to Spotify. |
| `FEED_AUTHOR` | No | Author name in the feed (default: feed title). |
| `FEED_CATEGORY` | No | Primary iTunes category (e.g. `News`, `News & Politics`). Default: `News`. |
| `FEED_CATEGORY_SUB` | No | Optional subcategory under the primary category. |
| `FEED_EXPLICIT` | No | Set to `true` if the show contains explicit content; default `false`. |
| `FEED_LINK` | No | Channel `<link>` in RSS (default: `https://news-podcast.goncaloraposo.com`). |
| `FEED_IMAGE` | No | `itunes:image` URL (default: `FEED_LINK/artwork.png`). |
| `FEED_URL` | No | Canonical feed URL for `atom:link rel="self"` (default: `FEED_LINK/feed.xml`). Keep this on your **branded** feed URL even when enclosures point at Archive.org. |
| `EPISODE_DURATION` | No | NotebookLM episode length: `short` or `5` (~5 min), `default`/`medium` (~10 min, default), or `long`/`20` (~20 min; falls back to default for pt-PT). |
| `NEWS_MAX_ARTICLES_PER_FEED` | No | Max articles per topic after dedup (default: 5). Up to this many from each feed (Main, World, …). |

No GNews or other news API key is required; news comes from the public Google News RSS (Portugal edition).

**CI no longer pushes `feed.xml` or `episodes.json` to git.** The workflow uses read-only repository permissions and has two jobs: `prepare` (collect news, generate audio, save it as an artifact) and `publish` (upload audio, publish `episodes.json`, then `feed.xml`). A failed `publish` job can be re-run (**Re-run failed jobs**) without regenerating the audio: identical audio already on Archive.org is skipped and the indexes are re-synced first.

There is no blocking verification after publishing (Archive.org sometimes takes over 30 minutes to serve updated files). Instead, the second daily scheduled run, which finds the episode already published, checks once that the audio, `episodes.json` and `feed.xml` on Archive.org agree, and fails if they do not.

**Article count and order:** We pull from nine feeds (main + Portugal + seven topics), then deduplicate by URL. Articles are ordered **main news first, then topics**; within each feed we keep **Google’s RSS order** (relevance-based, not chronological — Google doesn’t document the exact algorithm). We cap at **5 articles per topic by default** (so up to 45 total); set `NEWS_MAX_ARTICLES_PER_FEED` to change the per-topic cap. The generated Markdown lists each article with its **topic** (e.g. **Tópico:** Main). Results are limited to **pubDate on the previous calendar day in Lisbon**.

**Summaries:** Google News RSS often provides no real summary or only a list of related headlines. When the feed has no usable description we insert “(Resumo não disponível no feed.)”. For richer summaries you’d need a different source (e.g. a paid news API with full snippets).

For **GitHub Actions**, add these as repository secrets: `NOTEBOOKLM_AUTH_JSON`, `ARCHIVE_ACCESS_KEY`, `ARCHIVE_SECRET_KEY`. Set `ARCHIVE_ITEM_ID` (and optional `FEED_*`) as repository **variables** if you override defaults.

### Migrating: seed Internet Archive before the first CI run without tracked feed files

`docs/feed.xml` and `docs/_data/episodes.json` are **not** committed; each run **downloads** them from `https://archive.org/download/<ARCHIVE_ITEM_ID>/` before updating. **Once** (before merging or before the first scheduled run that expects IA), upload the current files:

```bash
news-podcast publish --feed docs/feed.xml --episodes docs/_data/episodes.json
```

Confirm both URLs return HTTP 200. After that, scheduled runs and local `news-podcast run` will download → update → format → publish.

### Cloudflare (branded `/feed.xml`)

Add a **single redirect** on `news-podcast.goncaloraposo.com`: path `/feed.xml` → `https://archive.org/download/<ARCHIVE_ITEM_ID>/feed.xml` (301 or 302). Some browsers or podcast apps may show the Archive URL after following the redirect; that is normal. Keeping **`FEED_URL`** on your branded URL preserves `atom:link rel="self"` for aggregators. Do **not** use registrar “masked” iframe forwarding for the feed (it serves HTML, not RSS).

### Episode list on GitHub Pages (CORS)

The site loads `https://archive.org/download/<item>/episodes.json` via `fetch`. Verify from your real Pages origin that the request succeeds. If Archive blocks your domain, options include a small reverse proxy on the same hostname or (last resort) copying JSON into the repo (duplicates the source of truth).

### Dry-run

- **CLI:** `news-podcast run --dry-run` (or `-n`) — downloads feed artifacts from IA, runs **collect** only; skips NotebookLM, episode upload, and feed append.
- **Actions:** **Run workflow** with **dry_run** enabled — same as above and skips format + `news-podcast publish`.

### Resume a failed run

Every non-dry run keeps `daily-podcast-YYYY-MM-DD` and the post-upload publication state for 7 days. To resume, use **Run workflow**, set `episode_date`, and set `resume_run_id` to the failed run ID. The workflow downloads that run's audio/news artifact, synchronizes the latest public indexes, skips an identical audio file already on Archive.org, and continues from publication. It never replaces the current indexes with the artifact's older copies.

Archive.org `429`/`502`/`503`/`504` and `total_tasks_queued` failures use waits of 1, 2, 4, 8, and 15 minutes. Authentication and validation errors fail immediately.

## Quick start (local)

The project uses **pip + setuptools** (no Poetry). Create a virtual environment with the standard library, then install in editable mode.

1. **Create virtual environment and install**

   ```bash
   cd news-podcast
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -e .
   ```

1. **Local env variables (secrets)**
   Copy the example file and fill in your values. The app loads `.env` automatically when you run it.

   ```bash
   cp .env.example .env
   # Edit .env and set ARCHIVE_ACCESS_KEY, ARCHIVE_SECRET_KEY (and optionally NOTEBOOKLM_AUTH_JSON)
   ```

   Do not commit `.env`.

1. **One-time NotebookLM login** (for local runs without `NOTEBOOKLM_AUTH_JSON`)

   ```bash
   pip install "notebooklm-py[browser]"
   playwright install chromium
   notebooklm login
   ```

   This stores auth in `~/.notebooklm/storage_state.json`.

1. **Export NotebookLM cookies for CI (optional)**\
   For GitHub Actions (or any headless run) you need to set `NOTEBOOKLM_AUTH_JSON` with a JSON string of your Google/NotebookLM session.

   **Easiest:** After running `notebooklm login` once locally, copy the contents of `~/.notebooklm/storage_state.json`. That file is the exact format needed. Set the repo secret `NOTEBOOKLM_AUTH_JSON` to that JSON (as a single line; no newlines). In `.env` you can put the same JSON on one line for local use.

   **Manual export from the browser:** Log in to [NotebookLM](https://notebooklm.google.com) in Chrome, then export cookies for `notebooklm.google.com` and `.google.com`. The JSON must match [notebooklm-py’s expected shape](https://github.com/teng-lin/notebooklm-py): a root object with a `"cookies"` array; each cookie has `name`, `value`, `domain`, `path`, `expires`, `httpOnly`, `secure`, `sameSite`. Required Google cookies include `SID`, `HSID`, `SSID`, `APISID`, `SAPISID`, `__Secure-1PSID`, `__Secure-3PSID`. Extensions like “Export cookie JSON file for Puppeteer” or “Cookies Transfer” can export in JSON; you may need to wrap or rename fields to match the format above. Cookies expire (often after days/weeks), so re-export periodically.

1. **Run**

   ```bash
   python -m news_podcast.main
   # or, after pip install -e .
   news-podcast
   # or explicitly:
   news-podcast run
   ```

   With `.env` in place, the app loads it automatically. It runs the full pipeline: **download feed from IA** → **collect** → **audio** → **upload** → **add-episode** (updates local `docs/feed.xml` and `docs/_data/episodes.json`). In CI, the workflow then formats those files and runs **`news-podcast publish`** to upload them to Archive.org. Locally, after a full run, run `news-podcast publish` (or `make format-json format-xml` then `publish`) if you want to push the updated feed to IA.

## Formatting

Install dev dependencies first:

```bash
make install-dev
```

Available formatters:

- `make format` runs all formatters (Python + Markdown + JSON + XML).
- `make format-py` runs `isort` + `black`.
- `make format-md` runs `mdformat` on markdown files.
- `make format-json` normalizes JSON files (`indent=2`, UTF-8).
- `make format-xml` pretty-prints XML files with XML declaration.

## CLI commands (step-by-step or full pipeline)

You can run the pipeline in one go with `news-podcast run`, or run each step separately:

| Command | Description |
| --- | --- |
| `news-podcast run` | Full pipeline: download `feed.xml` + `episodes.json` from IA → collect → audio → upload → add-episode. Default when no subcommand is given. |
| `news-podcast run --dry-run` | Download from IA + collect only (no audio, upload, or feed changes). |
| `news-podcast publish` | Upload the public indexes to Archive.org. Use `--target episodes`, `--target feed`, or the default `--target all` (JSON first, then XML); `--feed` / `--episodes` override paths. |
| `news-podcast collect` | Fetch news for a date, decode Google News links, write `episodes/news-{date}.md`. |
| `news-podcast audio` | Generate audio from a markdown file using NotebookLM. Use `--date YYYY-MM-DD` or `--input PATH` and optional `--output PATH`. With `--date` and no `--output`, the file is renamed to `episodes/{date}_{slug}.m4a` from the NotebookLM artifact title, and `episodes/{date}.meta.json` stores the lossless feed title for `upload`. |
| `news-podcast upload` | Upload a local audio file to Archive.org and **add or update** the episode in the feed. Episode title: `feed_title` from `episodes/{date}.meta.json` if present; else derived from the filename; else from the first article headline. Use `--episodes-dir` if not `./episodes`. If an episode for that date already exists without a URL (e.g. from `add-episode`), it is updated with the URL. |
| `news-podcast add-episode` | **Only add** an episode to the list (no upload). Pass a **file** (e.g. `episodes/news-{date}.md`) to derive title/date and load articles from the markdown, or use `--date` and `--title`. Optional `--url`; if omitted, adds a placeholder—run `upload` later to set the URL. Optional: `--articles-json` (fallback if articles can’t be parsed from the markdown), `--description`, `--length`, `--duration`, `--docs-dir`. |

### Examples (step-by-step)

```bash
# 1. Collect news for a date (default: previous day)
news-podcast collect
news-podcast collect --date 2026-02-26

# 2. Generate audio from the markdown produced by collect (renames to
#    episodes/2026-02-26_<artifact_slug>.m4a and writes episodes/2026-02-26.meta.json)
news-podcast audio --date 2026-02-26
# or fixed output path (no rename / no meta): --input ... --output episodes/custom.m4a

# 3. Upload the audio and add/update the episode in the feed (use the path after rename)
news-podcast upload episodes/2026-02-26_<artifact_slug>.m4a --date 2026-02-26

# 4. Or add the episode first (no URL), then upload later to set the URL
news-podcast add-episode episodes/2026-02-26.mp3 --date 2026-02-26 \
  --articles-json path/to/articles.json
# Then upload the same file; the existing episode for that date will get the URL
news-podcast upload episodes/2026-02-26.mp3 --date 2026-02-26
# Or add with URL if you already uploaded:
news-podcast add-episode --url "https://archive.org/download/..." --date 2026-02-26 \
  --title "Notícias de 2026-02-26"
```

### Upload a local file and add it to the feed

`upload` uploads the file and adds or updates the episode in the feed:

```bash
news-podcast upload path/to/episode.m4a --date 2026-02-24
# With custom docs dir: --docs-dir docs
```

### Add an episode without uploading (placeholder, then upload later)

`add-episode` only adds to the list; it does **not** upload. You can add with or without a URL:

```bash
# Add with title/date from file, no URL (placeholder)
news-podcast add-episode path/to/episode.m4a --date 2026-02-24 \
  --articles-json path/to/articles.json
# Later: upload the file; the placeholder for that date will get the URL
news-podcast upload path/to/episode.m4a --date 2026-02-24

# Add with URL (already uploaded); optional --duration for itunes:duration (e.g. 300 or 5:00)
news-podcast add-episode --url "https://archive.org/download/..." --date 2026-02-24 \
  --title "2026-02-24 Your title" --duration 5:30
```

- **upload:** Uploads to Archive.org and adds a new episode or updates an existing episode (same date, no URL) with the enclosure URL.
- **add-episode with file:** Uses the file only to derive title/date; does not upload. Add `--url` to set the enclosure URL, or omit it to add a placeholder and run `upload` later.
- **add-episode without file:** Requires `--date` and `--title`. Optional `--url`; omit to add a placeholder.

Requires `ARCHIVE_ACCESS_KEY` and `ARCHIVE_SECRET_KEY` (e.g. in `.env`) when uploading (file or `upload` command).

## RSS and GitHub Pages

- The public subscribe URL is **<https://news-podcast.goncaloraposo.com/feed.xml>** (redirect to Archive as above). The generated XML follows the **Spotify Podcast Delivery Specification** and Apple Podcasts requirements (itunes:category, itunes:explicit, itunes:duration, itunes:episodeType, atom:link self, XML declaration).
- **Artwork:** Use a square image (e.g. `artwork.png`) at **1400×1400–3000×3000 px** (JPEG or PNG, HTTPS) for best compatibility with Spotify and Apple. Set **`FEED_IMAGE`** if the image is not at `FEED_LINK/artwork.png`.
- Article links in episode descriptions are decoded from Google News redirect URLs to the original publisher URLs using [googlenewsdecoder](https://github.com/SSujitX/google-news-url-decoder).
- **Local preview:** Run `make preview` to serve the site at <http://localhost:4000>. Requires **Ruby 3.0+** (e.g. `brew install ruby` then use that Ruby’s `gem`/`bundle`, or install via [rbenv](https://github.com/rbenv/rbenv)). Ensure `docs/feed.xml` and `docs/_data/episodes.json` exist locally (download from IA or copy) so the pipeline and Jekyll-related tooling behave as expected; the episode **list** on the home page is loaded in the browser from Archive using `archive_item_id` and `podcast_feed_url` in `docs/_config.yml`.
- GitHub Pages is enabled from the `docs/` folder. The custom domain `news-podcast.goncaloraposo.com` is set in repo Settings → Pages; add a CNAME record in your DNS pointing to `goncaloraposo.github.io`. A `CNAME` file in `docs/` keeps the domain across builds.

## Spotify

1. **Add your email to the feed** (required for Spotify to verify ownership). Set `FEED_EMAIL` in `.env` (e.g. the same email as your Spotify account), then regenerate the feed (run the pipeline or `upload` so local `docs/feed.xml` is rewritten) and run **`news-podcast publish`** so Internet Archive serves the updated feed. Wait at least 15 minutes after the feed is live.
1. **Submit the podcast**: Go to [Spotify for Podcasters → Submit](https://podcasters.spotify.com/dash/submit), sign in, and paste your feed URL: **<https://news-podcast.goncaloraposo.com/feed.xml>**
1. **Verify**: Spotify will email you an 8-digit code; enter it in the submission form.
1. **Complete**: Choose category (e.g. News), language (Portuguese), country, then Submit. New episodes will appear on Spotify automatically; no need to resubmit.

## License

GPL-3.0 (see [LICENSE](LICENSE)).
