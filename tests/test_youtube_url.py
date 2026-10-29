import pytest

from app.youtube import parse_video_id


@pytest.mark.parametrize("url, expected", [
    ("https://www.youtube.com/watch?v=sunRCbqQ1CM", "sunRCbqQ1CM"),
    ("https://www.youtube.com/watch?v=21dqyBIyDwo", "21dqyBIyDwo"),
    ("https://www.youtube.com/watch?v=rCagqfufIVk&t=354s", "rCagqfufIVk"),
    ("https://youtu.be/sunRCbqQ1CM?t=5", "sunRCbqQ1CM"),
    ("https://www.youtube.com/shorts/sunRCbqQ1CM", "sunRCbqQ1CM"),
    ("https://www.youtube.com/embed/sunRCbqQ1CM", "sunRCbqQ1CM"),
    ("https://www.youtube.com/live/sunRCbqQ1CM?feature=share", "sunRCbqQ1CM"),
    ("https://m.youtube.com/watch?v=sunRCbqQ1CM", "sunRCbqQ1CM"),
    ("https://music.youtube.com/watch?v=sunRCbqQ1CM&list=PL123", "sunRCbqQ1CM"),
    ("youtube.com/watch?v=sunRCbqQ1CM", "sunRCbqQ1CM"),
    ("  https://www.youtube.com/watch?v=sunRCbqQ1CM  ", "sunRCbqQ1CM"),
])
def test_valid(url: str, expected: str) -> None:
    assert parse_video_id(url) == expected


@pytest.mark.parametrize("url", [
    "https://evil.com/watch?v=sunRCbqQ1CM",
    "https://www.youtube.com.evil.com/watch?v=sunRCbqQ1CM",
    "https://www.youtube.com/playlist?list=PL123",
    "https://www.youtube.com/watch?v=short",
    "https://www.youtube.com/watch",
    "https://www.youtube.com/@channel",
    "not a url at all",
    "",
])
def test_invalid(url: str) -> None:
    with pytest.raises(ValueError):
        parse_video_id(url)
