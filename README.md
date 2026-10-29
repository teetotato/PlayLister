# PlayLister

A small local web app. Paste a YouTube video URL (a single song, a DJ mix or a compilation) and PlayLister lists every song it can find in it, with the album cover, song name, artist, album, release year and a direct Apple Music link.

It only reads text that YouTube already shows (never audio), needs no API keys and no Apple Developer account, and does not create Apple Music playlists: the result is a list of links.

## Setup (PowerShell, from the project root)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Requires Python 3.11 or newer (developed on 3.12).

## Run

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open <http://127.0.0.1:8000>, paste a video URL and click **Find songs**.

## Test

```powershell
pytest -q
```

Tests run offline. To check the whole pipeline against live YouTube and iTunes:

```powershell
python scripts/e2e.py
```

To see exactly which songs change after you tweak the matching code:

```powershell
python scripts/e2e.py --json > before.json
# ...change the code...
python scripts/e2e.py --compare before.json
```

## How songs are found

1. YouTube's **Music section** (the structured song list under the description; YouTube shows at most 10 songs).
2. A **tracklist** in the description or the chapters, in lines like `00:00 Artist - Title`, `1. Artist - Title` or `Artist - Title 3:45`.
3. If the video has no such tracklist, the **author's comment**: the pinned (or the uploader's own) comment is read when the chapters only have song names (YouTube's automatic chapters are often wrong) or when the Music section is full, because then the video probably has more songs. Lists like `01 Song Title 00:01` work too. Other people's comments are used only when they list `Artist - Title`.
4. Song names without artists get the artist of the Music section when all its songs share one.
5. The lists are merged and de-duplicated; the Music section's own details (artist, album, cover) win.
6. Only if nothing was found: the **video title** (`Artist - Title`).

Each song is then matched on Apple Music through the iTunes API. PlayLister looks up the artist's own songs first, so covers, karaoke and piano versions by other artists are not picked; a plain text search is only the fallback, and results that look like covers are penalised. Rows can be:

- **matched**: link to the song on Apple Music;
- every song that comes from YouTube's Music section also gets a **Listen on YouTube** link to the original recording, even when Apple Music does not have it;
- **Low confidence**: a fuzzy match, worth checking;
- **Not found on Apple Music**: shown with the original text and no link.

## Settings (optional environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `PLAYLISTER_COUNTRY` | `US` | Apple Music storefront |
| `PLAYLISTER_COMMENT_LIMIT` | `100` | Comments read in the fallback step |
| `PLAYLISTER_MATCH_THRESHOLD` | `85` | Score for "matched" |
| `PLAYLISTER_LOW_THRESHOLD` | `65` | Score for "low confidence" |
| `PLAYLISTER_REQUEST_TIMEOUT` | `90` | Seconds before a request gives up with a "took too long" error |
| `PLAYLISTER_RESULT_TTL` | `600` | Seconds a finished result is remembered per video (`0` turns this off) |

## Known limitations

- Links only: no playlist creation, export or copy-all.
- Videos without a Music section or a text tracklist return no songs. Tracklists without artist names (`00:56 Song Title`) get the artist of the Music section when all its songs share one (for example a single-artist playlist). In a multi-artist mix they are still listed, with their time in the video, but marked "Artist not listed, so no Apple Music link", because a bare title cannot be matched reliably.
- Songs that are not on Apple Music (unreleased tracks, bootlegs, many DJ edits) cannot be linked.
- Covers, remixes and re-releases can link to a different release than the original.
- YouTube data comes from unofficial sources (`yt-dlp` and the watch page) and can break when YouTube changes. First try `pip install -U yt-dlp`.
- For personal, local use only; scraping YouTube pages is a grey area under YouTube's terms.
