import { and, asc, count, eq, inArray, isNull, like, or, sql } from "drizzle-orm";
import { exerciseAliases, exerciseCategories, exerciseSecondaryMuscleGroups, exerciseTargets, exercises, equipment, muscleGroups, sets, workouts } from "../db/schema";
import type { GymlogDb } from "../db";
import { ToolError, type ToolErrorCode } from "../lib/errors";
import { chunk } from "../lib/chunk";
import { buildSearchText, getAlias, normalizeText } from "../catalog/reference";
import type { ExerciseCard, ExerciseRef } from "../types";

type ExerciseRow = {
  id: string;
  datasetId: string | null;
  ownerId: string | null;
  nameEn: string;
  nameRu: string;
  searchText: string;
  primaryMuscleGroupId: string;
  equipmentId: string;
  categoryId: string;
  targetId: string | null;
  instructionsRu: string | null;
  mediaUrl: string | null;
  attribution: string | null;
  isCustom: boolean;
  isActive: boolean;
  createdAt: number;
  updatedAt: number;
  primaryGroupLabel: string;
  equipmentLabel: string;
  equipmentKind: string;
  categoryLabel: string;
  targetLabel: string | null;
};

const exerciseSelect = {
  id: exercises.id,
  datasetId: exercises.datasetId,
  ownerId: exercises.ownerId,
  nameEn: exercises.nameEn,
  nameRu: exercises.nameRu,
  searchText: exercises.searchText,
  primaryMuscleGroupId: exercises.primaryMuscleGroupId,
  equipmentId: exercises.equipmentId,
  categoryId: exercises.categoryId,
  targetId: exercises.targetId,
  instructionsRu: exercises.instructionsRu,
  mediaUrl: exercises.mediaUrl,
  attribution: exercises.attribution,
  isCustom: exercises.isCustom,
  isActive: exercises.isActive,
  createdAt: exercises.createdAt,
  updatedAt: exercises.updatedAt,
  primaryGroupLabel: muscleGroups.labelRu,
  equipmentLabel: equipment.labelRu,
  equipmentKind: equipment.kind,
  categoryLabel: exerciseCategories.labelRu,
  targetLabel: exerciseTargets.labelRu,
};

function visibleCondition(userId: string) {
  return and(
    eq(exercises.isActive, true),
    or(isNull(exercises.ownerId), eq(exercises.ownerId, userId)),
  );
}

export async function loadExerciseRows(db: GymlogDb, ids: string[], userId: string) {
  const result = new Map<string, ExerciseRow>();
  const unique = [...new Set(ids)];
  for (let index = 0; index < unique.length; index += 50) {
    const chunk = unique.slice(index, index + 50);
    if (!chunk.length) continue;
    const rows = await db
      .select(exerciseSelect)
      .from(exercises)
      .innerJoin(muscleGroups, eq(exercises.primaryMuscleGroupId, muscleGroups.id))
      .innerJoin(equipment, eq(exercises.equipmentId, equipment.id))
      .innerJoin(exerciseCategories, eq(exercises.categoryId, exerciseCategories.id))
      .leftJoin(exerciseTargets, eq(exercises.targetId, exerciseTargets.id))
      .where(and(inArray(exercises.id, chunk), visibleCondition(userId)));
    for (const row of rows) result.set(row.id, row as ExerciseRow);
  }
  return result;
}

export async function loadSecondaryGroups(db: GymlogDb, exerciseIds: string[]) {
  const map = new Map<string, Array<{ id: string; label_ru: string }>>();
  const unique = [...new Set(exerciseIds)];
  for (let index = 0; index < unique.length; index += 50) {
    const chunk = unique.slice(index, index + 50);
    if (!chunk.length) continue;
    const rows = await db
      .select({
        exerciseId: exerciseSecondaryMuscleGroups.exerciseId,
        id: muscleGroups.id,
        labelRu: muscleGroups.labelRu,
        position: exerciseSecondaryMuscleGroups.position,
      })
      .from(exerciseSecondaryMuscleGroups)
      .innerJoin(muscleGroups, eq(exerciseSecondaryMuscleGroups.muscleGroupId, muscleGroups.id))
      .where(inArray(exerciseSecondaryMuscleGroups.exerciseId, chunk))
      .orderBy(asc(exerciseSecondaryMuscleGroups.position));
    for (const row of rows) {
      const list = map.get(row.exerciseId) ?? [];
      list.push({ id: row.id, label_ru: row.labelRu });
      map.set(row.exerciseId, list);
    }
  }
  return map;
}

