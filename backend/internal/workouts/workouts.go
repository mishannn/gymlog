package workouts

import (
	"context"
	"math"
	"sort"

	"github.com/google/uuid"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

func (s *Service) assembleBundles(ctx context.Context, userID string, workouts []sqlc.Workout, includeDeleted bool) ([]map[string]any, error) {
	if len(workouts) == 0 {
		return []map[string]any{}, nil
	}
	ids := make([]string, 0, len(workouts))
	for _, w := range workouts {
		ids = append(ids, w.ID)
	}
	entries, err := s.Store.WorkoutEntriesByWorkoutIDs(ctx, ids)
	if err != nil {
		return nil, err
	}
	sets, err := s.Store.SetsByWorkoutIDs(ctx, ids, includeDeleted)
	if err != nil {
		return nil, err
	}
	var exerciseIDs []string
	for _, e := range entries {
		exerciseIDs = append(exerciseIDs, e.ExerciseID)
	}
	for _, set := range sets {
		exerciseIDs = append(exerciseIDs, set.ExerciseID)
	}
	exerciseIDs = exercisesUnique(exerciseIDs)
	refs, err := s.Exercises.LoadExerciseRefs(ctx, exerciseIDs, userID)
	if err != nil {
		return nil, err
	}
	entriesByWorkout := map[string][]sqlc.WorkoutExercise{}
	for _, e := range entries {
		entriesByWorkout[e.WorkoutID] = append(entriesByWorkout[e.WorkoutID], e)
	}
	setsByWorkout := map[string][]sqlc.Set{}
	for _, set := range sets {
		setsByWorkout[set.WorkoutID] = append(setsByWorkout[set.WorkoutID], set)
	}
	bundles := make([]map[string]any, 0, len(workouts))
	for _, workout := range workouts {
		wEntries := entriesByWorkout[workout.ID]
		bundleExercises := make([]map[string]any, 0, len(wEntries))
		for _, entry := range wEntries {
			ref := refs[entry.ExerciseID]
			if ref == nil {
				ref = map[string]any{
					"id": entry.ExerciseID, "name_ru": entry.ExerciseID, "name_en": entry.ExerciseID,
					"primary_muscle_group":    map[string]any{"id": "unknown", "label_ru": "Неизвестно"},
					"secondary_muscle_groups": []map[string]any{},
					"equipment":               map[string]any{"id": "unknown", "label_ru": "Неизвестно", "kind": "other"},
					"category":                map[string]any{"id": "unknown", "label_ru": "Неизвестно"},
					"target":                  nil,
				}
			}
			var exerciseSets []sqlc.Set
			for _, set := range setsByWorkout[workout.ID] {
				if set.ExerciseID == entry.ExerciseID {
					exerciseSets = append(exerciseSets, set)
				}
			}
			volume := 0.0
			setItems := make([]map[string]any, 0, len(exerciseSets))
			for _, item := range exerciseSets {
				volume += item.WeightKg * float64(item.Reps)
				var deletedAt any
				if item.DeletedAt != nil {
					deletedAt = *item.DeletedAt
				}
				setItems = append(setItems, map[string]any{
					"id": item.ID, "position": item.Position, "weight": item.WeightKg,
					"reps": item.Reps, "createdAt": item.CreatedAt, "updatedAt": item.UpdatedAt,
					"deletedAt": deletedAt,
				})
			}
			bundleExercises = append(bundleExercises, map[string]any{
				"id": entry.ID, "exerciseId": entry.ExerciseID, "position": entry.Position,
				"exercise": ref, "volume": volume, "sets": setItems,
			})
		}
		var deletedAt any
		if workout.DeletedAt != nil {
			deletedAt = *workout.DeletedAt
		}
		bundles = append(bundles, map[string]any{
			"workout": map[string]any{
				"id": workout.ID, "date": workout.Date, "startTime": workout.StartTime,
				"endTime": workout.EndTime, "note": workout.Note, "createdAt": workout.CreatedAt,
				"updatedAt": workout.UpdatedAt, "deletedAt": deletedAt, "source": workout.Source,
			},
			"exercises": bundleExercises,
		})
	}
	return bundles, nil
}

func exercisesUnique(items []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(items))
	for _, item := range items {
		if !seen[item] {
			seen[item] = true
			out = append(out, item)
		}
	}
	return out
}

