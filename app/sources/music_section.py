import re
from typing import Any, Iterator

from app.models import FoundSong

WATCH_URL = "https://www.youtube.com/watch?v={}"
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_COVER_HOST = re.compile(r"^https://[a-z0-9-]+\.googleusercontent\.com/[A-Za-z0-9_-]+$")
COVER_SIZE = 200


def _walk(node: Any) -> Iterator[Any]:
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        if isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)


def _text(node: Any) -> str | None:
    """Plain string, {"simpleText"}, {"content"} or {"runs"} -> str."""
    if isinstance(node, str):
        return node.strip() or None
    if isinstance(node, dict):
        if isinstance(node.get("simpleText"), str):
            return node["simpleText"].strip() or None
        if isinstance(node.get("content"), str):
            return node["content"].strip() or None
        if isinstance(node.get("runs"), list):
            joined = "".join(r.get("text", "") for r in node["runs"] if isinstance(r, dict))
            return joined.strip() or None
    return None


def _is_music_list(renderer: Any) -> bool:
    if not isinstance(renderer, dict):
        return False
    header = renderer.get("header")
    if not isinstance(header, dict):
        return False
    title = _text(header.get("richListHeaderRenderer", {}).get("title"))
    cards = renderer.get("cards")
    return (
        title == "Music"
        and isinstance(cards, list)
        and bool(cards)
        and all(isinstance(c, dict) and "videoAttributeViewModel" in c for c in cards)
    )


def extract_music_section(initial_data: dict) -> list[FoundSong]:
    """Songs from the "Music" card list in ytInitialData; [] when absent or malformed."""
    try:
        for node in _walk(initial_data):
            renderer = node.get("horizontalCardListRenderer") if isinstance(node, dict) else None
            if _is_music_list(renderer):
                return _songs(renderer["cards"])
    except (AttributeError, TypeError):
        return []
    return []


def _original_video_url(model: dict) -> str | None:
    """Link to the original recording's YouTube video, built from its validated 11-character id."""
    node: Any = model
    for key in ("onTap", "innertubeCommand", "watchEndpoint", "videoId"):
        node = node.get(key) if isinstance(node, dict) else None
    return WATCH_URL.format(node) if isinstance(node, str) and _VIDEO_ID.match(node) else None


def _cover_url(model: dict) -> str | None:
    """Cover art from the card, resized to COVER_SIZE px. Only Google-hosted images are accepted
    (this skips YouTube's generic placeholder icon, which lives on gstatic.com)."""
    sources = model.get("image", {}).get("sources") if isinstance(model.get("image"), dict) else None
    url = sources[0].get("url") if isinstance(sources, list) and sources and isinstance(sources[0], dict) else None
    if not isinstance(url, str) or not _COVER_HOST.match(url):
        return None
    return f"{url}=s{COVER_SIZE}-c"


def _songs(cards: list[dict]) -> list[FoundSong]:
    songs = []
    for card in cards:
        model = card["videoAttributeViewModel"]
        title = _text(model.get("title"))
        if not title:
            continue
        songs.append(
            FoundSong(
                artist=_text(model.get("subtitle")),
                title=title,
                album=_text(model.get("secondarySubtitle")),
                source="music_section",
                youtube_url=_original_video_url(model),
                image_url=_cover_url(model),
            )
        )
    return songs
