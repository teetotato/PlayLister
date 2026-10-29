from app.sources.title import parse_title


def test_official_video_noise_removed() -> None:
    song = parse_title("Daft Punk - One More Time (Official Video)")
    assert song is not None
    assert (song.artist, song.title, song.source) == ("Daft Punk", "One More Time", "title")


def test_no_separator() -> None:
    assert parse_title("Some Title Without Separator") is None


def test_en_dash_and_4k() -> None:
    song = parse_title("A – B [4K]")
    assert song is not None
    assert (song.artist, song.title) == ("A", "B")


def test_feat_is_not_noise() -> None:
    song = parse_title("A - B (feat. C)")
    assert song is not None and song.title == "B (feat. C)"


def test_remastered_year() -> None:
    song = parse_title("Queen - Bohemian Rhapsody (Remastered 2011) [Official Video]")
    assert song is not None and song.title == "Bohemian Rhapsody"
