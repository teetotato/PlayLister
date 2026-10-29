import asyncio
import json
from pathlib import Path

import httpx

from app import apple
from app.models import FoundSong

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def run_match(song: FoundSong, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await apple.match_song(client, song)
    return asyncio.run(go())


def always(name: str):
    return lambda request: httpx.Response(200, json=load(name))


def found(title: str, artist: str | None, album: str | None = None) -> FoundSong:
    return FoundSong(artist=artist, title=title, album=album, source="description")


def test_exact_match_populates_fields() -> None:
    track = run_match(found("Gossip", "Tame Impala"), always("itunes_exact.json"))
    assert track.status == "matched"
    assert track.score >= 85
    assert track.track_name == "Gossip"
    assert track.artist_name == "Tame Impala"
    assert track.album_name == "Currents"
    assert track.release_date == "2015-07-17"
    assert track.apple_url.startswith("https://music.apple.com/")


def test_request_parameters() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("entity") == "musicArtist":
            return httpx.Response(200, json=load("itunes_empty.json"))
        seen.append(request.url.params)
        return httpx.Response(200, json=load("itunes_exact.json"))

    run_match(found("Gossip (feat. Someone)", "Tame Impala"), handler)
    params = seen[0]
    assert params["term"] == "tame impala gossip"
    assert (params["media"], params["entity"], params["limit"], params["country"]) == ("music", "song", "25", "US")


def test_swapped_artist_and_title_matches() -> None:
    track = run_match(found("Tame Impala", "Gossip"), always("itunes_exact.json"))
    assert track.status == "matched"
    assert track.track_name == "Gossip"


def test_unrelated_candidates_are_not_found() -> None:
    track = run_match(found("Gossip", "Tame Impala"), always("itunes_unrelated.json"))
    assert track.status == "not_found"
    for field in ("track_name", "artist_name", "album_name", "release_date", "apple_url"):
        assert getattr(track, field) is None


def test_borderline_is_low_confidence() -> None:
    track = run_match(found("Midnight Rain Dance", "Blue Harbor"), always("itunes_borderline.json"))
    assert track.status == "low_confidence"
    assert track.apple_url is not None


def test_empty_results_not_found_and_title_only_retry() -> None:
    terms = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("entity") == "song":
            terms.append(request.url.params["term"])
        return httpx.Response(200, json=load("itunes_empty.json"))

    track = run_match(found("Gossip", "Tame Impala"), handler)
    assert track.status == "not_found"
    assert terms == ["tame impala gossip", "gossip"]


def test_title_only_retry_can_rescue_a_match() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        name = "itunes_exact.json" if request.url.params["term"] == "gossip" else "itunes_empty.json"
        return httpx.Response(200, json=load(name))

    assert run_match(found("Gossip", "Tame Impala"), handler).status == "matched"


def test_a_song_without_an_artist_is_listed_but_never_looked_up() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url)
        return httpx.Response(200, json=load("itunes_exact.json"))

    track = run_match(found("Gossip", None), handler)
    assert track.status == "artist_unknown"
    assert track.found.title == "Gossip"
    assert (track.apple_url, track.track_name, track.artwork_url) == (None, None, None)
    assert calls == []  # no iTunes request is wasted on a bare title


def test_album_bonus_prefers_matching_collection() -> None:
    data = {"results": [
        {"trackName": "Gossip", "artistName": "Tame Impala", "collectionName": "Greatest Hits", "releaseDate": "2020-01-01T00:00:00Z", "trackViewUrl": "https://music.apple.com/a"},
        {"trackName": "Gossip", "artistName": "Tame Impala", "collectionName": "Currents", "releaseDate": "2015-07-17T07:00:00Z", "trackViewUrl": "https://music.apple.com/b"},
    ]}
    track = run_match(found("Gosip", "Tame Impala", album="Currents"), lambda r: httpx.Response(200, json=data))
    assert track.apple_url == "https://music.apple.com/b"
    assert 94 < track.score < 100


def test_normalise() -> None:
    assert apple.normalise("  Água   de BEBER (Official Video) ") == "agua de beber"


ARTIST = {"artistId": 442122051, "artistName": "Frank Ocean", "wrapperType": "artist"}
ORIGINAL = {"wrapperType": "track", "trackName": "Nights", "artistName": "Frank Ocean", "collectionName": "Blonde",
            "releaseDate": "2016-08-20T07:00:00Z", "trackViewUrl": "https://music.apple.com/us/album/nights/1?i=2"}
