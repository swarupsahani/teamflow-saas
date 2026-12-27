"""Export OpenAPI specifications for both FastAPI and Django/DRF services."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT_DIR = ROOT / "docs" / "openapi"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def export_fastapi() -> None:
    from public_api.main import app

    spec = app.openapi()
    out = OUT_DIR / "fastapi-public-api-v1.json"
    out.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    print(f"Exported FastAPI OpenAPI spec -> {out}")


def export_django() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")
    import django

    django.setup()
    from drf_spectacular.generators import SchemaGenerator

    generator = SchemaGenerator()
    schema = generator.get_schema(request=None, public=True)
    out = OUT_DIR / "django-internal-api.json"
    out.write_text(json.dumps(schema, indent=2, default=str), encoding="utf-8")
    print(f"Exported Django/DRF OpenAPI spec -> {out}")


if __name__ == "__main__":
    export_fastapi()
    export_django()