export function toExerciseRef(
  row: ExerciseRow,
  secondary: Array<{ id: string; label_ru: string }> = [],
): ExerciseRef {
  return {
    id: row.id,
    name_ru: row.nameRu,
    name_en: row.nameEn,
    primary_muscle_group: { id: row.primaryMuscleGroupId, label_ru: row.primaryGroupLabel },
    secondary_muscle_groups: secondary,
    equipment: { id: row.equipmentId, label_ru: row.equipmentLabel, kind: row.equipmentKind },
    category: { id: row.categoryId, label_ru: row.categoryLabel },
    target: row.targetId && row.targetLabel ? { id: row.targetId, label_ru: row.targetLabel } : null,
  };
}

export async function loadExerciseRefs(db: GymlogDb, ids: string[], userId: string) {
  const [rows, secondary] = await Promise.all([
    loadExerciseRows(db, ids, userId),
    loadSecondaryGroups(db, ids),
  ]);
  const map = new Map<string, ExerciseRef>();
  for (const [id, row] of rows) map.set(id, toExerciseRef(row, secondary.get(id) ?? []));
  return map;
}

export interface Facets {
  muscle_groups: Array<{ id: string; labelRu: string; labelEn: string; hintRu: string | null; sortOrder: number }>;
  equipment: Array<{ id: string; labelRu: string; labelEn: string; kind: string; sortOrder: number }>;
  categories: Array<{ id: string; labelRu: string; labelEn: string; sortOrder: number }>;
  targets: Array<{ id: string; labelRu: string; labelEn: string }>;
}

export async function loadFacets(db: GymlogDb): Promise<Facets> {
  const [groups, equip, cats, targets] = await Promise.all([
    db.select().from(muscleGroups).orderBy(asc(muscleGroups.sortOrder)),
    db.select().from(equipment).orderBy(asc(equipment.sortOrder)),
    db.select().from(exerciseCategories).orderBy(asc(exerciseCategories.sortOrder)),
    db.select().from(exerciseTargets).orderBy(asc(exerciseTargets.id)),
  ]);
  return {
    muscle_groups: groups,
    equipment: equip,
    categories: cats,
    targets: targets,
  };
}

function findFacet<T extends { id: string; labelRu: string }>(
  values: T[],
  input: string,
  code: ToolErrorCode = "UNKNOWN_FACET",
) {
  const normalized = normalizeText(input);
  const found = values.find(
    (value) => value.id === input || normalizeText(value.labelRu) === normalized,
  );
  if (!found) {
    throw new ToolError(code, `Неизвестное значение: ${input}`, {
      hint: "Вызови get_exercise_facets и используй id или label_ru из ответа.",
    });
  }
  return found;
}

export type FacetWithCount = {
  id: string;
  label_ru: string;
  label_en: string;
  hint_ru?: string | null;
  kind?: string;
  exercise_count: number;
  sort_order?: number;
};

