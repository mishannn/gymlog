"""Catalog vocabulary, normalization, search text and muscle-group resolving.

Ported from backend/internal/catalog/catalog.go. The definition documents are
copied from the Go embedded assets into ``apps/training/assets`` so the Django
app is self-contained.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
CATALOG_DEFS_PATH = ASSETS_DIR / "catalog_i18n.json"
DATASET_PATH = ASSETS_DIR / "data" / "exercises.json"

MEDIA_BASE_CONST = "https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/"

KNOWN_TARGETS_CONST = [
    "abs",
    "quads",
    "pectorals",
    "lats",
    "delts",
    "glutes",
    "hamstrings",
    "calves",
    "biceps",
    "triceps",
    "forearms",
    "traps",
    "spine",
    "upper back",
    "levator scapulae",
    "serratus anterior",
    "adductors",
    "abductors",
    "cardiovascular system",
]


@dataclass(frozen=True)
class CatalogDefs:
    muscle_groups: list[dict] | tuple[dict, ...]
    category_order: list[str]
    category_labels: dict[str, str]
    equipment_order: list[str]
    equipment_labels: dict[str, str]
    equipment_kinds: dict[str, str]
    target_labels: dict[str, str]
    aliases: dict[str, str]
    category_fallback: dict[str, str | None]
    known_targets: list[str]
    media_base: str
    muscle_labels_en: dict[str, str]


@lru_cache(maxsize=1)
def load_catalog_defs() -> CatalogDefs:
    with CATALOG_DEFS_PATH.open("r", encoding="utf-8") as handle:
        doc = json.load(handle)
    raw = doc.get("catalog") or {}
    media_base = raw.get("media_base") or MEDIA_BASE_CONST
    return CatalogDefs(
        muscle_groups=list(raw.get("muscle_groups") or []),
        category_order=list(raw.get("category_order") or []),
        category_labels=dict(raw.get("category_labels") or {}),
        equipment_order=list(raw.get("equipment_order") or []),
        equipment_labels=dict(raw.get("equipment_labels") or {}),
        equipment_kinds=dict(raw.get("equipment_kinds") or {}),
        target_labels=dict(raw.get("target_labels") or {}),
        aliases=dict(raw.get("aliases") or {}),
        category_fallback=dict(raw.get("category_fallback") or {}),
        known_targets=list(raw.get("known_targets") or []),
        media_base=media_base,
        muscle_labels_en=dict(raw.get("muscle_labels_en") or {}),
    )


def known_targets() -> list[str]:
    defs = load_catalog_defs()
    if defs.known_targets:
        return list(defs.known_targets)
    return list(KNOWN_TARGETS_CONST)


def get_alias(name: str) -> str | None:
    defs = load_catalog_defs()
    return defs.aliases.get(name.lower())


@lru_cache(maxsize=1)
def _dataset_catalog_cached() -> tuple[dict, ...]:
    with DATASET_PATH.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError("decode embedded exercises: expected a JSON array")
    return tuple(data)


def load_dataset_catalog() -> list[dict]:
    return list(_dataset_catalog_cached())


def capitalize_words(value: str) -> str:
    chars = list(value)
    upper = True
    for index, char in enumerate(chars):
        if upper and "a" <= char <= "z":
            chars[index] = chr(ord(char) - 32)
        upper = char in (" ", "-", "\t", "\n")
    return "".join(chars)


def normalize_text(value: str) -> str:
    if value is None:
        value = ""
    text = str(value).strip().lower()
    out: list[str] = []
    prev_sep = False
    for char in text:
        code = ord(char)
        is_dash = char in ("_", "-") or 0x2010 <= code <= 0x2015
        if char == "ё":
            char = "е"
        if is_dash:
            if not prev_sep:
                out.append(" ")
                prev_sep = True
            continue
        category = unicodedata.category(char)
        if category[0] in ("L", "N", "M") or char.isspace():
            out.append(char)
            prev_sep = char.isspace()
        else:
            if not prev_sep:
                out.append(" ")
                prev_sep = True
    return " ".join("".join(out).split())


def build_search_text(name: str, name_ru: str, alias: str) -> str:
    parts = [part for part in (name, name_ru, alias) if part]
    return normalize_text(" ".join(parts))


def _target_to_group() -> dict[str, str]:
    return _target_map_cached()


@lru_cache(maxsize=1)
def _target_map_cached() -> dict[str, str]:
    defs = load_catalog_defs()
    mapping: dict[str, str] = {}
    for group in defs.muscle_groups:
        for alias in group.get("target_aliases") or []:
            mapping[normalize_text(alias)] = group["id"]
    return mapping


def group_from_target(value: str) -> str:
    return _target_to_group().get(normalize_text(value), "")


def group_from_name(exercise: dict, candidates: list[str] | None = None) -> str:
    defs = load_catalog_defs()
    text = normalize_text(
        " ".join(
            [
                str(exercise.get("target") or ""),
                str(exercise.get("name") or ""),
                str(exercise.get("name_ru") or ""),
                str(exercise.get("alias_ru") or ""),
            ]
        )
    )
    allowed = set(candidates) if candidates else None
    best_group = ""
    best_len = -1
    for group in defs.muscle_groups:
        if allowed is not None and group["id"] not in allowed:
            continue
        for alias in group.get("target_aliases") or []:
            normalized = normalize_text(alias)
            if len(normalized) < 4 or normalized not in text:
                continue
            if len(normalized) > best_len:
                best_len = len(normalized)
                best_group = group["id"]
    return best_group


_LEG_NAME_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(calf|calves|икр|голен|носк)", re.IGNORECASE), "calves"),
    (
        re.compile(
            r"(leg curl|hamstring curl|inverse leg curl|сгибани[ея] ног)",
            re.IGNORECASE,
        ),
        "hamstrings",
    ),
    (
        re.compile(
            r"(romanian|stiff[ -]?leg|straight[ -]?leg|good morning|румынск|прям[ыо]х ног)",
            re.IGNORECASE,
        ),
        "hamstrings",
    ),
    (re.compile(r"(leg extension|разгибани[ея] ног)", re.IGNORECASE), "quads"),
    (re.compile(r"(leg press|жим ног)", re.IGNORECASE), "quads"),
    (re.compile(r"(\brow\b)", re.IGNORECASE), "back"),
    (re.compile(r"(squat|присед)", re.IGNORECASE), "quads"),
    (re.compile(r"(lunge|step[ -]?up|выпад)", re.IGNORECASE), "quads"),
    (re.compile(r"(deadlift|становая)", re.IGNORECASE), "glutes"),
    (
        re.compile(
            r"(hip thrust|glute bridge|hip extension|kickback|abduction|adduction|"
            r"ягодич|мост|отведени|приведени)",
            re.IGNORECASE,
        ),
        "glutes",
    ),
]


def group_from_leg_name(exercise: dict) -> str:
    text = normalize_text(
        " ".join(
            [
                str(exercise.get("name") or ""),
                str(exercise.get("name_ru") or ""),
                str(exercise.get("alias_ru") or ""),
            ]
        )
    )
    for pattern, group in _LEG_NAME_RULES:
        if pattern.search(text):
            return group
    return ""


def resolve_exercise_muscle_group(exercise: dict) -> str:
    defs = load_catalog_defs()
    category = normalize_text(str(exercise.get("category") or ""))
    if category == "upper legs":
        by_leg = group_from_leg_name(exercise)
        if by_leg:
            return by_leg
    by_target = group_from_target(str(exercise.get("target") or ""))
    if by_target:
        return by_target
    if category == "upper legs":
        by_name = group_from_name(exercise, ["quads", "hamstrings", "glutes"])
        if by_name:
            return by_name
    elif category == "upper arms":
        by_name = group_from_name(exercise, ["biceps", "triceps"])
        if by_name:
            return by_name
    fallback = defs.category_fallback.get(category)
    if fallback:
        return fallback
    by_name = group_from_name(exercise, None)
    if by_name:
        return by_name
    return "core"


def secondary_muscle_groups(exercise: dict, primary: str) -> list[str]:
    groups: set[str] = set()
    for muscle in exercise.get("secondary_muscles") or exercise.get("secondaryMuscles") or []:
        group = group_from_target(str(muscle))
        if group and group != primary:
            groups.add(group)
    target_group = group_from_target(str(exercise.get("target") or ""))
    if target_group and target_group != primary:
        groups.add(target_group)
    return sorted(groups)


def levenshtein(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, lc in enumerate(left):
        current = [0] * (len(right) + 1)
        current[0] = i + 1
        for j, rc in enumerate(right):
            cost = 0 if lc == rc else 1
            a = current[j] + 1
            b = previous[j + 1] + 1
            c = previous[j] + cost
            value = a
            if b < value:
                value = b
            if c < value:
                value = c
            current[j + 1] = value
        previous = current
    return previous[len(right)]
