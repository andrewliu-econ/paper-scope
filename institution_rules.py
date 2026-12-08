from __future__ import annotations

import json
from pathlib import Path


CONFIG_DIR = Path(__file__).resolve().parent / "config"
OVERRIDES_PATH = CONFIG_DIR / "institution_name_overrides.json"
EXCLUSIONS_PATH = CONFIG_DIR / "institution_exclusions.txt"


def load_name_overrides(path: Path = OVERRIDES_PATH) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return {str(key).strip(): str(value).strip() for key, value in payload.items() if str(value).strip()}


def load_exclusions(path: Path = EXCLUSIONS_PATH) -> set[str]:
    if not path.exists():
        return set()
    output: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            value = line.strip()
            if value and not value.startswith("#"):
                output.add(value)
    return output

