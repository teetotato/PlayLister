# PlayLister plan

> Agent: read this entire file before doing anything. It is the source of truth for this project.
> After finishing work, update Task statuses and add a Session Log entry. Do not mark a task Done until its acceptance criteria pass.

## Meta
- Status: Core built and working (165 tests pass; 4 live videos fully matched, 50 songs). The UI was checked in a browser by the user and works. Remaining: first git commit (T-019, needs the user's go-ahead) and the long-mix rate-limit test (T-020, needs a URL).
- Plan created: 2026-10-29
- Last updated: 2026-10-29
- Last synced commit: f0be8a2 (initial commit on `master`; remote `origin` = https://github.com/teetotato/PlayLister, private)
- Current phase: P0 to P4 done; P5 follow-up: T-017, T-018, T-021 to T-026 done; T-019 and T-020 open

## 1. Overview
PlayLister is a local web app for one user. The user pastes a YouTube video URL (a single song, a DJ mix, or a compilation). PlayLister finds every song in that video and shows one row per song with the song name, artist, album (if any), release date, and a direct Apple Music link. It does NOT create Apple Music playlists (the user has no MusicKit token / Apple Developer account); the deliverable is a list of links. Songs are identified from text YouTube already exposes (its structured "Music" section in the description, chapters/description tracklists, comments, the video title), never from audio.

## 2. Goals and Success Criteria
- Run locally with `uvicorn`, open `http://127.0.0.1:8000`, paste a YouTube URL, click a button, see results.
- Each result row shows: album cover, song name, artist, album (omitted when none) with the release year (the API still returns the full `YYYY-MM-DD`; D-025), and an "Open in Apple Music" link that opens the song on Apple Music.
- Songs are extracted from YouTube's "Music" section when present. Chapters/description tracklists, then comments, then the title are used as described in section 5.
- Wrong or doubtful matches are visible: fuzzy matches show a "low confidence" badge; songs found in the video but not found on Apple Music still appear, labelled "Not found on Apple Music", with the original text.
- Works on the three test videos in section 6 without unhandled errors (T-015).
- No Apple Developer account, no paid API, no API keys required to run.

## 3. Non-Goals
Do NOT build any of these:
- Audio fingerprinting or any audio download (decided: scrapped by the user). No `ffmpeg`, no ACRCloud/AudD/Shazam.
- Creating or editing playlists in Apple Music (no MusicKit, no developer token, no user token).
- Export or copy features (no "copy all links", no .txt/.csv/.m3u download). Only per-song direct links.
- LLM / Claude parsing of text (regex only in v1).
- Accounts, login, database, saved history. Each request is independent.
- Playlist URLs, channel URLs, or non-YouTube inputs. One video URL per request.
- A "source" label in the UI (the API may include it for debugging; do not render it).
- Hosting/deployment. Local only; bind to `127.0.0.1`.
- A frontend framework or build step.

## 4. Tech Stack and Constraints
- Python 3.11+ (installed: 3.12.10, per-user via winget). Windows 11, PowerShell. If `py` is not found in a terminal opened before the install, open a new terminal.
- Backend: FastAPI + uvicorn. Why: small, async, single language for server and matching logic.
- YouTube data: `yt-dlp` (as a library, not CLI) for title, description, chapters, comments; `httpx` to fetch the watch page HTML for the "Music" section (`ytInitialData`). Both are unofficial and can break; see Risks.
- Apple Music matching: iTunes APIs (free, no key). (1) `https://itunes.apple.com/search` with `entity=musicArtist` to find the artist; (2) `https://itunes.apple.com/lookup?id=<artistId>&entity=song&limit=200` for the artist's own songs; (3) fallback `search` with `media=music`, `entity=song`, `country`, `limit=25`. Response fields used: `artistId`, `trackName`, `artistName`, `collectionName`, `releaseDate`, `trackViewUrl`. See D-018.
- Fuzzy matching: `rapidfuzz`.
- Frontend: one static `index.html` + `app.js` + `style.css`, vanilla JS, served by FastAPI `StaticFiles`.
- Tests: `pytest`. Tests must run offline (use saved fixtures and `httpx.MockTransport`); network use is limited to the spike and the E2E script.
- Security: build the YouTube URL yourself from the validated 11-character video ID. Never fetch a user-supplied URL directly (prevents SSRF). Reject any host that is not youtube.com, www.youtube.com, m.youtube.com, music.youtube.com, or youtu.be. Escape all text rendered in HTML (use `textContent`, never `innerHTML`, for song data).
- Personal local use only. Scraping YouTube pages is a grey area under YouTube's ToS; do not add features that distribute or host this.
- Never commit secrets. v1 needs none.

## 5. Architecture

### Pipeline
```
URL -> parse_video_id -> fetch_video (title, description, chapters, Music section)
    -> find_songs (source priority below) -> match_all (iTunes Search) -> PlaylistResult JSON -> UI
```

### Song source priority (decided; revised by D-028)
1. **Music section**: YouTube's structured "Music" section from `ytInitialData` (song, artist, album, cover, original video). Always attempted. YouTube shows at most `MUSIC_SECTION_CAP` (10) songs.
2. **`Artist - Title` tracklist** in the description text and chapter titles. Always attempted. If it yields songs, it is the base and Music-section songs not already present are appended (step 6); nothing else is consulted.
3. Otherwise (no such tracklist), compute the **title-only list** from description lines and chapter titles (`00:56 Song Title`; only when the video has a Music section; D-019).
4. **Comments** (pinned first, then the uploader's own, then top comments, capped at `PLAYLISTER_COMMENT_LIMIT`) are fetched when there is no Music section, or title-only lines exist (auto-generated chapters can be wrong), or the Music section is full (>= 10 songs, so more probably exist). The first comment with a tracklist wins: `Artist - Title` lines from any comment (numbered lists like `01 Artist - Title 00:01` are understood); title-only lines (`01 Title 00:01`) only from the pinned or uploader's comment and only with a Music section. It replaces the title-only list from step 3.
5. If no comment qualified: use the title-only list from step 3, else the Music section alone, else the **title parse** (`Artist - Title (Official Video)`).
6. Merge with the Music section: the tracklist/comment order is the base, Music-section songs not already present are appended. De-duplicate (fuzzy ratio >= 90) on normalised `artist title` in both orders, with and without bracketed text; entries without an artist are compared by title only. On a duplicate the Music-section artist/title/album/cover/video link win and the tracklist timestamp is kept (D-014). Title-only lists get the artist all Music-section songs share, flagged `artist_inferred` (D-019, D-027); with several artists they stay artist-less (`artist_unknown`, D-026).
7. If still zero: return an empty list. The UI says "No songs found in this video."

### Data model (pydantic, `app/models.py`)
- `FoundSong`: `artist: str | None`, `title: str`, `album: str | None`, `source: "music_section" | "description" | "chapters" | "comment" | "title"`, `timestamp_s: int | None`, `youtube_url: str | None` (the original recording's own YouTube video, built by `music_section.py` from the card's validated 11-character video id; only Music-section songs have it, and a few cards have none; D-024), `image_url: str | None` (the card's cover art, only from `*.googleusercontent.com`, resized with `=s200-c`; YouTube's generic placeholder icon is ignored; D-025).
- `Track`: `found: FoundSong`, `status: "matched" | "low_confidence" | "not_found" | "artist_unknown"`, `score: float`, `track_name`, `artist_name`, `album_name`, `release_date` (YYYY-MM-DD string or null), `apple_url`, `artwork_url` (Apple cover art of the matched release, only from `*.mzstatic.com`, enlarged from 100x100 to 200x200; all nullable when `not_found`).
- `PlaylistResult`: `video_id`, `video_title`, `tracks: list[Track]`.

### Matching rules (`app/apple.py`)
- Normalise: lowercase, strip accents, remove bracketed noise like `(Official Video)`, `[HD]`, `(Lyrics)`, `(Audio)`, remove `feat./ft./featuring` clauses for the search term only, collapse whitespace.
- Songs without an artist are never looked up: status `artist_unknown`, score 0, no Apple fields, no iTunes request (D-026). Search term for the others: `"{artist} {title}"`.
- Candidate source order (D-018): (1) if an artist is present, resolve the artist (`entity=musicArtist`, first result with name ratio >= 90; if the artist field finds none, try the title field, since tracklists may be `Title - Artist`) and score that artist's own songs from `lookup` (covers cannot appear there); (2) only if the best score is below `MATCH_THRESHOLD`, text search `"{artist} {title}"` (`"{title}"` if no artist) and keep the better result; (3) if still below `LOW_THRESHOLD` and an artist is present, text search `"{title}"` only. Responses are cached per (url, params) for the process, concurrency is capped at 3, 403/429/5xx/timeouts retry with backoff.
- Score each candidate: `0.6 * title_ratio + 0.4 * artist_ratio`, both orders (artist/title and swapped), keep the higher. `title_ratio` is whole-string `fuzz.ratio` (also compared with brackets, `feat.` clauses and a trailing ` - Remastered`-style suffix removed); it must be >= `MIN_TITLE_RATIO` (80) or the candidate scores 0, and below `EXACT_TITLE_RATIO` (90) the score is capped under `MATCH_THRESHOLD`, so the song is at most `low_confidence` (D-027). `artist_ratio` is `fuzz.ratio` and must be >= `MIN_ARTIST_RATIO` (60) when an artist is known, else the candidate scores 0 (D-023); a collaboration also matches through any one of its names, discounted x0.97 so a solo credit wins.
- Version penalties (D-018), unless the found text itself contains the word: -40 for cover/tribute/karaoke/instrumental/piano/lullaby/string quartet/etc. words in the candidate's track, artist or album; -10 for live/remix/acoustic/demo/radio edit etc.
- Status: score >= `MATCH_THRESHOLD` (85) -> `matched`; >= `LOW_THRESHOLD` (65) -> `low_confidence`; else `not_found`. Both thresholds are `(assumed)`; they are constants in `app/config.py` and were left unchanged after T-015.
- If the Music section supplied an album, add a +5 score bonus to a candidate whose `collectionName` fuzzy-matches (ratio >= 80); ranking uses the uncapped score, the reported `score` is capped at 100.
- `release_date`: take `releaseDate` (e.g. `2019-03-01T08:00:00Z`) and keep the date part only.
- `apple_url`: use `trackViewUrl` as returned.

### HTTP API
- `GET /api/health` -> `{"ok": true}`.
- `POST /api/playlist` body `{"url": "<youtube url>"}` -> `PlaylistResult` JSON. Errors: 400 invalid/unsupported URL; 404 video unavailable (private, removed, age-restricted, region-blocked); 502 YouTube could not be fetched or parsed; 504 the request took longer than `PLAYLISTER_REQUEST_TIMEOUT` (D-021); 500 unexpected error (message never contains internals). Successful results are cached per video id (D-022). Error body: `{"error": "<human readable message>"}`. A video with no songs returns 200 and `tracks: []`.
- `GET /` serves the UI.

### UI (`app/static/`)
- Input `id="url-input"`, button `id="go-btn"`, results container `id="results"`.
- While waiting, show "Finding songs..." and disable the button.
- Header after success: video title and "N songs".
- One row per track: a 64px cover image on the left (`track.artwork_url`, else `found.image_url`, else a grey placeholder; only https images from `*.mzstatic.com` or `*.googleusercontent.com`; `alt=""`, `loading=lazy`, `referrerPolicy=no-referrer`; a failed load turns into the placeholder), then song name (Apple's `track_name` when matched, else the original title), artist, one muted line `album · year` (year = first 4 characters of `release_date`; album or year omitted when missing), and a link "Open in Apple Music" (`target="_blank" rel="noopener"`). `low_confidence` rows get a visible "Low confidence" badge. `not_found` rows show the original text and "Not found on Apple Music" with no Apple link. `artist_unknown` rows show the song name, `At m:ss in the video` (from `found.timestamp_s`), a cover placeholder and "Artist not listed, so no Apple Music link"; the header count then reads `N songs (K without an artist, so no link)` (D-026). When `found.youtube_url` is present (and starts with `https://www.youtube.com/watch?v=`), every row, including `not_found` rows, also shows a secondary link "Listen on YouTube" (D-024).
- Errors are shown inline in plain language from the API `error` field.

### Directory layout (as built; project root is the folder containing this file)
```
PlayLister plan.md
README.md
requirements.txt
pytest.ini         # testpaths = tests, pythonpath = .
.gitignore
app/
  __init__.py
  config.py        # env + thresholds + timeout/TTL
  cache.py         # TTLCache (result cache)
  models.py
  youtube.py       # parse_video_id, fetch_video, fetch_comments
  resolve.py       # find_songs (source priority)
  apple.py         # normalise, iTunes search, match_song, match_all
  main.py          # FastAPI app, routes, static mount
  sources/
    __init__.py
    music_section.py
    tracklist.py
    title.py
  static/
    index.html
    app.js
    style.css
scripts/
  spike_music_section.py
  e2e.py
docs/
  spike-music-section.md
  e2e-results.md
tests/
  conftest.py      # clears the iTunes cache and zeroes backoff for every test
  fixtures/        # <id>_music_section.json, <id>_description.txt, <id>_chapters.json, itunes_*.json
  test_*.py
```

## 6. Conventions
- Test videos (contents documented in `docs/spike-music-section.md` and `docs/e2e-results.md`). Strip extra URL params like `&t=`:
  - `https://www.youtube.com/watch?v=sunRCbqQ1CM` (id `sunRCbqQ1CM`): multi-artist DJ mix, title-only chapters; 23 rows: 10 matched Music-section songs plus 13 `artist_unknown` chapter titles (D-026).
  - `https://www.youtube.com/watch?v=21dqyBIyDwo` (id `21dqyBIyDwo`): `Title - Artist` description; 16 songs.
  - `https://www.youtube.com/watch?v=rCagqfufIVk&t=354s` (id `rCagqfufIVk`): Tame Impala, title-only tracklist; 15 songs.
  - `https://www.youtube.com/watch?v=ffjjhRSd7Cw` (id `ffjjhRSd7Cw`): Daniel Caesar playlist from the user; YouTube's auto chapters are wrong, the pinned comment lists 36 songs; result 36/36 matched (D-027, D-028). Fixtures saved (`ffjjhRSd7Cw_*`).
  - `https://www.youtube.com/watch?v=P6E5mLWj61Y` (id `P6E5mLWj61Y`): Frank Ocean, Music section only; 9 songs; the regression case for covers (D-018); fixtures and recorded iTunes responses in `tests/fixtures/` (T-021).
- Writing code from the shell: heredocs and `python - <<EOF` snippets have turned `\b` into a backspace character, silently breaking regexes. Write code with the Write/Edit tools and check with `grep -c $'\x08' -r app tests scripts --include=*.py` (must print only zeros).
- Style: PEP 8, type hints on all public functions, small modules as in the layout above. Names in `snake_case`; no unused code.
- Commits: imperative present tense, one task per commit where practical, message starts with the task ID (e.g. `T-008: parse tracklists with regex`).
- Setup (PowerShell, from project root):
  - `py -m venv .venv`
  - `.\.venv\Scripts\Activate.ps1`
  - `pip install -r requirements.txt`
- Run: `uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`
- Test: `pytest -q`
- Update yt-dlp when YouTube changes break extraction: `pip install -U yt-dlp`.
- Environment variables (names only; all optional with defaults in `app/config.py`):
  - `PLAYLISTER_COUNTRY` (default `US`, iTunes storefront)
  - `PLAYLISTER_COMMENT_LIMIT` (default `100`)
  - `PLAYLISTER_MATCH_THRESHOLD` (default `85`)
  - `PLAYLISTER_LOW_THRESHOLD` (default `65`)
  - `PLAYLISTER_REQUEST_TIMEOUT` (default `90`, seconds for a whole `/api/playlist` request)
  - `PLAYLISTER_RESULT_TTL` (default `600`, seconds a finished result is cached; `0` disables)
- Tests must not hit the network. Fixtures go in `tests/fixtures/`. Fixtures captured from real videos should contain only the extracted pieces (the Music-section subtree, description text, chapters), not full page HTML.

## 7. Phases and Timeline

| Phase | Goal | Exit criteria | Size | Target |
|---|---|---|---|---|
| P0 Setup | Repo, venv, skeleton, health endpoint | `pytest` passes; `/api/health` returns ok | S | n/a |
| P1 Spike | Prove the YouTube "Music" section can be extracted; capture fixtures | `docs/spike-music-section.md` has a verdict per test video; fixtures saved | S | n/a |
| P2 Core | URL parsing, fetch, all song sources, orchestrator, Apple matching | All unit tests pass offline; `find_songs` + `match_all` work on test fixtures | L | n/a |
| P3 Web | API route and UI | Paste a test URL in the browser, see correct rows | M | n/a |
| P4 Verify | E2E on the test videos, tune thresholds, README | `docs/e2e-results.md` written; README commands verified | S | n/a |
| P5 Follow-up | Fixes and extensions found by real use (covers, title-only tracklists); housekeeping | T-017, T-018, T-021 to T-024 done; T-019, T-020 closed | S | n/a |

## 8. Tasks

### P0 Setup

- [x] **T-001 · Initialise repo and Python environment** — Status: Done
  - Depends on: none
  - Details: In the project root run `git init`. Create `.gitignore` (`.venv/`, `__pycache__/`, `.pytest_cache/`, `.env`). Run `py --version`; if < 3.11 record the version in Open Questions and continue with the installed version if >= 3.9. Create `.venv`. Create `requirements.txt` with: `fastapi`, `uvicorn[standard]`, `httpx`, `yt-dlp`, `rapidfuzz`, `pytest`. Install them.
  - Acceptance: `.\.venv\Scripts\python -c "import fastapi, httpx, yt_dlp, rapidfuzz, pytest"` exits 0. `git status` runs without error.

- [x] **T-002 · Create app skeleton, config and health endpoint** — Status: Done
  - Depends on: T-001
  - Details: Create `app/__init__.py`, `app/config.py` (reads the env vars from section 6 with defaults; exposes `COUNTRY`, `COMMENT_LIMIT`, `MATCH_THRESHOLD`, `LOW_THRESHOLD`), `app/main.py` (FastAPI app with `GET /api/health` returning `{"ok": true}`), and `tests/test_health.py` using `fastapi.testclient.TestClient`.
  - Acceptance: `pytest -q` passes. With `uvicorn app.main:app --port 8000` running, `curl http://127.0.0.1:8000/api/health` returns `{"ok":true}`.

### P1 Spike

- [x] **T-003 · Spike: extract the "Music" section from the 3 test videos** — Status: Done
  - Depends on: T-001
  - Details: Create `scripts/spike_music_section.py` taking a video ID/URL. Approach A: GET `https://www.youtube.com/watch?v=<id>` with `httpx`, browser-like `User-Agent`, `Accept-Language: en-US,en;q=0.9`, and cookie `CONSENT=YES+1` (assumed to bypass the EU consent page). Extract the JSON assigned to `var ytInitialData = ` (up to `;</script>`). Search it recursively for the key `videoDescriptionMusicSectionRenderer` (believed name; verify). Inside it, songs are believed to be under `carouselLockups[].carouselLockupRenderer` (title/subtitle in `videoLockup`, and `infoRows[].infoRowRenderer` with labels such as SONG, ARTIST, ALBUM). Record the real JSON paths found. Approach B (only if A finds nothing): `yt_dlp.YoutubeDL({"quiet": True}).extract_info(url, download=False)` and print `track`, `artist`, `album`, `chapters`, `description`. Approach C (only if A and B find nothing but the video page visibly has a Music section in a browser): call the innertube `/youtubei/v1/next` endpoint using the `INNERTUBE_API_KEY` and context found in the page's `ytcfg`. Save per video: `tests/fixtures/<id>_music_section.json` (just the renderer subtree, if found), `tests/fixtures/<id>_description.txt`, `tests/fixtures/<id>_chapters.json`. Write `docs/spike-music-section.md`: per video, which approach worked, the JSON path, number of songs found, and any problems (consent page, empty section, etc.).
  - Acceptance: Running the script for each of the 3 test IDs prints either a numbered list of songs or `NO MUSIC SECTION`. `docs/spike-music-section.md` exists with a verdict for all 3 videos. Fixtures exist for every video fetched. **Gate:** if no approach finds a Music section for ANY of the 3 videos, stop and report this to the user before starting T-006. T-004, T-005, T-008, T-009, T-011 and T-012 do not depend on the result and may proceed.

### P2 Core

- [x] **T-004 · Define data models** — Status: Done
  - Depends on: T-002
  - Details: Implement `FoundSong`, `Track`, `PlaylistResult` exactly as in section 5 in `app/models.py` (pydantic v2, installed with FastAPI).
  - Acceptance: `tests/test_models.py` builds each model, serialises with `.model_dump()`, and checks that `Track` with `status="not_found"` allows null Apple fields. `pytest -q` passes.

- [x] **T-005 · Parse and validate YouTube URLs** — Status: Done
  - Depends on: T-002
  - Details: In `app/youtube.py` implement `parse_video_id(url: str) -> str` raising `ValueError` for invalid input. Accept `watch?v=`, `youtu.be/<id>`, `/shorts/<id>`, `/embed/<id>`, `/live/<id>` on hosts youtube.com, www.youtube.com, m.youtube.com, music.youtube.com, youtu.be. The ID must match `^[A-Za-z0-9_-]{11}$`. Ignore all other params (`t`, `list`, etc.). Reject other hosts, empty strings, and playlist-only URLs (`/playlist?list=...`).
  - Acceptance: `tests/test_youtube_url.py` passes, covering: the 3 test URLs (the third returns `rCagqfufIVk`), a `youtu.be` URL, a shorts URL, `https://evil.com/watch?v=sunRCbqQ1CM` (ValueError), `https://www.youtube.com/playlist?list=PL123` (ValueError), and garbage text (ValueError).

- [x] **T-006 · Extract songs from the Music section** — Status: Done
  - Depends on: T-003, T-004
  - Details: In `app/sources/music_section.py` implement `extract_music_section(initial_data: dict) -> list[FoundSong]` using the JSON paths documented in `docs/spike-music-section.md`. Set `source="music_section"`, `album` when present, `timestamp_s=None`. Return `[]` (never raise) if the section is absent or has unexpected shape. Skip entries without a title.
  - Acceptance: `tests/test_music_section.py` loads the saved fixtures and asserts the expected song count (from the spike doc) and that artist/title are non-empty strings; an empty dict input returns `[]`; a malformed dict returns `[]`.

- [x] **T-007 · Fetch video data and comments** — Status: Done
  - Depends on: T-003, T-004, T-005, T-006
  - Details: In `app/youtube.py` implement `fetch_video(video_id: str) -> VideoData` (dataclass: `title`, `description`, `chapters: list[tuple[int, str]]`, `music_section: list[FoundSong]`) and `fetch_comments(video_id: str, limit: int) -> list[str]` (pinned comment first; use yt-dlp `getcomments` with `extractor_args` `max_comments`). Use the extraction approach that worked in T-003 for the Music section; `title/description/chapters` come from `yt_dlp` `extract_info(download=False)`. yt-dlp is blocking: expose both as sync functions and call them with `asyncio.to_thread` from async code. Define `VideoUnavailableError` (private, removed, age-restricted, region-blocked) and `YouTubeFetchError` (network/parse failure); map yt-dlp `DownloadError` messages to the right one.
  - Acceptance: Unit tests with mocked yt-dlp/httpx pass (`pytest -q`). Live check: `python -c "from app.youtube import fetch_video; v=fetch_video('sunRCbqQ1CM'); print(v.title, len(v.music_section))"` prints a title and a count without error. A made-up ID `aaaaaaaaaaa` raises `VideoUnavailableError`.

- [x] **T-008 · Regex tracklist parser** — Status: Done
  - Depends on: T-004
  - Details: In `app/sources/tracklist.py` implement `parse_tracklist(text: str, source: str) -> list[FoundSong]` and `parse_chapters(chapters: list[tuple[int, str]]) -> list[FoundSong]`. Per line: optional leading index (`1.`, `01)`, `#1`, `1 -`), optional timestamp (`mm:ss`, `h:mm:ss`, optionally wrapped in `[]` or `()`) either at the start or the end of the line, then `Artist <sep> Title` where `<sep>` is ` - `, ` – `, or ` — ` (split on the FIRST separator; the rest is the title). Strip surrounding decoration (emoji bullets, `*`, `>`), trailing noise like `(Official Video)`. Keep `timestamp_s` when present. A text counts as a tracklist only if >= 3 lines parse (assumed; avoids false positives from a single timestamp line). Chapters: run each chapter title through the same line parser using the chapter start as `timestamp_s`; accept only if >= 3 chapters parse. Do not use any LLM.
  - Acceptance: `tests/test_tracklist.py` has at least 10 cases that pass, including: `00:00 Artist - Title`; `1. Artist – Title`; `[12:34] Artist — Title`; `Artist - Title 3:45` (timestamp at end); `01) Artist - Title (feat. X)`; `1:02:03 Artist - Title`; a description with prose plus a tracklist (prose lines ignored); a description with only 2 matching lines (returns `[]`); a title containing a hyphen like `Artist - Song - Remix` (title is `Song - Remix`); and the saved description/chapters fixtures from T-003 (assert count >= 1 if those fixtures contain a tracklist).

- [x] **T-009 · Title parser (last-resort source)** — Status: Done
  - Depends on: T-004
  - Details: In `app/sources/title.py` implement `parse_title(title: str) -> FoundSong | None`. Split `Artist - Title` on the first ` - `/` – `/` — `; strip noise tokens in brackets/parentheses: official video, official music video, official audio, lyrics, lyric video, audio, visualizer, HD, 4K, remastered (case-insensitive). Return `None` if there is no separator. `source="title"`.
  - Acceptance: `tests/test_title.py` passes with: `Daft Punk - One More Time (Official Video)` -> artist `Daft Punk`, title `One More Time`; `Some Title Without Separator` -> `None`; `A – B [4K]` -> artist `A`, title `B`.

- [x] **T-010 · Song source orchestrator** — Status: Done
  - Depends on: T-007, T-008, T-009
  - Details: In `app/resolve.py` implement `find_songs(video: VideoData, comments_fetcher: Callable[[], list[str]]) -> list[FoundSong]` following the "Song source priority" in section 5 exactly: Music section + description tracklist + chapters merged and de-duplicated; comments fetched via `comments_fetcher` only when that merged list is empty; title parse only if still empty. The de-duplication key is the normalised `artist title`; two songs are duplicates when `rapidfuzz.fuzz.ratio >= 90`. Prefer the entry that has more fields (album, timestamp).
  - Acceptance: `tests/test_resolve.py` passes with stubbed inputs covering: Music section only; tracklist only; both overlapping (no duplicates, tracklist order first); both empty then comments yield songs (and `comments_fetcher` is called exactly once); `comments_fetcher` is NOT called when step 1-3 produced songs; everything empty then title parse; everything empty returns `[]`.

- [x] **T-011 · iTunes search and matching** — Status: Done
  - Depends on: T-004
  - Details: In `app/apple.py` implement `normalise(text)`, `async search_itunes(client, term, country) -> list[dict]` (GET `https://itunes.apple.com/search` with `media=music&entity=song&limit=5`, timeout 10 s) and `async match_song(client, song) -> Track` following "Matching rules" in section 5, including swapped-order scoring, the title-only retry, the album bonus, and date truncation. Thresholds come from `app/config.py`.
  - Acceptance: `tests/test_apple.py` uses `httpx.MockTransport` with saved iTunes-shaped JSON fixtures (`tests/fixtures/itunes_*.json`, hand-written to match the real response fields) and passes for: exact match -> `matched` with all fields populated and `release_date` as `YYYY-MM-DD`; swapped artist/title -> `matched`; unrelated candidates -> `not_found` with null Apple fields; borderline candidate -> `low_confidence`; empty `results` -> `not_found`; artist null -> still returns a Track.

- [x] **T-012 · Batch matching with rate-limit handling** — Status: Done
  - Depends on: T-011
  - Details: In `app/apple.py` implement `async match_all(songs: list[FoundSong]) -> list[Track]` preserving input order. Use one shared `httpx.AsyncClient`, `asyncio.Semaphore(3)`, an in-memory dict cache keyed on `(term, country)` for the process lifetime, and retry up to 3 times with exponential backoff (0.5 s, 1 s, 2 s) on HTTP 403, 429 and 5xx and on timeouts. If retries are exhausted, return that track as `not_found` rather than failing the whole request. Do not hard-code a per-minute limit (see Open Questions).
  - Acceptance: `tests/test_match_all.py` (mock transport) passes for: 30 songs return 30 tracks in order; a 429 response followed by a 200 yields a successful match; persistent 429 yields `not_found` for that song without raising; duplicate searches hit the transport once (cache).

### P3 Web

- [x] **T-013 · Playlist API route** — Status: Done
  - Depends on: T-007, T-010, T-012
  - Details: In `app/main.py` add `POST /api/playlist` per section 5. Flow: `parse_video_id` -> `fetch_video` (in thread) -> `find_songs` (comments fetched lazily in a thread) -> `match_all` -> `PlaylistResult`. Error mapping: `ValueError` -> 400; `VideoUnavailableError` -> 404; `YouTubeFetchError` -> 502; each with `{"error": "..."}`. Never leak stack traces.
  - Acceptance: `tests/test_api.py` with monkeypatched fetch/match functions passes for: valid URL -> 200 and tracks in the response; invalid URL -> 400; unavailable video -> 404; fetch failure -> 502; no songs -> 200 with `tracks: []`.

- [x] **T-014 · Web UI** — Status: Done (manual browser check confirmed by the user on 2026-10-29, after the covers/year/YouTube-link changes)
  - Depends on: T-013
  - Details: Create `app/static/index.html`, `app.js`, `style.css` and mount them at `/` using `StaticFiles(html=True)`. Implement the UI behaviour exactly as in section 5 ("UI"). Render all song data with `textContent`. The link uses `apple_url` only when it starts with `https://`. Layout must be readable at phone width (single column, no horizontal scroll).
  - Acceptance: `GET /` returns 200 and the HTML contains `id="url-input"`, `id="go-btn"`, `id="results"` (add this to a test). Manual check with the server running: paste a test URL, see the loading text, then rows with name, artist, album (when present), release date and a working "Open in Apple Music" link; a low-confidence row shows the badge; a not-found row shows the original text and no link; an invalid URL shows an inline error; the browser console has no errors.

### P4 Verify

- [x] **T-015 · End-to-end check on the test videos and threshold tuning** — Status: Done
  - Depends on: T-014
  - Details: Create `scripts/e2e.py` that runs the full pipeline for the 3 test URLs and prints, per video: which sources contributed, songs found, and counts of matched / low_confidence / not_found, plus the full rows. Manually spot-check at least 5 matched links per video by opening them. If many correct songs are marked `low_confidence` or wrong songs are marked `matched`, adjust `MATCH_THRESHOLD` / `LOW_THRESHOLD` defaults in `app/config.py`. Write results, thresholds used, and failure notes into `docs/e2e-results.md`. If the regex tracklist parser misses tracklists that are visibly present in a description or comment, add the failing line formats to `tests/test_tracklist.py` and fix the regex.
  - Acceptance: `python scripts/e2e.py` runs without an unhandled exception for all 3 videos. `docs/e2e-results.md` records, for each video, songs found and the matched/low/not-found counts, or a documented reason for zero songs (e.g. "no Music section, no tracklist"). `pytest -q` still passes.

- [x] **T-016 · README** — Status: Done
  - Depends on: T-015
  - Details: Write `README.md`: what PlayLister is, setup commands, run command, test command, how songs are found (source priority), known limitations (links only; videos with no text tracklist return no songs; unofficial YouTube data may break; `pip install -U yt-dlp`).
  - Acceptance: Every command in the README, run from a fresh shell in the project root, works as written.

### P5 Follow-up

- [x] **T-017 · Match the original recording, not covers (unplanned, user-reported)** — Status: Done
  - Depends on: T-011, T-012
  - Details: User reported links to instrumental/piano covers (video `P6E5mLWj61Y`). Implemented D-018 in `app/apple.py`: artist lookup route (`_find_artist_id`, `lookup_artist_songs`, `_match_from_artist`), text-search fallback with `SEARCH_LIMIT=25`, cover/version penalties (`_version_penalty`), collaboration-aware `_artist_ratio`, whole-string `_title_ratio` with `MIN_TITLE_RATIO=60`, uncapped ranking so the album bonus breaks ties, generic `_get_results` cache/retry layer. `app/sources/title.py` noise words now include `album`, `single`, `version`. Files: `app/apple.py`, `app/sources/title.py`, `tests/test_apple.py`, `tests/test_match_all.py`.
  - Acceptance (met): `pytest -q` passes, incl. tests that covers are never linked, the original is chosen from the artist lookup, solo beats collaboration, and a shorter title inside a longer one does not match. Live: `scripts/e2e.py https://www.youtube.com/watch?v=P6E5mLWj61Y` shows 9/9 songs matched to Frank Ocean's own recordings.

- [x] **T-018 · Use title-only tracklists when the Music section has a single artist (resolves most of Q-4)** — Status: Done
  - Depends on: T-008, T-010
  - Details: D-019. `parse_titles` and `parse_chapter_titles` in `app/sources/tracklist.py` (timestamp/index required, >= 3 lines, `Intro`/`Outro`-style entries dropped); `_shared_artist` and `_title_only_tracklist` in `app/resolve.py`; `_is_duplicate` compares by title when either artist is missing; a song without an artist can never be `matched` (`_track` in `app/apple.py`). Files: `app/sources/tracklist.py`, `app/resolve.py`, `app/apple.py`, `tests/test_tracklist.py`, `tests/test_resolve.py`, `tests/test_apple.py`.
  - Acceptance (met): `pytest -q` passes. Live: `rCagqfufIVk` returns 15 songs (was 10), all matched; `sunRCbqQ1CM` is unchanged at 10 songs.

- [x] **T-021 · Frank Ocean regression test from recorded data (promoted from Suggested)** — Status: Done
  - Depends on: T-017
  - Details: Saved the video's fixtures (`tests/fixtures/P6E5mLWj61Y_music_section.json`, `_description.txt`, `_chapters.json`, via `scripts/spike_music_section.py P6E5mLWj61Y --save`) and recorded real iTunes responses (`itunes_frank_ocean_artist.json`, `itunes_frank_ocean_lookup.json` with 200 songs, `itunes_frank_ocean_search.json` with 71 results, many of them covers; fields trimmed to those the app reads). `tests/test_regression_frank_ocean.py` replays them through `find_songs` + `match_all`. Writing it exposed a second bug, fixed in `app/apple.py`: with the artist lookup unavailable, `Super Rich Kids` by an unrelated artist (Dean Nelson, artist similarity 45) was linked as low confidence because an exact title alone scored 78. Added `MIN_ARTIST_RATIO = 60` (D-023).
  - Acceptance (met): all 9 songs `matched` to `Frank Ocean` on the expected albums with no cover words in the result; with an empty lookup, no cover is linked; the test also asserts the search fixture really contains >= 10 covers, so it cannot pass vacuously.

- [x] **T-022 · Whole-request timeout on `POST /api/playlist` (promoted from Suggested)** — Status: Done
  - Depends on: T-013
  - Details: `asyncio.timeout(config.REQUEST_TIMEOUT_S)` around the build step in `app/main.py`; on expiry the API returns `504 {"error": "This video took too long to process. Try again, or try a shorter one."}` (D-021). New env var `PLAYLISTER_REQUEST_TIMEOUT`, default 90 s (longer than the suggested 60 s so 30+ song mixes are not cut off; revisit after T-020). Worker threads already running (yt-dlp) cannot be cancelled and finish in the background. Files: `app/main.py`, `app/config.py`, `tests/test_api.py`.
  - Acceptance (met): a test with a 0.05 s timeout and a 0.5 s fetch gets 504.

- [x] **T-023 · Cache finished results per video (promoted from Suggested)** — Status: Done
  - Depends on: T-013
  - Details: `app/cache.py` (`TTLCache`: expiry, max 64 entries, oldest dropped, TTL <= 0 disables) used by `app/main.py`, keyed by the 11-character video id so different URL forms of one video share an entry (D-022). Env var `PLAYLISTER_RESULT_TTL`, default 600 s. Not cached: errors, and results with zero tracks (they may come from a temporary YouTube problem). Known limitation: a result where iTunes failed for some songs after all retries (shown as `not_found`) is cached too until the TTL ends. Files: `app/cache.py`, `app/main.py`, `app/config.py`, `tests/conftest.py` (clears the cache between tests), `tests/test_cache.py`, `tests/test_api.py`.
  - Acceptance (met): a second request for the same video, even via another URL form, does not call `fetch_video`; errors and empty results are fetched again.

- [x] **T-024 · `--json` and `--compare` for the e2e script (promoted from Suggested)** — Status: Done
  - Depends on: T-015
  - Details: `scripts/e2e.py` now uses argparse. `--json` prints one comparable row per song (found text, status, match, URL) for each video; `--compare OLD.json` re-runs and lists CHANGED / NEW / REMOVED songs against a saved run. Workflow: `python scripts/e2e.py --json > before.json`, change matching code, `python scripts/e2e.py --compare before.json`. The default test videos now include `P6E5mLWj61Y`. Failures are reported on stderr. Files: `scripts/e2e.py`, `tests/test_e2e_script.py`.
  - Acceptance (met): `summarise` and `diff_summaries` are unit-tested; live: `--json` then `--compare` of the same code prints `No differences.`

- [x] **T-025 · "Listen on YouTube" link from the Music card (promoted from Suggested)** — Status: Done
  - Depends on: T-006, T-014
  - Details: Each Music-section card carries the original recording's video id (`videoAttributeViewModel.onTap.innertubeCommand.watchEndpoint.videoId`). `app/sources/music_section.py` (`_original_video_url`) validates it against `^[A-Za-z0-9_-]{11}$` and builds `https://www.youtube.com/watch?v=<id>` into the new `FoundSong.youtube_url`; `app/resolve.py` `_combine` keeps it when a Music-section song is merged with a tracklist entry. `app/static/app.js` (`makeLink`, `addLinks`) renders "Listen on YouTube" as a second link next to "Open in Apple Music", also on `not_found` rows, and only for URLs starting with `https://www.youtube.com/watch?v=`; `style.css` adds `.links` and `.link.secondary`. `scripts/spike_music_section.py` `trim_section` now keeps the video id, and the four `tests/fixtures/*_music_section.json` files were re-saved with it. In the test videos 37 of 39 cards have a link (2 cards in `21dqyBIyDwo` have none). Files: `app/models.py`, `app/sources/music_section.py`, `app/resolve.py`, `app/static/app.js`, `app/static/style.css`, `scripts/spike_music_section.py`, `tests/test_music_section.py`, `tests/test_resolve.py`, `tests/test_models.py`, fixtures.
  - Acceptance (met): `pytest -q` passes (142), including invalid ids (`short`, `has/slash/11`, `javascript:1`, numbers, null) being dropped and the link surviving a merge. `app.js` was executed in Node against a fake DOM with the real API response plus hostile values: rows show both links with `target=_blank rel=noopener`; a `javascript:` Apple URL and a non-YouTube link are not rendered; HTML in titles stays plain text. Still to do by hand: the real-browser check (T-014).

- [x] **T-026 · Album covers on the cards and year-only dates (user request)** — Status: Done
  - Depends on: T-014, T-025
  - Details: D-025. Backend: `Track.artwork_url` (from iTunes `artworkUrl100`, host-checked against `*.mzstatic.com`, enlarged to `ARTWORK_SIZE=200`; `_artwork_url` in `app/apple.py`) and `FoundSong.image_url` (from the Music card's `image.sources[0].url`, host-checked against `*.googleusercontent.com`, `=s200-c` appended; `_cover_url` in `app/sources/music_section.py`; kept by `_combine` in `app/resolve.py`). Frontend: `renderCover`, `isTrustedImage`, `coverPlaceholder`, `metaLine` in `app/static/app.js`; `.info`, `.cover`, `.cover.placeholder` in `style.css`. The date now shows only the year (`album · year`); the JSON keeps the full date. Fixtures: the four `*_music_section.json` re-saved with `image`; `itunes_frank_ocean_*.json` re-recorded with `artworkUrl100`; `scripts/spike_music_section.py` `trim_section` keeps `image`. Files: `app/models.py`, `app/apple.py`, `app/sources/music_section.py`, `app/resolve.py`, `app/static/*`, `scripts/spike_music_section.py`, tests (`test_apple.py`, `test_music_section.py`, `test_resolve.py`, `test_models.py`, `test_regression_frank_ocean.py`).
  - Acceptance (met): `pytest -q` passes (148), incl. artwork enlarged and restricted to Apple's image host, foreign/placeholder/non-https images rejected, all 9 Frank Ocean cards have cover art. `app.js` executed in Node against the real Bossa Nova response plus hostile values: real rows get an `<img>` with the Apple URL, the meta line shows `The Shadow of Your Smile · 1965`, untrusted hosts and `javascript:` URLs become the placeholder, a failed image load is replaced by the placeholder. Live API: all 16 Bossa Nova tracks have `artwork_url`; 8 have a `found.image_url`. Still to do by hand: the real-browser look (T-014).

- [x] **T-029 · Use the author's comment tracklist when chapters are wrong (user report)** — Status: Done
  - Depends on: T-010, T-018
  - Details: D-028. `app/youtube.py`: `Comment` dataclass and `fetch_comments` ordering (pinned, uploader, top). `app/sources/tracklist.py`: `_strip_list_numbers`, used by `parse_tracklist` and `parse_titles`. `app/resolve.py`: `_with_shared_artist`, `_comment_tracklist`, new `find_songs` flow, `MUSIC_SECTION_CAP`. Fixtures for the video: `tests/fixtures/ffjjhRSd7Cw_{music_section.json,description.txt,chapters.json,pinned_comment.txt}`. Files also touched: `tests/test_resolve.py`, `tests/test_tracklist.py`, `tests/test_youtube_fetch.py`.
  - Acceptance (met): `pytest -q` passes (165), incl. a replay of the real video (36 songs from the pinned comment, none of the wrong chapter titles, timestamps kept, Music-section cover/link kept), viewer title-only lists ignored, chapters used when no comment qualifies, no comment fetch for short Music sections. Live: `ffjjhRSd7Cw` gives 36 songs, all matched, in 10 s; `--compare` against the earlier baseline shows no change to the other videos.

- [x] **T-027 · Show artist-less songs as plain text (promoted from Suggested)** — Status: Done
  - Depends on: T-018, T-026
  - Details: D-026. `app/models.py`: `Track.status` gains `artist_unknown`. `app/resolve.py` `_title_only_tracklist` now keeps the bare titles when the Music section has several artists (previously returned `[]`). `app/apple.py` `match_song` returns `artist_unknown` for any song without an artist before any request; the artist-less scoring branch in `_candidate_score` and the confidence cap in `_track` were removed as dead code. `app/static/app.js`: `formatTimestamp`, `artist_unknown` branch in `renderTrack`, header count. `scripts/e2e.py` reports `artist_unknown`. Files: `app/models.py`, `app/resolve.py`, `app/apple.py`, `app/static/app.js`, `scripts/e2e.py`, `tests/test_apple.py`, `tests/test_resolve.py`, `tests/test_models.py`.
  - Acceptance (met): `pytest -q` passes (149): an artist-less song makes zero iTunes requests and is `artist_unknown`; `sunRCbqQ1CM` yields 23 rows (10 Music-section songs, 13 chapter titles in video order with timestamps, `Intro` dropped, 4 chapter/Music duplicates merged). Live API for `sunRCbqQ1CM`: 13 `artist_unknown` + 10 `matched`. `app.js` run in Node on that response: header `23 songs (13 without an artist, so no link)`; first row `Go Away` / `At 2:15 in the video` / `Artist not listed, so no Apple Music link`.

- [x] **T-019 · Make the first git commit(s)** — Status: Done (2026-10-29, `f0be8a2`: one baseline commit of 59 files; `.venv`, caches and `.env` excluded; no secrets or files over 500 KB found before committing)
  - Depends on: none
  - Details: Confirm `.gitignore` covers `.venv/`, `__pycache__/`, `.pytest_cache/`, `.env`. Commit following the convention in section 6. A single baseline commit is acceptable because the work was not committed per task. Do not commit without the user asking.
  - Acceptance: `git log` shows the commit(s); `git status` is clean; no `.venv` or `__pycache__` in the commit.

- [x] **T-028 · Publish the repo to GitHub** — Status: Done (2026-10-29: GitHub CLI 2.103.3 installed with winget, signed in as `teetotato` via the browser device code; private repo https://github.com/teetotato/PlayLister created with `gh repo create PlayLister --private --source . --push`; `master` tracks `origin/master`)
  - Depends on: T-019
  - Details: Create a GitHub repository (default to private unless the user says public; the repo holds code, docs and fixtures with YouTube/iTunes metadata, no secrets), then `git remote add origin <url>` and `git push -u origin master`. Either the user creates an empty repo and gives its URL (Git Credential Manager asks them to sign in on the first push), or installs the GitHub CLI (`winget install GitHub.cli`) and runs `gh auth login`, after which `gh repo create PlayLister --private --source . --push` does all of it. Never put a token in the remote URL or in files.
  - Acceptance: `git remote -v` shows the origin; `git status -sb` shows `master` tracking `origin/master`; the repo is visible on GitHub with the right visibility.

- [x] **T-020 · Test a long mix (30+ songs) against the iTunes rate limit (Q-2)** — Status: Done (2026-10-29)
  - Depends on: T-017
  - Details: Run `python scripts/e2e.py <url>` on a mix with 30+ songs by many different artists (each artist costs one artist search plus one lookup, plus fallback searches). Record time taken and any 403/429/`not_found` caused by retries exhausted in `docs/e2e-results.md`. If limits are hit, add a small delay or lower `CONCURRENCY` and log it as a Decision.
  - Result: the user's video `ffjjhRSd7Cw` (26 songs, one artist) finished in 11 s, but one artist needs few requests, so it is not a real stress test. A synthetic run of 45 well-known songs by 45 different artists through `match_all` took 36 s and made 92 requests (about 150 per minute): all HTTP 200, no 403/429, no request gave up after retries; 44 matched, 1 `not_found` (Mount Kimbie - Blood and Peaches). No delay or lower concurrency is needed. The script was throwaway (not in the repo).
  - Acceptance (met): result recorded in `docs/e2e-results.md`; Q-2 marked resolved.

## 9. Decisions Log

| ID | Decision | Reason | Date |
|---|---|---|---|
| D-001 | App name is PlayLister. | User choice. | 2026-10-29 |
| D-002 | Output is per-song Apple Music links; no playlist creation. | User has no MusicKit token / Apple Developer account. | 2026-10-29 |
| D-003 | Use the iTunes Search API for matching. | Free, no key, returns Apple Music/iTunes URLs, album and release date. | 2026-10-29 |
| D-004 | Local web app. | User choice. | 2026-10-29 |
| D-005 | Python + FastAPI + yt-dlp + rapidfuzz; plain HTML/JS frontend. | "Most efficient" per user; yt-dlp is the most maintained YouTube data tool; no build step. | 2026-10-29 |
| D-006 | Audio fingerprinting is scrapped entirely. | User decision; avoids paid APIs, audio download, and low accuracy on blended mixes. | 2026-10-29 |
| D-007 | Source priority: Music section + description/chapters tracklist, then comments, then title. | The Music section is structured data from YouTube but partial on mixes; tracklists fill gaps; comments are slow so only used as fallback. | 2026-10-29 |
| D-008 | Text parsing is regex only; no LLM in v1. | User choice; keeps v1 key-free and free to run. | 2026-10-29 |
| D-009 | UI shows: song name, artist, album (if any), release date, direct link. No export, no copy-all, no source label. | User choice. | 2026-10-29 |
| D-010 | Songs not matched on Apple Music still appear, labelled "Not found on Apple Music". Fuzzy matches get a "Low confidence" badge. | Wrong links are the main silent failure mode. | 2026-10-29 |
| D-011 | Input is one video URL per request; only video ID is used to build the fetched URL. | Scope control and SSRF prevention. | 2026-10-29 |
| D-012 | Matching scores both artist/title orders. | Regex cannot reliably tell `Artist - Title` from `Title - Artist`. | 2026-10-29 |
| D-013 | The Music section is read from `horizontalCardListRenderer` (header "Music") with `videoAttributeViewModel` cards, not the plan's `videoDescriptionMusicSectionRenderer`. | Verified on all 3 test videos in T-003; the old key does not exist in the page. See `docs/spike-music-section.md`. | 2026-10-29 |
| D-014 | De-duplication in `resolve.py` compares both artist/title orders and also a form with bracketed text removed; when merged, the Music-section artist/title/album win and the tracklist timestamp is kept. | Tracklists often say `Title - Artist`, and the Music section adds suffixes like `(Mono Version)`; without this the Bossa Nova video listed 18 songs instead of 16. | 2026-10-29 |
| D-015 | `parse_tracklist` accepts lines with an index/timestamp when there are >= 3 of them; plain `Artist - Title` lines count only as a run of >= 3 consecutive lines. | Stops prose like `Booking - email me` from being read as songs. | 2026-10-29 |
| D-016 | If the watch-page fetch fails (HTTP error, consent/block page) but yt-dlp works, `fetch_video` returns an empty Music section instead of raising. | Title, description and chapters can still produce songs; only a yt-dlp failure is a hard error. | 2026-10-29 |
| D-024 | The UI shows a secondary "Listen on YouTube" link (the original recording's own video, from the Music card) next to the Apple Music link. This amends D-009 ("direct link"), which did not forbid it but listed what the UI shows. The link is built server-side from a validated video id, never copied from YouTube's URL fields. | User asked for it (promoted from the suggestions). Useful when a song is not on Apple Music, or to hear the original. | 2026-10-29 |
| D-025 | Cards show cover art and the release year only. Cover = Apple artwork of the matched release, else the Music card's own image, else a placeholder. The API still returns the full `release_date`. Images are only rendered from `*.mzstatic.com` and `*.googleusercontent.com` (checked on the server and again in the browser), with no referrer sent. | User request. Apple art matches the album shown; the card image covers songs not on Apple Music. The full date stays in the JSON for tooling. | 2026-10-29 |
| D-026 | Songs without an artist (title-only chapters/description lines in multi-artist mixes) are included in the result with the new status `artist_unknown`: listed with name and video timestamp, never looked up or linked. The `artist is null` scoring branch and the `low_confidence` cap were removed. | User asked for the names to be shown (promoted from Suggested). A trial run that linked them showed 12 of 13 links were wrong, so linking stays off; no iTunes requests are spent on them either. | 2026-10-29 |
| D-027 | (a) Titles must be >= 80% alike to be offered at all (was 60) and >= 90% alike to be `matched` (a near-miss title is at most `low_confidence`). (b) A borrowed artist (D-019) is flagged `FoundSong.artist_inferred`; if such a song is not found under that artist, the row becomes `artist_unknown` with the artist cleared instead of claiming the artist in a `not_found` row. | Found with the user's video `ffjjhRSd7Cw` (Daniel Caesar): `Unstable` was `matched` to `Unstoppable` (84% alike, the artist's 40 free points did the rest), `Love Me` to `Let Me Go`, `The Deal` to `THE GLADE`; and 8 chapter titles that are not his songs showed as `Daniel Caesar - Grace: Not found`. Right titles score >= 92 (typos included), wrong ones <= 84, so the gap is clean. | 2026-10-29 |
| D-028 | Source priority changed: comments are now consulted before title-only chapters/description lines, and also when the Music section is full (>= 10 songs). The author's (pinned or uploader's) comment may supply title-only lists; viewers' comments only `Artist - Title` lists. `fetch_comments` returns `Comment(text, authoritative)` ordered pinned, uploader, top. Numbered list lines (`01 Title 00:01`) are un-numbered when they form a run n, n+1, n+2. | User report on `ffjjhRSd7Cw`: YouTube's automatic chapters were wrong (19 wrong titles) while the author's pinned comment listed the real 36 songs. Result: 36/36 songs matched (was 26 rows with 12 unknown). Cost: one comment fetch (a few seconds) for videos with a full Music section; videos with a plain `Artist - Title` description tracklist are unaffected. | 2026-10-29 |
| D-021 | `POST /api/playlist` has a whole-request timeout (`PLAYLISTER_REQUEST_TIMEOUT`, default 90 s) and returns `504` with a plain-language error. | Each step had its own timeout but the request as a whole could hang the page on "Finding songs...". 90 s rather than 60 s so long mixes still finish; tune after T-020. | 2026-10-29 |
| D-022 | Finished results are cached in memory per video id for `PLAYLISTER_RESULT_TTL` seconds (default 600; 0 disables); errors and empty results are not cached. | Re-submitting a URL repeated every YouTube and iTunes request. Empty results can be caused by temporary YouTube problems. Still a local, single-process app: no database (section 3 stays true). | 2026-10-29 |
| D-023 | When the artist is known, a candidate whose artist similarity is below `MIN_ARTIST_RATIO` (60) scores 0, mirroring `MIN_TITLE_RATIO`. | The T-021 regression test showed the right title by an unrelated artist reached low confidence on title alone. | 2026-10-29 |
| D-020 | Python 3.12.10 installed per-user with winget; `.venv` created from it. | Python was not installed on the machine; the user approved installing it. | 2026-10-29 |
| D-018 | Matching prefers the original recording: (1) find the artist with iTunes `entity=musicArtist` (name ratio >= 90) and `lookup` their own songs (limit 200, cached per artist), (2) text search (limit 25, was 5) only if that scores below `MATCH_THRESHOLD`. Candidates whose track/artist/album text contains cover words (cover, tribute, karaoke, instrumental, piano, lullaby, string quartet, ...) that the YouTube text does not contain lose 40 points; live/remix/acoustic versions lose 10. A solo credit outranks a collaboration (x0.97). The album bonus now ranks on the uncapped score. | User report on `P6E5mLWj61Y` (Frank Ocean playlist): text search is flooded with karaoke/piano/string-quartet covers, so 5 of 9 songs linked to covers. After the change all 9 link to Frank Ocean's recordings on the right albums. Supersedes the "limit=5" and `token_set_ratio` artist rules in section 5. | 2026-10-29 |
| D-017 | Title-only tracklist lines (`00:56 Song Title`, no artist) are not used on their own. Superseded by D-019. | With `artist = None` a title alone can link the wrong artist for common titles. | 2026-10-29 |
| D-019 | Title-only lines (description lines with a timestamp/index, and chapter titles; `Intro`/`Outro`-style entries dropped) are used only when the video has a Music section whose songs (>= 3) all share one artist; that artist is applied to them. With several artists they were originally ignored (superseded by D-026: they are now listed as `artist_unknown`). Title similarity must be >= 60 and uses whole-string ratio, so a shorter title inside a longer one no longer matches. | User chose option 2 for Q-4. Live test on the mixed-artist mix `sunRCbqQ1CM`: 12 of 13 artist-less rows linked to unrelated songs (e.g. `Child` -> `Sweet Child O' Mine`), so they are not shown. | 2026-10-29 |

## 10. Open Questions

| # | Question | Resolved by | Default in the meantime |
|---|---|---|---|
| Q-1 | Can the "Music" section actually be extracted for the user's mixes? | T-003 | **Resolved 2026-10-29:** yes, all 3 videos, with different key names (D-013). The section is capped at 10 songs. |
| Q-2 | iTunes Search API rate limit. It is commonly reported as roughly 20 requests/minute per IP, unverified. Mixes with 30+ songs may hit it. | T-012, T-015 | **Resolved 2026-10-29 (T-020):** 92 requests in 36 s (45 songs, 45 artists, concurrency 3) produced no 403/429. The \"20 per minute\" figure does not apply at this rate. Keep the semaphore, backoff and cache. |
| Q-3 | Installed Python version. | T-001 | **Resolved:** Python was not installed; Python 3.12.10 was installed per-user with winget. |
| Q-4 | Are regex tracklists sufficient for the user's real videos? | T-015 | **Resolved enough (D-019, D-026):** title-only tracklists are linked when the Music section has a single artist; otherwise they are listed as `artist_unknown`. Only Claude-based parsing (needs an API key) could link them; not built. |
| Q-5 | Apple Music region. | User, later | `US` storefront via `PLAYLISTER_COUNTRY`. |
| Q-6 | What the three test videos contain (not inspected by the planner). | T-003 | **Resolved:** see the table in `docs/spike-music-section.md`. |

## 11. Risks and Considerations
- **Unofficial YouTube data.** The Music section and yt-dlp rely on YouTube's undocumented page structure. Mitigation: isolate extraction in `music_section.py` and `youtube.py`, return `[]` instead of crashing, keep fixtures, update yt-dlp first when things break.
- **Partial or absent Music section on DJ mixes.** YouTube lists only tracks it matched, with no timestamps. Mitigation: merge with the description/chapters tracklist; the UI states "No songs found" when everything is empty. There is no audio fallback by design (D-006).
- **Consent page / bot checks.** The watch-page fetch can return a consent interstitial or a block page. Mitigation: consent cookie, browser-like headers, and a `YouTubeFetchError` with a clear message.
- **iTunes rate limiting and latency on long mixes** (see Q-2). Mitigation: concurrency cap, retry/backoff, cache. v1 returns the full result at once, with a loading state; streaming results is in the backlog.
- **Wrong matches.** Covers, remixes, live versions, and re-releases can match a different release date or album than the original. Mitigation: artist-first lookup, cover/version penalties, whole-string title matching, thresholds, low-confidence badge, album bonus, `not_found` label instead of guessing (D-018).
- **Cover-word list can reject real songs.** A genuine song whose title or album contains a word like `piano`, `cover` or `live` is penalised unless the YouTube text has the same word. Mitigation: the penalty only applies to words absent from the found text; if a real song shows as `not_found`, check `_COVER_WORDS` in `app/apple.py`.
- **Artist lookup limits.** `lookup` returns at most 200 songs per artist, and the artist is the first search result with name ratio >= 90, so a prolific artist's song can be missed, or a same-named artist chosen. Mitigation: text search fallback.
- **More iTunes requests per mix.** Each distinct artist costs 2 extra requests (artist search + lookup). See T-020.
- **Cached failures.** A cached result can contain songs shown as `not_found` only because iTunes failed after all retries (T-023). Mitigation: the TTL is 10 minutes; restart the server or set `PLAYLISTER_RESULT_TTL=0` to force fresh lookups.
- **Timeouts do not stop work.** After a 504 (T-022) the yt-dlp thread keeps running in the background until it finishes; repeated slow requests can pile up threads.
- **Songs not on Apple Music** (unreleased tracks, bootlegs, many DJ edits). They cannot be linked; they are shown as not found.
- **Comment fetching is slow** (several seconds) so it only runs as a fallback and is capped.
- **ToS.** Scraping YouTube pages is a grey area; keep use personal and local, and do not add hosting.
- **Windows specifics.** Use PowerShell syntax in all documented commands (`.\.venv\Scripts\Activate.ps1`).

## 12. Backlog and Ideas
Not approved for current phases. Do not build unless a task promotes them.
- Apple Music playlist creation through MusicKit (needs an Apple Developer account and developer + user tokens).
- Claude/LLM parsing of messy tracklists if regex coverage is poor (needs an Anthropic API key).
- Region/storefront selector in the UI.
- Stream results to the UI as each song is matched.
- Support YouTube playlist URLs.
- Show the source of each song in the UI.
- Multi-artist mixes with title-only tracklists (see Q-4): needs smarter artist inference or Claude-based parsing.
- Silence yt-dlp's own `ERROR:` lines in the server log (it prints them even with `quiet`).

### Suggested (not approved)
Added by the dev-update on 2026-10-29. Do not build unless promoted to a task.
- **Use the original-video link to cross-check the Apple match** (the link itself is built, T-025): e.g. compare the linked video's title with the matched song. Needs an extra fetch per song, so only worth it if wrong matches keep appearing.
- **Basic CI/lint** (`pytest`, `ruff`) once the repo has commits (T-019).

## 13. Session Log
(Newest entry first; the older entries below the first ten are in chronological order.)
- 2026-10-29 (author comments) — T-029 / D-028: the user pointed out that YouTube's auto chapters on `ffjjhRSd7Cw` were wrong and the author's pinned comment had the real list. Comments are now read before title-only chapters and when the Music section is full; numbered `NN Title mm:ss` lists are understood. 36/36 songs matched. `pytest -q`: 165 passed. Not yet committed or pushed (commit only when the user asks). **Next up: ask the user whether to commit and push; remaining ideas are in section 12.**
- 2026-10-29 (T-020 / Daniel Caesar video) — The user's `ffjjhRSd7Cw` exposed two matching flaws, fixed as D-027 (title thresholds 80/90, `artist_inferred`). T-020 closed: no rate limiting at 150 requests/min. `pytest -q`: 155 passed; `--compare` against the earlier baseline showed no change to the 50 earlier matches. Known: `Like Me` (chapter) and `Do You Like Me?` (Music section) are probably the same song and show as two rows. NOT committed or pushed yet (the commit rule: only when the user asks). **Next up: no open tasks; ask the user whether to commit/push these changes, and about the remaining suggestions in section 12.**
- 2026-10-29 (GitHub) — T-028 done: private repo https://github.com/teetotato/PlayLister, pushed. The `gh` login stays on this machine (`gh auth logout` removes it). Push later changes with `git push`. **Next up: T-020 (needs a 30+ song mix URL).**
- 2026-10-29 (first commit) — T-019 done: commit `f0be8a2` (59 files). GitHub push (T-028) not done: `gh` is not installed and there is no remote; needs the user to create/sign in. **Next up: T-028 once the user chooses visibility and creates the repo or installs `gh`; T-020 needs a 30+ song mix URL.**
- 2026-10-29 (artist-less rows) — T-027 / D-026: multi-artist mixes now list their artist-less chapter titles as `artist_unknown` rows (plain text, timestamp, no link). `pytest -q`: 149 passed; live API and page code checked on `sunRCbqQ1CM` (23 rows). Possible follow-up: a duplicate like `Strawberry Face` (chapter) vs `STRAWBERRY FIELDS` (Music section) shows twice because the names differ too much to merge. **Next up: T-019 (first commit, when the user says so), T-020 (needs a 30+ song mix URL).**
- 2026-10-29 (user check) — The user confirmed in the browser that everything works, which closes T-014. No code changed. **Next up: T-019 (first commit, when the user says so), T-020 (when the user supplies a 30+ song mix).** Optional ideas still in section 12: artist-less rows as plain text, CI/lint, cross-check via the linked video.
- 2026-10-29 (covers) — T-026: album covers and year-only dates (D-025). `pytest -q`: 148 passed; page code executed in Node against real API data. Not yet seen in a real browser. **Next up unchanged: T-014 manual browser check (now covers, year, both links, placeholder), T-019, T-020.**
- 2026-10-29 (Music card) — T-025: "Listen on YouTube" link from the Music card (D-024); `FoundSong.youtube_url`, extractor, merge, UI, fixtures re-saved. `pytest -q`: 142 passed. `app.js` executed in Node with a fake DOM (real API data plus hostile values), see T-025 for results. Follow-up the same day: the user did not see the new link because the browser kept a stale `app.js` (the server verified correct: new JS, CSS and API data). Fixed in `app/main.py` with `RevalidatingStaticFiles` (`Cache-Control: no-cache`, ETag revalidation); test added (143 pass). A browser that already cached the old file needs one hard refresh (Ctrl+F5). Remaining suggestions: artist-less rows as plain text, CI/lint, cross-check via the linked video. **Next up unchanged: T-014 manual browser check (now also look at the second link), T-019, T-020.**
- 2026-10-29 (suggestions promoted) — User approved 4 of the 7 suggestions; built as T-021 (Frank Ocean regression test from recorded iTunes data), T-022 (90 s request timeout, 504), T-023 (10 min result cache by video id), T-024 (`--json` / `--compare` for `scripts/e2e.py`). T-021 exposed a real matching bug: the right title by an unrelated artist reached low confidence on title alone; fixed with `MIN_ARTIST_RATIO` (D-023). `pytest -q`: 138 passed. Live: all 4 videos, 50 songs, all matched; `--compare` of two identical runs prints "No differences." Files: `app/cache.py` (new), `app/main.py`, `app/config.py`, `app/apple.py`, `scripts/e2e.py`, `tests/conftest.py`, `tests/test_cache.py`, `tests/test_regression_frank_ocean.py`, `tests/test_e2e_script.py`, `tests/test_api.py`, `tests/test_apple.py`, 6 new fixtures. Remaining suggestions: show artist-less rows as plain text, original-video link, CI/lint. **Next up unchanged: T-014 manual browser check, then T-019 (commit, needs the user's go-ahead), T-020 (needs a long mix URL).**
- 2026-10-29 (dev-update) — Reconciled the plan with the code after the build session and two user-driven follow-ups. Tasks touched: T-014 (still partly done: manual browser check pending), T-017 and T-018 added as Done (unplanned work, see their Files lines), T-019 and T-020 added as Todo. Updated sections 4, 5 (source priority 2b, matching rules, layout), 6 (test videos, shell gotcha), 8, 9 (D-020), 11, 12. Verified now: `pytest -q` 122 passed; live e2e on 4 videos all matched (see `docs/e2e-results.md`). Also verified over HTTP against the user's running `--reload` server: `POST /api/playlist` for `rCagqfufIVk` returned 15 tracks, all matched. Not verified: the UI in a real browser. Known issues: `sunRCbqQ1CM` shows 10 of its 18 chapters (Q-4, needs Claude parsing or a UI for artist-less rows); no commits. **Next up: T-014's manual browser check (start the server, paste the 4 test URLs, check badge/error/console) because it is the only unfinished acceptance criterion; then T-019 once the user agrees to commit; T-020 when the user supplies a long mix.**
- 2026-10-29 — Plan created from planning discussion. No code written yet. First task: T-001. Note for the next agent: T-003 (spike) is the biggest unknown; its JSON key names are unverified. The three test videos were supplied by the user but not inspected by the planner.
- 2026-10-29 (build session) — Executed T-001 to T-016. Python was missing, so Python 3.12.10 was installed with winget (per-user) after the user agreed; `.venv` created. T-003 spike passed the gate: the Music section exists on all 3 videos but under different key names (D-013); capped at 10 songs. Built models, URL parsing, Music-section extractor, tracklist/title parsers, orchestrator with swap-aware de-duplication (D-014), iTunes matcher with cache/retry/semaphore, API route, UI, e2e script, README. `pytest -q`: 102 passed, offline. `scripts/e2e.py`: 10 / 16 / 10 songs found on the 3 test videos, all matched; 15 links spot-checked (HTTP 200, right song); thresholds left at 85/65. Fixed along the way: yt-dlp's "This video is unavailable" message was not recognised as VideoUnavailableError. NOT done: T-014's manual browser check (no browser was driven; API and static files were verified over HTTP and `app.js` passes `node --check`). Open for the user: Q-4 (title-only tracklists miss 5-8 songs on 2 of 3 videos). No git commits were made (commit only on request); everything is untracked in the new repo.
- 2026-10-29 (follow-up) — User reported links pointing to instrumental/piano covers (`P6E5mLWj61Y`). Cause: iTunes text search returned mostly covers and the originals were not in the top results; the artist check also treated "Tame Impala Tribute Band" as a perfect match. Fix: D-018 (artist lookup route, cover penalties, stricter artist ratio, limit 25). Added 9 tests (111 pass). Re-ran e2e on all 4 videos: all songs matched, no covers. Gotcha: shell heredocs turned `\b` into a backspace character twice (silently breaking regexes); write code files with the Write/Edit tools, and check with `grep -c $'\x08'`. Next agent: read `docs/e2e-results.md` and `docs/spike-music-section.md` first.
- 2026-10-29 (Q-4) — Implemented option 2 (D-019): `parse_titles` / `parse_chapter_titles` in `tracklist.py`, `_title_only_tracklist` in `resolve.py`. Tame Impala video: 10 -> 15 songs, all matched. Live testing exposed two matcher bugs, both fixed: `token_set_ratio` made `Backwards (feat. ...)` a perfect match for `Feeling Like We Only Go Backwards` (now whole-string `_title_ratio`, min 60), and artist-less rows linked to unrelated songs (now ignored for multi-artist mixes). 122 tests pass; all 4 live videos fully matched.