export async function getExerciseFacets(
  db: GymlogDb,
  userId: string,
): Promise<{
  muscle_groups: FacetWithCount[];
  equipment: FacetWithCount[];
  categories: FacetWithCount[];
  targets: FacetWithCount[];
  usage_hint: string;
}> {
  const [facets, groupCounts, equipCounts, categoryCounts, targetCounts] = await Promise.all([
    loadFacets(db),
    db
      .select({ id: exercises.primaryMuscleGroupId, value: count() })
      .from(exercises)
      .where(visibleCondition(userId))
      .groupBy(exercises.primaryMuscleGroupId),
    db
      .select({ id: exercises.equipmentId, value: count() })
      .from(exercises)
      .where(visibleCondition(userId))
      .groupBy(exercises.equipmentId),
    db
      .select({ id: exercises.categoryId, value: count() })
      .from(exercises)
      .where(visibleCondition(userId))
      .groupBy(exercises.categoryId),
    db
      .select({ id: exercises.targetId, value: count() })
      .from(exercises)
      .where(visibleCondition(userId))
      .groupBy(exercises.targetId),
  ]);
  const toMap = (rows: Array<{ id: string | null; value: number }>) =>
    new Map(rows.filter((row) => row.id).map((row) => [row.id as string, Number(row.value)]));
  const groupMap = toMap(groupCounts);
  const equipMap = toMap(equipCounts);
  const categoryMap = toMap(categoryCounts);
  const targetMap = toMap(targetCounts);

  return {
    muscle_groups: facets.muscle_groups.map((item) => ({
      id: item.id,
      label_ru: item.labelRu,
      label_en: item.labelEn,
      hint_ru: item.hintRu,
      exercise_count: groupMap.get(item.id) ?? 0,
    })),
    equipment: facets.equipment.map((item) => ({
      id: item.id,
      label_ru: item.labelRu,
      label_en: item.labelEn,
      kind: item.kind,
      exercise_count: equipMap.get(item.id) ?? 0,
    })),
    categories: facets.categories.map((item) => ({
      id: item.id,
      label_ru: item.labelRu,
      label_en: item.labelEn,
      exercise_count: categoryMap.get(item.id) ?? 0,
    })),
    targets: facets.targets.map((item) => ({
      id: item.id,
      label_ru: item.labelRu,
      label_en: item.labelEn,
      exercise_count: targetMap.get(item.id) ?? 0,
    })),
    usage_hint:
      "Фильтруй search_exercises по id из этого ответа; не выдумывай названия групп.",
  };
}

export interface SearchExercisesInput {
  query?: string;
  muscle_group?: string;
  equipment?: string;
  category?: string;
  target?: string;
  include_secondary?: boolean;
  limit?: number;
}

