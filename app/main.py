import asyncio
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import apple, config, resolve, youtube
from app.cache import TTLCache
from app.models import PlaylistResult

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"
_results: TTLCache[PlaylistResult] = TTLCache(config.RESULT_TTL_S)

app = FastAPI(title="PlayLister")


class PlaylistRequest(BaseModel):
    url: str


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(RequestValidationError)
async def _invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    return _error(400, "Please paste a YouTube video URL.")


@app.get("/api/health")
def health() -> dict[str, bool]:
    return {"ok": True}


async def _build_playlist(video_id: str) -> PlaylistResult:
    video = await asyncio.to_thread(youtube.fetch_video, video_id)
    songs = await asyncio.to_thread(
        resolve.find_songs, video, lambda: youtube.fetch_comments(video_id, config.COMMENT_LIMIT)
    )
    tracks = await apple.match_all(songs)
    return PlaylistResult(video_id=video_id, video_title=video.title, tracks=tracks)


@app.post("/api/playlist", response_model=PlaylistResult)
async def playlist(body: PlaylistRequest) -> PlaylistResult | JSONResponse:
    try:
        video_id = youtube.parse_video_id(body.url)
        if (cached := _results.get(video_id)) is not None:
            return cached
        async with asyncio.timeout(config.REQUEST_TIMEOUT_S):
            result = await _build_playlist(video_id)
    except ValueError as exc:
        return _error(400, str(exc))
    except youtube.VideoUnavailableError as exc:
        return _error(404, str(exc))
    except youtube.YouTubeFetchError as exc:
        return _error(502, str(exc))
    except TimeoutError:
        return _error(504, "This video took too long to process. Try again, or try a shorter one.")
    except Exception:
        log.exception("Unexpected error while building playlist")
        return _error(500, "Something went wrong while processing that video.")
    if result.tracks:  # an empty result may come from a temporary YouTube problem, so do not keep it
        _results.set(video_id, result)
    return result


# Registered last so it never shadows the API routes.
class RevalidatingStaticFiles(StaticFiles):
    """Static files that browsers must re-check on every load (cheap, via ETag), so a changed
    app.js or style.css is picked up straight away instead of a stale copy being reused."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", RevalidatingStaticFiles(directory=STATIC_DIR, html=True), name="static")
