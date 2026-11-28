"""Serve the built web UI (ui/dist) at /ui, if it has been built."""

from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

UI_DIST = Path(__file__).resolve().parent.parent / "ui" / "dist"


class SinglePageApp(StaticFiles):
    """Static files, but unknown page paths get index.html.

    The browser owns routes like /ui/documents/doc_1 (React Router), so the
    server answers them with the app shell. A missing *file* (a path whose last
    part has a dot, like assets/app.js) is still a real 404.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or "." in path.rsplit("/", 1)[-1]:
                raise
            return await super().get_response("index.html", scope)


def mount_ui(app: FastAPI, dist: Path = UI_DIST) -> bool:
    """Mount the UI at /ui if `dist` holds a build. Returns whether it did."""
    if not (dist / "index.html").is_file():
        return False
    app.mount("/ui", SinglePageApp(directory=dist, html=True), name="ui")
    return True
