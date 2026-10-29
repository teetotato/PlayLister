"""Regression for the cover bug (D-018), replayed offline from real data.

Video P6E5mLWj61Y (a Frank Ocean playlist) used to link 5 of its 9 songs to karaoke, piano and
string-quartet covers. The fixtures are the video's Music section and the iTunes responses
recorded for it: the artist's own songs (`lookup`) and text-search results that are full of covers.
"""
import asyncio
import json
import re
from pathlib import Path

import httpx

from app import apple
from app.resolve import find_songs
from app.sources.music_section import extract_music_section
from app.youtube import VideoData

FIXTURES = Path(__file__).parent / "fixtures"
COVER_WORDS = re.compile(r"cover|tribute|karaoke|instrumental|piano|lullab|string quartet|originally performed|8-bit", re.I)

EXPECTED_ALBUMS = {
    "Super Rich Kids (Album Version)": "channel ORANGE",
    "Forrest Gump": "channel ORANGE",
    "SELF CONTROL": "Blonde",
    "NIGHTS": "Blonde",
    "Lost (Album Version)": "channel ORANGE",
    "Chanel": "Chanel - Single",
    "PINK + WHITE": "Blonde",
    "SKYLINE TO": "Blonde",
    "WHITE FERRARI": "Blonde",
}


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def video() -> VideoData:
    section = extract_music_section({"horizontalCardListRenderer": load("P6E5mLWj61Y_music_section.json")})
    return VideoData(title="Frank Ocean", description="", chapters=[], music_section=section)


def handler(lookup_has_songs: bool):
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lookup"):
            body = load("itunes_frank_ocean_lookup.json") if lookup_has_songs else {"results": [load("itunes_frank_ocean_lookup.json")["results"][0]]}
            return httpx.Response(200, json=body)
        if request.url.params["entity"] == "musicArtist":
            return httpx.Response(200, json=load("itunes_frank_ocean_artist.json"))
        return httpx.Response(200, json=load("itunes_frank_ocean_search.json"))  # the cover-filled text search
    return respond


def match(monkeypatch, lookup_has_songs: bool):
    real = httpx.AsyncClient
    monkeypatch.setattr(apple.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler(lookup_has_songs)), **kw))
    songs = find_songs(video(), lambda: [])
    return asyncio.run(apple.match_all(songs))


def test_fixture_search_results_really_are_full_of_covers() -> None:
    results = load("itunes_frank_ocean_search.json")["results"]
    covers = [r for r in results if COVER_WORDS.search(f"{r['trackName']} {r['artistName']} {r['collectionName']}")]
    assert len(covers) >= 10  # guards the test itself: the bug cannot be reproduced without covers in the data


def test_every_song_is_matched_to_frank_ocean_not_a_cover(monkeypatch) -> None:
    tracks = match(monkeypatch, lookup_has_songs=True)
    assert len(tracks) == 9
    for t in tracks:
        assert t.status == "matched", t.found.title
        assert t.artist_name == "Frank Ocean", t.found.title
        assert not COVER_WORDS.search(f"{t.track_name} {t.album_name}"), t.found.title
        assert t.album_name == EXPECTED_ALBUMS[t.found.title], t.found.title
    assert len({t.apple_url for t in tracks}) == 9
    for t in tracks:  # every card gets cover art from Apple, at the enlarged size
        assert t.artwork_url and t.artwork_url.startswith("https://") and "/200x200bb." in t.artwork_url, t.found.title


def test_without_the_artist_lookup_covers_are_still_never_linked(monkeypatch) -> None:
    """If the artist's songs are unavailable, only the cover-filled text search remains."""
    for t in match(monkeypatch, lookup_has_songs=False):
        assert t.status == "not_found" or t.artist_name == "Frank Ocean", (t.found.title, t.artist_name)
        assert t.apple_url is None or not COVER_WORDS.search(f"{t.track_name} {t.album_name}"), t.found.title
