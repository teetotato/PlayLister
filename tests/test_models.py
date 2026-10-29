from app.models import FoundSong, PlaylistResult, Track


def test_found_song_defaults() -> None:
    song = FoundSong(title="Gossip", source="description")
    assert song.model_dump() == {
        "artist": None, "title": "Gossip", "album": None,
        "source": "description", "timestamp_s": None, "youtube_url": None, "image_url": None, "artist_inferred": False,
    }


def test_not_found_track_allows_null_apple_fields() -> None:
    track = Track(found=FoundSong(title="x", source="title"), status="not_found", score=12.5)
    dumped = track.model_dump()
    for key in ("track_name", "artist_name", "album_name", "release_date", "apple_url"):
        assert dumped[key] is None


def test_playlist_result_round_trip() -> None:
    track = Track(
        found=FoundSong(artist="A", title="T", album="Al", source="music_section", timestamp_s=5),
        status="matched", score=97.0, track_name="T", artist_name="A", album_name="Al",
        release_date="2019-03-01", apple_url="https://music.apple.com/us/album/x",
    )
    result = PlaylistResult(video_id="sunRCbqQ1CM", video_title="Mix", tracks=[track])
    assert PlaylistResult(**result.model_dump()) == result


def test_artist_unknown_is_a_valid_status() -> None:
    track = Track(found=FoundSong(title="Child", source="chapters", timestamp_s=1545), status="artist_unknown", score=0.0)
    assert track.model_dump()["status"] == "artist_unknown"
    assert track.apple_url is None
