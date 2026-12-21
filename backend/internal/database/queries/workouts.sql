-- name: GetProfileByUserID :one
SELECT * FROM user_profiles WHERE user_id = $1 LIMIT 1;

-- name: InsertProfile :exec
INSERT INTO user_profiles (user_id, timezone, units, experience, mode, days_per_week, focus_groups, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);

-- name: UpdateProfile :exec
UPDATE user_profiles
SET timezone = $2, units = $3, experience = $4, mode = $5,
    days_per_week = $6, focus_groups = $7, updated_at = $8
WHERE user_id = $1;

-- name: DeleteUserProfile :exec
DELETE FROM user_profiles WHERE user_id = $1;

-- name: InsertWorkout :exec
INSERT INTO workouts (id, user_id, date, start_time, end_time, note, created_at, updated_at, source)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);

-- name: InsertWorkoutIgnoreConflict :exec
INSERT INTO workouts (id, user_id, date, start_time, end_time, note, created_at, updated_at, source)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
ON CONFLICT DO NOTHING;

-- name: GetWorkoutByID :one
SELECT * FROM workouts WHERE id = $1 LIMIT 1;

-- name: GetWorkoutForUser :one
SELECT * FROM workouts WHERE id = $1 AND user_id = $2 LIMIT 1;

-- name: GetWorkoutForUserActive :one
SELECT * FROM workouts WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL LIMIT 1;

-- name: FindWorkoutForUser :one
SELECT * FROM workouts
WHERE user_id = $1 AND deleted_at IS NULL
  AND ($2 = '' OR id = $2)
  AND ($3 = '' OR date = $3)
ORDER BY date DESC, start_time DESC, created_at DESC
LIMIT 1;

-- name: ListWorkoutsForUser :many
SELECT * FROM workouts
WHERE user_id = $1 AND deleted_at IS NULL
  AND ($2 = '' OR date >= $2)
  AND ($3 = '' OR date <= $3)
ORDER BY date DESC, start_time DESC, created_at DESC
LIMIT $4;

-- name: GetLatestWorkoutForUser :one
SELECT * FROM workouts
WHERE user_id = $1 AND deleted_at IS NULL
ORDER BY date DESC, start_time DESC, created_at DESC
LIMIT 1;

-- name: ListAllWorkoutsForUser :many
SELECT * FROM workouts WHERE user_id = $1 ORDER BY date, created_at;

-- name: UpdateWorkoutFields :exec
UPDATE workouts
SET date = $2, start_time = $3, end_time = $4, note = $5, updated_at = $6
WHERE id = $1;

-- name: UpdateWorkoutFull :exec
UPDATE workouts
SET date = $2, start_time = $3, end_time = $4, note = $5, created_at = $6,
    updated_at = $7, deleted_at = $8, source = $9
WHERE id = $1 AND user_id = $10;

-- name: UpdateWorkoutUpdatedAt :exec
UPDATE workouts SET updated_at = $2 WHERE id = $1;

-- name: UpdateWorkoutDeletedAt :exec
UPDATE workouts SET deleted_at = $2, updated_at = $3 WHERE id = $1;

-- name: SoftDeleteWorkoutForUser :execrows
UPDATE workouts SET deleted_at = $3, updated_at = $3
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: DeleteWorkoutByIDAndUser :execrows
DELETE FROM workouts WHERE id = $1 AND user_id = $2;

-- name: CountWorkouts :one
SELECT COUNT(*) FROM workouts;

-- name: CountDeletedWorkouts :one
SELECT COUNT(*) FROM workouts WHERE deleted_at IS NOT NULL;

-- name: ListEntriesByWorkoutID :many
SELECT * FROM workout_exercises WHERE workout_id = $1 ORDER BY position;

-- name: InsertWorkoutExercise :exec
INSERT INTO workout_exercises (id, workout_id, exercise_id, position, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6);

-- name: InsertWorkoutExerciseIgnoreConflict :exec
INSERT INTO workout_exercises (id, workout_id, exercise_id, position, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6)
ON CONFLICT DO NOTHING;

-- name: DeleteEntriesByWorkoutID :exec
DELETE FROM workout_exercises WHERE workout_id = $1;

-- name: ListSetsByWorkoutIDAll :many
SELECT * FROM sets WHERE workout_id = $1 ORDER BY position;

-- name: ListSetsByWorkoutIDActive :many
SELECT * FROM sets WHERE workout_id = $1 AND deleted_at IS NULL ORDER BY position;

-- name: ListSetsByWorkoutAndExerciseActive :many
SELECT * FROM sets
WHERE workout_id = $1 AND exercise_id = $2 AND deleted_at IS NULL
ORDER BY position;

