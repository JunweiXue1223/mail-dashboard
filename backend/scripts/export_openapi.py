"""Print the API's OpenAPI schema (used by the frontend's `npm run gen:api`).

    .venv/bin/python scripts/export_openapi.py > ../frontend/openapi.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

json.dump(app.openapi(), sys.stdout, indent=2, sort_keys=True)
sys.stdout.write("\n")