COVERS = [
    {"trackName": "Nights", "artistName": "Blond Piano", "collectionName": "Piano Tribute to Frank Ocean",
     "releaseDate": "2017-03-19T07:00:00Z", "trackViewUrl": "https://music.apple.com/cover-piano"},
    {"trackName": "Nights (Originally Performed by Frank Ocean) [Karaoke]", "artistName": "Singer's Edge Karaoke",
     "collectionName": "Karaoke Hits", "releaseDate": "2017-01-01T07:00:00Z", "trackViewUrl": "https://music.apple.com/cover-karaoke"},
]


def frank_ocean_handler(calls: list[str], lookup_songs: list[dict]):
    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.path.endswith("/lookup"):
            calls.append("lookup")
            return httpx.Response(200, json={"results": [ARTIST, *lookup_songs]})
        if params["entity"] == "musicArtist":
            calls.append("artist")
            return httpx.Response(200, json={"results": [ARTIST]})
        calls.append("search")
        return httpx.Response(200, json={"results": COVERS})
    return handler


def test_original_comes_from_artist_lookup_not_cover_filled_search() -> None:
    calls: list[str] = []
    track = run_match(found("NIGHTS", "Frank Ocean", "Blonde"), frank_ocean_handler(calls, [ORIGINAL]))
    assert track.status == "matched"
    assert track.apple_url == ORIGINAL["trackViewUrl"]
    assert track.artist_name == "Frank Ocean"
    assert calls == ["artist", "lookup"]  # no text search needed


def test_covers_are_never_linked_when_the_original_is_missing() -> None:
    calls: list[str] = []
    track = run_match(found("NIGHTS", "Frank Ocean"), frank_ocean_handler(calls, []))
    assert track.status == "not_found"
    assert track.apple_url is None
    assert "search" in calls  # fell back to text search, which only returned covers


def test_album_version_noise_does_not_hide_the_original() -> None:
    original = {**ORIGINAL, "trackName": "Super Rich Kids (feat. Earl Sweatshirt)", "collectionName": "channel ORANGE"}
    track = run_match(found("Super Rich Kids (Album Version)", "Frank Ocean", "channel ORANGE"),
                      frank_ocean_handler([], [original]))
    assert track.status == "matched"
    assert track.apple_url == original["trackViewUrl"]


def test_album_picks_the_matching_release_among_duplicates() -> None:
    single = {**ORIGINAL, "collectionName": "Nights - Single", "trackViewUrl": "https://music.apple.com/single"}
    track = run_match(found("Nights", "Frank Ocean", "Blonde"), frank_ocean_handler([], [single, ORIGINAL]))
    assert track.apple_url == ORIGINAL["trackViewUrl"]


def test_swapped_artist_and_title_still_finds_the_artist() -> None:
    track = run_match(found("Frank Ocean", "Nights"), frank_ocean_handler([], [ORIGINAL]))
    assert track.status == "matched"
    assert track.apple_url == ORIGINAL["trackViewUrl"]


def test_cover_words_in_the_found_text_are_not_penalised() -> None:
    piano_man = {"trackName": "Piano Man", "artistName": "Billy Joel", "collectionName": "Piano Man",
                 "releaseDate": "1973-11-09T08:00:00Z", "trackViewUrl": "https://music.apple.com/piano-man"}
    track = run_match(found("Piano Man", "Billy Joel"), lambda r: httpx.Response(200, json={"results": [piano_man]}))
    assert track.status == "matched"


def test_solo_credit_outranks_a_collaboration() -> None:
    collab = {"trackName": "Bim Bom", "artistName": "Herbie Mann, Joao Gilberto & Antonio Carlos Jobim",
              "collectionName": "Recorded In Rio", "releaseDate": "1965-01-01T08:00:00Z", "trackViewUrl": "https://music.apple.com/collab"}
    solo = {**collab, "artistName": "Joao Gilberto", "collectionName": "O Mito", "trackViewUrl": "https://music.apple.com/solo"}
    track = run_match(found("Bim Bom", "João Gilberto"), lambda r: httpx.Response(200, json={"results": [collab, solo]}))
    assert track.apple_url == "https://music.apple.com/solo"


def test_collaboration_still_matches_a_single_credited_artist() -> None:
    collab = {"trackName": "The Girl from Ipanema", "artistName": "Stan Getz & João Gilberto",
              "collectionName": "Getz/Gilberto", "releaseDate": "1964-03-01T08:00:00Z", "trackViewUrl": "https://music.apple.com/gi"}
    track = run_match(found("The Girl From Ipanema", "Stan Getz"), lambda r: httpx.Response(200, json={"results": [collab]}))
    assert track.status == "matched"


def test_a_shorter_title_inside_a_longer_one_is_not_a_match() -> None:
    wrong = {"trackName": "Backwards (feat. Kendrick Lamar)", "artistName": "Tame Impala", "collectionName": "Divergent",
             "releaseDate": "2014-03-04T08:00:00Z", "trackViewUrl": "https://music.apple.com/wrong"}
    track = run_match(found("Feeling Like We Only Go Backwards", "Tame Impala"), lambda r: httpx.Response(200, json={"results": [wrong]}))
    assert track.status == "not_found"