export async function searchExercises(
  db: GymlogDb,
  userId: string,
  input: SearchExercisesInput,
) {
  const limit = Math.min(Math.max(input.limit ?? 8, 1), 50);
  const hasFilter = Boolean(
    input.muscle_group || input.equipment || input.category || input.target,
  );
  const query = input.query?.trim() ?? "";
  if (!query && !hasFilter) {
    throw new ToolError("EMPTY_QUERY", "Укажи query или хотя бы один фильтр.", {
      hint: "Сначала вызови get_exercise_facets, если не знаешь id группы или снаряда.",
    });
  }

  const facets = await loadFacets(db);
  const conditions = [visibleCondition(userId)];

  if (input.muscle_group) {
    const group = findFacet(facets.muscle_groups, input.muscle_group);
    if (input.include_secondary) {
      conditions.push(
        or(
          eq(exercises.primaryMuscleGroupId, group.id),
          sql`exists (select 1 from ${exerciseSecondaryMuscleGroups} where ${exerciseSecondaryMuscleGroups.exerciseId} = ${exercises.id} and ${exerciseSecondaryMuscleGroups.muscleGroupId} = ${group.id})`,
        )!,
      );
    } else {
      conditions.push(eq(exercises.primaryMuscleGroupId, group.id));
    }
  }
  if (input.equipment) {
    const value = findFacet(facets.equipment, input.equipment);
    conditions.push(eq(exercises.equipmentId, value.id));
  }
  if (input.category) {
    const value = findFacet(facets.categories, input.category);
    conditions.push(eq(exercises.categoryId, value.id));
  }
  if (input.target) {
    const value = findFacet(facets.targets, input.target);
    conditions.push(eq(exercises.targetId, value.id));
  }

  const normalizedQuery = normalizeText(query);
  const tokens = normalizedQuery.split(" ").filter(Boolean);
  for (const token of tokens) {
    conditions.push(like(exercises.searchText, `%${token}%`));
  }

  const candidates = await db
    .select(exerciseSelect)
    .from(exercises)
    .innerJoin(muscleGroups, eq(exercises.primaryMuscleGroupId, muscleGroups.id))
    .innerJoin(equipment, eq(exercises.equipmentId, equipment.id))
    .innerJoin(exerciseCategories, eq(exercises.categoryId, exerciseCategories.id))
    .leftJoin(exerciseTargets, eq(exercises.targetId, exerciseTargets.id))
    .where(and(...conditions))
    .orderBy(asc(exercises.nameRu))
    .limit(300);

  const ids = candidates.map((row) => row.id);
  const aliasRows: Array<{ exerciseId: string; alias: string; normalized: string }> = [];
  const usageRows: Array<{ exerciseId: string; uses: number }> = [];
  for (const part of chunk(ids, 50)) {
    const [aliases, usage] = await Promise.all([
      db
        .select({ exerciseId: exerciseAliases.exerciseId, alias: exerciseAliases.alias, normalized: exerciseAliases.normalizedAlias })
        .from(exerciseAliases)
        .where(and(inArray(exerciseAliases.exerciseId, part), or(isNull(exerciseAliases.userId), eq(exerciseAliases.userId, userId)))),
      db
        .select({ exerciseId: sets.exerciseId, uses: count() })
        .from(sets)
        .innerJoin(workouts, eq(sets.workoutId, workouts.id))
        .where(and(eq(workouts.userId, userId), isNull(sets.deletedAt), inArray(sets.exerciseId, part)))
        .groupBy(sets.exerciseId),
    ]);
    aliasRows.push(...aliases);
    usageRows.push(...usage);
  }
  const secondary = await loadSecondaryGroups(db, ids);

  const aliasesByExercise = new Map<string, string[]>();
  for (const row of aliasRows) {
    const list = aliasesByExercise.get(row.exerciseId) ?? [];
    list.push(row.normalized);
    aliasesByExercise.set(row.exerciseId, list);
  }
  const usageByExercise = new Map(usageRows.map((row) => [row.exerciseId, Number(row.uses)]));

  type MatchKind = "exact" | "alias" | "prefix" | "contains";
  const rank: Record<MatchKind, number> = { exact: 4, alias: 3, prefix: 2, contains: 1 };

  const scored = candidates.map((row) => {
    const nameEn = normalizeText(row.nameEn);
    const nameRu = normalizeText(row.nameRu);
    const aliases = aliasesByExercise.get(row.id) ?? [];
    let match: MatchKind = "contains";
    if (!normalizedQuery) {
      match = "exact";
    } else if (nameEn === normalizedQuery || nameRu === normalizedQuery) {
      match = "exact";
    } else if (aliases.includes(normalizedQuery)) {
      match = "alias";
    } else if (
      nameEn.startsWith(normalizedQuery) ||
      nameRu.startsWith(normalizedQuery) ||
      aliases.some((alias) => alias.startsWith(normalizedQuery))
    ) {
      match = "prefix";
    }
    const usage = usageByExercise.get(row.id) ?? 0;
    const ref = toExerciseRef(row as ExerciseRow, secondary.get(row.id) ?? []);
    return { ...ref, match, usage_count: usage, _rank: rank[match] };
  });

  scored.sort(
    (a, b) =>
      b._rank - a._rank ||
      b.usage_count - a.usage_count ||
      a.name_ru.localeCompare(b.name_ru, "ru"),
  );

  return {
    ok: true as const,
    query: query || null,
    filters: {
      muscle_group: input.muscle_group ?? null,
      equipment: input.equipment ?? null,
      category: input.category ?? null,
      target: input.target ?? null,
      include_secondary: Boolean(input.include_secondary),
    },
    count: scored.length,
    items: scored.slice(0, limit).map(({ _rank, ...item }) => item),
  };
}

function levenshtein(a: string, b: string) {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;
  let previous = Array.from({ length: b.length + 1 }, (_value, index) => index);
  for (let i = 1; i <= a.length; i += 1) {
    const current = [i];
    for (let j = 1; j <= b.length; j += 1) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      current[j] = Math.min(
        (current[j - 1] ?? 0) + 1,
        (previous[j] ?? 0) + 1,
        (previous[j - 1] ?? 0) + cost,
      );
    }
    previous = current;
  }
  return previous[b.length] ?? 0;
}

