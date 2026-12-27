from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict

from .utils import assert_file_exists, read_json, resolve_resource_path


@dataclass(frozen=True)
class Strings:
    lang: str
    text: Dict[str, str]

    def get(self, key: str) -> str:
        if key not in self.text:
            # Fail loudly for missing UI strings (research UI should be deterministic)
            raise KeyError(f"Missing i18n string key: {key} ({self.lang})")
        return self.text[key]


def load_strings(lang: str) -> Strings:
    lang = lang.lower().strip()
    if lang not in ("fa", "en"):
        raise ValueError("language must be 'fa' or 'en'")

    path = Path("i18n") / f"{lang}.json"
    assert_file_exists(path, "i18n")
    return Strings(lang=lang, text=read_json(resolve_resource_path(path)))
