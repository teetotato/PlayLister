"""Spike: extract the YouTube "Music" section (and description/chapters) for a video.

Usage: python scripts/spike_music_section.py <video id or url> [--save]
"""
import json
import re
import sys
from pathlib import Path

import httpx

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
COOKIES = {"CONSENT": "YES+1", "SOCS": "CAI"}


def video_id(arg: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", arg)
    return m.group(1) if m else arg


def fetch_initial_data(vid: str) -> dict:
    r = httpx.get(
        f"https://www.youtube.com/watch?v={vid}",
        headers=HEADERS, cookies=COOKIES, follow_redirects=True, timeout=20,
    )
    r.raise_for_status()
    html = r.text
    marker = "var ytInitialData = "
    start = html.find(marker)
    if start < 0:
        raise RuntimeError(f"ytInitialData not found (len={len(html)}, consent={'consent.youtube' in r.url.host + str(r.url)})")
    start += len(marker)
    data, _ = json.JSONDecoder().raw_decode(html[start:])
    return data


def find_key(obj, key, path=""):
    """Yield (path, value) for every occurrence of `key`."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            if k == key:
                yield p, v
            yield from find_key(v, key, p)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from find_key(v, key, f"{path}[{i}]")


def text_of(node) -> str | None:
    if isinstance(node, dict):
        if "simpleText" in node:
            return node["simpleText"]
        if "runs" in node:
            return "".join(r.get("text", "") for r in node["runs"])
    return None


def find_music_section(data: dict):
    """Return (path, horizontalCardListRenderer) of the card list headed "Music"."""
    for path, renderer in find_key(data, "horizontalCardListRenderer"):
        title = text_of(renderer.get("header", {}).get("richListHeaderRenderer", {}).get("title"))
        cards = renderer.get("cards", [])
        if title == "Music" and cards and all("videoAttributeViewModel" in c for c in cards):
            return path, renderer
    return None


def trim_section(renderer: dict) -> dict:
    """Keep header, the text fields and the original video id of each card; drop tracking/menu/image noise."""
    cards = []
    for c in renderer["cards"]:
        m = c["videoAttributeViewModel"]
        card = {k: m[k] for k in ("title", "subtitle", "secondarySubtitle") if k in m}
        endpoint = m.get("onTap", {}).get("innertubeCommand", {}).get("watchEndpoint", {})
        if m.get("image"):
            card["image"] = m["image"]
        if "videoId" in endpoint:
            card["onTap"] = {"innertubeCommand": {"watchEndpoint": {"videoId": endpoint["videoId"]}}}
        cards.append({"videoAttributeViewModel": card})
    header = renderer["header"]["richListHeaderRenderer"]
    return {"header": {"richListHeaderRenderer": {k: header[k] for k in ("title", "subtitle") if k in header}}, "cards": cards}


def main() -> None:
    vid = video_id(sys.argv[1])
    save = "--save" in sys.argv
    print(f"video {vid}")
    data = fetch_initial_data(vid)
    section = find_music_section(data)
    if section:
        path, renderer = section
        print("approach A: Music section found at", path)
        cards = renderer.get("cards", [])
        if save:
            FIXTURES.mkdir(parents=True, exist_ok=True)
            (FIXTURES / f"{vid}_music_section.json").write_text(
                json.dumps(trim_section(renderer), indent=2, ensure_ascii=False), encoding="utf-8")
        for n, card in enumerate(cards, 1):
            m = card["videoAttributeViewModel"]
            album = (m.get("secondarySubtitle") or {}).get("content")
            print(f"{n}. {m.get('title')} | {m.get('subtitle')} | {album}")
    else:
        print("NO MUSIC SECTION")

    # description / chapters via yt-dlp (approach B)
    try:
        import yt_dlp
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
        print("title:", info.get("title"))
        print("yt-dlp track/artist/album:", info.get("track"), info.get("artist"), info.get("album"))
        chapters = [(int(c["start_time"]), c["title"]) for c in info.get("chapters") or []]
        print("chapters:", len(chapters))
        if save:
            (FIXTURES / f"{vid}_description.txt").write_text(info.get("description") or "", encoding="utf-8")
            (FIXTURES / f"{vid}_chapters.json").write_text(json.dumps(chapters, ensure_ascii=False), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print("yt-dlp failed:", e)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