func (s *Service) GetWorkout(ctx context.Context, userID string, query map[string]any) (map[string]any, error) {
	id := jsonutil.AsString(query["id"])
	date := jsonutil.AsString(query["date"])
	if date != "" && !timeutil.IsDateKey(date) {
		return nil, apperr.Tool("INVALID_INPUT", "date: YYYY-MM-DD")
	}
	row, err := s.Store.FindWorkoutForUser(ctx, sqlc.FindWorkoutForUserParams{
		UserID: userID, Column2: id, Column3: date,
	})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("WORKOUT_NOT_FOUND", "Workout not found",
			apperr.WithHint("Check the date or id; list_workouts has the list."))
	}
	if err != nil {
		return nil, err
	}
	bundles, err := s.assembleBundles(ctx, userID, []sqlc.Workout{row}, false)
	if err != nil {
		return nil, err
	}
	return bundles[0], nil
}

func (s *Service) ListWorkouts(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	limit := 20
	if v, ok := input["limit"]; ok && jsonutil.Truthy(v) {
		if n, ok2 := jsonutil.AsInt(v); ok2 {
			limit = n
		}
	}
	if limit < 1 {
		limit = 1
	}
	if limit > 100 {
		limit = 100
	}
	fromVal := jsonutil.AsString(input["from"])
	if fromVal == "" {
		fromVal = jsonutil.AsString(input["from_date"])
	}
	if fromVal != "" && !timeutil.IsDateKey(fromVal) {
		return nil, apperr.Tool("INVALID_INPUT", "from: YYYY-MM-DD")
	}
	toVal := jsonutil.AsString(input["to"])
	if toVal == "" {
		toVal = jsonutil.AsString(input["to_date"])
	}
	if toVal != "" && !timeutil.IsDateKey(toVal) {
		return nil, apperr.Tool("INVALID_INPUT", "to: YYYY-MM-DD")
	}
	rows, err := s.Store.ListWorkoutsForUser(ctx, sqlc.ListWorkoutsForUserParams{
		UserID: userID, Column2: fromVal, Column3: toVal, Limit: int32(limit + 1),
	})
	if err != nil {
		return nil, err
	}
	hasMore := len(rows) > limit
	if hasMore {
		rows = rows[:limit]
	}
	bundles, err := s.assembleBundles(ctx, userID, rows, false)
	if err != nil {
		return nil, err
	}
	items := make([]map[string]any, 0, len(bundles))
	for _, bundle := range bundles {
		workout := bundle["workout"].(map[string]any)
		exerciseItems := bundle["exercises"].([]map[string]any)
		refs := make([]any, 0, len(exerciseItems))
		setCount := 0
		volume := 0.0
		for _, item := range exerciseItems {
			refs = append(refs, item["exercise"])
			setsList := item["sets"].([]map[string]any)
			setCount += len(setsList)
			for _, set := range setsList {
				volume += set["weight"].(float64) * float64(set["reps"].(int))
			}
		}
		items = append(items, map[string]any{
			"id": workout["id"], "date": workout["date"], "start_time": workout["startTime"],
			"end_time": workout["endTime"], "note": workout["note"], "exercises": refs,
			"set_count": setCount, "volume": volume,
		})
	}
	return map[string]any{"ok": true, "items": items, "has_more": hasMore}, nil
}

