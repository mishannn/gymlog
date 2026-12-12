from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..catalog import (
    build_search_text,
    get_alias,
    normalize_text,
)
from ..errors import ToolError
from ..models import (
    Equipment,
    Exercise,
    ExerciseAlias,
    ExerciseCategory,
    ExerciseSecondaryMuscleGroup,
    ExerciseTarget,
    MuscleGroup,
    SetEntry,
    Workout,
)


@dataclass
class ExerciseRow:
    id: str
    dataset_id: str | None
    owner_id: str | None
    name_en: str
    name_ru: str
    search_text: str
    primary_muscle_group_id: str
    equipment_id: str
    category_id: str
    target_id: str | None
    instructions_ru: str | None
    media_url: str | None
    attribution: str | None
    is_custom: bool
    is_active: bool
    created_at: int
    updated_at: int
    primary_group_label: str
    equipment_label: str
    equipment_kind: str
    category_label: str
    target_label: str | None


def visible_condition(user_id: str):
    return and_(
        Exercise.is_active.is_(True),
        or_(Exercise.owner_id.is_(None), Exercise.owner_id == user_id),
    )


def _chunks(items: list[str], size: int = 50):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def _exercise_statement():
    return (
        select(
            Exercise,
            MuscleGroup.label_ru.label("primary_group_label"),
            Equipment.label_ru.label("equipment_label"),
            Equipment.kind.label("equipment_kind"),
            ExerciseCategory.label_ru.label("category_label"),
            ExerciseTarget.label_ru.label("target_label"),
        )
        .join(MuscleGroup, Exercise.primary_muscle_group_id == MuscleGroup.id)
        .join(Equipment, Exercise.equipment_id == Equipment.id)
        .join(ExerciseCategory, Exercise.category_id == ExerciseCategory.id)
        .outerjoin(ExerciseTarget, Exercise.target_id == ExerciseTarget.id)
    )


def _to_row(item) -> ExerciseRow:
    exercise: Exercise = item[0]
    return ExerciseRow(
        id=exercise.id,
        dataset_id=exercise.dataset_id,
        owner_id=exercise.owner_id,
        name_en=exercise.name_en,
        name_ru=exercise.name_ru,
        search_text=exercise.search_text,
        primary_muscle_group_id=exercise.primary_muscle_group_id,
        equipment_id=exercise.equipment_id,
        category_id=exercise.category_id,
        target_id=exercise.target_id,
        instructions_ru=exercise.instructions_ru,
        media_url=exercise.media_url,
        attribution=exercise.attribution,
        is_custom=exercise.is_custom,
        is_active=exercise.is_active,
        created_at=exercise.created_at,
        updated_at=exercise.updated_at,
        primary_group_label=item.primary_group_label,
        equipment_label=item.equipment_label,
        equipment_kind=item.equipment_kind,
        category_label=item.category_label,
        target_label=item.target_label,
    )


async def load_exercise_rows(
    session: AsyncSession, ids: list[str], user_id: str
) -> dict[str, ExerciseRow]:
    result: dict[str, ExerciseRow] = {}
    unique = list(dict.fromkeys(ids))
    for part in _chunks(unique):
        rows = (
            await session.execute(
                _exercise_statement().where(
                    Exercise.id.in_(part), visible_condition(user_id)
                )
            )
        ).all()
        for item in rows:
            row = _to_row(item)
            result[row.id] = row
    return result


async def load_secondary_groups(
    session: AsyncSession, exercise_ids: list[str]
) -> dict[str, list[dict[str, str]]]:
    result: dict[str, list[dict[str, str]]] = {}
    unique = list(dict.fromkeys(exercise_ids))
    for part in _chunks(unique):
        rows = (
            await session.execute(
                select(
                    ExerciseSecondaryMuscleGroup.exercise_id,
                    MuscleGroup.id,
                    MuscleGroup.label_ru,
                    ExerciseSecondaryMuscleGroup.position,
                )
                .join(
                    MuscleGroup,
                    ExerciseSecondaryMuscleGroup.muscle_group_id == MuscleGroup.id,
                )
                .where(ExerciseSecondaryMuscleGroup.exercise_id.in_(part))
                .order_by(ExerciseSecondaryMuscleGroup.position)
            )
        ).all()
        for item in rows:
            result.setdefault(item.exercise_id, []).append(
                {"id": item.id, "label_ru": item.label_ru}
            )
    return result


