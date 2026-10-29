import re
from typing import Callable

from rapidfuzz import fuzz

from app.apple import normalise
from app.models import FoundSong
from app.sources.title import parse_title
from app.sources.tracklist import MIN_SONGS, parse_chapter_titles, parse_chapters, parse_titles, parse_tracklist
from app.youtube import Comment, VideoData

DUPLICATE_RATIO = 90
MUSIC_SECTION_CAP = 10  # YouTube shows at most this many songs, so a full section suggests there are more
_BRACKETED = re.compile(r"[\(\[][^\)\]]*[\)\]]")


def _forms(song: FoundSong) -> list[str]:
    """Normalised "artist title" in both orders (tracklists often say "title - artist"),
    each with and without any bracketed text such as "(Mono Version)"."""
    artist = song.artist or ""
    forms = []
    for first, second in ((artist, song.title), (song.title, artist)):
        text = f"{first} {second}"
        forms.append(normalise(text))
        forms.append(normalise(_BRACKETED.sub(" ", text)))
    return forms


def _is_duplicate(a: FoundSong, b: FoundSong) -> bool:
    if a.artist is None or b.artist is None:  # title-only entries can only be compared by title
        titles_a = {normalise(a.title), normalise(_BRACKETED.sub(" ", a.title))}
        titles_b = {normalise(b.title), normalise(_BRACKETED.sub(" ", b.title))}
        return any(fuzz.ratio(x, y) >= DUPLICATE_RATIO for x in titles_a for y in titles_b)
    straight, straight_plain = _forms(b)[:2]
    return any(
        fuzz.ratio(form, target) >= DUPLICATE_RATIO
        for form in _forms(a)
        for target in (straight, straight_plain)
    )


def _combine(kept: FoundSong, duplicate: FoundSong) -> FoundSong:
    """Merge two entries for the same song. Music-section artist/title are authoritative."""
    base, other = (duplicate, kept) if duplicate.source == "music_section" else (kept, duplicate)
    return base.model_copy(update={
        "album": base.album or other.album,
        "youtube_url": base.youtube_url or other.youtube_url,
        "image_url": base.image_url or other.image_url,
        "timestamp_s": base.timestamp_s if base.timestamp_s is not None else other.timestamp_s,
    })


def _merge(primary: list[FoundSong], extra: list[FoundSong]) -> list[FoundSong]:
    """`primary` order first, then `extra` songs not already present."""
    merged = list(primary)
    for song in extra:
        for index, existing in enumerate(merged):
            if _is_duplicate(existing, song):
                merged[index] = _combine(existing, song)
                break
        else:
            merged.append(song)
    return merged


def _shared_artist(music: list[FoundSong]) -> str | None:
    """The artist every Music-section song has, if there are enough songs and they all agree."""
    artists = [song.artist for song in music if song.artist]
    if len(artists) >= MIN_SONGS and len({normalise(a) for a in artists}) == 1:
        return artists[0]
    return None


def _with_shared_artist(titles: list[FoundSong], music: list[FoundSong]) -> list[FoundSong]:
    """Give artist-less songs the artist every Music-section song shares, if any.

    With several artists the titles stay artist-less: they are still listed (with their timestamps),
    but never matched, because a bare title like "Child" or "Focus" matches many unrelated songs.
    """
    artist = _shared_artist(music)
    if artist is None:
        return titles
    return [song.model_copy(update={"artist": artist, "artist_inferred": True}) for song in titles]


def _comment_tracklist(comments: list[Comment], music: list[FoundSong]) -> list[FoundSong]:
    """The first comment that holds a tracklist. Anyone's comment may list `Artist - Title` lines,
    but title-only lists are only trusted from the pinned or uploader's own comment, and only
    for videos that have a Music section (i.e. are music), so a viewer's timestamps are not read as songs."""
    for comment in comments:
        songs = parse_tracklist(comment.text, "comment")
        if not songs and comment.authoritative and music:
            songs = _with_shared_artist(parse_titles(comment.text, "comment"), music)
        if songs:
            return songs
    return []


def find_songs(video: VideoData, comments_fetcher: Callable[[], list[Comment]]) -> list[FoundSong]:
    music = video.music_section
    tracklist = _merge(
        parse_tracklist(video.description, "description"),
        parse_chapters(video.chapters),
    )
    if tracklist:
        return _merge(tracklist, music)

    # No `Artist - Title` tracklist. Title-only chapters can be wrong (YouTube's auto-generated ones
    # often are), so when the video's author may have listed the real songs in a comment, look there first.
    title_only = (
        _with_shared_artist(_merge(parse_titles(video.description, "description"), parse_chapter_titles(video.chapters)), music)
        if music else []
    )
    if not music or title_only or len(music) >= MUSIC_SECTION_CAP:
        from_comments = _comment_tracklist(comments_fetcher(), music)
        if from_comments:
            return _merge(from_comments, music)
    if title_only:
        return _merge(title_only, music)
    if music:
        return list(music)

    from_title = parse_title(video.title)
    return [from_title] if from_title else []