func (s *Service) GetExerciseHistory(ctx context.Context, userID, exerciseInput string, limit int) (map[string]any, error) {
	resolved, err := s.Exercises.ResolveExercise(ctx, userID, exerciseInput)
	if err != nil {
		return nil, err
	}
	exerciseID := resolved.Row.ID
	rows, err := s.Store.ListSetsByExerciseForUser(ctx, sqlc.ListSetsByExerciseForUserParams{
		UserID: userID, ExerciseID: exerciseID,
	})
	if err != nil {
		return nil, err
	}
	byWorkout := map[string][]sqlc.ListSetsByExerciseForUserRow{}
	var order []string
	for _, row := range rows {
		if _, exists := byWorkout[row.WorkoutID]; !exists {
			order = append(order, row.WorkoutID)
		}
		byWorkout[row.WorkoutID] = append(byWorkout[row.WorkoutID], row)
	}
	sessions := make([]map[string]any, 0, len(order))
	for _, wid := range order {
		workoutSets := byWorkout[wid]
		sort.SliceStable(workoutSets, func(i, j int) bool { return workoutSets[i].Position < workoutSets[j].Position })
		top := workoutSets[0]
		for _, set := range workoutSets[1:] {
			if set.WeightKg > top.WeightKg || (set.WeightKg == top.WeightKg && set.Reps > top.Reps) {
				top = set
			}
		}
		setItems := make([]map[string]any, 0, len(workoutSets))
		volume := 0.0
		for _, set := range workoutSets {
			setItems = append(setItems, map[string]any{"id": set.ID, "weight": set.WeightKg, "reps": set.Reps})
			volume += set.WeightKg * float64(set.Reps)
		}
		sessions = append(sessions, map[string]any{
			"workout_id": wid, "date": workoutSets[0].Date, "start_time": workoutSets[0].StartTime,
			"sets": setItems, "volume": volume,
			"top_set": map[string]any{"weight": top.WeightKg, "reps": top.Reps},
		})
	}
	sort.SliceStable(sessions, func(i, j int) bool {
		return sessions[i]["date"].(string) > sessions[j]["date"].(string)
	})
	if limit < 1 {
		limit = 1
	}
	if limit > 50 {
		limit = 50
	}
	if len(sessions) > limit {
		sessions = sessions[:limit]
	}
	pr, maxReps, e1rm, totalVolume := 0.0, 0, 0.0, 0.0
	for _, row := range rows {
		if row.WeightKg > pr {
			pr = row.WeightKg
		}
		if row.Reps > maxReps {
			maxReps = row.Reps
		}
		est := row.WeightKg * (1 + float64(row.Reps)/30)
		if est > e1rm {
			e1rm = est
		}
		totalVolume += row.WeightKg * float64(row.Reps)
	}
	return map[string]any{
		"ok":       true,
		"exercise": resolved.Ref,
		"stats": map[string]any{
			"pr": pr, "pr_reps": maxReps, "e1rm": math.RoundToEven(e1rm*10) / 10,
			"total_workouts": len(byWorkout), "total_sets": len(rows), "total_volume": totalVolume,
		},
		"sessions": sessions,
	}, nil
}

func (s *Service) GetWeekSummary(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	profile, err := s.GetOrCreateProfile(ctx, userID)
	if err != nil {
		return nil, err
	}
	fromVal := jsonutil.AsString(input["from"])
	if fromVal == "" {
		fromVal = jsonutil.AsString(input["from_date"])
	}
	toVal := jsonutil.AsString(input["to"])
	if toVal == "" {
		toVal = jsonutil.AsString(input["to_date"])
	}
	dates := timeutil.WeekRange(profile["timezone"].(string), fromVal, toVal)
	totalRows, err := s.Store.WeekTotals(ctx, sqlc.WeekTotalsParams{
		UserID: userID, Date: dates["from"], Date_2: dates["to"],
	})
	if err != nil {
		return nil, err
	}
	groupRows, err := s.Store.WeekByMuscleGroup(ctx, sqlc.WeekByMuscleGroupParams{
		UserID: userID, Date: dates["from"], Date_2: dates["to"],
	})
	if err != nil {
		return nil, err
	}
	equipRows, err := s.Store.WeekByEquipment(ctx, sqlc.WeekByEquipmentParams{
		UserID: userID, Date: dates["from"], Date_2: dates["to"],
	})
	if err != nil {
		return nil, err
	}
	volumeOf := func(v any) float64 {
		f, _ := jsonutil.AsFloat(v)
		return f
	}
	toGroups := func(rows []sqlc.WeekByMuscleGroupRow) []map[string]any {
		out := make([]map[string]any, 0, len(rows))
		for _, r := range rows {
			out = append(out, map[string]any{
				"id": r.ID, "label_ru": r.LabelRu, "sets": r.Sets, "volume": volumeOf(r.Volume),
			})
		}
		return out
	}
	equipOut := make([]map[string]any, 0, len(equipRows))
	for _, r := range equipRows {
		equipOut = append(equipOut, map[string]any{
			"id": r.ID, "label_ru": r.LabelRu, "sets": r.Sets, "volume": volumeOf(r.Volume),
		})
	}
	return map[string]any{
		"ok": true, "from": dates["from"], "to": dates["to"],
		"timezone": profile["timezone"], "workouts": totalRows.Workouts, "sets": totalRows.Sets,
		"volume": volumeOf(totalRows.Volume), "by_muscle_group": toGroups(groupRows),
		"by_equipment": equipOut,
	}, nil
}

