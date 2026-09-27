"""Vercel entry point for the FastAPI application."""

from apps.api.trishul.main import app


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
        await self.application(scope, receive, send)


app = VercelPathMiddleware(app)

__all__ = ["app"]
