package main

import (
	"encoding/json"

	"github.com/google/uuid"
	"gorm.io/gorm"
)

func recordAudit(tx *gorm.DB, userID string, clientID *string, tool string, args any, resultSummary string, before, after map[string]any) error {
	if args == nil {
		args = map[string]any{}
	}
	argsJSON := marshalJSON(args)
	var beforeJSON, afterJSON *string
	if len(before) > 0 {
		s := marshalJSON(before)
		beforeJSON = &s
	}
	if len(after) > 0 {
		s := marshalJSON(after)
		afterJSON = &s
	}
	var summary *string
	if resultSummary != "" {
		s := resultSummary
		summary = &s
	}
	row := McpAudit{
		ID: uuid.NewString(), UserID: userID, ClientID: clientID, Tool: tool,
		ArgsJSON: argsJSON, ResultSummary: summary, BeforeJSON: beforeJSON,
		AfterJSON: afterJSON, CreatedAt: nowMS(),
	}
	return tx.Create(&row).Error
}

func setSnapshot(db *gorm.DB, userID, setID string) (map[string]any, error) {
	var row struct {
		ID         string  `gorm:"column:id"`
		WorkoutID  string  `gorm:"column:workout_id"`
		ExerciseID string  `gorm:"column:exercise_id"`
		Position   int     `gorm:"column:position"`
		WeightKg   float64 `gorm:"column:weight_kg"`
		Reps       int     `gorm:"column:reps"`
		CreatedAt  int64   `gorm:"column:created_at"`
		UpdatedAt  int64   `gorm:"column:updated_at"`
		DeletedAt  *int64  `gorm:"column:deleted_at"`
	}
	err := db.Table("sets AS s").
		Select("s.*").
		Joins("JOIN workouts AS w ON w.id = s.workout_id").
		Where("s.id = ? AND w.user_id = ?", setID, userID).Limit(1).Take(&row).Error
	if err == gorm.ErrRecordNotFound {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var deletedAt any
	if row.DeletedAt != nil {
		deletedAt = *row.DeletedAt
	}
	return map[string]any{
		"kind": "set",
		"set": map[string]any{
			"id": row.ID, "workoutId": row.WorkoutID, "exerciseId": row.ExerciseID,
			"position": row.Position, "weight": row.WeightKg, "reps": row.Reps,
			"createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt, "deletedAt": deletedAt,
		},
	}, nil
}

func profileSnapshot(db *gorm.DB, userID string) (map[string]any, error) {
	var row UserProfile
	err := db.Where("user_id = ?", userID).Take(&row).Error
	if err == gorm.ErrRecordNotFound {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var focus []any
	if row.FocusGroups != "" {
		_ = json.Unmarshal([]byte(row.FocusGroups), &focus)
	}
	if focus == nil {
		focus = []any{}
	}
	return map[string]any{
		"kind": "profile",
		"profile": map[string]any{
			"userId": row.UserID, "timezone": row.Timezone, "units": row.Units,
			"experience": row.Experience, "mode": row.Mode, "daysPerWeek": row.DaysPerWeek,
			"focusGroups": focus, "createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
		},
	}, nil
}

func snapshotInt64(m map[string]any, key string) *int64 {
	if v, ok := m[key]; ok && v != nil {
		if n, ok2 := asInt64(v); ok2 {
			return &n
		}
	}
	return nil
}

func snapshotString(m map[string]any, key string) *string {
	if v, ok := m[key]; ok && v != nil {
		if s, ok2 := v.(string); ok2 {
			return &s
		}
	}
	return nil
}

func restoreWorkout(tx *gorm.DB, userID string, snapshot map[string]any) error {
	workoutSnapshotMap := asMap(snapshot["workout"])
	workoutID := asString(workoutSnapshotMap["id"])
	var owner Workout
	err := tx.Where("id = ? AND user_id = ?", workoutID, userID).Take(&owner).Error
	if err == gorm.ErrRecordNotFound {
		return toolErr("WORKOUT_NOT_FOUND", "Cannot undo: workout not found.")
	}
	if err != nil {
		return err
	}
	if err := tx.Where("workout_id = ?", workoutID).Delete(&SetEntry{}).Error; err != nil {
		return err
	}
	if err := tx.Where("workout_id = ?", workoutID).Delete(&WorkoutExercise{}).Error; err != nil {
		return err
	}
	createdAt, _ := asInt64(workoutSnapshotMap["createdAt"])
	updatedAt, _ := asInt64(workoutSnapshotMap["updatedAt"])
	updates := map[string]any{
		"date":       asString(workoutSnapshotMap["date"]),
		"start_time": snapshotString(workoutSnapshotMap, "startTime"),
		"end_time":   snapshotString(workoutSnapshotMap, "endTime"),
		"note":       snapshotString(workoutSnapshotMap, "note"),
		"created_at": createdAt, "updated_at": updatedAt,
		"deleted_at": snapshotInt64(workoutSnapshotMap, "deletedAt"),
		"source":     asString(workoutSnapshotMap["source"]),
	}
	if err := tx.Model(&Workout{}).Where("id = ?", workoutID).Updates(updates).Error; err != nil {
		return err
	}
	exercises, _ := snapshot["exercises"].([]any)
	for _, exRaw := range exercises {
		ex := asMap(exRaw)
		entry := WorkoutExercise{
			ID: uuid.NewString(), WorkoutID: workoutID, ExerciseID: asString(ex["exerciseId"]),
			Position: intOf(ex["position"]), CreatedAt: createdAt, UpdatedAt: updatedAt,
		}
		if err := tx.Create(&entry).Error; err != nil {
			return err
		}
		sets, _ := ex["sets"].([]any)
		for _, setRaw := range sets {
			sm := asMap(setRaw)
			weight, _ := asFloat(sm["weight"])
			reps := intOf(sm["reps"])
			setCreated, _ := asInt64(sm["createdAt"])
			setUpdated, _ := asInt64(sm["updatedAt"])
			set := SetEntry{
				ID: asString(sm["id"]), WorkoutID: workoutID, ExerciseID: asString(ex["exerciseId"]),
				Position: intOf(sm["position"]), WeightKg: weight, Reps: reps,
				CreatedAt: setCreated, UpdatedAt: setUpdated, DeletedAt: snapshotInt64(sm, "deletedAt"),
			}
			if err := tx.Create(&set).Error; err != nil {
				return err
			}
		}
	}
	return nil
}

func intOf(v any) int {
	n, _ := asInt(v)
	return n
}

func hardDeleteWorkout(tx *gorm.DB, userID, workoutID string) error {
	var count int64
	if err := tx.Model(&Workout{}).Where("id = ? AND user_id = ?", workoutID, userID).Count(&count).Error; err != nil {
		return err
	}
	if count == 0 {
		return nil
	}
	if err := tx.Where("workout_id = ?", workoutID).Delete(&SetEntry{}).Error; err != nil {
		return err
	}
	if err := tx.Where("workout_id = ?", workoutID).Delete(&WorkoutExercise{}).Error; err != nil {
		return err
	}
	return tx.Where("id = ?", workoutID).Delete(&Workout{}).Error
}

func restoreSet(tx *gorm.DB, snapshot map[string]any) error {
	setSnapshotMap := asMap(snapshot["set"])
	id := asString(setSnapshotMap["id"])
	weight, _ := asFloat(setSnapshotMap["weight"])
	createdAt, _ := asInt64(setSnapshotMap["createdAt"])
	updatedAt, _ := asInt64(setSnapshotMap["updatedAt"])
	var existing SetEntry
	err := tx.Where("id = ?", id).Take(&existing).Error
	if err == nil {
		return tx.Model(&SetEntry{}).Where("id = ?", id).Updates(map[string]any{
			"workout_id":  asString(setSnapshotMap["workoutId"]),
			"exercise_id": asString(setSnapshotMap["exerciseId"]),
			"position":    intOf(setSnapshotMap["position"]),
			"weight_kg":   weight, "reps": intOf(setSnapshotMap["reps"]),
			"created_at": createdAt, "updated_at": updatedAt,
			"deleted_at": snapshotInt64(setSnapshotMap, "deletedAt"),
		}).Error
	}
	if err != gorm.ErrRecordNotFound {
		return err
	}
	row := SetEntry{
		ID: id, WorkoutID: asString(setSnapshotMap["workoutId"]),
		ExerciseID: asString(setSnapshotMap["exerciseId"]),
		Position:   intOf(setSnapshotMap["position"]), WeightKg: weight,
		Reps: intOf(setSnapshotMap["reps"]), CreatedAt: createdAt, UpdatedAt: updatedAt,
		DeletedAt: snapshotInt64(setSnapshotMap, "deletedAt"),
	}
	return tx.Create(&row).Error
}

func undoLastChange(tx *gorm.DB, userID string) (map[string]any, error) {
	var row McpAudit
	q := tx.Where("user_id = ? AND tool <> ? AND (result_summary IS NULL OR result_summary <> ?)",
		userID, "undo_last_change", "undone").Order("created_at DESC").Limit(1)
	err := q.Take(&row).Error
	if err == gorm.ErrRecordNotFound {
		return nil, toolErr("NOT_FOUND", "There are no MCP changes to undo.")
	}
	if err != nil {
		return nil, err
	}
	var before, after map[string]any
	if row.BeforeJSON != nil && *row.BeforeJSON != "" {
		_ = json.Unmarshal([]byte(*row.BeforeJSON), &before)
	}
	if row.AfterJSON != nil && *row.AfterJSON != "" {
		_ = json.Unmarshal([]byte(*row.AfterJSON), &after)
	}
	var target map[string]any
	if len(after) > 0 {
		target = after
	} else {
		target = before
	}
	if len(target) == 0 {
		return nil, toolErr("NOT_FOUND", "The last change has no snapshot to undo.")
	}
	kind := asString(target["kind"])
	switch kind {
	case "workout":
		if len(before) == 0 {
			targetWorkout := asMap(asMap(target["workout"])["workout"])
			if err := hardDeleteWorkout(tx, userID, asString(targetWorkout["id"])); err != nil {
				return nil, err
			}
		} else if asString(before["kind"]) == "workout" {
			if err := restoreWorkout(tx, userID, asMap(before["workout"])); err != nil {
				return nil, err
			}
		}
	case "set":
		if len(before) == 0 {
			setID := asString(asMap(target["set"])["id"])
			if err := tx.Where("id = ?", setID).Delete(&SetEntry{}).Error; err != nil {
				return nil, err
			}
		} else if asString(before["kind"]) == "set" {
			if err := restoreSet(tx, asMap(before["set"])); err != nil {
				return nil, err
			}
		}
	case "exercise":
		exerciseID := asString(target["exerciseId"])
		var count int64
		if err := tx.Model(&SetEntry{}).Where("exercise_id = ?", exerciseID).Count(&count).Error; err != nil {
			return nil, err
		}
		if count > 0 {
			if err := tx.Model(&Exercise{}).Where("id = ? AND owner_id = ?", exerciseID, userID).Updates(map[string]any{
				"is_active": false, "updated_at": nowMS(),
			}).Error; err != nil {
				return nil, err
			}
		} else {
			if err := tx.Where("exercise_id = ?", exerciseID).Delete(&ExerciseAlias{}).Error; err != nil {
				return nil, err
			}
			if err := tx.Where("exercise_id = ?", exerciseID).Delete(&ExerciseSecondaryMuscleGroup{}).Error; err != nil {
				return nil, err
			}
			if err := tx.Where("id = ? AND owner_id = ?", exerciseID, userID).Delete(&Exercise{}).Error; err != nil {
				return nil, err
			}
		}
	case "profile":
		if len(before) > 0 && asString(before["kind"]) == "profile" {
			profile := asMap(before["profile"])
			var userProfile UserProfile
			err := tx.Where("user_id = ?", userID).Take(&userProfile).Error
			if err == nil {
				focusRaw, _ := json.Marshal(profile["focusGroups"])
				createdAt, _ := asInt64(profile["createdAt"])
				updatedAt, _ := asInt64(profile["updatedAt"])
				days := intOf(profile["daysPerWeek"])
				if err := tx.Model(&UserProfile{}).Where("user_id = ?", userID).Updates(map[string]any{
					"timezone": asString(profile["timezone"]), "units": asString(profile["units"]),
					"experience": asString(profile["experience"]), "mode": asString(profile["mode"]),
					"days_per_week": days, "focus_groups": string(focusRaw),
					"created_at": createdAt, "updated_at": updatedAt,
				}).Error; err != nil {
					return nil, err
				}
			}
		}
	}
	if err := tx.Model(&McpAudit{}).Where("id = ?", row.ID).Update("result_summary", "undone").Error; err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true, "undone_tool": row.Tool, "undone_at": row.CreatedAt, "kind": kind,
	}, nil
}
