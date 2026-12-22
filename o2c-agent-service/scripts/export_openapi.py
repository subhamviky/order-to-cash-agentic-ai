"""Write api/openapi.json: the service's OpenAPI document, as the app itself produces it.

    python scripts/export_openapi.py            # rewrite the file
    python scripts/export_openapi.py --check    # exit 1 if the committed file is out of date

tests/test_api_contract.py fails while the committed file differs from the app's document.
Offline: importing the app opens no connection.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from o2c_agent_service.main import app  # noqa: E402

OUT = ROOT / "api" / "openapi.json"


def document() -> str:
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    text = document()
    if "--check" in sys.argv[1:]:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        print("api/openapi.json is up to date" if current == text else "api/openapi.json is out of date")
        sys.exit(0 if current == text else 1)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
