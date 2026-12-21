-- name: ListMuscleGroups :many
SELECT * FROM muscle_groups ORDER BY sort_order;

-- name: ListEquipment :many
SELECT * FROM equipment ORDER BY sort_order;

-- name: ListExerciseCategories :many
SELECT * FROM exercise_categories ORDER BY sort_order;

-- name: ListExerciseTargets :many
SELECT * FROM exercise_targets ORDER BY id;

-- name: UpsertMuscleGroup :exec
INSERT INTO muscle_groups (id, label_ru, label_en, hint_ru, sort_order, growth_base, size_weight)
VALUES ($1, $2, $3, $4, $5, $6, $7)
ON CONFLICT (id) DO UPDATE SET
  label_ru = excluded.label_ru, label_en = excluded.label_en, hint_ru = excluded.hint_ru,
  sort_order = excluded.sort_order, growth_base = excluded.growth_base, size_weight = excluded.size_weight;

-- name: UpsertEquipment :exec
INSERT INTO equipment (id, label_ru, label_en, kind, sort_order)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (id) DO UPDATE SET
  label_ru = excluded.label_ru, label_en = excluded.label_en, kind = excluded.kind, sort_order = excluded.sort_order;

-- name: UpsertExerciseCategory :exec
INSERT INTO exercise_categories (id, label_ru, label_en, sort_order)
VALUES ($1, $2, $3, $4)
ON CONFLICT (id) DO UPDATE SET
  label_ru = excluded.label_ru, label_en = excluded.label_en, sort_order = excluded.sort_order;

-- name: UpsertExerciseTarget :exec
INSERT INTO exercise_targets (id, label_ru, label_en)
VALUES ($1, $2, $3)
ON CONFLICT (id) DO UPDATE SET label_ru = excluded.label_ru, label_en = excluded.label_en;

-- name: CountExercisesByMuscleGroup :many
SELECT primary_muscle_group_id, COUNT(*) AS cnt
FROM exercises
WHERE is_active = TRUE AND (owner_id IS NULL OR owner_id = $1)
GROUP BY primary_muscle_group_id;

-- name: CountExercisesByEquipment :many
SELECT equipment_id, COUNT(*) AS cnt
FROM exercises
WHERE is_active = TRUE AND (owner_id IS NULL OR owner_id = $1)
GROUP BY equipment_id;

-- name: CountExercisesByCategory :many
SELECT category_id, COUNT(*) AS cnt
FROM exercises
WHERE is_active = TRUE AND (owner_id IS NULL OR owner_id = $1)
GROUP BY category_id;

-- name: CountExercisesByTarget :many
SELECT target_id, COUNT(*) AS cnt
FROM exercises
WHERE is_active = TRUE AND (owner_id IS NULL OR owner_id = $1) AND target_id IS NOT NULL
GROUP BY target_id;

-- name: GetExerciseByID :one
SELECT * FROM exercises WHERE id = $1 LIMIT 1;

-- name: GetExerciseRowByID :one
SELECT e.id, e.dataset_id, e.owner_id, e.name_en, e.name_ru, e.search_text,
  e.primary_muscle_group_id, e.equipment_id, e.category_id, e.target_id,
  e.instructions_ru, e.media_url, e.attribution, e.is_custom, e.is_active,
  e.created_at, e.updated_at,
  mg.label_ru AS primary_group_label, eq.label_ru AS equipment_label,
  eq.kind AS equipment_kind, ec.label_ru AS category_label,
  et.label_ru AS target_label
FROM exercises e
JOIN muscle_groups mg ON mg.id = e.primary_muscle_group_id
JOIN equipment eq ON eq.id = e.equipment_id
JOIN exercise_categories ec ON ec.id = e.category_id
LEFT JOIN exercise_targets et ON et.id = e.target_id
WHERE e.id = $1 AND e.is_active = TRUE AND (e.owner_id IS NULL OR e.owner_id = $2)
LIMIT 1;

-- name: ResolveExerciseCandidates :many
SELECT e.id, e.dataset_id, e.owner_id, e.name_en, e.name_ru, e.search_text,
  e.primary_muscle_group_id, e.equipment_id, e.category_id, e.target_id,
  e.instructions_ru, e.media_url, e.attribution, e.is_custom, e.is_active,
  e.created_at, e.updated_at,
  mg.label_ru AS primary_group_label, eq.label_ru AS equipment_label,
  eq.kind AS equipment_kind, ec.label_ru AS category_label,
  et.label_ru AS target_label
FROM exercises e
JOIN muscle_groups mg ON mg.id = e.primary_muscle_group_id
JOIN equipment eq ON eq.id = e.equipment_id
JOIN exercise_categories ec ON ec.id = e.category_id
LEFT JOIN exercise_targets et ON et.id = e.target_id
WHERE e.is_active = TRUE AND (e.owner_id IS NULL OR e.owner_id = $1)
  AND (e.search_text LIKE $2 OR e.id IN (
    SELECT exercise_id FROM exercise_aliases
    WHERE normalized_alias = $3 AND (user_id IS NULL OR user_id = $4)
  ))