def to_exercise_ref(
    row: ExerciseRow, secondary: list[dict[str, str]] | None = None
) -> dict[str, Any]:
    return {
        "id": row.id,
        "name_ru": row.name_ru,
        "name_en": row.name_en,
        "primary_muscle_group": {
            "id": row.primary_muscle_group_id,
            "label_ru": row.primary_group_label,
        },
        "secondary_muscle_groups": secondary or [],
        "equipment": {
            "id": row.equipment_id,
            "label_ru": row.equipment_label,
            "kind": row.equipment_kind,
        },
        "category": {"id": row.category_id, "label_ru": row.category_label},
        "target": (
            {"id": row.target_id, "label_ru": row.target_label}
            if row.target_id and row.target_label
            else None
        ),
    }


async def load_exercise_refs(
    session: AsyncSession, ids: list[str], user_id: str
) -> dict[str, dict[str, Any]]:
    rows = await load_exercise_rows(session, ids, user_id)
    secondary = await load_secondary_groups(session, ids)
    return {key: to_exercise_ref(row, secondary.get(key, [])) for key, row in rows.items()}


async def load_facets(session: AsyncSession) -> dict[str, list]:
    groups = (
        await session.execute(select(MuscleGroup).order_by(MuscleGroup.sort_order))
    ).scalars().all()
    equipment = (
        await session.execute(select(Equipment).order_by(Equipment.sort_order))
    ).scalars().all()
    categories = (
        await session.execute(select(ExerciseCategory).order_by(ExerciseCategory.sort_order))
    ).scalars().all()
    targets = (
        await session.execute(select(ExerciseTarget).order_by(ExerciseTarget.id))
    ).scalars().all()
    return {
        "muscle_groups": list(groups),
        "equipment": list(equipment),
        "categories": list(categories),
        "targets": list(targets),
    }


def find_facet(values: list, value: str, code: str = "UNKNOWN_FACET"):
    normalized = normalize_text(value)
    for item in values:
        if item.id == value or normalize_text(item.label_ru) == normalized:
            return item
    raise ToolError(
        code,
        f"Unknown value: {value}",
        hint="Call get_exercise_facets and use an id or label_ru from the response.",
    )


async def get_exercise_facets(session: AsyncSession, user_id: str) -> dict[str, Any]:
    facets = await load_facets(session)
    condition = visible_condition(user_id)

    async def counts(column):
        rows = (
            await session.execute(
                select(column, func.count()).where(condition).group_by(column)
            )
        ).all()
        return {row[0]: int(row[1]) for row in rows if row[0]}

    group_counts = await counts(Exercise.primary_muscle_group_id)
    equip_counts = await counts(Exercise.equipment_id)
    category_counts = await counts(Exercise.category_id)
    target_counts = await counts(Exercise.target_id)

    return {
        "muscle_groups": [
            {
                "id": item.id,
                "label_ru": item.label_ru,
                "label_en": item.label_en,
                "hint_ru": item.hint_ru,
                "exercise_count": group_counts.get(item.id, 0),
            }
            for item in facets["muscle_groups"]
        ],
        "equipment": [
            {
                "id": item.id,
                "label_ru": item.label_ru,
                "label_en": item.label_en,
                "kind": item.kind,
                "exercise_count": equip_counts.get(item.id, 0),
            }
            for item in facets["equipment"]
        ],
        "categories": [
            {
                "id": item.id,
                "label_ru": item.label_ru,
                "label_en": item.label_en,
                "exercise_count": category_counts.get(item.id, 0),
            }
            for item in facets["categories"]
        ],
        "targets": [
            {
                "id": item.id,
                "label_ru": item.label_ru,
                "label_en": item.label_en,
                "exercise_count": target_counts.get(item.id, 0),
            }
            for item in facets["targets"]
        ],
        "usage_hint": "Filter search_exercises by id from this response; do not invent group names.",
    }