export interface ResolvedExercise {
  row: ExerciseRow;
  ref: ExerciseRef;
  match: "id" | "exact" | "alias" | "fuzzy";
}

export async function resolveExercise(
  db: GymlogDb,
  userId: string,
  value: string,
): Promise<ResolvedExercise> {
  const input = value.trim();
  if (!input) throw new ToolError("INVALID_INPUT", "Название или id упражнения пустое.");

  const byId = await loadExerciseRows(db, [input], userId);
  const direct = byId.get(input);
  if (direct) {
    const secondary = await loadSecondaryGroups(db, [input]);
    return {
      row: direct,
      ref: toExerciseRef(direct, secondary.get(input) ?? []),
      match: "id",
    };
  }

  const normalized = normalizeText(input);
  const candidates = await db
    .select(exerciseSelect)
    .from(exercises)
    .innerJoin(muscleGroups, eq(exercises.primaryMuscleGroupId, muscleGroups.id))
    .innerJoin(equipment, eq(exercises.equipmentId, equipment.id))
    .innerJoin(exerciseCategories, eq(exercises.categoryId, exerciseCategories.id))
    .leftJoin(exerciseTargets, eq(exercises.targetId, exerciseTargets.id))
    .where(
      and(
        visibleCondition(userId),
        or(
          like(exercises.searchText, `%${normalized}%`),
          sql`exists (select 1 from ${exerciseAliases} where ${exerciseAliases.exerciseId} = ${exercises.id} and ${exerciseAliases.normalizedAlias} = ${normalized})`,
        ),
      ),
    )
    .limit(300);

  const ids = candidates.map((row) => row.id);
  const aliasRows: Array<{ exerciseId: string; normalized: string }> = [];
  for (const part of chunk(ids, 50)) {
    const aliases = await db
      .select({ exerciseId: exerciseAliases.exerciseId, normalized: exerciseAliases.normalizedAlias })
      .from(exerciseAliases)
      .where(and(inArray(exerciseAliases.exerciseId, part), or(isNull(exerciseAliases.userId), eq(exerciseAliases.userId, userId))));
    aliasRows.push(...aliases);
  }
  const secondary = await loadSecondaryGroups(db, ids);
  const aliasesByExercise = new Map<string, Set<string>>();
  for (const row of aliasRows) {
    const set = aliasesByExercise.get(row.exerciseId) ?? new Set<string>();
    set.add(row.normalized);
    aliasesByExercise.set(row.exerciseId, set);
  }

  const exact = candidates.filter((row) => {
    const names = [normalizeText(row.nameEn), normalizeText(row.nameRu)];
    return names.includes(normalized) || aliasesByExercise.get(row.id)?.has(normalized);
  });
  if (exact.length === 1) {
    const row = exact[0]!;
    return {
      row,
      ref: toExerciseRef(row as ExerciseRow, secondary.get(row.id) ?? []),
      match: aliasesByExercise.get(row.id)?.has(normalized) ? "alias" : "exact",
    };
  }
  if (exact.length > 1) throw ambiguous(exact as ExerciseRow[], secondary, input);

  if (normalized.length >= 3) {
    const prefix = candidates.filter((row) => {
      const names = [normalizeText(row.nameEn), normalizeText(row.nameRu)];
      return names.some((name) => name.startsWith(normalized));
    });
    if (prefix.length === 1) {
      const row = prefix[0]!;
      return {
        row,
        ref: toExerciseRef(row as ExerciseRow, secondary.get(row.id) ?? []),
        match: "exact",
      };
    }
    if (prefix.length > 1) throw ambiguous(prefix as ExerciseRow[], secondary, input);
  }

  // Typo tolerance: compare the query against all visible names/aliases.
  const all = await db
    .select({ id: exercises.id })
    .from(exercises)
    .where(visibleCondition(userId));
  const allIds = all.map((row) => row.id);
  const [allRows, allSecondary] = await Promise.all([
    loadExerciseRows(db, allIds, userId),
    loadSecondaryGroups(db, allIds),
  ]);
  const allAliases: Array<{ exerciseId: string; normalized: string }> = [];
  for (const part of chunk(allIds, 50)) {
    const aliases = await db
      .select({ exerciseId: exerciseAliases.exerciseId, normalized: exerciseAliases.normalizedAlias })
      .from(exerciseAliases)
      .where(and(inArray(exerciseAliases.exerciseId, part), or(isNull(exerciseAliases.userId), eq(exerciseAliases.userId, userId))));
    allAliases.push(...aliases);
  }
  const aliasMap = new Map<string, string[]>();
  for (const item of allAliases) {
    const list = aliasMap.get(item.exerciseId) ?? [];
    list.push(item.normalized);
    aliasMap.set(item.exerciseId, list);
  }
  let best: { id: string; distance: number } | undefined;
  const threshold = Math.max(1, Math.floor(normalized.length * 0.3));
  for (const row of allRows.values()) {
    const names = [normalizeText(row.nameEn), normalizeText(row.nameRu), ...(aliasMap.get(row.id) ?? [])];
    for (const name of names) {
      const distance = levenshtein(normalized, name);
      if (distance <= threshold && (!best || distance < best.distance)) {
        best = { id: row.id, distance };
      }
    }
  }
  if (best) {
    const row = allRows.get(best.id)!;
    return {
      row,
      ref: toExerciseRef(row, allSecondary.get(row.id) ?? []),
      match: "fuzzy",
    };
  }

  if (candidates.length > 1) throw ambiguous(candidates as ExerciseRow[], secondary, input);
  throw new ToolError("NOT_FOUND", `Упражнение не найдено: ${input}`, {
    hint: "Вызови search_exercises с query или get_exercise_facets.",
  });
}

