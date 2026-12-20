"""ASGI entry point (uvicorn app.main:app)."""

from .api import create_app
from .config import get_settings

app = create_app(get_settings())