def test_remastered_suffix_and_mono_version_still_match() -> None:
    cand = {"trackName": "The Girl from Ipanema - Remastered 2011", "artistName": "Stan Getz", "collectionName": "Getz/Gilberto",
            "releaseDate": "1964-03-01T08:00:00Z", "trackViewUrl": "https://music.apple.com/ok"}
    track = run_match(found("The Girl From Ipanema (Mono Version)", "Stan Getz"), lambda r: httpx.Response(200, json={"results": [cand]}))
    assert track.status == "matched"


def test_the_right_title_by_an_unrelated_artist_is_not_offered() -> None:
    other = {"trackName": "Super Rich Kids", "artistName": "Dean Nelson", "collectionName": "Super Rich Kids - Single",
             "releaseDate": "2019-01-01T08:00:00Z", "trackViewUrl": "https://music.apple.com/other-artist"}
    track = run_match(found("Super Rich Kids", "Frank Ocean"), lambda r: httpx.Response(200, json={"results": [other]}))
    assert track.status == "not_found"
    assert track.apple_url is None


ART = "https://is1-ssl.mzstatic.com/image/thumb/Music116/v4/cd/d3/d0/x/1827849271625.jpg/100x100bb.jpg"


def test_artwork_is_enlarged_and_limited_to_apples_image_host() -> None:
    def match_with(artwork):
        apple.clear_cache()  # the same search term is answered from the cache otherwise
        cand = {"trackName": "Gossip", "artistName": "Tame Impala", "collectionName": "Currents",
                "releaseDate": "2015-07-17T07:00:00Z", "trackViewUrl": "https://music.apple.com/g", "artworkUrl100": artwork}
        return run_match(found("Gossip", "Tame Impala"), lambda r: httpx.Response(200, json={"results": [cand]}))

    assert match_with(ART).artwork_url == ART.replace("100x100bb", "200x200bb")
    for bad in ("https://evil.example/100x100bb.jpg", "http://is1-ssl.mzstatic.com/a/100x100bb.jpg",
                "https://mzstatic.com.evil.example/a.jpg", "javascript:alert(1)", None, 5):
        assert match_with(bad).artwork_url is None


def test_not_found_tracks_have_no_artwork() -> None:
    track = run_match(found("Gossip", "Tame Impala"), always("itunes_unrelated.json"))
    assert track.status == "not_found" and track.artwork_url is None


def _cand(title: str, artist: str = "Daniel Caesar") -> dict:
    return {"trackName": title, "artistName": artist, "collectionName": "NEVER ENOUGH",
            "releaseDate": "2023-04-03T07:00:00Z", "trackViewUrl": f"https://music.apple.com/{title}"}


def test_a_near_miss_title_by_the_right_artist_is_never_confident() -> None:
    track = run_match(found("Unstable", "Daniel Caesar"), lambda r: httpx.Response(200, json={"results": [_cand("Unstoppable")]}))
    assert track.status == "low_confidence"  # not "matched": the title is only 84% alike


def test_a_different_title_by_the_right_artist_is_not_offered() -> None:
    for wanted, offered in (("Love Me", "Let Me Go"), ("New Orleans", "Neu Roses (Transgressor's Song)"), ("The Deal", "THE GLADE")):
        apple.clear_cache()
        track = run_match(found(wanted, "Daniel Caesar"), lambda r, o=offered: httpx.Response(200, json={"results": [_cand(o)]}))
        assert track.status == "not_found", wanted
        assert track.apple_url is None


def test_small_typos_in_the_title_still_match() -> None:
    track = run_match(found("Feeling Like We Only Go Backwards", "Tame Impala"),
                      lambda r: httpx.Response(200, json={"results": [_cand("Feels Like We Only Go Backwards", "Tame Impala")]}))
    assert track.status == "matched"


def _inferred(title: str) -> FoundSong:
    return FoundSong(artist="Daniel Caesar", title=title, source="chapters", timestamp_s=60, artist_inferred=True)


def test_an_inferred_artist_is_dropped_when_the_song_is_not_theirs() -> None:
    track = run_match(_inferred("Grace"), lambda r: httpx.Response(200, json={"results": []}))
    assert track.status == "artist_unknown"
    assert track.found.artist is None and track.found.title == "Grace" and track.found.timestamp_s == 60
    assert track.apple_url is None


def test_an_inferred_artist_still_links_when_the_song_is_theirs() -> None:
    track = run_match(_inferred("Unstoppable"), lambda r: httpx.Response(200, json={"results": [_cand("Unstoppable")]}))
    assert track.status == "matched"
    assert track.found.artist == "Daniel Caesar"
