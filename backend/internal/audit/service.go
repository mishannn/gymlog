package audit

import (
	"context"
	"encoding/json"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/exercises"
	"gymlog/internal/jsonutil"
	"gymlog/internal/nutrition"
	"gymlog/internal/workouts"
)

type Service struct {
	Store     *database.Store
	Workouts  *workouts.Service
	Exercises *exercises.Service
	Nutrition *nutrition.Service
}

func New(store *database.Store) *Service {
	return &Service{
		Store: store, Workouts: workouts.New(store), Exercises: exercises.New(store),
		Nutrition: nutrition.New(store),
	}
}

func (s *Service) UndoLastChange(ctx context.Context, userID string) (map[string]any, error) {
	row, err := s.Store.GetLastMcpAuditForUndo(ctx, sqlc.GetLastMcpAuditForUndoParams{
		UserID: userID, Tool: "undo_last_change", ResultSummary: jsonutil.StrPtr("undone"),
	})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("NOT_FOUND", "There are no MCP changes to undo.")
	}
	if err != nil {
		return nil, err
	}
	var before, after map[string]any
	if row.BeforeJson != nil && *row.BeforeJson != "" {
		_ = json.Unmarshal([]byte(*row.BeforeJson), &before)
	}
	if row.AfterJson != nil && *row.AfterJson != "" {
		_ = json.Unmarshal([]byte(*row.AfterJson), &after)
	}
	var target map[string]any
	if len(after) > 0 {
		target = after
	} else {
		target = before
	}
	if len(target) == 0 {
		return nil, apperr.Tool("NOT_FOUND", "The last change has no snapshot to undo.")
	}
	kind := jsonutil.AsString(target["kind"])
	switch kind {
	case "workout":
		if len(before) == 0 {
			targetWorkout := jsonutil.AsMap(jsonutil.AsMap(target["workout"])["workout"])
			if err := s.Workouts.HardDeleteWorkout(ctx, userID, jsonutil.AsString(targetWorkout["id"])); err != nil {
				return nil, err
			}
		} else if jsonutil.AsString(before["kind"]) == "workout" {
			if err := s.Workouts.RestoreWorkout(ctx, userID, jsonutil.AsMap(before["workout"])); err != nil {
				return nil, err
			}
		}
	case "set":
		if len(before) == 0 {
			setID := jsonutil.AsString(jsonutil.AsMap(target["set"])["id"])
			if err := s.Workouts.HardDeleteSet(ctx, setID); err != nil {
				return nil, err
			}
		} else if jsonutil.AsString(before["kind"]) == "set" {
			if err := s.Workouts.RestoreSet(ctx, jsonutil.AsMap(before["set"])); err != nil {
				return nil, err
			}
		}
	case "exercise":
		exerciseID := jsonutil.AsString(target["exerciseId"])
		if err := s.Exercises.UndoCustomExercise(ctx, userID, exerciseID); err != nil {
			return nil, err
		}
	case "profile":
		if len(before) > 0 && jsonutil.AsString(before["kind"]) == "profile" {
			if err := s.Workouts.RestoreProfileSnapshot(ctx, userID, jsonutil.AsMap(before["profile"])); err != nil {
				return nil, err
			}
		}
	case "food_item":
		itemID := jsonutil.AsString(jsonutil.AsMap(target["foodItem"])["id"])
		if len(before) == 0 {
			if err := s.Nutrition.UndoCreateFoodItem(ctx, userID, itemID); err != nil {
				return nil, err
			}
		} else if jsonutil.AsString(before["kind"]) == "food_item" {
			if err := s.Nutrition.RestoreFoodItemSnapshot(ctx, userID, before); err != nil {
				return nil, err
			}
		}
	case "meal":
		meal := jsonutil.AsMap(target["meal"])
		mealID := jsonutil.AsString(meal["id"])
		if len(before) == 0 {
			if err := s.Nutrition.HardDeleteMeal(ctx, userID, mealID); err != nil {
				return nil, err
			}
		} else if jsonutil.AsString(before["kind"]) == "meal" {
			if err := s.Nutrition.RestoreMealSnapshot(ctx, userID, before); err != nil {
				return nil, err
			}
		}
	}
	if err := s.Store.MarkMcpAuditUndone(ctx, sqlc.MarkMcpAuditUndoneParams{
		ID: row.ID, ResultSummary: jsonutil.StrPtr("undone"),
	}); err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true, "undone_tool": row.Tool, "undone_at": row.CreatedAt, "kind": kind,
	}, nil
}

func auditRowToMap(row sqlc.ListAdminAuditsRow) map[string]any {
	var actorEmail any
	if row.ActorEmail != nil {
		actorEmail = *row.ActorEmail
	}
	var targetID any
	if row.TargetID != nil {
		targetID = *row.TargetID
	}
	var detail any
	if d := Detail(row.DetailJson); d != nil {
		detail = *d
	}
	return map[string]any{
		"id": row.ID, "actor_email": actorEmail, "action": row.Action,
		"target_type": row.TargetType, "target_id": targetID,
		"created_at": row.CreatedAt, "detail": detail,
	}
}

func (s *Service) AdminAuditRows(ctx context.Context, limit int) ([]map[string]any, error) {
	rows, err := s.Store.ListAdminAudits(ctx, int32(limit))
	if err != nil {
		return nil, err
	}
	out := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		var r sqlc.ListAdminAuditsRow = row
		out = append(out, auditRowToMap(r))
	}
	return out, nil
}

func (s *Service) AdminAuditRowsForTarget(ctx context.Context, targetType, targetID string, limit int) ([]map[string]any, error) {
	rows, err := s.Store.ListAdminAuditsForTarget(ctx, sqlc.ListAdminAuditsForTargetParams{
		TargetType: targetType, TargetID: &targetID, Limit: int32(limit),
	})
	if err != nil {
		return nil, err
	}
	out := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		var actorEmail any
		if row.ActorEmail != nil {
			actorEmail = *row.ActorEmail
		}
		var tid any
		if row.TargetID != nil {
			tid = *row.TargetID
		}
		var detail any
		if d := Detail(row.DetailJson); d != nil {
			detail = *d
		}
		out = append(out, map[string]any{
			"id": row.ID, "actor_email": actorEmail, "action": row.Action,
			"target_type": row.TargetType, "target_id": tid,
			"created_at": row.CreatedAt, "detail": detail,
		})
	}
	return out, nil
}