-- name: ListSetsByExerciseForUser :many
SELECT s.id, s.workout_id, w.date, w.start_time, s.weight_kg, s.reps, s.position
FROM sets s
JOIN workouts w ON w.id = s.workout_id
WHERE w.user_id = $1 AND w.deleted_at IS NULL
  AND s.exercise_id = $2 AND s.deleted_at IS NULL
ORDER BY w.date DESC, s.position ASC;

-- name: GetSetByID :one
SELECT * FROM sets WHERE id = $1 LIMIT 1;

-- name: GetActiveSetForUser :one
SELECT s.* FROM sets s
JOIN workouts w ON w.id = s.workout_id
WHERE s.id = $1 AND w.user_id = $2 AND w.deleted_at IS NULL AND s.deleted_at IS NULL
LIMIT 1;

-- name: InsertSet :exec
INSERT INTO sets (id, workout_id, exercise_id, position, weight_kg, reps, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: InsertSetIgnoreConflict :exec
INSERT INTO sets (id, workout_id, exercise_id, position, weight_kg, reps, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
ON CONFLICT DO NOTHING;

-- name: UpdateSetWeightReps :exec
UPDATE sets SET weight_kg = $2, reps = $3, updated_at = $4 WHERE id = $1;

-- name: UpdateSetSync :exec
UPDATE sets SET position = $2, weight_kg = $3, reps = $4, updated_at = $5 WHERE id = $1;

-- name: UpdateSetFull :exec
UPDATE sets
SET workout_id = $2, exercise_id = $3, position = $4, weight_kg = $5, reps = $6,
    created_at = $7, updated_at = $8, deleted_at = $9
WHERE id = $1;

-- name: SoftDeleteSetByID :exec
UPDATE sets SET deleted_at = $2, updated_at = $2 WHERE id = $1;

-- name: HardDeleteSetByID :exec
DELETE FROM sets WHERE id = $1;

-- name: HardDeleteSetsByWorkoutID :exec
DELETE FROM sets WHERE workout_id = $1;

-- name: DeleteUserWorkoutSets :exec
DELETE FROM sets WHERE workout_id IN (SELECT id FROM workouts WHERE user_id = $1);

-- name: DeleteUserWorkoutEntries :exec
DELETE FROM workout_exercises WHERE workout_id IN (SELECT id FROM workouts WHERE user_id = $1);

-- name: DeleteUserWorkouts :exec
DELETE FROM workouts WHERE user_id = $1;

-- name: CountSetsByExerciseID :one
SELECT COUNT(*) FROM sets WHERE exercise_id = $1;

-- name: WeekTotals :one
SELECT COUNT(DISTINCT w.id) AS workouts, COUNT(s.id) AS sets, COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
FROM workouts w
LEFT JOIN sets s ON s.workout_id = w.id
WHERE w.user_id = $1 AND w.deleted_at IS NULL AND s.deleted_at IS NULL
  AND w.date >= $2 AND w.date <= $3;

-- name: WeekByMuscleGroup :many
SELECT mg.id, mg.label_ru, COUNT(s.id) AS sets, COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
FROM sets s
JOIN workouts w ON w.id = s.workout_id
JOIN exercises e ON e.id = s.exercise_id
JOIN muscle_groups mg ON mg.id = e.primary_muscle_group_id
WHERE w.user_id = $1 AND w.deleted_at IS NULL AND s.deleted_at IS NULL
  AND w.date >= $2 AND w.date <= $3
GROUP BY mg.id, mg.label_ru, mg.sort_order
ORDER BY mg.sort_order;

-- name: WeekByEquipment :many
SELECT eq.id, eq.label_ru, COUNT(s.id) AS sets, COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume
FROM sets s
JOIN workouts w ON w.id = s.workout_id
JOIN exercises e ON e.id = s.exercise_id
JOIN equipment eq ON eq.id = e.equipment_id
WHERE w.user_id = $1 AND w.deleted_at IS NULL AND s.deleted_at IS NULL
  AND w.date >= $2 AND w.date <= $3
GROUP BY eq.id, eq.label_ru, eq.sort_order
ORDER BY eq.sort_order;

-- name: UpdateProfileRestore :exec
UPDATE user_profiles
SET timezone = $2, units = $3, experience = $4, mode = $5,
    days_per_week = $6, focus_groups = $7, created_at = $8, updated_at = $9
WHERE user_id = $1;

-- name: InsertSetFull :exec
INSERT INTO sets (id, workout_id, exercise_id, position, weight_kg, reps, created_at, updated_at, deleted_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);
