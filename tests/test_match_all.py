import asyncio
import json
from pathlib import Path

import httpx

from app import apple
from app.models import FoundSong

FIXTURES = Path(__file__).parent / "fixtures"
EXACT = json.loads((FIXTURES / "itunes_exact.json").read_text(encoding="utf-8"))


def song(title: str, artist: str = "Tame Impala") -> FoundSong:
    return FoundSong(artist=artist, title=title, source="description")


def patch_client(monkeypatch, handler) -> None:
    real = httpx.AsyncClient
    monkeypatch.setattr(apple.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def song_search(handler):
    """Answer artist lookups with nothing and pass song searches to `handler`."""
    def wrapped(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("entity") != "song":
            return httpx.Response(200, json={"results": []})
        return handler(request)
    return wrapped


def echo_handler(request: httpx.Request) -> httpx.Response:
    name = request.url.params["term"].split(" ", 2)[-1].title()
    return httpx.Response(200, json={"results": [{
        "trackName": name, "artistName": "Tame Impala", "collectionName": "X",
        "releaseDate": "2015-01-01T00:00:00Z", "trackViewUrl": f"https://music.apple.com/{name}",
    }]})


def test_thirty_songs_in_order(monkeypatch) -> None:
    patch_client(monkeypatch, song_search(echo_handler))
    songs = [song(f"Song{n}") for n in range(30)]
    tracks = asyncio.run(apple.match_all(songs))
    assert [t.found.title for t in tracks] == [s.title for s in songs]
    assert all(t.status == "matched" for t in tracks)


def test_429_then_200_succeeds(monkeypatch) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429) if len(calls) == 1 else httpx.Response(200, json=EXACT)

    patch_client(monkeypatch, song_search(handler))
    [track] = asyncio.run(apple.match_all([song("Gossip")]))
    assert track.status == "matched"
    assert len(calls) == 2


def test_persistent_429_is_not_found_without_raising(monkeypatch) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429)

    patch_client(monkeypatch, handler)
    tracks = asyncio.run(apple.match_all([song("Gossip"), song("Other")]))
    assert [t.status for t in tracks] == ["not_found", "not_found"]
    assert len(calls) >= 2 * 4  # 1 try + 3 retries per distinct search


def test_timeout_is_retried(monkeypatch) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json=EXACT)

    patch_client(monkeypatch, handler)
    [track] = asyncio.run(apple.match_all([song("Gossip")]))
    assert track.status == "matched"


def test_duplicate_searches_hit_transport_once(monkeypatch) -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["term"])
        return httpx.Response(200, json=EXACT)

    patch_client(monkeypatch, song_search(handler))
    tracks = asyncio.run(apple.match_all([song("Gossip")] * 5))
    assert len(tracks) == 5
    assert calls == ["tame impala gossip"]


def test_artist_lookup_is_shared_across_songs_of_one_artist(monkeypatch) -> None:
    calls = []
    artist = {"artistId": 7, "artistName": "Tame Impala"}
    songs = [{"trackName": f"Song{n}", "artistName": "Tame Impala", "collectionName": "X",
              "releaseDate": "2015-01-01T00:00:00Z", "trackViewUrl": f"https://music.apple.com/{n}"} for n in range(10)]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/lookup"):
            calls.append("lookup")
            return httpx.Response(200, json={"results": [artist, *songs]})
        calls.append(request.url.params["entity"])
        return httpx.Response(200, json={"results": [artist]})

    patch_client(monkeypatch, handler)
    tracks = asyncio.run(apple.match_all([song(f"Song{n}") for n in range(10)]))
    assert [t.status for t in tracks] == ["matched"] * 10
    assert calls.count("lookup") == 1
    assert calls.count("musicArtist") == 1