function ambiguous(
  rows: ExerciseRow[],
  secondary: Map<string, Array<{ id: string; label_ru: string }>>,
  input: string,
) {
  const candidates = rows
    .slice(0, 10)
    .map((row) => toExerciseRef(row, secondary.get(row.id) ?? []));
  return new ToolError(
    "AMBIGUOUS_EXERCISE",
    `Уточни упражнение: «${input}» подходит к нескольким вариантам.`,
    { candidates, hint: "Выбери один из candidates и передай его id." },
  );
}

export async function getExerciseCard(
  db: GymlogDb,
  userId: string,
  value: string,
): Promise<ExerciseCard> {
  const resolved = await resolveExercise(db, userId, value);
  const row = resolved.row;
  const [aliasRows, secondary, stats] = await Promise.all([
    db
      .select({ alias: exerciseAliases.alias, locale: exerciseAliases.locale })
      .from(exerciseAliases)
      .where(and(eq(exerciseAliases.exerciseId, row.id), or(isNull(exerciseAliases.userId), eq(exerciseAliases.userId, userId))))
      .orderBy(asc(exerciseAliases.alias)),
    loadSecondaryGroups(db, [row.id]),
    db
      .select({
        weight: sets.weightKg,
        reps: sets.reps,
        date: workouts.date,
      })
      .from(sets)
      .innerJoin(workouts, eq(sets.workoutId, workouts.id))
      .where(
        and(
          eq(workouts.userId, userId),
          eq(sets.exerciseId, row.id),
          isNull(workouts.deletedAt),
          isNull(sets.deletedAt),
        ),
      ),
  ]);
  const weights = stats.map((item) => item.weight).filter((weight) => weight > 0);
  const e1rm = stats.reduce(
    (best, item) => Math.max(best, item.weight * (1 + item.reps / 30)),
    0,
  );
  return {
    ...toExerciseRef(row, secondary.get(row.id) ?? []),
    aliases: aliasRows,
    instructions_ru: row.instructionsRu ? (JSON.parse(row.instructionsRu) as string[]) : [],
    media_url: row.mediaUrl,
    attribution: row.attribution,
    last_used: stats.length ? stats.map((item) => item.date).sort().at(-1) ?? null : null,
    usage_count: stats.length,
    pr: weights.length ? Math.max(...weights) : 0,
    pr_reps: stats.length ? Math.max(...stats.map((item) => item.reps)) : 0,
    e1rm: Math.round(e1rm * 10) / 10,
  };
}