func (s *Service) weekTotals(ctx context.Context, userID, fromKey, toKey string) (map[string]any, error) {
	row, err := s.Store.WeekTotals(ctx, sqlc.WeekTotalsParams{UserID: userID, Date: fromKey, Date_2: toKey})
	if err != nil {
		return nil, err
	}
	vol, _ := jsonutil.AsFloat(row.Volume)
	return map[string]any{"workouts": int(row.Workouts), "sets": int(row.Sets), "volume": vol}, nil
}

func (s *Service) GetContext(ctx context.Context, userID string) (map[string]any, error) {
	profile, err := s.GetOrCreateProfile(ctx, userID)
	if err != nil {
		return nil, err
	}
	tz := profile["timezone"].(string)
	today := timeutil.TodayKey(tz)
	weekStart := timeutil.StartOfWeekKey(today)
	previousStart := timeutil.ShiftDateKey(weekStart, -7)
	previousEnd := timeutil.ShiftDateKey(weekStart, -1)
	current, err := s.weekTotals(ctx, userID, weekStart, today)
	if err != nil {
		return nil, err
	}
	previous, err := s.weekTotals(ctx, userID, previousStart, previousEnd)
	if err != nil {
		return nil, err
	}
	var latest any
	latestRow, err := s.Store.GetLatestWorkoutForUser(ctx, userID)
	if err == nil {
		bundles, err := s.assembleBundles(ctx, userID, []sqlc.Workout{latestRow}, false)
		if err != nil {
			return nil, err
		}
		if len(bundles) > 0 {
			latest = bundles[0]
		}
	} else if !database.IsNotFound(err) {
		return nil, err
	}
	curVol, _ := current["volume"].(float64)
	prevVol, _ := previous["volume"].(float64)
	curSets, _ := current["sets"].(int)
	prevSets, _ := previous["sets"].(int)
	curW, _ := current["workouts"].(int)
	prevW, _ := previous["workouts"].(int)
	return map[string]any{
		"ok": true,
		"profile": map[string]any{
			"timezone": profile["timezone"], "units": profile["units"],
			"experience": profile["experience"], "mode": profile["mode"],
			"days_per_week": profile["daysPerWeek"], "focus_groups": profile["focusGroups"],
		},
		"today": today,
		"week": map[string]any{
			"from": weekStart, "to": today,
			"workouts": curW, "sets": curSets, "volume": curVol,
			"delta_volume": curVol - prevVol, "delta_sets": curSets - prevSets,
			"delta_workouts": curW - prevW,
		},
		"last_workout": latest,
		"usage_hint":   "To search exercises, call get_exercise_facets first; the date is already in the user's timezone.",
	}, nil
}

func ValidateWeight(weight any) error {
	f, ok := jsonutil.AsFloat(weight)
	if !ok || f < 0 || f > 500 {
		return apperr.Tool("INVALID_INPUT", "Weight must be a number from 0 to 500 kg.")
	}
	return nil
}

func ValidateReps(reps any) error {
	f, ok := jsonutil.AsFloat(reps)
	if !ok || f != math.Trunc(f) || f < 1 || f > 100 {
		return apperr.Tool("INVALID_INPUT", "Reps must be an integer from 1 to 100.")
	}
	return nil
}

func ValidateSet(value map[string]any) error {
	if err := ValidateWeight(value["weight"]); err != nil {
		return err
	}
	return ValidateReps(value["reps"])
}

type resolvedLogExercise struct {
	ExerciseID string
	Ref        map[string]any
	Sets       []map[string]any
}

