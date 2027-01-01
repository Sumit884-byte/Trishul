"""Vercel entry point for the FastAPI application."""

from pathlib import Path

from apps.api.trishul.main import app
from starlette.responses import PlainTextResponse
from starlette.staticfiles import StaticFiles


WEB_DIST = Path(__file__).resolve().parents[1] / "apps" / "web" / "dist"
static_app = StaticFiles(directory=str(WEB_DIST), html=True) if WEB_DIST.is_dir() else None


class VercelPathMiddleware:
    """Restore the original API path after Vercel's internal rewrite."""

    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/api/index.py":
            scope = dict(scope)
            scope["path"] = "/"
            scope["raw_path"] = b"/"
        elif scope["type"] == "http" and scope["path"].startswith("/api/index.py/"):
            scope = dict(scope)
            scope["path"] = "/api/" + scope["path"][len("/api/index.py/"):]
            scope["raw_path"] = scope["path"].encode("utf-8")
        if scope["type"] == "http" and scope["path"].startswith("/api/"):
            await self.application(scope, receive, send)
        elif static_app is not None:
            await static_app(scope, receive, send)
        else:
            response = PlainTextResponse("Not found", status_code=404)
            await response(scope, receive, send)


app = VercelPathMiddleware(app)

__all__ = ["app"]
