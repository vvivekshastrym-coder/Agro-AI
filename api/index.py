"""Vercel Python Serverless Function entrypoint for Agro AI FastAPI backend."""
import pathlib
import sys

# Ensure repository root and _vendor are on Python module search path
ROOT = str(pathlib.Path(__file__).resolve().parent.parent)
VENDOR = str(pathlib.Path(ROOT) / "_vendor")

if VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend.app.main import app

__all__ = ["app"]
