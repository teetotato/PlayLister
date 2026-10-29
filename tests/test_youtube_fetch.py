import json

import httpx
import pytest
import yt_dlp

from app import youtube
from app.youtube import (
    VideoUnavailableError, YouTubeFetchError, fetch_comments, fetch_video,
)

INFO = {
    "title": "A Mix",
    "description": "desc",
    "chapters": [{"start_time": 0.0, "title": "One"}, {"start_time": 65.5, "title": "Two"}],
}
MUSIC = {"header": {"richListHeaderRenderer": {"title": {"simpleText": "Music"}}},
         "cards": [{"videoAttributeViewModel": {"title": "T", "subtitle": "A", "secondarySubtitle": {"content": "Al"}}}]}


def page(data: dict) -> str:
    return f"<html><script>var ytInitialData = {json.dumps(data)};</script></html>"


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_video(monkeypatch) -> None:
    monkeypatch.setattr(youtube, "_ydl_info", lambda vid, opts: INFO)
    data = {"x": [{"horizontalCardListRenderer": MUSIC}]}
    video = fetch_video("sunRCbqQ1CM", client_for(lambda req: httpx.Response(200, text=page(data))))
    assert video.title == "A Mix"
    assert video.chapters == [(0, "One"), (65, "Two")]
    assert [(s.artist, s.title, s.album) for s in video.music_section] == [("A", "T", "Al")]


def test_page_failure_degrades_to_no_music_section(monkeypatch) -> None:
    monkeypatch.setattr(youtube, "_ydl_info", lambda vid, opts: INFO)
    video = fetch_video("sunRCbqQ1CM", client_for(lambda req: httpx.Response(503)))
    assert video.title == "A Mix" and video.music_section == []


def test_consent_page_without_initial_data(monkeypatch) -> None:
    monkeypatch.setattr(youtube, "_ydl_info", lambda vid, opts: INFO)
    video = fetch_video("sunRCbqQ1CM", client_for(lambda req: httpx.Response(200, text="<html>consent</html>")))
    assert video.music_section == []


@pytest.mark.parametrize("message, error", [
    ("ERROR: [youtube] aaaaaaaaaaa: Video unavailable", VideoUnavailableError),
    ("ERROR: [youtube] aaaaaaaaaaa: This video is unavailable", VideoUnavailableError),
    ("ERROR: Private video. Sign in if you've been granted access", VideoUnavailableError),
    ("ERROR: Sign in to confirm your age", VideoUnavailableError),
    ("ERROR: Sign in to confirm you're not a bot", YouTubeFetchError),
    ("ERROR: Unable to download webpage: timed out", YouTubeFetchError),
])
def test_ytdlp_error_mapping(monkeypatch, message, error) -> None:
    class FakeYDL:
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def extract_info(self, url, download):
            raise yt_dlp.utils.DownloadError(message)

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", FakeYDL)
    with pytest.raises(error):
        fetch_video("aaaaaaaaaaa", client_for(lambda req: httpx.Response(200, text="")))


def test_fetch_comments_pinned_first_and_limited(monkeypatch) -> None:
    seen = {}

    def fake(video_id, opts):
        seen.update(opts)
        return {"comments": [{"text": "b"}, {"text": "pinned", "is_pinned": True}, {"text": ""}, {"text": "c"},
                             {"text": "by the uploader", "author_is_uploader": True}]}

    monkeypatch.setattr(youtube, "_ydl_info", fake)
    comments = fetch_comments("sunRCbqQ1CM", 3)
    assert [c.text for c in comments] == ["pinned", "by the uploader", "b"]  # pinned, then uploader, then top
    assert [c.authoritative for c in comments] == [True, True, False]
    assert seen["getcomments"] is True
    assert seen["extractor_args"]["youtube"]["max_comments"][0] == "3"