LIMIT 300;

-- name: ListVisibleExerciseIDs :many
SELECT id FROM exercises
WHERE is_active = TRUE AND (owner_id IS NULL OR owner_id = $1);

-- name: ListAliasesForExercise :many
SELECT alias, locale FROM exercise_aliases
WHERE exercise_id = $1 AND (user_id IS NULL OR user_id = $2)
ORDER BY alias;

-- name: ListVisibleAliases :many
SELECT exercise_id, normalized_alias FROM exercise_aliases
WHERE (user_id IS NULL OR user_id = $1);

-- name: InsertExerciseAlias :exec
INSERT INTO exercise_aliases (id, exercise_id, alias, normalized_alias, locale, user_id, source)
VALUES ($1, $2, $3, $4, $5, $6, $7);

-- name: InsertExerciseAliasIgnoreConflict :exec
INSERT INTO exercise_aliases (id, exercise_id, alias, normalized_alias, locale, user_id, source)
VALUES ($1, $2, $3, $4, $5, $6, $7)
ON CONFLICT DO NOTHING;

-- name: DeleteAliasesByExerciseID :exec
DELETE FROM exercise_aliases WHERE exercise_id = $1;

-- name: DeleteDatasetAliasesByExerciseID :exec
DELETE FROM exercise_aliases WHERE exercise_id = $1 AND source = 'dataset';

-- name: DeleteUserExerciseAliases :exec
DELETE FROM exercise_aliases
WHERE user_id = $1 OR exercise_id IN (SELECT id FROM exercises WHERE owner_id = $1);

-- name: InsertSecondaryGroupIgnoreConflict :exec
INSERT INTO exercise_secondary_muscle_groups (exercise_id, muscle_group_id, position)
VALUES ($1, $2, $3)
ON CONFLICT DO NOTHING;

-- name: DeleteSecondaryGroupsByExerciseID :exec
DELETE FROM exercise_secondary_muscle_groups WHERE exercise_id = $1;

-- name: DeleteUserExerciseSecondaryGroups :exec
DELETE FROM exercise_secondary_muscle_groups
WHERE exercise_id IN (SELECT id FROM exercises WHERE owner_id = $1);

-- name: InsertExercise :exec
INSERT INTO exercises (id, dataset_id, owner_id, name_en, name_ru, search_text,
  primary_muscle_group_id, equipment_id, category_id, target_id, instructions_ru,
  media_url, attribution, is_custom, is_active, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17);

-- name: InsertExerciseIgnoreConflict :exec
INSERT INTO exercises (id, dataset_id, owner_id, name_en, name_ru, search_text,
  primary_muscle_group_id, equipment_id, category_id, target_id, instructions_ru,
  media_url, attribution, is_custom, is_active, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)
ON CONFLICT DO NOTHING;

-- name: UpdateCustomExercise :exec
UPDATE exercises
SET name_en = $2, name_ru = $3, search_text = $4, primary_muscle_group_id = $5,
    equipment_id = $6, category_id = $7, target_id = $8, instructions_ru = $9,
    media_url = $10, attribution = $11, is_active = $12, updated_at = $13
WHERE id = $1;

-- name: UpdateSeededExercise :exec
UPDATE exercises
SET dataset_id = $2, owner_id = $3, name_en = $4, name_ru = $5, search_text = $6,
    primary_muscle_group_id = $7, equipment_id = $8, category_id = $9, target_id = $10,
    instructions_ru = $11, media_url = $12, attribution = $13, is_custom = $14,
    is_active = $15, updated_at = $16
WHERE id = $1;

-- name: DeactivateOwnedExercise :exec
UPDATE exercises SET is_active = FALSE, updated_at = $3
WHERE id = $1 AND owner_id = $2 AND is_active = TRUE;

-- name: DeleteOwnedExercise :exec
DELETE FROM exercises WHERE id = $1 AND owner_id = $2;

-- name: DeleteUserExercises :exec
DELETE FROM exercises WHERE owner_id = $1;

-- name: ListCustomExercisesByOwner :many
SELECT * FROM exercises WHERE owner_id = $1 AND is_custom = TRUE ORDER BY created_at;

-- name: ListExerciseCardSets :many
SELECT s.weight_kg, s.reps, w.date
FROM sets s
JOIN workouts w ON w.id = s.workout_id
WHERE w.user_id = $1 AND s.exercise_id = $2
  AND w.deleted_at IS NULL AND s.deleted_at IS NULL;

-- name: UsageCountsForUser :many
SELECT s.exercise_id, COUNT(*) AS cnt
FROM sets s
JOIN workouts w ON w.id = s.workout_id
WHERE w.user_id = $1 AND s.deleted_at IS NULL
GROUP BY s.exercise_id;
