"""Self-written English CEFR framework (YAML) shared by tutor-api and planner-api."""

from functools import lru_cache
from pathlib import Path

import yaml

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
_DIR = Path(__file__).parent


@lru_cache
def framework(language: str = "en") -> dict:
    return yaml.safe_load((_DIR / "english.yaml").read_text(encoding="utf-8"))


@lru_cache
def placement_bank(language: str = "en") -> dict:
    return yaml.safe_load((_DIR / "placement_en.yaml").read_text(encoding="utf-8"))


def level_index(level: str) -> int:
    return LEVELS.index(level)


def shift_level(level: str, delta: int) -> str:
    return LEVELS[max(0, min(len(LEVELS) - 1, level_index(level) + delta))]


def describe_level(level: str, language: str = "en") -> str:
    lv = framework(language)["levels"][level]
    can = "; ".join(f"{k}: {v}" for k, v in lv["can_do"].items())
    return f"{level} – {lv['summary']} Can-do: {can}"