func (s *Service) LogWorkout(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	profile, err := s.GetOrCreateProfile(ctx, userID)
	if err != nil {
		return nil, err
	}
	date := jsonutil.AsString(input["date"])
	if date == "" {
		date = timeutil.TodayKey(profile["timezone"].(string))
	}
	if !timeutil.IsDateKey(date) {
		return nil, apperr.Tool("INVALID_INPUT", "date: YYYY-MM-DD")
	}
	exercisesRaw := jsonutil.AsSlice(input["exercises"])
	if len(exercisesRaw) == 0 {
		return nil, apperr.Tool("INVALID_INPUT", "Add at least one exercise.")
	}
	var mergedOrder []string
	merged := map[string]*resolvedLogExercise{}
	for _, raw := range exercisesRaw {
		item := jsonutil.AsMap(raw)
		resolved, err := s.Exercises.ResolveExercise(ctx, userID, jsonutil.AsString(item["exercise"]))
		if err != nil {
			return nil, err
		}
		rawSets := jsonutil.AsSlice(item["sets"])
		setItems := make([]map[string]any, 0, len(rawSets))
		for _, sv := range rawSets {
			sm := jsonutil.AsMap(sv)
			if err := ValidateSet(sm); err != nil {
				return nil, err
			}
			setItems = append(setItems, sm)
		}
		entry := merged[resolved.Row.ID]
		if entry != nil {
			entry.Sets = append(entry.Sets, setItems...)
		} else {
			merged[resolved.Row.ID] = &resolvedLogExercise{
				ExerciseID: resolved.Row.ID, Ref: resolved.Ref, Sets: setItems,
			}
			mergedOrder = append(mergedOrder, resolved.Row.ID)
		}
	}
	now := timeutil.NowMS()
	workoutID := uuid.NewString()
	var note *string
	if v := jsonutil.AsString(input["note"]); v != "" {
		note = &v
	} else if raw, ok := input["note"]; ok && raw != nil {
		if sv, ok := raw.(string); ok && sv == "" {
			empty := ""
			note = &empty
		}
	}
	workout := sqlc.Workout{
		ID: workoutID, UserID: userID, Date: date, Note: note,
		CreatedAt: now, UpdatedAt: now, Source: "mcp",
	}
	if err := s.Store.InsertWorkout(ctx, sqlc.InsertWorkoutParams{
		ID: workout.ID, UserID: workout.UserID, Date: workout.Date, StartTime: nil, EndTime: nil,
		Note: workout.Note, CreatedAt: now, UpdatedAt: now, Source: "mcp",
	}); err != nil {
		return nil, err
	}
	for i, eid := range mergedOrder {
		item := merged[eid]
		if err := s.Store.InsertWorkoutExercise(ctx, sqlc.InsertWorkoutExerciseParams{
			ID: uuid.NewString(), WorkoutID: workoutID, ExerciseID: eid,
			Position: i + 1, CreatedAt: now, UpdatedAt: now,
		}); err != nil {
			return nil, err
		}
		for j, sv := range item.Sets {
			w, _ := jsonutil.AsFloat(sv["weight"])
			r, _ := jsonutil.AsInt(sv["reps"])
			if err := s.Store.InsertSet(ctx, sqlc.InsertSetParams{
				ID: uuid.NewString(), WorkoutID: workoutID, ExerciseID: eid,
				Position: j + 1, WeightKg: w, Reps: r, CreatedAt: now, UpdatedAt: now,
			}); err != nil {
				return nil, err
			}
		}
	}
	bundles, err := s.assembleBundles(ctx, userID, []sqlc.Workout{workout}, false)
	if err != nil {
		return nil, err
	}
	refs := make([]map[string]any, 0, len(mergedOrder))
	for _, eid := range mergedOrder {
		refs = append(refs, merged[eid].Ref)
	}
	return map[string]any{
		"ok": true, "duplicate": false, "workout": bundles[0],
		"resolved_date": date, "exercises": refs,
	}, nil
}

