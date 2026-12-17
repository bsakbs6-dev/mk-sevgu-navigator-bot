from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from data import DEFAULT_DEADLINES

STORAGE_FILE = Path(__file__).parent / "deadlines.json"


def _load_all() -> dict[str, list[dict[str, str]]]:
    if not STORAGE_FILE.exists():
        return {}
    try:
        raw = json.loads(STORAGE_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return raw
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def _save_all(data: dict[str, list[dict[str, str]]]) -> None:
    STORAGE_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def get_deadlines(user_id: int) -> list[dict[str, str]]:
    data = _load_all()
    key = str(user_id)
    if key not in data:
        data[key] = [item.copy() for item in DEFAULT_DEADLINES]
        _save_all(data)
    return data[key]


def add_deadline(user_id: int, subject: str, title: str, date_str: str) -> dict[str, str]:
    data = _load_all()
    key = str(user_id)
    items = data.get(key)
    if items is None:
        items = [item.copy() for item in DEFAULT_DEADLINES]

    next_id = str(max((int(i["id"]) for i in items if i["id"].isdigit()), default=0) + 1)
    entry = {
        "id": next_id,
        "subject": subject.strip(),
        "title": title.strip(),
        "date": date_str.strip(),
    }
    items.append(entry)
    data[key] = items
    _save_all(data)
    return entry


def remove_deadline(user_id: int, deadline_id: str) -> bool:
    data = _load_all()
    key = str(user_id)
    items = data.get(key)
    if not items:
        return False
    new_items = [item for item in items if item.get("id") != deadline_id]
    if len(new_items) == len(items):
        return False
    data[key] = new_items
    _save_all(data)
    return True
