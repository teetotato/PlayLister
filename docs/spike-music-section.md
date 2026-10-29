# Spike: YouTube "Music" section (T-003)

Run: `python scripts/spike_music_section.py <id> --save` (2026-10-29).

## Result: Approach A works for all 3 videos. B and C were not needed for the Music section.

Approach A: `httpx` GET `https://www.youtube.com/watch?v=<id>` with browser-like `User-Agent`, `Accept-Language`, cookies `CONSENT=YES+1` and `SOCS=CAI`. No consent page was returned. `var ytInitialData = ` is parsed with `json.JSONDecoder().raw_decode`.

**The plan's key names were wrong.** `videoDescriptionMusicSectionRenderer` / `carouselLockupRenderer` / `infoRowRenderer` do not appear in the page (0 hits). YouTube now uses:

```
engagementPanels[*].engagementPanelSectionListRenderer.content
  .structuredDescriptionContentRenderer.items[*].horizontalCardListRenderer
    .header.richListHeaderRenderer.title.simpleText == "Music"      (subtitle: "10 songs")
    .cards[*].videoAttributeViewModel
        .title                         -> song title
        .subtitle                      -> artist
        .secondarySubtitle.content     -> album (key absent or "" when none)
```

Locate it by searching for any `horizontalCardListRenderer` whose header title is `Music` and whose cards are all `videoAttributeViewModel` (the index in `items` was 4 on all three videos but must not be hard-coded). The sibling list titled `Chapters` holds `macroMarkersListItemRenderer` cards and must not be mistaken for it.

Fixtures (`tests/fixtures/<id>_music_section.json`) hold the trimmed renderer: `header.richListHeaderRenderer.{title,subtitle}` and each card's `videoAttributeViewModel.{title,subtitle,secondarySubtitle}`. Full-fidelity renderers also contain `image`, `onTap`, `overflowMenuOnTap` etc., which the extractor ignores.

## Per video

| Video | Music section | Description tracklist | Chapters |
|---|---|---|---|
| `sunRCbqQ1CM` (DJ mix, "20 Tracks") | 10 songs, with artist and album | none | 18, title only (`Go Away`, `Sweet Time`, ...) |
| `21dqyBIyDwo` (Bossa Nova playlist) | 10 songs, with artist; 1 without album | 15 lines `mm:ss Title - Artist` | 15, `Title - Artist` |
| `rCagqfufIVk` (Tame Impala playlist) | 10 songs, artist always Tame Impala; 1 without album | 15 lines `mm:ss Title` (no artist) | 15, title only |

## Findings that affect later tasks

1. **The Music section is capped at 10 songs** even when the video has 15-20 (all three say "10 songs"). Other songs only come from the description/chapters.
2. **Tracklist order is `Title - Artist` in `21dqyBIyDwo`** (the plan's examples use `Artist - Title`). The regex cannot tell; swapped-order scoring in T-011 (D-012) covers it. The Music section gives the same songs as artist/title, and merge de-duplication (T-010) uses a swap-insensitive key so they collapse.
3. **Title-only lines (no artist, no separator) are common**: `sunRCbqQ1CM` chapters and `rCagqfufIVk` description/chapters. The plan's parser needs `Artist <sep> Title`, so for these videos it yields nothing and only the 10 Music-section songs are returned (5 of 15 missing for `rCagqfufIVk`, 8 of 18 for `sunRCbqQ1CM`). To be reviewed in T-015 (see Open Questions Q-4).
4. Text contains non-ASCII (`João`, `Água`): files must be read/written as UTF-8 (the Windows console needs `sys.stdout.reconfigure(encoding="utf-8")`).
5. yt-dlp returns `track`/`artist`/`album` = None for all three, so it is only useful for title, description and chapters.
6. Songs in the Music section expected counts: 10 / 10 / 10.