export async function listMuscleGroups(db: GymlogDb, userId: string, includeCounts = false) {
  const facets = await getExerciseFacets(db, userId);
  return facets.muscle_groups
    .map((item) => ({
      id: item.id,
      label_ru: item.label_ru,
      label_en: item.label_en,
      hint_ru: item.hint_ru,
      ...(includeCounts ? { exercise_count: item.exercise_count } : {}),
    }))
    .map((item) => item);
}

export async function listEquipmentValues(db: GymlogDb, kind?: string) {
  const facets = await loadFacets(db);
  return facets.equipment
    .filter((item) => !kind || item.kind === kind)
    .map((item) => ({
      id: item.id,
      label_ru: item.labelRu,
      label_en: item.labelEn,
      kind: item.kind,
    }));
}

export async function listExerciseCategories(db: GymlogDb) {
  const facets = await loadFacets(db);
  return facets.categories.map((item) => ({
    id: item.id,
    label_ru: item.labelRu,
    label_en: item.labelEn,
  }));
}

export async function createCustomExercise(
  db: GymlogDb,
  userId: string,
  input: {
    name: string;
    nameRu?: string;
    muscleGroup: string;
    equipment: string;
    category?: string;
    target?: string;
    instructions?: string[];
  },
) {
  const name = input.name.trim();
  if (!name) throw new ToolError("INVALID_INPUT", "Название упражнения пустое.");
  const facets = await loadFacets(db);
  const group = findFacet(facets.muscle_groups, input.muscleGroup);
  const equipmentValue = findFacet(facets.equipment, input.equipment);
  const groupCategory =
    {
      chest: "chest",
      back: "back",
      shoulders: "shoulders",
      biceps: "upper arms",
      triceps: "upper arms",
      forearms: "lower arms",
      core: "waist",
      quads: "upper legs",
      hamstrings: "upper legs",
      glutes: "upper legs",
      calves: "lower legs",
    }[group.id] ?? "waist";
  const category = input.category
    ? findFacet(facets.categories, input.category)
    : facets.categories.find((item) => item.id === groupCategory) ?? facets.categories[0];
  if (!category) throw new ToolError("UNKNOWN_FACET", "Нет категорий упражнений.");
  const target = input.target ? findFacet(facets.targets, input.target) : null;
  const aliasRu = input.nameRu?.trim() || getAlias(name);
  const nameRu = (input.nameRu || aliasRu || name).trim();
  const now = Date.now();
  const id = crypto.randomUUID();
  await db.insert(exercises).values({
    id,
    datasetId: null,
    ownerId: userId,
    nameEn: name,
    nameRu,
    searchText: buildSearchText(name, nameRu, aliasRu),
    primaryMuscleGroupId: group.id,
    equipmentId: equipmentValue.id,
    categoryId: category.id,
    targetId: target?.id ?? null,
    instructionsRu: JSON.stringify(input.instructions ?? []),
    mediaUrl: null,
    attribution: null,
    isCustom: true,
    isActive: true,
    createdAt: now,
    updatedAt: now,
  });
  const aliases = [...new Set([aliasRu, input.nameRu].filter((value): value is string => Boolean(value)))];
  if (aliases.length) {
    await db
      .insert(exerciseAliases)
      .values(
        aliases.map((alias) => ({
          id: crypto.randomUUID(),
          exerciseId: id,
          alias,
          normalizedAlias: normalizeText(alias),
          locale: /[а-яё]/i.test(alias) ? "ru" : "en",
          userId,
          source: "user",
        })),
      )
      .onConflictDoNothing();
  }
  const row = (await loadExerciseRows(db, [id], userId)).get(id);
  if (!row) throw new ToolError("INTERNAL", "Не удалось создать упражнение.");
  return { id, row, ref: toExerciseRef(row) };
}

export async function loadTargetsAndFacets(db: GymlogDb) {
  const facets = await loadFacets(db);
  return facets;
}

export { findFacet, exerciseSelect, visibleCondition };