async def search_exercises(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    limit = min(max(int(input_data.get("limit") or 8), 1), 50)
    query = (input_data.get("query") or "").strip()
    muscle_group = input_data.get("muscle_group")
    equipment = input_data.get("equipment")
    category = input_data.get("category")
    target = input_data.get("target")
    include_secondary = bool(input_data.get("include_secondary"))
    has_filter = bool(muscle_group or equipment or category or target)
    if not query and not has_filter:
        raise ToolError(
            "EMPTY_QUERY",
            "Provide query or at least one filter.",
            hint="Call get_exercise_facets first if you do not know a group or equipment id.",
        )

    facets = await load_facets(session)
    conditions = [visible_condition(user_id)]
    if muscle_group:
        group = find_facet(facets["muscle_groups"], muscle_group)
        if include_secondary:
            secondary_exists = (
                select(ExerciseSecondaryMuscleGroup.exercise_id)
                .where(
                    ExerciseSecondaryMuscleGroup.exercise_id == Exercise.id,
                    ExerciseSecondaryMuscleGroup.muscle_group_id == group.id,
                )
                .exists()
            )
            conditions.append(
                or_(Exercise.primary_muscle_group_id == group.id, secondary_exists)
            )
        else:
            conditions.append(Exercise.primary_muscle_group_id == group.id)
    if equipment:
        conditions.append(
            Exercise.equipment_id == find_facet(facets["equipment"], equipment).id
        )
    if category:
        conditions.append(
            Exercise.category_id == find_facet(facets["categories"], category).id
        )
    if target:
        conditions.append(Exercise.target_id == find_facet(facets["targets"], target).id)

    normalized_query = normalize_text(query)
    for token in normalized_query.split():
        conditions.append(Exercise.search_text.contains(token))

    candidates = (
        await session.execute(
            _exercise_statement()
            .where(and_(*conditions))
            .order_by(Exercise.name_ru)
            .limit(300)
        )
    ).all()
    rows = [_to_row(item) for item in candidates]
    ids = [row.id for row in rows]

    alias_rows = []
    usage_rows = []
    for part in _chunks(ids):
        aliases = (
            await session.execute(
                select(ExerciseAlias.exercise_id, ExerciseAlias.normalized_alias).where(
                    ExerciseAlias.exercise_id.in_(part),
                    or_(ExerciseAlias.user_id.is_(None), ExerciseAlias.user_id == user_id),
                )
            )
        ).all()
        alias_rows.extend(aliases)
        usage = (
            await session.execute(
                select(SetEntry.exercise_id, func.count())
                .join(Workout, SetEntry.workout_id == Workout.id)
                .where(
                    Workout.user_id == user_id,
                    SetEntry.deleted_at.is_(None),
                    SetEntry.exercise_id.in_(part),
                )
                .group_by(SetEntry.exercise_id)
            )
        ).all()
        usage_rows.extend(usage)

    secondary = await load_secondary_groups(session, ids)
    aliases_by_exercise: dict[str, list[str]] = {}
    for item in alias_rows:
        aliases_by_exercise.setdefault(item.exercise_id, []).append(item.normalized_alias)
    usage_by_exercise = {item[0]: int(item[1]) for item in usage_rows}

    rank = {"exact": 4, "alias": 3, "prefix": 2, "contains": 1}
    scored = []
    for row in rows:
        name_en = normalize_text(row.name_en)
        name_ru = normalize_text(row.name_ru)
        aliases = aliases_by_exercise.get(row.id, [])
        if not normalized_query or name_en == normalized_query or name_ru == normalized_query:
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
        scored.append(
            {
                **ref,
                "match": match,
                "usage_count": usage_by_exercise.get(row.id, 0),
                "_rank": rank[match],
            }
        )

    scored.sort(key=lambda item: (-item["_rank"], -item["usage_count"], item["name_ru"]))
    return {
        "ok": True,
        "query": query or None,
        "filters": {
            "muscle_group": muscle_group or None,
            "equipment": equipment or None,
            "category": category or None,
            "target": target or None,
            "include_secondary": include_secondary,
        },
        "count": len(scored),
        "items": [
            {key: value for key, value in item.items() if key != "_rank"}
            for item in scored[:limit]
        ],
    }


def levenshtein(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i]
        for j, right_char in enumerate(right, 1):
            cost = 0 if left_char == right_char else 1
            current.append(
                min(current[j - 1] + 1, previous[j] + 1, previous[j - 1] + cost)
            )
        previous = current
    return previous[-1]


async def _aliases_for(
    session: AsyncSession, ids: list[str], user_id: str
) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for part in _chunks(ids):
        rows = (
            await session.execute(
                select(ExerciseAlias.exercise_id, ExerciseAlias.normalized_alias).where(
                    ExerciseAlias.exercise_id.in_(part),
                    or_(ExerciseAlias.user_id.is_(None), ExerciseAlias.user_id == user_id),
                )
            )
        ).all()
        for item in rows:
            result.setdefault(item.exercise_id, []).append(item.normalized_alias)
    return result


async def resolve_exercise(
    session: AsyncSession, user_id: str, value: str
) -> dict[str, Any]:
    raw = (value or "").strip()
    if not raw:
        raise ToolError("INVALID_INPUT", "Exercise name or id is empty.")

    by_id = await load_exercise_rows(session, [raw], user_id)
    if raw in by_id:
        row = by_id[raw]
        secondary = await load_secondary_groups(session, [raw])
        return {"row": row, "ref": to_exercise_ref(row, secondary.get(raw, [])), "match": "id"}

    normalized = normalize_text(raw)
    alias_subquery = select(ExerciseAlias.exercise_id).where(
        ExerciseAlias.normalized_alias == normalized,
        or_(ExerciseAlias.user_id.is_(None), ExerciseAlias.user_id == user_id),
    )
    candidates = (
        await session.execute(
            _exercise_statement()
            .where(
                visible_condition(user_id),
                or_(
                    Exercise.search_text.contains(normalized),
                    Exercise.id.in_(alias_subquery),
                ),
            )
            .limit(300)
        )
    ).all()
    rows = [_to_row(item) for item in candidates]
    ids = [row.id for row in rows]
    aliases_by_exercise = await _aliases_for(session, ids, user_id)
    secondary = await load_secondary_groups(session, ids)

    exact = [
        row
        for row in rows
        if normalized in (normalize_text(row.name_en), normalize_text(row.name_ru))
        or normalized in aliases_by_exercise.get(row.id, [])
    ]
    if len(exact) == 1:
        row = exact[0]
        return {
            "row": row,
            "ref": to_exercise_ref(row, secondary.get(row.id, [])),
            "match": "alias" if normalized in aliases_by_exercise.get(row.id, []) else "exact",
        }
    if len(exact) > 1:
        raise _ambiguous(exact, secondary, raw)

    if len(normalized) >= 3:
        prefix = [
            row
            for row in rows
            if any(
                name.startswith(normalized)
                for name in (normalize_text(row.name_en), normalize_text(row.name_ru))
            )
        ]
        if len(prefix) == 1:
            row = prefix[0]
            return {
                "row": row,
                "ref": to_exercise_ref(row, secondary.get(row.id, [])),
                "match": "exact",
            }
        if len(prefix) > 1:
            raise _ambiguous(prefix, secondary, raw)

    all_ids = list(
        (
            await session.execute(select(Exercise.id).where(visible_condition(user_id)))
        ).scalars().all()
    )
    all_rows = await load_exercise_rows(session, all_ids, user_id)
    all_aliases = await _aliases_for(session, all_ids, user_id)
    all_secondary = await load_secondary_groups(session, all_ids)
    best: tuple[str, int] | None = None
    threshold = max(1, int(len(normalized) * 0.3))
    for row in all_rows.values():
        names = [
            normalize_text(row.name_en),
            normalize_text(row.name_ru),
            *all_aliases.get(row.id, []),
        ]
        for name in names:
            distance = levenshtein(normalized, name)
            if distance <= threshold and (best is None or distance < best[1]):
                best = (row.id, distance)
    if best:
        row = all_rows[best[0]]
        return {
            "row": row,
            "ref": to_exercise_ref(row, all_secondary.get(row.id, [])),
            "match": "fuzzy",
        }

    if len(rows) > 1:
        raise _ambiguous(rows, secondary, raw)
    raise ToolError(
        "NOT_FOUND",
        f"Exercise not found: {raw}",
        hint="Call search_exercises with query or get_exercise_facets.",
    )


def _ambiguous(
    rows: list[ExerciseRow],
    secondary: dict[str, list[dict[str, str]]],
    raw: str,
) -> ToolError:
    candidates = [to_exercise_ref(row, secondary.get(row.id, [])) for row in rows[:10]]
    return ToolError(
        "AMBIGUOUS_EXERCISE",
        f'Clarify the exercise: "{raw}" matches several options.',
        candidates=candidates,
        hint="Choose one of the candidates and pass its id.",
    )


async def get_exercise_card(session: AsyncSession, user_id: str, value: str) -> dict[str, Any]:
    resolved = await resolve_exercise(session, user_id, value)
    row: ExerciseRow = resolved["row"]
    aliases = (
        await session.execute(
            select(ExerciseAlias.alias, ExerciseAlias.locale)
            .where(
                ExerciseAlias.exercise_id == row.id,
                or_(ExerciseAlias.user_id.is_(None), ExerciseAlias.user_id == user_id),
            )
            .order_by(ExerciseAlias.alias)
        )
    ).all()
    secondary = await load_secondary_groups(session, [row.id])
    stats = (
        await session.execute(
            select(SetEntry.weight_kg, SetEntry.reps, Workout.date)
            .join(Workout, SetEntry.workout_id == Workout.id)
            .where(
                Workout.user_id == user_id,
                SetEntry.exercise_id == row.id,
                Workout.deleted_at.is_(None),
                SetEntry.deleted_at.is_(None),
            )
        )
    ).all()
    weights = [item.weight_kg for item in stats if item.weight_kg > 0]
    e1rm = max((item.weight_kg * (1 + item.reps / 30) for item in stats), default=0)
    return {
        **to_exercise_ref(row, secondary.get(row.id, [])),
        "aliases": [{"alias": item.alias, "locale": item.locale} for item in aliases],
        "instructions_ru": json.loads(row.instructions_ru) if row.instructions_ru else [],
        "media_url": row.media_url,
        "attribution": row.attribution,
        "last_used": max((item.date for item in stats), default=None),
        "usage_count": len(stats),
        "pr": max(weights) if weights else 0,
        "pr_reps": max((item.reps for item in stats), default=0),
        "e1rm": round(e1rm * 10) / 10,
    }


async def list_muscle_groups(
    session: AsyncSession, user_id: str, include_counts: bool = False
) -> list[dict[str, Any]]:
    facets = await get_exercise_facets(session, user_id)
    items = []
    for item in facets["muscle_groups"]:
        value = {
            "id": item["id"],
            "label_ru": item["label_ru"],
            "label_en": item["label_en"],
            "hint_ru": item["hint_ru"],
        }
        if include_counts:
            value["exercise_count"] = item["exercise_count"]
        items.append(value)
    return items


async def list_equipment_values(session: AsyncSession, kind: str | None = None) -> list[dict]:
    facets = await load_facets(session)
    return [
        {
            "id": item.id,
            "label_ru": item.label_ru,
            "label_en": item.label_en,
            "kind": item.kind,
        }
        for item in facets["equipment"]
        if not kind or item.kind == kind
    ]


async def list_exercise_categories(session: AsyncSession) -> list[dict]:
    facets = await load_facets(session)
    return [
        {"id": item.id, "label_ru": item.label_ru, "label_en": item.label_en}
        for item in facets["categories"]
    ]


async def create_custom_exercise(
    session: AsyncSession, user_id: str, input_data: dict[str, Any]
) -> dict[str, Any]:
    name = (input_data.get("name") or "").strip()
    if not name:
        raise ToolError("INVALID_INPUT", "Exercise name is empty.")
    facets = await load_facets(session)
    group = find_facet(
        facets["muscle_groups"],
        input_data.get("muscleGroup") or input_data.get("muscle_group") or "",
    )
    equipment = find_facet(facets["equipment"], input_data.get("equipment") or "")
    group_category = {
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
    }.get(group.id, "waist")
    if input_data.get("category"):
        category = find_facet(facets["categories"], input_data["category"])
    else:
        category = next(
            (item for item in facets["categories"] if item.id == group_category),
            facets["categories"][0],
        )
    target = (
        find_facet(facets["targets"], input_data["target"])
        if input_data.get("target")
        else None
    )
    name_ru_input = input_data.get("nameRu") or input_data.get("name_ru")
    alias_ru = (name_ru_input or "").strip() or get_alias(name)
    name_ru = (name_ru_input or alias_ru or name).strip()
    now = int(__import__("time").time() * 1000)
    exercise_id = str(uuid.uuid4())
    session.add(
        Exercise(
            id=exercise_id,
            dataset_id=None,
            owner_id=user_id,
            name_en=name,
            name_ru=name_ru,
            search_text=build_search_text(name, name_ru, alias_ru),
            primary_muscle_group_id=group.id,
            equipment_id=equipment.id,
            category_id=category.id,
            target_id=target.id if target else None,
            instructions_ru=json.dumps(input_data.get("instructions") or []),
            media_url=None,
            attribution=None,
            is_custom=True,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
    )
    await session.flush()
    for alias in dict.fromkeys(
        value for value in (alias_ru, name_ru_input) if value
    ):
        session.add(
            ExerciseAlias(
                id=str(uuid.uuid4()),
                exercise_id=exercise_id,
                alias=alias,
                normalized_alias=normalize_text(alias),
                locale="ru" if __import__("re").search(r"[а-яё]", alias, __import__("re").I) else "en",
                user_id=user_id,
                source="user",
            )
        )
    await session.flush()
    row = (await load_exercise_rows(session, [exercise_id], user_id)).get(exercise_id)
    if row is None:
        raise ToolError("INTERNAL", "Could not create the exercise.")
    return {"id": exercise_id, "row": row, "ref": to_exercise_ref(row)}
