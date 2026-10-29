# End-to-end results (T-015)

Run: `python scripts/e2e.py` on 2026-10-29, US storefront, thresholds `MATCH_THRESHOLD=85`, `LOW_THRESHOLD=65` (unchanged; no tuning needed).

| Video | Songs found | Sources | Matched | Low confidence | Not found |
|---|---|---|---|---|---|
| `sunRCbqQ1CM` Wav Session 17 mix ("20 Tracks") | 10 | music_section 10 | 10 | 0 | 0 |
| `21dqyBIyDwo` Bossa Nova Playlist | 16 | music_section 10, description 6 (15 listed + 1 Music-only song, after merging 9 duplicates) | 16 | 0 | 0 |
| `rCagqfufIVk` Tame Impala playlist | 15 | music_section 10, description 5 (title-only lines, artist borrowed from the Music section) | 15 | 0 | 0 |

No unhandled exceptions. `pytest -q` passes (122 tests at the latest run).

## Spot-check

The first 5 matched links of each video (15 in total) were fetched: all returned HTTP 200 and the page named the expected song. All titles and artists in the full rows were read by eye and look correct, including the `Title - Artist` lines from the Bossa Nova description (matched via swapped-order scoring) and accented names (`Água de Beber`, `João Gilberto`).

## Update after the follow-up changes (2026-10-29)

- Matching now prefers the artist's own songs and rejects covers (D-018); checked on a fourth video, `P6E5mLWj61Y` (Frank Ocean, 9 songs, all matched to Frank Ocean's recordings on the right albums).
- Title-only tracklists are used when the Music section has a single artist (D-019), which brought `rCagqfufIVk` from 10 to 15 songs. Whole-string title matching fixed `Feeling Like We Only Go Backwards`, which had linked to `Backwards (feat. Kendrick Lamar)`.
- All four videos: every song matched, none low confidence or not found (50 songs). 138 tests pass after the later additions (regression test for `P6E5mLWj61Y` from recorded data, request timeout, result cache, minimum artist similarity).
- `scripts/e2e.py` now accepts `--json` and `--compare OLD.json` (see the README).

## Known gaps (details in `docs/spike-music-section.md`)

1. **Multi-artist mixes with title-only tracklists cannot be linked.** `sunRCbqQ1CM` has 18 chapters (`Go Away`, `Dance With Me`, ...) without artist names. They are now listed as `artist_unknown` rows (plain text with the video timestamp, no link; D-026): 23 rows = 10 matched Music-section songs + 13 artist-less titles. A trial that tried to link them matched 12 of 13 to unrelated songs (e.g. `Child` -> `Sweet Child O' Mine`). Only Claude-based parsing (needs an API key) could resolve the artists. One chapter and a Music-section song can be the same song under different names (`Strawberry Face` vs `STRAWBERRY FIELDS`) and then show twice.
2. (Closed) The browser UI was confirmed working by the user on 2026-10-29. Earlier note: the UI was first not exercised in a real browser: the API and static files were verified over HTTP (`/`, `/app.js`, `/api/health`, `/api/playlist`) and `app.js` passes `node --check`. The manual UI checks in T-014 (loading text, badge, inline error, console) are still to be done by hand.

## iTunes rate limit (Q-2)

No 403/429 was seen: 36 searches across the three videos, run with concurrency 3, all succeeded. Mixes of 30+ songs have not been tried.
