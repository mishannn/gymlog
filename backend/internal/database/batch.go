package database

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"

	"gymlog/internal/database/sqlc"
)

// sqlc generates static queries, which is ideal for 95% of the code. The few
// bulk lookups below need a variable number of IN placeholders. Both SQLite
// and PostgreSQL understand numbered $N placeholders, so one implementation
// works for both dialects.

const batchChunkSize = 200

func placeholders(start, n int) string {
	parts := make([]string, n)
	for i := 0; i < n; i++ {
		parts[i] = fmt.Sprintf("$%d", start+i)
	}
	return strings.Join(parts, ",")
}

func stringArgs(ids []string) []any {
	args := make([]any, len(ids))
	for i, id := range ids {
		args[i] = id
	}
	return args
}

func chunks(ids []string, size int) [][]string {
	var out [][]string
	for i := 0; i < len(ids); i += size {
		end := i + size
		if end > len(ids) {
			end = len(ids)
		}
		out = append(out, ids[i:end])
	}
	return out
}

// WorkoutsByIDs returns all workouts (including soft-deleted ones) by id.
func (s *Store) WorkoutsByIDs(ctx context.Context, ids []string) ([]sqlc.Workout, error) {
	var out []sqlc.Workout
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, user_id, date, start_time, end_time, note, created_at, updated_at, deleted_at, source
			FROM workouts WHERE id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var w sqlc.Workout
			if err := rows.Scan(&w.ID, &w.UserID, &w.Date, &w.StartTime, &w.EndTime, &w.Note,
				&w.CreatedAt, &w.UpdatedAt, &w.DeletedAt, &w.Source); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, w)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// WorkoutEntriesByWorkoutIDs returns workout exercises ordered by position.
func (s *Store) WorkoutEntriesByWorkoutIDs(ctx context.Context, ids []string) ([]sqlc.WorkoutExercise, error) {
	var out []sqlc.WorkoutExercise
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, workout_id, exercise_id, position, created_at, updated_at
			FROM workout_exercises WHERE workout_id IN (` + placeholders(1, len(part)) + `) ORDER BY position`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var e sqlc.WorkoutExercise
			if err := rows.Scan(&e.ID, &e.WorkoutID, &e.ExerciseID, &e.Position, &e.CreatedAt, &e.UpdatedAt); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, e)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// SetsByWorkoutIDs returns sets for the given workouts ordered by position.
func (s *Store) SetsByWorkoutIDs(ctx context.Context, ids []string, includeDeleted bool) ([]sqlc.Set, error) {
	var out []sqlc.Set
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, workout_id, exercise_id, position, weight_kg, reps, created_at, updated_at, deleted_at
			FROM sets WHERE workout_id IN (` + placeholders(1, len(part)) + `)`
		if !includeDeleted {
			query += ` AND deleted_at IS NULL`
		}
		query += ` ORDER BY position`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var set sqlc.Set
			if err := rows.Scan(&set.ID, &set.WorkoutID, &set.ExerciseID, &set.Position,
				&set.WeightKg, &set.Reps, &set.CreatedAt, &set.UpdatedAt, &set.DeletedAt); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, set)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// SetWithOwner couples a set row with the owner of its workout.
type SetWithOwner struct {
	Set    sqlc.Set
	UserID string
}

// SetsWithOwnersByIDs loads sets joined with their workout owner.
func (s *Store) SetsWithOwnersByIDs(ctx context.Context, ids []string) ([]SetWithOwner, error) {
	var out []SetWithOwner
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT s.id, s.workout_id, s.exercise_id, s.position, s.weight_kg, s.reps,
			s.created_at, s.updated_at, s.deleted_at, w.user_id
			FROM sets s JOIN workouts w ON w.id = s.workout_id
			WHERE s.id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var item SetWithOwner
			if err := rows.Scan(&item.Set.ID, &item.Set.WorkoutID, &item.Set.ExerciseID, &item.Set.Position,
				&item.Set.WeightKg, &item.Set.Reps, &item.Set.CreatedAt, &item.Set.UpdatedAt,
				&item.Set.DeletedAt, &item.UserID); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, item)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// ExerciseIDsByIDs returns the subset of ids that exist in exercises.
func (s *Store) ExerciseIDsByIDs(ctx context.Context, ids []string) ([]string, error) {
	var out []string
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id FROM exercises WHERE id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, id)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// ExerciseEntryIDsByIDs returns the subset of workout exercise ids that exist.
func (s *Store) ExerciseEntryIDsByIDs(ctx context.Context, ids []string) ([]string, error) {
	var out []string
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id FROM workout_exercises WHERE id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, id)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// ExercisesByIDs loads raw exercise rows (including inactive/foreign ones).
func (s *Store) ExercisesByIDs(ctx context.Context, ids []string) ([]sqlc.Exercise, error) {
	var out []sqlc.Exercise
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, dataset_id, owner_id, name_en, name_ru, search_text,
			primary_muscle_group_id, equipment_id, category_id, target_id, instructions_ru,
			media_url, attribution, is_custom, is_active, created_at, updated_at
			FROM exercises WHERE id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var e sqlc.Exercise
			if err := rows.Scan(&e.ID, &e.DatasetID, &e.OwnerID, &e.NameEn, &e.NameRu, &e.SearchText,
				&e.PrimaryMuscleGroupID, &e.EquipmentID, &e.CategoryID, &e.TargetID,
				&e.InstructionsRu, &e.MediaUrl, &e.Attribution, &e.IsCustom, &e.IsActive,
				&e.CreatedAt, &e.UpdatedAt); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, e)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// SoftDeleteWorkoutsByIDs marks active workouts of userID as deleted.
