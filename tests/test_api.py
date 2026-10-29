import pytest
from fastapi.testclient import TestClient

from app import main
from app.models import FoundSong, Track
from app.youtube import VideoData, VideoUnavailableError, YouTubeFetchError

client = TestClient(main.app)
URL = "https://www.youtube.com/watch?v=sunRCbqQ1CM"


def song(title: str) -> FoundSong:
    return FoundSong(artist="A", title=title, source="music_section")


@pytest.fixture
def stubbed(monkeypatch):
    monkeypatch.setattr(main.youtube, "fetch_video", lambda vid: VideoData(title="Mix", description=""))
    monkeypatch.setattr(main.resolve, "find_songs", lambda video, fetcher: [song("One"), song("Two")])

    async def fake_match_all(songs):
        return [
            Track(found=s, status="matched", score=99.0, track_name=s.title, artist_name="A",
                  release_date="2020-01-01", apple_url=f"https://music.apple.com/{s.title}")
            for s in songs
        ]

    monkeypatch.setattr(main.apple, "match_all", fake_match_all)


def test_valid_url(stubbed) -> None:
    response = client.post("/api/playlist", json={"url": URL})
    assert response.status_code == 200
    body = response.json()
    assert body["video_id"] == "sunRCbqQ1CM"
    assert body["video_title"] == "Mix"
    assert [t["track_name"] for t in body["tracks"]] == ["One", "Two"]


@pytest.mark.parametrize("payload", [
    {"url": "https://evil.com/watch?v=sunRCbqQ1CM"},
    {"url": "nonsense"},
    {"url": ""},
    {},
    {"url": 5},
])
def test_invalid_url_is_400(payload) -> None:
    response = client.post("/api/playlist", json=payload)
    assert response.status_code == 400
    assert response.json()["error"]


def test_unavailable_video_is_404(monkeypatch) -> None:
    def raise_unavailable(vid):
        raise VideoUnavailableError("This video is unavailable.")

    monkeypatch.setattr(main.youtube, "fetch_video", raise_unavailable)
    response = client.post("/api/playlist", json={"url": URL})
    assert response.status_code == 404
    assert response.json() == {"error": "This video is unavailable."}


def test_fetch_failure_is_502(monkeypatch) -> None:
    def raise_fetch(vid):
        raise YouTubeFetchError("Could not fetch.")

    monkeypatch.setattr(main.youtube, "fetch_video", raise_fetch)
    assert client.post("/api/playlist", json={"url": URL}).status_code == 502


def test_unexpected_error_does_not_leak(monkeypatch) -> None:
    def boom(vid):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(main.youtube, "fetch_video", boom)
    response = client.post("/api/playlist", json={"url": URL})
    assert response.status_code == 500
    assert "secret" not in response.text


def test_no_songs_is_200_with_empty_tracks(monkeypatch) -> None:
    monkeypatch.setattr(main.youtube, "fetch_video", lambda vid: VideoData(title="Silent", description=""))
    monkeypatch.setattr(main.resolve, "find_songs", lambda video, fetcher: [])
    response = client.post("/api/playlist", json={"url": URL})
    assert response.status_code == 200
    assert response.json()["tracks"] == []


def test_comments_fetcher_is_lazy_and_uses_video_id(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(main.youtube, "fetch_video", lambda vid: VideoData(title="x", description=""))
    monkeypatch.setattr(main.youtube, "fetch_comments", lambda vid, limit: calls.append((vid, limit)) or [])
    monkeypatch.setattr(main.resolve, "find_songs", lambda video, fetcher: fetcher() and [])
    client.post("/api/playlist", json={"url": URL})
    assert calls == [("sunRCbqQ1CM", main.config.COMMENT_LIMIT)]


def test_index_page_has_required_elements() -> None:
    response = client.get("/")
    assert response.status_code == 200
    for needle in ('id="url-input"', 'id="go-btn"', 'id="results"'):
        assert needle in response.text


def test_second_request_for_the_same_video_is_served_from_the_cache(stubbed, monkeypatch) -> None:
    fetches = []
    real = main.youtube.fetch_video
    monkeypatch.setattr(main.youtube, "fetch_video", lambda vid: fetches.append(vid) or real(vid))
    first = client.post("/api/playlist", json={"url": URL})
    second = client.post("/api/playlist", json={"url": "https://youtu.be/sunRCbqQ1CM?t=5"})  # same video, other URL form
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert fetches == ["sunRCbqQ1CM"]


def test_empty_results_are_not_cached(monkeypatch) -> None:
    fetches = []
    monkeypatch.setattr(main.youtube, "fetch_video", lambda vid: fetches.append(vid) or VideoData(title="Silent", description=""))
    monkeypatch.setattr(main.resolve, "find_songs", lambda video, fetcher: [])
    client.post("/api/playlist", json={"url": URL})
    client.post("/api/playlist", json={"url": URL})
    assert len(fetches) == 2


def test_errors_are_not_cached(monkeypatch) -> None:
    calls = []

    def flaky(vid):
        calls.append(vid)
        raise YouTubeFetchError("Could not fetch.")

    monkeypatch.setattr(main.youtube, "fetch_video", flaky)
    client.post("/api/playlist", json={"url": URL})
    client.post("/api/playlist", json={"url": URL})
    assert len(calls) == 2


def test_slow_request_times_out_with_504(monkeypatch) -> None:
    import time

    monkeypatch.setattr(main.config, "REQUEST_TIMEOUT_S", 0.05)
    monkeypatch.setattr(main.youtube, "fetch_video", lambda vid: time.sleep(0.5) or VideoData(title="x", description=""))
    response = client.post("/api/playlist", json={"url": URL})
    assert response.status_code == 504
    assert "too long" in response.json()["error"]


def test_static_files_are_revalidated_so_changes_show_up() -> None:
    for path in ("/", "/app.js", "/style.css"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"
    etag = client.get("/app.js").headers["etag"]
    assert client.get("/app.js", headers={"If-None-Match": etag}).status_code == 304  # unchanged file costs no body
