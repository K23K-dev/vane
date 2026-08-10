"""Stable ASGI import path for local serving."""

from quantdesk.app import app, create_app

__all__ = ["app", "create_app"]
