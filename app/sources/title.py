import re

from app.models import FoundSong

SEPARATOR = re.compile(r"\s+[-–—]\s+")
_NOISE_WORDS = (
    r"official|music|video|audio|lyrics?|lyric|visuali[sz]er|hd|hq|4k|"
    r"remaster(?:ed)?|full|album|single|version|\d{4}"
)
_NOISE_GROUP = re.compile(
    rf"\s*[\(\[]\s*(?:(?:{_NOISE_WORDS})\b[\s\-/&+]*)+[\)\]]", re.IGNORECASE
)


def strip_noise(text: str) -> str:
    """Remove bracketed noise such as (Official Video) or [4K]."""
    return _NOISE_GROUP.sub("", text).strip()


def parse_title(title: str) -> FoundSong | None:
    parts = SEPARATOR.split(title.strip(), maxsplit=1)
    if len(parts) != 2:
        return None
    artist, song = parts[0].strip(), strip_noise(parts[1])
    if not artist or not song:
        return None
    return FoundSong(artist=artist, title=song, source="title")
