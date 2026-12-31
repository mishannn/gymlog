"""Exercise catalog and custom exercise service.

Ported from internal/exercises/{service,search,sync}.go. Public functions accept
a user id string (or user object) and return JSON-compatible dicts matching the
MCP/API shapes.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Count, Q

from apps.common.errors import ToolError

from .models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
    WorkoutExercise,
    WorkoutSet,
)
from .normalization import (
    build_search_text,
    get_alias,
    group_from_target,
    levenshtein,
    load_catalog_defs,
    normalize_text,
    resolve_exercise_muscle_group,
    secondary_muscle_groups,
)
from .utils import (
    as_float,
    as_int,
    as_int64,
    as_map,
    as_slice,
    as_str,
    chunked,
    deterministic_id,
    int_or_now,
    is_false_strict,
    js_number_string,
    now_ms,
    parse_instructions,
    ptr_equal,
    public_uuid,
    round_even_1,
    string_ptr_if,
    truthy,
    unique_strings,
    user_id_of,
)

_CYRILLIC_RE = re.compile(r"[а-яё]", re.IGNORECASE)

_MUSCLE_GROUPS_FALLBACK = {
    "chest": "chest",
    "back": "back",
    "shoulders": "shoulders",
    "biceps": "upper arms",
    "triceps": "upper arms",
    "forearms": "lower arms",
    "core": "waist",
    "quads": "upper legs",
    "hamstrings": "upper legs",
    "glutes": "upper legs",
    "calves": "lower legs",
}


@dataclass
class Facets:
    muscle_groups: list[MuscleGroup]
    equipment: list[Equipment]
    categories: list[ExerciseCategory]
    targets: list[ExerciseTarget]


@dataclass
class Resolved:
    row: Exercise
    ref: dict
    match: str

    def __getitem__(self, key):
        return getattr(self, key)

    def get(self, key, default=None):
        return getattr(self, key, default)


def load_facets() -> Facets:
    return Facets(
        muscle_groups=list(MuscleGroup.objects.order_by("sort_order")),
        equipment=list(Equipment.objects.order_by("sort_order")),
        categories=list(ExerciseCategory.objects.order_by("sort_order")),
        targets=list(ExerciseTarget.objects.order_by("id")),
    )


def find_facet_by(values, value, code="UNKNOWN_FACET"):
    raw = as_str(value)
    normalized = normalize_text(raw)
    for item in values:
        if item.id == raw or normalize_text(item.label_ru) == normalized:
            return item
    raise ToolError(
        code,
        "Unknown value: " + raw,
        hint="Call get_exercise_facets and use an id or label_ru from the response.",
    )


def _visible_exercise_query(user_id: str):
    return Exercise.objects.filter(is_active=True).filter(
        Q(owner_id__isnull=True) | Q(owner_id=user_id)
    )


def load_exercise_rows(ids, user_id) -> dict[str, Exercise]:
    uid = user_id_of(user_id)
    unique = unique_strings([as_str(item) for item in ids if as_str(item)])
    result: dict[str, Exercise] = {}
    for part in chunked(unique, 200):
        rows = (
            Exercise.objects.filter(id__in=part, is_active=True)
            .filter(Q(owner_id__isnull=True) | Q(owner_id=uid))
            .select_related("primary_muscle_group", "equipment", "category", "target")
        )
        for row in rows:
            result[row.id] = row
    return result


def load_secondary_groups(ids) -> dict[str, list[dict]]:
    unique = unique_strings([as_str(item) for item in ids if as_str(item)])
    result: dict[str, list[dict]] = {}
    for part in chunked(unique, 200):
        links = (
            ExerciseSecondaryMuscleGroup.objects.filter(exercise_id__in=part)
            .select_related("muscle_group")
            .order_by("position")
        )
        for link in links:
            result.setdefault(link.exercise_id, []).append(
                {"id": link.muscle_group_id, "label_ru": link.muscle_group.label_ru}
            )
    return result


def to_exercise_ref(exercise: Exercise, secondary: list[dict] | None = None) -> dict:
    if secondary is None:
        secondary = []
    target = None
    if exercise.target_id:
        target_row = exercise.target
        if target_row is not None and target_row.label_ru:
            target = {"id": exercise.target_id, "label_ru": target_row.label_ru}
    return {
        "id": exercise.id,
        "name_ru": exercise.name_ru,
        "name_en": exercise.name_en,
        "primary_muscle_group": {
            "id": exercise.primary_muscle_group_id,
            "label_ru": exercise.primary_muscle_group.label_ru,
        },
        "secondary_muscle_groups": secondary,
        "equipment": {
            "id": exercise.equipment_id,
            "label_ru": exercise.equipment.label_ru,
            "kind": exercise.equipment.kind,
        },
        "category": {
            "id": exercise.category_id,
            "label_ru": exercise.category.label_ru,
        },
        "target": target,
    }


def load_exercise_refs(ids, user_id) -> dict[str, dict]:
    uid = user_id_of(user_id)
    rows = load_exercise_rows(ids, uid)
    secondary = load_secondary_groups(ids)
    return {
        key: to_exercise_ref(row, secondary.get(key, [])) for key, row in rows.items()
    }


def exercise_snapshot_from_row(
    exercise: Exercise,
    secondary_ids: list[str] | None = None,
    alias_ru: str | None = None,
) -> dict:
    """Build a diary snapshot from the current exercise catalog row."""
    if secondary_ids is None:
        secondary_ids = list(
            ExerciseSecondaryMuscleGroup.objects.filter(exercise_id=exercise.id)
            .order_by("position")
            .values_list("muscle_group_id", flat=True)
        )
    if alias_ru is None:
        alias_ru = get_alias(exercise.name_en) or ""
    return {
        "id": exercise.id,
        "name": exercise.name_en,
        "nameRu": exercise.name_ru,
        "aliasRu": alias_ru,
        "category": exercise.category_id,
        "equipment": exercise.equipment_id,
        "target": exercise.target_id or "",
        "muscleGroup": exercise.primary_muscle_group_id,
        "secondaryMuscles": [str(value) for value in secondary_ids],
        "searchText": exercise.search_text,
    }


def load_exercise_snapshots(ids, user_id) -> dict[str, dict]:
    """Derive snapshots for the visible catalog rows matching *ids*."""
    uid = user_id_of(user_id)
    unique = unique_strings([as_str(item) for item in ids if as_str(item)])
    result: dict[str, dict] = {}
    if not unique:
        return result
    secondary = load_secondary_groups(unique)
    aliases_by_id: dict[str, list[str]] = {}
    for part in chunked(unique, 200):
        alias_rows = (
            ExerciseAlias.objects.filter(exercise_id__in=part, locale="ru")
            .order_by("exercise_id", "alias")
            .values_list("exercise_id", "alias")
        )
        for exercise_id, alias in alias_rows:
            aliases_by_id.setdefault(exercise_id, []).append(alias)
        rows = (
            Exercise.objects.filter(id__in=part)
            .filter(Q(owner_id__isnull=True) | Q(owner_id=uid))
            .select_related("primary_muscle_group", "equipment", "category", "target")
        )
        for row in rows:
            alias_ru = get_alias(row.name_en) or ""
            if not alias_ru:
                candidates = aliases_by_id.get(row.id, [])
                alias_ru = next(
                    (alias for alias in candidates if alias and alias != row.name_ru),
                    candidates[0] if candidates else "",
                )
            secondary_ids = [item["id"] for item in secondary.get(row.id, [])]
            result[row.id] = exercise_snapshot_from_row(
                row, secondary_ids, alias_ru
            )
    return result


def _facet_exercise_counts(user_id: str):
    visible = _visible_exercise_query(user_id)
    groups = dict(
        visible.values_list("primary_muscle_group_id").annotate(cnt=Count("id"))
    )
    equipment = dict(visible.values_list("equipment_id").annotate(cnt=Count("id")))
    categories = dict(visible.values_list("category_id").annotate(cnt=Count("id")))
    targets = dict(
        visible.filter(target_id__isnull=False)
        .values_list("target_id")
        .annotate(cnt=Count("id"))
    )
    return groups, equipment, categories, targets


def get_exercise_facets(user_id) -> dict:
    uid = user_id_of(user_id)
    facets = load_facets()
    group_counts, equip_counts, cat_counts, target_counts = _facet_exercise_counts(uid)
    groups = [
        {
            "id": g.id,
            "label_ru": g.label_ru,
            "label_en": g.label_en,
            "hint_ru": g.hint_ru,
            "exercise_count": group_counts.get(g.id, 0),
        }
        for g in facets.muscle_groups
    ]
    equipment = [
        {
            "id": e.id,
            "label_ru": e.label_ru,
            "label_en": e.label_en,
            "kind": e.kind,
            "exercise_count": equip_counts.get(e.id, 0),
        }
        for e in facets.equipment
    ]
    categories = [
        {
            "id": c.id,
            "label_ru": c.label_ru,
            "label_en": c.label_en,
            "exercise_count": cat_counts.get(c.id, 0),
        }
        for c in facets.categories
    ]
    targets = [
        {
            "id": t.id,
            "label_ru": t.label_ru,
            "label_en": t.label_en,
            "exercise_count": target_counts.get(t.id, 0),
        }
        for t in facets.targets
    ]
    return {
        "muscle_groups": groups,
        "equipment": equipment,
        "categories": categories,
        "targets": targets,
        "usage_hint": "Filter search_exercises by id from this response; do not invent group names.",
    }


def list_muscle_groups(user_id, include_counts: bool = False) -> list[dict]:
    facets = get_exercise_facets(user_id)
    items = []
    for group in facets["muscle_groups"]:
        item = {
            "id": group["id"],
            "label_ru": group["label_ru"],
            "label_en": group["label_en"],
            "hint_ru": group["hint_ru"],
        }
        if include_counts:
            item["exercise_count"] = group["exercise_count"]
        items.append(item)
    return items


def list_equipment_values(kind: str = "") -> list[dict]:
    facets = load_facets()
    items = []
    for item in facets.equipment:
        if kind and item.kind != kind:
            continue
        items.append(
            {
                "id": item.id,
                "label_ru": item.label_ru,
                "label_en": item.label_en,
                "kind": item.kind,
            }
        )
    return items


def list_exercise_categories() -> list[dict]:
    facets = load_facets()
    return [
        {"id": item.id, "label_ru": item.label_ru, "label_en": item.label_en}
        for item in facets.categories
    ]


def _aliases_by_exercise_ids(ids, user_id) -> dict[str, list[str]]:
    unique = unique_strings([as_str(item) for item in ids if as_str(item)])
    result: dict[str, list[str]] = {}
    for part in chunked(unique, 300):
        rows = (
            ExerciseAlias.objects.filter(exercise_id__in=part)
            .filter(Q(user_id__isnull=True) | Q(user_id=user_id))
            .values_list("exercise_id", "normalized_alias")
        )
        for exercise_id, normalized in rows:
            result.setdefault(exercise_id, []).append(normalized)
    return result


def _visible_aliases_for_ids(ids, user_id) -> dict[str, list[str]]:
    return _aliases_by_exercise_ids(ids, user_id)


def search_exercises(user_id, input: dict | None = None) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    limit = 8
    if "limit" in data and truthy(data.get("limit")):
        value, ok = as_int(data.get("limit"))
        if ok:
            limit = value
    if limit < 1:
        limit = 1
    if limit > 50:
        limit = 50

    query = as_str(data.get("query")).strip()
    muscle_group = as_str(data.get("muscle_group"))
    equipment = as_str(data.get("equipment"))
    category = as_str(data.get("category"))
    target = as_str(data.get("target"))
    include_secondary = False
    if "include_secondary" in data:
        include_secondary = truthy(data.get("include_secondary"))
    has_filter = bool(muscle_group or equipment or category or target)
    if query == "" and not has_filter:
        raise ToolError(
            "EMPTY_QUERY",
            "Provide query or at least one filter.",
            hint="Call get_exercise_facets first if you do not know a group or equipment id.",
        )

    facets = load_facets()
    qs = _visible_exercise_query(uid).select_related(
        "primary_muscle_group", "equipment", "category", "target"
    )
    needs_distinct = False
    if muscle_group:
        group = find_facet_by(facets.muscle_groups, muscle_group)
        if include_secondary:
            qs = qs.filter(
                Q(primary_muscle_group_id=group.id)
                | Q(secondary_muscle_links__muscle_group_id=group.id)
            )
            needs_distinct = True
        else:
            qs = qs.filter(primary_muscle_group_id=group.id)
    if equipment:
        item = find_facet_by(facets.equipment, equipment)
        qs = qs.filter(equipment_id=item.id)
    if category:
        item = find_facet_by(facets.categories, category)
        qs = qs.filter(category_id=item.id)
    if target:
        item = find_facet_by(facets.targets, target)
        qs = qs.filter(target_id=item.id)

    normalized_query = normalize_text(query)
    for token in normalized_query.split():
        qs = qs.filter(search_text__contains=token)

    if needs_distinct:
        qs = qs.distinct()
    rows = list(qs.order_by("name_ru")[:300])

    ids = [row.id for row in rows]
    aliases_by_exercise = _visible_aliases_for_ids(ids, uid)
    usage_rows = (
        WorkoutSet.objects.filter(
            workout__user_id=uid,
            workout__deleted_at__isnull=True,
            deleted_at__isnull=True,
        )
        .values("exercise_id")
        .annotate(cnt=Count("id"))
    )
    usage_by_exercise = {row["exercise_id"]: int(row["cnt"]) for row in usage_rows}
    secondary = load_secondary_groups(ids)

    rank = {"exact": 4, "alias": 3, "prefix": 2, "contains": 1}
    scored = []
    for row in rows:
        name_en = normalize_text(row.name_en)
        name_ru = normalize_text(row.name_ru)
        aliases = aliases_by_exercise.get(row.id, [])
        if normalized_query == "" or name_en == normalized_query or name_ru == normalized_query:
            match = "exact"
        elif normalized_query in aliases:
            match = "alias"
        elif (
            name_en.startswith(normalized_query)
            or name_ru.startswith(normalized_query)
            or any(alias.startswith(normalized_query) for alias in aliases)
        ):
            match = "prefix"
        else:
            match = "contains"
        ref = to_exercise_ref(row, secondary.get(row.id, []))
        ref["match"] = match
        ref["usage_count"] = usage_by_exercise.get(row.id, 0)
        scored.append(
            {
                "ref": ref,
                "rank": rank[match],
                "usage": usage_by_exercise.get(row.id, 0),
                "name": row.name_ru,
            }
        )

    scored.sort(key=lambda item: (-item["rank"], -item["usage"], item["name"]))
    items = [item["ref"] for item in scored[:limit]]

    def opt_str(value: str):
        return value if value != "" else None

    return {
        "ok": True,
        "query": query if query != "" else None,
        "filters": {
            "muscle_group": opt_str(muscle_group),
            "equipment": opt_str(equipment),
            "category": opt_str(category),
            "target": opt_str(target),
            "include_secondary": include_secondary,
        },
        "count": len(scored),
        "items": items,
    }


def _ambiguous_exercise(rows: list[Exercise], secondary: dict[str, list[dict]], raw: str) -> ToolError:
    candidates = [
        to_exercise_ref(row, secondary.get(row.id, [])) for row in rows[:10]
    ]
    return ToolError(
        "AMBIGUOUS_EXERCISE",
        f'Clarify the exercise: "{raw}" matches several options.',
        hint="Choose one of the candidates and pass its id.",
        candidates=candidates,
    )


def resolve_exercise(user_id, value) -> Resolved:
    uid = user_id_of(user_id)
    raw = as_str(value).strip()
    if raw == "":
        raise ToolError("INVALID_INPUT", "Exercise name or id is empty.")

    by_id = load_exercise_rows([raw], uid)
    if raw in by_id:
        row = by_id[raw]
        secondary = load_secondary_groups([raw])
        return Resolved(row=row, ref=to_exercise_ref(row, secondary.get(raw, [])), match="id")

    normalized = normalize_text(raw)
    alias_ids = (
        ExerciseAlias.objects.filter(normalized_alias=normalized)
        .filter(Q(user_id__isnull=True) | Q(user_id=uid))
        .values("exercise_id")
    )
    candidate_rows = list(
        _visible_exercise_query(uid)
        .select_related("primary_muscle_group", "equipment", "category", "target")
        .filter(Q(search_text__contains=normalized) | Q(id__in=alias_ids))[:300]
    )
    rows = candidate_rows
    ids = [row.id for row in rows]
    aliases_by_exercise = _aliases_by_exercise_ids(ids, uid)
    secondary = load_secondary_groups(ids)

    exact = []
    for row in rows:
        if (
            normalize_text(row.name_en) == normalized
            or normalize_text(row.name_ru) == normalized
            or normalized in aliases_by_exercise.get(row.id, [])
        ):
            exact.append(row)
    if len(exact) == 1:
        row = exact[0]
        match = "alias" if normalized in aliases_by_exercise.get(row.id, []) else "exact"
        return Resolved(
            row=row,
            ref=to_exercise_ref(row, secondary.get(row.id, [])),
            match=match,
        )
    if len(exact) > 1:
        raise _ambiguous_exercise(exact, secondary, raw)

    if len(normalized) >= 3:
        prefix = [
            row
            for row in rows
            if normalize_text(row.name_en).startswith(normalized)
            or normalize_text(row.name_ru).startswith(normalized)
        ]
        if len(prefix) == 1:
            row = prefix[0]
            return Resolved(
                row=row,
                ref=to_exercise_ref(row, secondary.get(row.id, [])),
                match="exact",
            )
        if len(prefix) > 1:
            raise _ambiguous_exercise(prefix, secondary, raw)

    all_ids = list(_visible_exercise_query(uid).values_list("id", flat=True))
    all_rows = load_exercise_rows(all_ids, uid)
    all_aliases = _aliases_by_exercise_ids(all_ids, uid)
    all_secondary = load_secondary_groups(all_ids)

    best_id = ""
    best_dist = 0
    threshold = math.floor(len(normalized) * 0.3)
    if threshold < 1:
        threshold = 1
    for row_id, row in all_rows.items():
        names = [
            normalize_text(row.name_en),
            normalize_text(row.name_ru),
            *all_aliases.get(row_id, []),
        ]
        for name in names:
            distance = levenshtein(normalized, name)
            if distance <= threshold and (best_id == "" or distance < best_dist):
                best_id = row_id
                best_dist = distance
    if best_id != "":
        row = all_rows[best_id]
        return Resolved(
            row=row,
            ref=to_exercise_ref(row, all_secondary.get(best_id, [])),
            match="fuzzy",
        )

    if len(rows) > 1:
        raise _ambiguous_exercise(rows, secondary, raw)
    raise ToolError(
        "NOT_FOUND",
        "Exercise not found: " + raw,
        hint="Call search_exercises with query or get_exercise_facets.",
    )


def get_exercise_card(user_id, value) -> dict:
    uid = user_id_of(user_id)
    resolved = resolve_exercise(uid, value)
    row = resolved.row

    aliases = list(
        ExerciseAlias.objects.filter(exercise_id=row.id)
        .filter(Q(user_id__isnull=True) | Q(user_id=uid))
        .order_by("alias")
        .values("alias", "locale")
    )
    secondary = load_secondary_groups([row.id])
    stats = list(
        WorkoutSet.objects.filter(
            workout__user_id=uid,
            exercise_id=row.id,
            workout__deleted_at__isnull=True,
            deleted_at__isnull=True,
        ).values_list("weight_kg", "reps", "workout__date")
    )

    pr = 0.0
    e1rm = 0.0
    max_reps = 0
    last_used = ""
    for weight_kg, reps, date in stats:
        if weight_kg > 0 and weight_kg > pr:
            pr = weight_kg
        estimate = weight_kg * (1 + reps / 30)
        if estimate > e1rm:
            e1rm = estimate
        if reps > max_reps:
            max_reps = reps
        if date > last_used:
            last_used = date

    alias_list = [{"alias": item["alias"], "locale": item["locale"]} for item in aliases]
    ref = to_exercise_ref(row, secondary.get(row.id, []))
    ref["aliases"] = alias_list
    ref["instructions_ru"] = parse_instructions(row.instructions_ru)
    ref["media_url"] = row.media_url
    ref["attribution"] = row.attribution
    ref["last_used"] = last_used if last_used != "" else None
    ref["usage_count"] = len(stats)
    ref["pr"] = pr
    ref["pr_reps"] = max_reps
    ref["e1rm"] = round_even_1(e1rm)
    return ref


def _insert_alias_if_missing(exercise_id: str, alias: str, locale: str, user_id, source: str):
    normalized = normalize_text(alias)
    exists = ExerciseAlias.objects.filter(
        exercise_id=exercise_id, normalized_alias=normalized, user_id=user_id
    ).exists()
    if not exists:
        ExerciseAlias.objects.create(
            id=public_uuid(),
            exercise_id=exercise_id,
            alias=alias,
            normalized_alias=normalized,
            locale=locale,
            user_id=user_id,
            source=source,
        )


def _locale_for_alias(alias: str) -> str:
    return "ru" if _CYRILLIC_RE.search(alias) else "en"


def create_custom_exercise(user_id, input: dict) -> dict:
    uid = user_id_of(user_id)
    data = as_map(input)
    name = as_str(data.get("name")).strip()
    if name == "":
        raise ToolError("INVALID_INPUT", "Exercise name is empty.")

    with transaction.atomic():
        facets = load_facets()
        group_raw = as_str(data.get("muscleGroup"))
        if group_raw == "":
            group_raw = as_str(data.get("muscle_group"))
        group = find_facet_by(facets.muscle_groups, group_raw)
        equipment = find_facet_by(facets.equipment, as_str(data.get("equipment")))

        group_category = _MUSCLE_GROUPS_FALLBACK.get(group.id, "waist")
        category_raw = as_str(data.get("category"))
        if category_raw != "":
            category = find_facet_by(facets.categories, category_raw)
        else:
            category = None
            for item in facets.categories:
                if item.id == group_category:
                    category = item
                    break
            if category is None and facets.categories:
                category = facets.categories[0]
            if category is None:
                raise ToolError("INTERNAL", "Could not create the exercise.")

        target = None
        target_raw = as_str(data.get("target"))
        if target_raw != "":
            target = find_facet_by(facets.targets, target_raw)

        name_ru_input = as_str(data.get("nameRu"))
        if name_ru_input == "":
            name_ru_input = as_str(data.get("name_ru"))
        alias_ru = name_ru_input.strip()
        if alias_ru == "":
            alias_ru = get_alias(name) or ""
        name_ru = name_ru_input.strip()
        if name_ru == "":
            name_ru = alias_ru.strip()
        if name_ru == "":
            name_ru = name

        now = now_ms()
        exercise_id = public_uuid()
        raw_instructions = data.get("instructions")
        instructions = raw_instructions if isinstance(raw_instructions, list) else []

        Exercise.objects.create(
            id=exercise_id,
            dataset_id=None,
            owner_id=uid,
            name_en=name,
            name_ru=name_ru,
            search_text=build_search_text(name, name_ru, alias_ru),
            primary_muscle_group_id=group.id,
            equipment_id=equipment.id,
            category_id=category.id,
            target_id=target.id if target else None,
            instructions_ru=instructions,
            media_url=None,
            attribution=None,
            is_custom=True,
            is_active=True,
            created_at=now,
            updated_at=now,
        )

        alias_values: list[str] = []
        for value in (alias_ru, name_ru_input):
            if value != "" and value not in alias_values:
                alias_values.append(value)
        for alias in alias_values:
            _insert_alias_if_missing(
                exercise_id, alias, _locale_for_alias(alias), uid, "user"
            )

        row = (
            Exercise.objects.select_related(
                "primary_muscle_group", "equipment", "category", "target"
            ).get(id=exercise_id)
        )
        return {"id": exercise_id, "row": row, "ref": to_exercise_ref(row, [])}


def update_custom_exercise(user_id, exercise_id, input: dict) -> dict:
    """Update an owned custom exercise (MCP/direct management path)."""
    uid = user_id_of(user_id)
    data = as_map(input)
    with transaction.atomic():
        row = (
            Exercise.objects.select_related(
                "primary_muscle_group", "equipment", "category", "target"
            )
            .filter(id=exercise_id, owner_id=uid, is_custom=True)
            .first()
        )
        if row is None:
            raise ToolError("NOT_FOUND", "Exercise not found.")

        facets = load_facets()
        name = row.name_en
        if "name" in data:
            name = as_str(data.get("name")).strip()
            if name == "":
                raise ToolError("INVALID_INPUT", "Exercise name is empty.")

        if "muscleGroup" in data and as_str(data.get("muscleGroup")) != "":
            group = find_facet_by(facets.muscle_groups, data.get("muscleGroup"))
        elif "muscle_group" in data and as_str(data.get("muscle_group")) != "":
            group = find_facet_by(facets.muscle_groups, data.get("muscle_group"))
        else:
            group = row.primary_muscle_group

        if "equipment" in data:
            equipment = find_facet_by(facets.equipment, data.get("equipment"))
        else:
            equipment = row.equipment

        if "category" in data:
            category = find_facet_by(facets.categories, data.get("category"))
        else:
            category = row.category

        if "target" in data:
            target = None
            target_raw = as_str(data.get("target"))
            if target_raw != "":
                target = find_facet_by(facets.targets, target_raw)
        else:
            target = row.target

        if "nameRu" in data or "name_ru" in data:
            name_ru_input = as_str(data.get("nameRu")) or as_str(data.get("name_ru"))
        else:
            name_ru_input = row.name_ru
        alias_ru = name_ru_input.strip()
        if alias_ru == "":
            alias_ru = get_alias(name) or ""
        name_ru = name_ru_input.strip() or alias_ru.strip() or name

        if "instructions" in data:
            raw_instructions = data.get("instructions")
            instructions = raw_instructions if isinstance(raw_instructions, list) else []

        is_active = row.is_active
        if "isActive" in data and isinstance(data.get("isActive"), bool):
            is_active = data["isActive"]
        if "is_active" in data and isinstance(data.get("is_active"), bool):
            is_active = data["is_active"]

        row.name_en = name
        row.name_ru = name_ru
        row.search_text = build_search_text(name, name_ru, alias_ru)
        row.primary_muscle_group_id = group.id
        row.equipment_id = equipment.id
        row.category_id = category.id
        row.target_id = target.id if target else None
        if "instructions" in data:
            row.instructions_ru = instructions
        row.is_active = is_active
        row.updated_at = now_ms()
        row.save()

        alias_values: list[str] = []
        if "aliasRu" in data:
            alias_ru_input = as_str(data.get("aliasRu")).strip()
            if alias_ru_input:
                alias_values.append(alias_ru_input)
        for value in (alias_ru, name_ru_input):
            if value != "" and value not in alias_values:
                alias_values.append(value)
        for alias in alias_values:
            _insert_alias_if_missing(
                row.id, alias, _locale_for_alias(alias), uid, "user"
            )

        if "secondaryMuscles" in data:
            raw_secondary = as_slice(data.get("secondaryMuscles"))
            groups: list[str] = []
            for value in raw_secondary:
                gid = group_from_target(as_str(value))
                if gid and gid != group.id and gid not in groups:
                    groups.append(gid)
            groups.sort()
            ExerciseSecondaryMuscleGroup.objects.filter(exercise_id=row.id).delete()
            for index, gid in enumerate(groups, start=1):
                ExerciseSecondaryMuscleGroup.objects.get_or_create(
                    exercise_id=row.id,
                    muscle_group_id=gid,
                    defaults={"position": index},
                )

        row = (
            Exercise.objects.select_related(
                "primary_muscle_group", "equipment", "category", "target"
            ).get(id=row.id)
        )
        secondary = load_secondary_groups([row.id])
        return {"id": row.id, "row": row, "ref": to_exercise_ref(row, secondary.get(row.id, []))}


def deactivate_custom_exercise(user_id, exercise_id, *, now: int | None = None) -> bool:
    uid = user_id_of(user_id)
    timestamp = now if now is not None else now_ms()
    updated = Exercise.objects.filter(
        id=exercise_id, owner_id=uid, is_active=True
    ).update(is_active=False, updated_at=timestamp)
    return updated > 0


def undo_custom_exercise(user_id, exercise_id) -> None:
    """Undo a custom exercise creation: deactivate if used, else hard delete."""
    uid = user_id_of(user_id)
    with transaction.atomic():
        owned = Exercise.objects.filter(
            id=exercise_id, owner_id=uid, is_custom=True
        ).first()
        if owned is None:
            return
        used_sets = WorkoutSet.objects.filter(exercise_id=exercise_id).exists()
        used_entries = WorkoutExercise.objects.filter(exercise_id=exercise_id).exists()
        if used_sets or used_entries:
            deactivate_custom_exercise(uid, exercise_id)
            return
        ExerciseAlias.objects.filter(exercise_id=exercise_id).delete()
        ExerciseSecondaryMuscleGroup.objects.filter(exercise_id=exercise_id).delete()
        Exercise.objects.filter(id=exercise_id, owner_id=uid).delete()


def list_custom_exercises(user_id) -> list[Exercise]:
    uid = user_id_of(user_id)
    return list(
        Exercise.objects.filter(owner_id=uid, is_custom=True).order_by("created_at")
    )


def _choose_category(category: str, group_id: str, lookups: dict, facets: Facets) -> str:
    if category != "" and category in lookups["category_ids"]:
        return category
    mapped = _MUSCLE_GROUPS_FALLBACK.get(group_id)
    if mapped and mapped in lookups["category_ids"]:
        return mapped
    if "waist" in lookups["category_ids"]:
        return "waist"
    for item in facets.categories:
        return item.id
    return "waist"


def _normalize_equipment(value: str, lookups: dict) -> str:
    defs = load_catalog_defs()
    if value != "" and value in lookups["equipment_ids"]:
        return value
    normalized = normalize_text(value)
    for candidate in defs.equipment_order:
        if normalize_text(candidate) == normalized and candidate in lookups["equipment_ids"]:
            return candidate
    return "body weight"


def _make_sync_lookups(facets: Facets) -> dict:
    return {
        "equipment_ids": {item.id for item in facets.equipment},
        "category_ids": {item.id for item in facets.categories},
        "target_ids": {item.id for item in facets.targets},
        "group_ids": {item.id for item in facets.muscle_groups},
    }


def _py_str_or(data: dict, key: str, fallback: str) -> str:
    value = data.get(key)
    if isinstance(value, str) and value != "":
        return value
    return fallback


def _insert_exercise_extras(
    exercise_id: str,
    user_id: str,
    alias_ru: str,
    name_ru: str,
    secondary: list[str],
) -> None:
    alias_values: list[str] = []
    for value in (alias_ru, name_ru):
        if value != "" and value not in alias_values:
            alias_values.append(value)
    for alias in alias_values:
        _insert_alias_if_missing(
            exercise_id, alias, _locale_for_alias(alias), user_id, "user"
        )
    for index, group_id in enumerate(secondary, start=1):
        ExerciseSecondaryMuscleGroup.objects.get_or_create(
            exercise_id=exercise_id,
            muscle_group_id=group_id,
            defaults={"position": index},
        )


def _merge_custom_items(user_id: str, incoming, now: int):
    facets = load_facets()
    lookups = _make_sync_lookups(facets)
    remap: dict[str, str] = {}
    details: list[dict] = []
    items = as_slice(incoming)

    ids: list[str] = []
    for raw in items:
        item = as_map(raw)
        item_id = item.get("id")
        if isinstance(item_id, str) and item_id != "":
            ids.append(item_id)
    ids = unique_strings(ids)

    existing_by_id: dict[str, Exercise] = {}
    for part in chunked(ids, 200):
        for row in Exercise.objects.filter(id__in=part):
            existing_by_id[row.id] = row

    for raw in items:
        item = as_map(raw)
        item_id = item.get("id")
        name = item.get("name")
        if not isinstance(item_id, str) or item_id == "" or not isinstance(name, str) or name == "":
            details.append({"input_id": item_id if isinstance(item_id, str) else "", "id": "", "action": "invalid_skipped"})
            continue

        existing = existing_by_id.get(item_id)
        existing_name = ""
        if existing is not None:
            src = existing.name_ru or existing.name_en
            existing_name = normalize_text(src)
        incoming_name_raw = _py_str_or(item, "nameRu", name)
        incoming_name = normalize_text(incoming_name_raw)

        if existing is None:
            can_reuse = True
        else:
            owner_matches = (
                (existing.owner_id is not None and existing.owner_id == user_id)
                or existing.owner_id is None
            )
            name_matches = existing_name == "" or existing_name == incoming_name
            can_reuse = owner_matches and name_matches

        target_id = item_id
        if existing is not None and not can_reuse:
            target_id = deterministic_id("exercise", user_id, item_id, incoming_name)
            remap[item_id] = target_id
        if (
            existing is not None
            and can_reuse
            and (existing.owner_id is None or existing.owner_id != user_id)
        ):
            target_id = deterministic_id("exercise", user_id, item_id, incoming_name)
            remap[item_id] = target_id

        category = _py_str_or(item, "category", "")
        equipment = _py_str_or(item, "equipment", "body weight")
        target = _py_str_or(item, "target", "")
        muscle_group = _py_str_or(item, "muscleGroup", "")
        secondary_input = as_slice(item.get("secondaryMuscles"))
        secondary_strings = [value for value in secondary_input if isinstance(value, str)]

        exercise_data = {
            "name": name,
            "name_ru": incoming_name_raw,
            "category": category,
            "equipment": equipment,
            "target": target,
            "secondary_muscles": secondary_strings,
        }
        if muscle_group != "" and muscle_group in lookups["group_ids"]:
            primary = muscle_group
        else:
            primary = resolve_exercise_muscle_group(exercise_data)
        secondary = secondary_muscle_groups(exercise_data, primary)
        chosen_category = _choose_category(category, primary, lookups, facets)
        equipment_id = _normalize_equipment(equipment, lookups)
        target_id_value = target if (target != "" and target in lookups["target_ids"]) else None

        alias_ru = ""
        raw_alias = item.get("aliasRu")
        if isinstance(raw_alias, str):
            alias_ru = raw_alias.strip()
        if alias_ru == "":
            alias_ru = get_alias(name) or ""

        raw_name_ru_value = item.get("nameRu")
        if isinstance(raw_name_ru_value, str) and raw_name_ru_value != "":
            name_ru = raw_name_ru_value
        else:
            name_ru = ""
        if name_ru == "":
            name_ru = alias_ru
        if name_ru == "":
            name_ru = name
        name_ru = name_ru.strip()

        instructions_raw = item.get("instructionStepsRu")
        if truthy(instructions_raw) and isinstance(instructions_raw, list):
            instructions = instructions_raw
        else:
            instructions = []

        media_url = None
        if "mediaUrl" in item and item.get("mediaUrl") is not None:
            if isinstance(item.get("mediaUrl"), str):
                media_url = item.get("mediaUrl")
        attribution = None
        if "attribution" in item:
            if isinstance(item.get("attribution"), str):
                attribution = item.get("attribution")

        is_active = not is_false_strict(item.get("isActive"))
        updated_at = int_or_now(item.get("updatedAt"), now)
        created_at = int_or_now(item.get("createdAt"), now)

        raw_name_ru = ""
        if isinstance(raw_name_ru_value, str):
            raw_name_ru = raw_name_ru_value

        already_owned = (
            existing is not None
            and existing.owner_id is not None
            and existing.owner_id == user_id
            and can_reuse
        )
        if already_owned:
            incoming_updated, _ = as_int64(item.get("updatedAt"))
            if item.get("updatedAt") is None:
                incoming_updated = 0
            if incoming_updated <= existing.updated_at:
                details.append({"input_id": item_id, "id": existing.id, "action": "skipped"})
                continue

            search_text = build_search_text(name, name_ru, alias_ru)
            Exercise.objects.filter(id=existing.id).update(
                name_en=name,
                name_ru=name_ru,
                search_text=search_text,
                primary_muscle_group_id=primary,
                equipment_id=equipment_id,
                category_id=chosen_category,
                target_id=target_id_value,
                instructions_ru=instructions,
                media_url=media_url,
                attribution=attribution,
                is_active=is_active,
                updated_at=updated_at,
            )
            existing.name_en = name
            existing.name_ru = name_ru
            existing.search_text = search_text
            existing.primary_muscle_group_id = primary
            existing.equipment_id = equipment_id
            existing.category_id = chosen_category
            existing.target_id = target_id_value
            existing.instructions_ru = instructions
            existing.media_url = media_url
            existing.attribution = attribution
            existing.is_active = is_active
            existing.updated_at = updated_at
            ExerciseSecondaryMuscleGroup.objects.filter(exercise_id=existing.id).delete()
            _insert_exercise_extras(existing.id, user_id, alias_ru, raw_name_ru, secondary)
            details.append({"input_id": item_id, "id": existing.id, "action": "updated"})
            continue

        search_text = build_search_text(name, name_ru, alias_ru)
        existed_before = Exercise.objects.filter(id=target_id).exists()
        if not existed_before:
            Exercise.objects.create(
                id=target_id,
                dataset_id=None,
                owner_id=user_id,
                name_en=name,
                name_ru=name_ru,
                search_text=search_text,
                primary_muscle_group_id=primary,
                equipment_id=equipment_id,
                category_id=chosen_category,
                target_id=target_id_value,
                instructions_ru=instructions,
                media_url=media_url,
                attribution=attribution,
                is_custom=True,
                is_active=is_active,
                created_at=created_at,
                updated_at=updated_at,
            )
        _insert_exercise_extras(target_id, user_id, alias_ru, raw_name_ru, secondary)
        details.append(
            {
                "input_id": item_id,
                "id": target_id,
                "action": "created" if not existed_before else "insert_ignored",
            }
        )

    return remap, details


def merge_custom_from_sync(user_id, incoming) -> dict[str, str]:
    """Merge custom exercises from a sync payload and return id remapping."""
    uid = user_id_of(user_id)
    with transaction.atomic():
        remap, _ = _merge_custom_items(uid, incoming, now_ms())
    return remap


def upsert_custom_exercise(user_id, item: dict, *, now: int | None = None) -> dict:
    """Apply one custom exercise using sync merge/LWW semantics.

    Returns ``{"id", "remapped_from", "action", "remap", "row"}`` where ``id``
    is the server exercise id (possibly a deterministic collision remap).
    """
    uid = user_id_of(user_id)
    timestamp = now if now is not None else now_ms()
    with transaction.atomic():
        remap, details = _merge_custom_items(uid, [item], timestamp)
        detail = details[0] if details else {"input_id": "", "id": "", "action": "skipped"}
        input_id = as_str(as_map(item).get("id"))
        target_id = detail.get("id") or remap.get(input_id, input_id)
        row = (
            Exercise.objects.select_related(
                "primary_muscle_group", "equipment", "category", "target"
            )
            .filter(id=target_id)
            .first()
        )
    return {
        "id": target_id,
        "remapped_from": input_id if target_id != input_id else None,
        "action": detail.get("action", "skipped"),
        "remap": remap,
        "row": row,
    }