func (s *Store) SoftDeleteWorkoutsByIDs(ctx context.Context, userID string, ids []string, now int64) error {
	for _, part := range chunks(ids, batchChunkSize) {
		n := len(part)
		query := `UPDATE workouts SET deleted_at = $1, updated_at = $1
			WHERE user_id = $2 AND deleted_at IS NULL AND id IN (` + placeholders(3, n) + `)`
		args := append([]any{now, userID}, stringArgs(part)...)
		if _, err := s.ExecContext(ctx, query, args...); err != nil {
			return err
		}
	}
	return nil
}

// SoftDeleteSetsByIDs marks active sets as deleted.
func (s *Store) SoftDeleteSetsByIDs(ctx context.Context, ids []string, now int64) error {
	for _, part := range chunks(ids, batchChunkSize) {
		query := `UPDATE sets SET deleted_at = $1, updated_at = $1
			WHERE deleted_at IS NULL AND id IN (` + placeholders(2, len(part)) + `)`
		args := append([]any{now}, stringArgs(part)...)
		if _, err := s.ExecContext(ctx, query, args...); err != nil {
			return err
		}
	}
	return nil
}

// SecondaryGroupRow is a secondary muscle group joined with its label.
type SecondaryGroupRow struct {
	ExerciseID string
	ID         string
	LabelRu    string
	Position   int
}

// SecondaryGroupsByExerciseIDs loads secondary muscle groups for exercises.
func (s *Store) SecondaryGroupsByExerciseIDs(ctx context.Context, ids []string) ([]SecondaryGroupRow, error) {
	var out []SecondaryGroupRow
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT smg.exercise_id, mg.id, mg.label_ru, smg.position
			FROM exercise_secondary_muscle_groups smg
			JOIN muscle_groups mg ON mg.id = smg.muscle_group_id
			WHERE smg.exercise_id IN (` + placeholders(1, len(part)) + `) ORDER BY smg.position`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var r SecondaryGroupRow
			if err := rows.Scan(&r.ExerciseID, &r.ID, &r.LabelRu, &r.Position); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, r)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// FoodItemsByIDs returns all food items (including deleted tombstones) by id.
func (s *Store) FoodItemsByIDs(ctx context.Context, ids []string) ([]sqlc.FoodItem, error) {
	var out []sqlc.FoodItem
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, owner_id, name, normalized_name, default_unit, calories, protein, fat, carbs, is_active, created_at, updated_at
			FROM food_items WHERE id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var item sqlc.FoodItem
			if err := rows.Scan(&item.ID, &item.OwnerID, &item.Name, &item.NormalizedName,
				&item.DefaultUnit, &item.Calories, &item.Protein, &item.Fat, &item.Carbs,
				&item.IsActive, &item.CreatedAt, &item.UpdatedAt); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, item)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// MealsByIDs returns all meals (including soft-deleted) by id.
func (s *Store) MealsByIDs(ctx context.Context, ids []string) ([]sqlc.Meal, error) {
	var out []sqlc.Meal
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, user_id, date, time, meal_type, note, created_at, updated_at, deleted_at, source
			FROM meals WHERE id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var m sqlc.Meal
			if err := rows.Scan(&m.ID, &m.UserID, &m.Date, &m.Time, &m.MealType, &m.Note,
				&m.CreatedAt, &m.UpdatedAt, &m.DeletedAt, &m.Source); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, m)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// MealItemsByMealIDs returns meal items for the given meals ordered by position.
func (s *Store) MealItemsByMealIDs(ctx context.Context, ids []string, includeDeleted bool) ([]sqlc.MealItem, error) {
	var out []sqlc.MealItem
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT id, meal_id, food_item_id, position, amount, unit, created_at, updated_at, deleted_at
			FROM meal_items WHERE meal_id IN (` + placeholders(1, len(part)) + `)`
		if !includeDeleted {
			query += ` AND deleted_at IS NULL`
		}
		query += ` ORDER BY position, created_at`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var item sqlc.MealItem
			if err := rows.Scan(&item.ID, &item.MealID, &item.FoodItemID, &item.Position,
				&item.Amount, &item.Unit, &item.CreatedAt, &item.UpdatedAt, &item.DeletedAt); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, item)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// MealItemWithOwner couples a meal item with the owner of its meal.
type MealItemWithOwner struct {
	Item   sqlc.MealItem
	UserID string
}

// MealItemsWithOwnersByIDs loads meal items joined with meal owners.
func (s *Store) MealItemsWithOwnersByIDs(ctx context.Context, ids []string) ([]MealItemWithOwner, error) {
	var out []MealItemWithOwner
	for _, part := range chunks(ids, batchChunkSize) {
		query := `SELECT mi.id, mi.meal_id, mi.food_item_id, mi.position, mi.amount, mi.unit,
			mi.created_at, mi.updated_at, mi.deleted_at, m.user_id
			FROM meal_items mi JOIN meals m ON m.id = mi.meal_id
			WHERE mi.id IN (` + placeholders(1, len(part)) + `)`
		rows, err := s.QueryContext(ctx, query, stringArgs(part)...)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var item MealItemWithOwner
			if err := rows.Scan(&item.Item.ID, &item.Item.MealID, &item.Item.FoodItemID,
				&item.Item.Position, &item.Item.Amount, &item.Item.Unit, &item.Item.CreatedAt,
				&item.Item.UpdatedAt, &item.Item.DeletedAt, &item.UserID); err != nil {
				rows.Close()
				return nil, err
			}
			out = append(out, item)
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// IsNotFound reports whether err is sql.ErrNoRows.
func IsNotFound(err error) bool { return errors.Is(err, sql.ErrNoRows) }
