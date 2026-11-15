"""Writes the API description that the frontend's types are generated from.
Usage: python export_openapi.py ../frontend/src/api/openapi.json"""
import json
import os
import sys

os.environ.setdefault("SEED_DEMO_DATA", "0")
from app.main import app  # noqa: E402

with open(sys.argv[1] if len(sys.argv) > 1 else "openapi.json", "w", encoding="utf-8") as f:
    json.dump(app.openapi(), f, indent=1)
