from typing import Literal

from pydantic import BaseModel


class FoundSong(BaseModel):
    artist: str | None = None
    title: str
    album: str | None = None
    source: Literal["music_section", "description", "chapters", "comment", "title"]
    timestamp_s: int | None = None
    youtube_url: str | None = None  # the original recording's own YouTube video (Music section only)
    image_url: str | None = None  # cover art from the Music card (Music section only)
    artist_inferred: bool = False  # the artist was borrowed from the Music section, not listed for this song


class Track(BaseModel):
    found: FoundSong
    status: Literal["matched", "low_confidence", "not_found", "artist_unknown"]
    score: float
    track_name: str | None = None
    artist_name: str | None = None
    album_name: str | None = None
    release_date: str | None = None
    apple_url: str | None = None
    artwork_url: str | None = None  # cover art of the matched release


class PlaylistResult(BaseModel):
    video_id: str
    video_title: str
    tracks: list[Track]
