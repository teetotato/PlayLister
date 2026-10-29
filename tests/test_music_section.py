import json
from pathlib import Path

import pytest

from app.sources.music_section import extract_music_section

FIXTURES = Path(__file__).parent / "fixtures"
VIDEO_IDS = ["sunRCbqQ1CM", "21dqyBIyDwo", "rCagqfufIVk"]


def wrap(renderer: dict) -> dict:
    """Embed the saved renderer where it lives in ytInitialData."""
    return {"engagementPanels": [{"engagementPanelSectionListRenderer": {"content": {
        "structuredDescriptionContentRenderer": {"items": [
            {"horizontalCardListRenderer": {"header": {"richListHeaderRenderer": {"title": {"simpleText": "Chapters"}}},
                                            "cards": [{"macroMarkersListItemRenderer": {}}]}},
            {"horizontalCardListRenderer": renderer},
        ]}}}}]}


@pytest.mark.parametrize("video_id", VIDEO_IDS)
def test_fixture_songs(video_id: str) -> None:
    renderer = json.loads((FIXTURES / f"{video_id}_music_section.json").read_text(encoding="utf-8"))
    songs = extract_music_section(wrap(renderer))
    assert len(songs) == 10
    for song in songs:
        assert song.artist and song.title
        assert song.source == "music_section"
        assert song.timestamp_s is None


def test_album_present_and_absent() -> None:
    renderer = json.loads((FIXTURES / "rCagqfufIVk_music_section.json").read_text(encoding="utf-8"))
    songs = extract_music_section(wrap(renderer))
    assert (songs[0].title, songs[0].artist, songs[0].album) == ("Gossip", "Tame Impala", "Currents")
    assert songs[3].title == "On Track" and songs[3].album is None


def test_entries_without_title_are_skipped() -> None:
    renderer = {
        "header": {"richListHeaderRenderer": {"title": {"simpleText": "Music"}}},
        "cards": [
            {"videoAttributeViewModel": {"subtitle": "No Title"}},
            {"videoAttributeViewModel": {"title": "Kept", "subtitle": "A"}},
        ],
    }
    assert [s.title for s in extract_music_section(wrap(renderer))] == ["Kept"]


@pytest.mark.parametrize("data", [
    {},
    {"horizontalCardListRenderer": "oops"},
    {"horizontalCardListRenderer": {"header": None, "cards": None}},
    {"horizontalCardListRenderer": {"header": {"richListHeaderRenderer": {"title": 5}}, "cards": [1]}},
    [1, 2, {"a": None}],
])
def test_absent_or_malformed_returns_empty(data) -> None:
    assert extract_music_section(data) == []


def test_original_recording_link_is_built_from_the_video_id() -> None:
    renderer = json.loads((FIXTURES / "P6E5mLWj61Y_music_section.json").read_text(encoding="utf-8"))
    songs = extract_music_section(wrap(renderer))
    assert songs[0].youtube_url == "https://www.youtube.com/watch?v=0XCQNpjWmRE"  # Super Rich Kids
    assert all(s.youtube_url and s.youtube_url.startswith("https://www.youtube.com/watch?v=") for s in songs)


def test_a_card_without_a_link_still_yields_the_song() -> None:
    renderer = json.loads((FIXTURES / "21dqyBIyDwo_music_section.json").read_text(encoding="utf-8"))
    songs = extract_music_section(wrap(renderer))
    assert len(songs) == 10
    assert any(s.youtube_url is None for s in songs)
    assert any(s.youtube_url for s in songs)


def test_invalid_video_ids_are_dropped() -> None:
    def card(video_id) -> dict:
        return {"videoAttributeViewModel": {"title": "T", "subtitle": "A", "onTap": {
            "innertubeCommand": {"watchEndpoint": {"videoId": video_id}}}}}

    renderer = {
        "header": {"richListHeaderRenderer": {"title": {"simpleText": "Music"}}},
        "cards": [card("0XCQNpjWmRE"), card("short"), card("has/slash/11"), card("javascript:1"), card(123), card(None)],
    }
    assert [s.youtube_url for s in extract_music_section(wrap(renderer))] == [
        "https://www.youtube.com/watch?v=0XCQNpjWmRE", None, None, None, None, None]


def test_cover_art_is_resized_google_hosted_image() -> None:
    renderer = json.loads((FIXTURES / "rCagqfufIVk_music_section.json").read_text(encoding="utf-8"))
    songs = extract_music_section(wrap(renderer))
    with_art = [s for s in songs if s.image_url]
    assert len(with_art) == 9  # "On Track" has no album and only YouTube's generic icon
    assert all(s.image_url.startswith("https://yt3.googleusercontent.com/") and s.image_url.endswith("=s200-c") for s in with_art)
    assert next(s for s in songs if s.title == "On Track").image_url is None


def test_generic_placeholder_and_foreign_hosts_are_not_used_as_cover_art() -> None:
    renderer = json.loads((FIXTURES / "21dqyBIyDwo_music_section.json").read_text(encoding="utf-8"))
    songs = {s.title: s for s in extract_music_section(wrap(renderer))}
    assert songs["Bim Bom"].image_url is None  # YouTube's generic gstatic.com icon
    assert songs["Take Me To Aruanda"].image_url is not None

    def card(url) -> dict:
        return {"videoAttributeViewModel": {"title": "T", "image": {"sources": [{"url": url}]}}}

    section = {
        "header": {"richListHeaderRenderer": {"title": {"simpleText": "Music"}}},
        "cards": [card("https://evil.example/a.jpg"), card("http://yt3.googleusercontent.com/abc"),
                  card("https://yt3.googleusercontent.com.evil.example/abc"), card("javascript:alert(1)"), card(None),
                  {"videoAttributeViewModel": {"title": "T", "image": "oops"}}],
    }
    assert [s.image_url for s in extract_music_section(wrap(section))] == [None] * 6