func (s *Service) AppendSets(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	workoutID := jsonutil.AsString(input["workout_id"])
	workout, err := s.Store.GetWorkoutForUserActive(ctx, sqlc.GetWorkoutForUserActiveParams{ID: workoutID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("WORKOUT_NOT_FOUND", "Workout not found.")
	}
	if err != nil {
		return nil, err
	}
	resolved, err := s.Exercises.ResolveExercise(ctx, userID, jsonutil.AsString(input["exercise"]))
	if err != nil {
		return nil, err
	}
	setsRaw := jsonutil.AsSlice(input["sets"])
	if len(setsRaw) == 0 {
		return nil, apperr.Tool("INVALID_INPUT", "At least one set is required.")
	}
	var sets []map[string]any
	for _, sv := range setsRaw {
		sm := jsonutil.AsMap(sv)
		if err := ValidateSet(sm); err != nil {
			return nil, err
		}
		sets = append(sets, sm)
	}
	existingEntries, err := s.Store.ListEntriesByWorkoutID(ctx, workout.ID)
	if err != nil {
		return nil, err
	}
	foundEntry := false
	for _, e := range existingEntries {
		if e.ExerciseID == resolved.Row.ID {
			foundEntry = true
			break
		}
	}
	now := timeutil.NowMS()
	if !foundEntry {
		if err := s.Store.InsertWorkoutExercise(ctx, sqlc.InsertWorkoutExerciseParams{
			ID: uuid.NewString(), WorkoutID: workout.ID, ExerciseID: resolved.Row.ID,
			Position: len(existingEntries) + 1, CreatedAt: now, UpdatedAt: now,
		}); err != nil {
			return nil, err
		}
	}
	existingSets, err := s.Store.ListSetsByWorkoutAndExerciseActive(ctx, sqlc.ListSetsByWorkoutAndExerciseActiveParams{
		WorkoutID: workout.ID, ExerciseID: resolved.Row.ID,
	})
	if err != nil {
		return nil, err
	}
	start := 0
	for _, set := range existingSets {
		if set.Position > start {
			start = set.Position
		}
	}
	for i, sv := range sets {
		w, _ := jsonutil.AsFloat(sv["weight"])
		r, _ := jsonutil.AsInt(sv["reps"])
		if err := s.Store.InsertSet(ctx, sqlc.InsertSetParams{
			ID: uuid.NewString(), WorkoutID: workout.ID, ExerciseID: resolved.Row.ID,
			Position: start + i + 1, WeightKg: w, Reps: r, CreatedAt: now, UpdatedAt: now,
		}); err != nil {
			return nil, err
		}
	}
	if err := s.Store.UpdateWorkoutUpdatedAt(ctx, sqlc.UpdateWorkoutUpdatedAtParams{ID: workout.ID, UpdatedAt: now}); err != nil {
		return nil, err
	}
	workout.UpdatedAt = now
	bundles, err := s.assembleBundles(ctx, userID, []sqlc.Workout{workout}, false)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true, "duplicate": false, "workout": bundles[0], "exercise": resolved.Ref,
	}, nil
}

func (s *Service) findSetForUser(ctx context.Context, userID, setID string) (*sqlc.Set, error) {
	entry, err := s.Store.GetActiveSetForUser(ctx, sqlc.GetActiveSetForUserParams{ID: setID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &entry, nil
}

func (s *Service) UpdateSet(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	setID := jsonutil.AsString(input["set_id"])
	entry, err := s.findSetForUser(ctx, userID, setID)
	if err != nil {
		return nil, err
	}
	if entry == nil {
		return nil, apperr.Tool("SET_NOT_FOUND", "Set not found.")
	}
	weightRaw, hasWeight := input["weight"]
	repsRaw, hasReps := input["reps"]
	if (!hasWeight || weightRaw == nil) && (!hasReps || repsRaw == nil) {
		return nil, apperr.Tool("INVALID_INPUT", "Provide weight and/or reps.")
	}
	if hasWeight && weightRaw != nil {
		if err := ValidateWeight(weightRaw); err != nil {
			return nil, err
		}
	}
	if hasReps && repsRaw != nil {
		if err := ValidateReps(repsRaw); err != nil {
			return nil, err
		}
	}
	before := map[string]any{"weight": entry.WeightKg, "reps": entry.Reps}
	now := timeutil.NowMS()
	newWeight := entry.WeightKg
	if hasWeight && weightRaw != nil {
		newWeight, _ = jsonutil.AsFloat(weightRaw)
	}
	newReps := entry.Reps
	if hasReps && repsRaw != nil {
		newReps, _ = jsonutil.AsInt(repsRaw)
	}
	if err := s.Store.UpdateSetWeightReps(ctx, sqlc.UpdateSetWeightRepsParams{
		ID: entry.ID, WeightKg: newWeight, Reps: newReps, UpdatedAt: now,
	}); err != nil {
		return nil, err
	}
	if err := s.Store.UpdateWorkoutUpdatedAt(ctx, sqlc.UpdateWorkoutUpdatedAtParams{ID: entry.WorkoutID, UpdatedAt: now}); err != nil {
		return nil, err
	}
	refs, err := s.Exercises.LoadExerciseRefs(ctx, []string{entry.ExerciseID}, userID)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true,
		"set": map[string]any{
			"id": entry.ID, "workout_id": entry.WorkoutID, "weight": newWeight,
			"reps": newReps, "position": entry.Position,
		},
		"exercise": refs[entry.ExerciseID], "before": before,
	}, nil
}

func (s *Service) DeleteSet(ctx context.Context, userID, setID string) (map[string]any, error) {
	entry, err := s.findSetForUser(ctx, userID, setID)
	if err != nil {
		return nil, err
	}
	if entry == nil {
		return nil, apperr.Tool("SET_NOT_FOUND", "Set not found.")
	}
	now := timeutil.NowMS()
	if err := s.Store.SoftDeleteSetByID(ctx, sqlc.SoftDeleteSetByIDParams{ID: entry.ID, DeletedAt: &now}); err != nil {
		return nil, err
	}
	if err := s.Store.UpdateWorkoutUpdatedAt(ctx, sqlc.UpdateWorkoutUpdatedAtParams{ID: entry.WorkoutID, UpdatedAt: now}); err != nil {
		return nil, err
	}
	refs, err := s.Exercises.LoadExerciseRefs(ctx, []string{entry.ExerciseID}, userID)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true, "deleted_set_id": setID, "workout_id": entry.WorkoutID,
		"exercise": refs[entry.ExerciseID], "deleted_at": now,
	}, nil
}

