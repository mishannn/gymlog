package workouts

import (
	"context"
	"encoding/json"
	"math"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

func (s *Service) GetOrCreateProfile(ctx context.Context, userID string) (map[string]any, error) {
	row, err := s.Store.GetProfileByUserID(ctx, userID)
	if err == nil {
		var focus []any
		if row.FocusGroups != "" {
			_ = json.Unmarshal([]byte(row.FocusGroups), &focus)
		}
		if focus == nil {
			focus = []any{}
		}
		return map[string]any{
			"userId": row.UserID, "timezone": row.Timezone, "units": row.Units,
			"experience": row.Experience, "mode": row.Mode, "daysPerWeek": row.DaysPerWeek,
			"focusGroups": focus, "createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
		}, nil
	}
	if !database.IsNotFound(err) {
		return nil, err
	}
	now := timeutil.NowMS()
	row = sqlc.UserProfile{
		UserID: userID, Timezone: "Europe/Moscow", Units: "metric", Experience: "intermediate",
		Mode: "growth", DaysPerWeek: 4, FocusGroups: "[]", CreatedAt: now, UpdatedAt: now,
	}
	if err := s.Store.InsertProfile(ctx, sqlc.InsertProfileParams{
		UserID: row.UserID, Timezone: row.Timezone, Units: row.Units,
		Experience: row.Experience, Mode: row.Mode, DaysPerWeek: row.DaysPerWeek,
		FocusGroups: row.FocusGroups, CreatedAt: row.CreatedAt, UpdatedAt: row.UpdatedAt,
	}); err != nil {
		return nil, err
	}
	return map[string]any{
		"userId": userID, "timezone": row.Timezone, "units": row.Units,
		"experience": row.Experience, "mode": row.Mode, "daysPerWeek": row.DaysPerWeek,
		"focusGroups": []any{}, "createdAt": now, "updatedAt": now,
	}, nil
}

func (s *Service) UpdateProfile(ctx context.Context, userID string, patch map[string]any) (map[string]any, error) {
	current, err := s.GetOrCreateProfile(ctx, userID)
	if err != nil {
		return nil, err
	}
	tz := jsonutil.AsString(patch["timezone"])
	if tz == "" {
		tz = current["timezone"].(string)
	}
	if tz != "" && !timeutil.ValidTimezone(tz) {
		return nil, apperr.Tool("INVALID_INPUT", "Unknown timezone: "+tz)
	}
	experience := jsonutil.AsString(patch["experience"])
	if experience == "" {
		experience = current["experience"].(string)
	}
	if experience != "beginner" && experience != "intermediate" && experience != "advanced" {
		return nil, apperr.Tool("INVALID_INPUT", "experience: beginner | intermediate | advanced")
	}
	mode := jsonutil.AsString(patch["mode"])
	if mode == "" {
		mode = current["mode"].(string)
	}
	if mode != "growth" && mode != "maintain" {
		return nil, apperr.Tool("INVALID_INPUT", "mode: growth | maintain")
	}
	var days int
	if v, ok := patch["days_per_week"]; ok && v != nil {
		f, okf := jsonutil.AsFloat(v)
		if !okf || f != math.Trunc(f) {
			return nil, apperr.Tool("INVALID_INPUT", "days_per_week: integer from 2 to 6")
		}
		days = int(f)
	} else {
		days = current["daysPerWeek"].(int)
	}
	if days < 2 || days > 6 {
		return nil, apperr.Tool("INVALID_INPUT", "days_per_week: integer from 2 to 6")
	}
	var focus []any
	if v, ok := patch["focus_groups"]; ok && v != nil {
		sl, okS := v.([]any)
		if !okS {
			return nil, apperr.Tool("INVALID_INPUT", "focus_groups: at most 3 groups")
		}
		focus = sl
	} else {
		if f, ok := current["focusGroups"].([]any); ok {
			focus = f
		} else {
			focus = []any{}
		}
	}
	if len(focus) > 3 {
		return nil, apperr.Tool("INVALID_INPUT", "focus_groups: at most 3 groups")
	}
	facets, err := s.Exercises.LoadFacets(ctx)
	if err != nil {
		return nil, err
	}
	known := map[string]bool{}
	for _, g := range facets.MuscleGroups {
		known[g.ID] = true
	}
	for _, g := range focus {
		gs := jsonutil.AsString(g)
		if !known[gs] {
			return nil, apperr.Tool("INVALID_INPUT", "Unknown group: "+gs)
		}
	}
	units := jsonutil.AsString(patch["units"])
	if units == "" {
		units = current["units"].(string)
	}
	now := timeutil.NowMS()
	focusRaw, _ := json.Marshal(focus)
	if err := s.Store.UpdateProfile(ctx, sqlc.UpdateProfileParams{
		UserID: userID, Timezone: tz, Units: units, Experience: experience,
		Mode: mode, DaysPerWeek: days, FocusGroups: string(focusRaw), UpdatedAt: now,
	}); err != nil {
		return nil, err
	}
	return s.GetOrCreateProfile(ctx, userID)
}

func (s *Service) ProfileSnapshot(ctx context.Context, userID string) (map[string]any, error) {
	row, err := s.Store.GetProfileByUserID(ctx, userID)
	if database.IsNotFound(err) {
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

// RestoreProfileSnapshot restores a profile snapshot recorded by MCP audit undo.
func (s *Service) RestoreProfileSnapshot(ctx context.Context, userID string, profile map[string]any) error {
	if len(profile) == 0 {
		return nil
	}
	if _, err := s.Store.GetProfileByUserID(ctx, userID); database.IsNotFound(err) {
		return nil
	} else if err != nil {
		return err
	}
	focusRaw, _ := json.Marshal(profile["focusGroups"])
	createdAt, _ := jsonutil.AsInt64(profile["createdAt"])
	updatedAt, _ := jsonutil.AsInt64(profile["updatedAt"])
	days, _ := jsonutil.AsInt(profile["daysPerWeek"])
	return s.Store.UpdateProfileRestore(ctx, sqlc.UpdateProfileRestoreParams{
		UserID: userID, Timezone: jsonutil.AsString(profile["timezone"]),
		Units: jsonutil.AsString(profile["units"]), Experience: jsonutil.AsString(profile["experience"]),
		Mode: jsonutil.AsString(profile["mode"]), DaysPerWeek: days,
		FocusGroups: string(focusRaw), CreatedAt: createdAt, UpdatedAt: updatedAt,
	})
}