func (s *Service) SoftDeleteWorkout(ctx context.Context, userID, workoutID string) (map[string]any, error) {
	workout, err := s.Store.GetWorkoutForUserActive(ctx, sqlc.GetWorkoutForUserActiveParams{ID: workoutID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("WORKOUT_NOT_FOUND", "Workout not found.")
	}
	if err != nil {
		return nil, err
	}
	now := timeutil.NowMS()
	if err := s.Store.UpdateWorkoutDeletedAt(ctx, sqlc.UpdateWorkoutDeletedAtParams{ID: workout.ID, DeletedAt: &now, UpdatedAt: now}); err != nil {
		return nil, err
	}
	workout.DeletedAt = &now
	workout.UpdatedAt = now
	bundles, err := s.assembleBundles(ctx, userID, []sqlc.Workout{workout}, false)
	if err != nil {
		return nil, err
	}
	return map[string]any{"workout": bundles[0], "deleted_at": now}, nil
}

func (s *Service) WorkoutSnapshot(ctx context.Context, userID, workoutID string) (map[string]any, error) {
	workout, err := s.Store.GetWorkoutForUser(ctx, sqlc.GetWorkoutForUserParams{ID: workoutID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	bundles, err := s.assembleBundles(ctx, userID, []sqlc.Workout{workout}, true)
	if err != nil {
		return nil, err
	}
	if len(bundles) == 0 {
		return nil, nil
	}
	return bundles[0], nil
}

func (s *Service) SetSnapshot(ctx context.Context, userID, setID string) (map[string]any, error) {
	row, err := s.Store.GetSetSnapshotForUser(ctx, sqlc.GetSetSnapshotForUserParams{ID: setID, UserID: userID})
	if database.IsNotFound(err) {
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

func snapshotInt64(m map[string]any, key string) *int64 {
	if v, ok := m[key]; ok && v != nil {
		if n, ok2 := jsonutil.AsInt64(v); ok2 {
			return &n
		}
	}
	return nil
}

func snapshotString(m map[string]any, key string) *string {
	if v, ok := m[key]; ok && v != nil {
		if sv, ok2 := v.(string); ok2 {
			return &sv
		}
	}
	return nil
}

func intOf(v any) int {
	n, _ := jsonutil.AsInt(v)
	return n
}

func (s *Service) RestoreWorkout(ctx context.Context, userID string, snapshot map[string]any) error {
	workoutMap := jsonutil.AsMap(snapshot["workout"])
	workoutID := jsonutil.AsString(workoutMap["id"])
	if _, err := s.Store.GetWorkoutForUser(ctx, sqlc.GetWorkoutForUserParams{ID: workoutID, UserID: userID}); database.IsNotFound(err) {
		return apperr.Tool("WORKOUT_NOT_FOUND", "Cannot undo: workout not found.")
	} else if err != nil {
		return err
	}
	if err := s.Store.HardDeleteSetsByWorkoutID(ctx, workoutID); err != nil {
		return err
	}
	if err := s.Store.DeleteEntriesByWorkoutID(ctx, workoutID); err != nil {
		return err
	}
	createdAt, _ := jsonutil.AsInt64(workoutMap["createdAt"])
	updatedAt, _ := jsonutil.AsInt64(workoutMap["updatedAt"])
	if err := s.Store.UpdateWorkoutFull(ctx, sqlc.UpdateWorkoutFullParams{
		ID: workoutID, Date: jsonutil.AsString(workoutMap["date"]),
		StartTime: snapshotString(workoutMap, "startTime"), EndTime: snapshotString(workoutMap, "endTime"),
		Note: snapshotString(workoutMap, "note"), CreatedAt: createdAt, UpdatedAt: updatedAt,
		DeletedAt: snapshotInt64(workoutMap, "deletedAt"), Source: jsonutil.AsString(workoutMap["source"]),
		UserID: userID,
	}); err != nil {
		return err
	}
	exercisesRaw, _ := snapshot["exercises"].([]any)
	for _, exRaw := range exercisesRaw {
		ex := jsonutil.AsMap(exRaw)
		exerciseID := jsonutil.AsString(ex["exerciseId"])
		if err := s.Store.InsertWorkoutExercise(ctx, sqlc.InsertWorkoutExerciseParams{
			ID: uuid.NewString(), WorkoutID: workoutID, ExerciseID: exerciseID,
			Position: intOf(ex["position"]), CreatedAt: createdAt, UpdatedAt: updatedAt,
		}); err != nil {
			return err
		}
		sets, _ := ex["sets"].([]any)
		for _, setRaw := range sets {
			sm := jsonutil.AsMap(setRaw)
			weight, _ := jsonutil.AsFloat(sm["weight"])
			setCreated, _ := jsonutil.AsInt64(sm["createdAt"])
			setUpdated, _ := jsonutil.AsInt64(sm["updatedAt"])
			if err := s.Store.InsertSetFull(ctx, sqlc.InsertSetFullParams{
				ID: jsonutil.AsString(sm["id"]), WorkoutID: workoutID, ExerciseID: exerciseID,
				Position: intOf(sm["position"]), WeightKg: weight, Reps: intOf(sm["reps"]),
				CreatedAt: setCreated, UpdatedAt: setUpdated, DeletedAt: snapshotInt64(sm, "deletedAt"),
			}); err != nil {
				return err
			}
		}
	}
	return nil
}

func (s *Service) HardDeleteWorkout(ctx context.Context, userID, workoutID string) error {
	if _, err := s.Store.GetWorkoutForUser(ctx, sqlc.GetWorkoutForUserParams{ID: workoutID, UserID: userID}); database.IsNotFound(err) {
		return nil
	} else if err != nil {
		return err
	}
	if err := s.Store.HardDeleteSetsByWorkoutID(ctx, workoutID); err != nil {
		return err
	}
	if err := s.Store.DeleteEntriesByWorkoutID(ctx, workoutID); err != nil {
		return err
	}
	_, err := s.Store.DeleteWorkoutByIDAndUser(ctx, sqlc.DeleteWorkoutByIDAndUserParams{ID: workoutID, UserID: userID})
	return err
}

func (s *Service) RestoreSet(ctx context.Context, snapshot map[string]any) error {
	setMap := jsonutil.AsMap(snapshot["set"])
	id := jsonutil.AsString(setMap["id"])
	weight, _ := jsonutil.AsFloat(setMap["weight"])
	createdAt, _ := jsonutil.AsInt64(setMap["createdAt"])
	updatedAt, _ := jsonutil.AsInt64(setMap["updatedAt"])
	_, err := s.Store.GetSetByID(ctx, id)
	if err == nil {
		return s.Store.UpdateSetFull(ctx, sqlc.UpdateSetFullParams{
			ID: id, WorkoutID: jsonutil.AsString(setMap["workoutId"]),
			ExerciseID: jsonutil.AsString(setMap["exerciseId"]), Position: intOf(setMap["position"]),
			WeightKg: weight, Reps: intOf(setMap["reps"]), CreatedAt: createdAt,
			UpdatedAt: updatedAt, DeletedAt: snapshotInt64(setMap, "deletedAt"),
		})
	}
	if !database.IsNotFound(err) {
		return err
	}
	return s.Store.InsertSetFull(ctx, sqlc.InsertSetFullParams{
		ID: id, WorkoutID: jsonutil.AsString(setMap["workoutId"]),
		ExerciseID: jsonutil.AsString(setMap["exerciseId"]), Position: intOf(setMap["position"]),
		WeightKg: weight, Reps: intOf(setMap["reps"]), CreatedAt: createdAt,
		UpdatedAt: updatedAt, DeletedAt: snapshotInt64(setMap, "deletedAt"),
	})
}

func (s *Service) HardDeleteSet(ctx context.Context, setID string) error {
	return s.Store.HardDeleteSetByID(ctx, setID)
}
