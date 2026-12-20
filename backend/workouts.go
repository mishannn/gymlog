package main

import (
	"encoding/json"
	"math"
	"sort"

	"github.com/google/uuid"
	"gorm.io/gorm"
)

func getOrCreateProfile(db *gorm.DB, userID string) (map[string]any, error) {
	var row UserProfile
	err := db.Where("user_id = ?", userID).Take(&row).Error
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
	now := nowMS()
	row = UserProfile{
		UserID: userID, Timezone: "Europe/Moscow", Units: "metric", Experience: "intermediate",
		Mode: "growth", DaysPerWeek: 4, FocusGroups: "[]", CreatedAt: now, UpdatedAt: now,
	}
	if err := db.Create(&row).Error; err != nil {
		return nil, err
	}
	return map[string]any{
		"userId": userID, "timezone": row.Timezone, "units": row.Units,
		"experience": row.Experience, "mode": row.Mode, "daysPerWeek": row.DaysPerWeek,
		"focusGroups": []any{}, "createdAt": now, "updatedAt": now,
	}, nil
}

func updateProfile(db *gorm.DB, userID string, patch map[string]any) (map[string]any, error) {
	current, err := getOrCreateProfile(db, userID)
	if err != nil {
		return nil, err
	}
	tz := asString(patch["timezone"])
	if tz == "" {
		tz = current["timezone"].(string)
	}
	if tz != "" && !validTimezone(tz) {
		return nil, toolErr("INVALID_INPUT", "Unknown timezone: "+tz)
	}
	experience := asString(patch["experience"])
	if experience == "" {
		experience = current["experience"].(string)
	}
	if experience != "beginner" && experience != "intermediate" && experience != "advanced" {
		return nil, toolErr("INVALID_INPUT", "experience: beginner | intermediate | advanced")
	}
	mode := asString(patch["mode"])
	if mode == "" {
		mode = current["mode"].(string)
	}
	if mode != "growth" && mode != "maintain" {
		return nil, toolErr("INVALID_INPUT", "mode: growth | maintain")
	}
	var days int
	if v, ok := patch["days_per_week"]; ok && v != nil {
		f, okf := asFloat(v)
		if !okf || f != math.Trunc(f) {
			return nil, toolErr("INVALID_INPUT", "days_per_week: integer from 2 to 6")
		}
		days = int(f)
	} else {
		days = current["daysPerWeek"].(int)
	}
	if days < 2 || days > 6 {
		return nil, toolErr("INVALID_INPUT", "days_per_week: integer from 2 to 6")
	}
	var focus []any
	if v, ok := patch["focus_groups"]; ok && v != nil {
		sl, okS := v.([]any)
		if !okS {
			return nil, toolErr("INVALID_INPUT", "focus_groups: at most 3 groups")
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
		return nil, toolErr("INVALID_INPUT", "focus_groups: at most 3 groups")
	}
	var knownIDs []string
	if err := db.Model(&MuscleGroup{}).Pluck("id", &knownIDs).Error; err != nil {
		return nil, err
	}
	known := map[string]bool{}
	for _, id := range knownIDs {
		known[id] = true
	}
	for _, g := range focus {
		gs := asString(g)
		if !known[gs] {
			return nil, toolErr("INVALID_INPUT", "Unknown group: "+gs)
		}
	}
	units := asString(patch["units"])
	if units == "" {
		units = current["units"].(string)
	}
	now := nowMS()
	focusRaw, _ := json.Marshal(focus)
	var row UserProfile
	if err := db.Where("user_id = ?", userID).Take(&row).Error; err != nil {
		return nil, err
	}
	if err := db.Model(&UserProfile{}).Where("user_id = ?", userID).Updates(map[string]any{
		"timezone": tz, "units": units, "experience": experience, "mode": mode,
		"days_per_week": days, "focus_groups": string(focusRaw), "updated_at": now,
	}).Error; err != nil {
		return nil, err
	}
	return getOrCreateProfile(db, userID)
}

func assembleBundles(db *gorm.DB, userID string, workouts []Workout, includeDeleted bool) ([]map[string]any, error) {
	if len(workouts) == 0 {
		return []map[string]any{}, nil
	}
	ids := make([]string, 0, len(workouts))
	for _, w := range workouts {
		ids = append(ids, w.ID)
	}
	var entries []WorkoutExercise
	var sets []SetEntry
	for _, part := range chunkStrings(ids, 50) {
		if len(part) == 0 {
			continue
		}
		var partEntries []WorkoutExercise
		if err := db.Where("workout_id IN ?", part).Order("position").Find(&partEntries).Error; err != nil {
			return nil, err
		}
		entries = append(entries, partEntries...)
		q := db.Where("workout_id IN ?", part)
		if !includeDeleted {
			q = q.Where("deleted_at IS NULL")
		}
		var partSets []SetEntry
		if err := q.Order("position").Find(&partSets).Error; err != nil {
			return nil, err
		}
		sets = append(sets, partSets...)
	}
	var exerciseIDs []string
	for _, e := range entries {
		exerciseIDs = append(exerciseIDs, e.ExerciseID)
	}
	for _, s := range sets {
		exerciseIDs = append(exerciseIDs, s.ExerciseID)
	}
	exerciseIDs = uniqueStrings(exerciseIDs)
	refs, err := loadExerciseRefs(db, exerciseIDs, userID)
	if err != nil {
		return nil, err
	}
	entriesByWorkout := map[string][]WorkoutExercise{}
	for _, e := range entries {
		entriesByWorkout[e.WorkoutID] = append(entriesByWorkout[e.WorkoutID], e)
	}
	setsByWorkout := map[string][]SetEntry{}
	for _, s := range sets {
		setsByWorkout[s.WorkoutID] = append(setsByWorkout[s.WorkoutID], s)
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
			var exerciseSets []SetEntry
			for _, s := range setsByWorkout[workout.ID] {
				if s.ExerciseID == entry.ExerciseID {
					exerciseSets = append(exerciseSets, s)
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

func getWorkout(db *gorm.DB, userID string, query map[string]any) (map[string]any, error) {
	q := db.Model(&Workout{}).Where("user_id = ? AND deleted_at IS NULL", userID)
	if id := asString(query["id"]); id != "" {
		q = q.Where("id = ?", id)
	}
	if date := asString(query["date"]); date != "" {
		if !isDateKey(date) {
			return nil, toolErr("INVALID_INPUT", "date: YYYY-MM-DD")
		}
		q = q.Where("date = ?", date)
	}
	var row Workout
	err := q.Order("date DESC, start_time DESC, created_at DESC").Take(&row).Error
	if err == gorm.ErrRecordNotFound {
		return nil, toolErr("WORKOUT_NOT_FOUND", "Workout not found",
			withHint("Check the date or id; list_workouts has the list."))
	}
	if err != nil {
		return nil, err
	}
	bundles, err := assembleBundles(db, userID, []Workout{row}, false)
	if err != nil {
		return nil, err
	}
	return bundles[0], nil
}

func listWorkouts(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	limit := 20
	if v, ok := input["limit"]; ok && truthy(v) {
		if n, ok2 := asInt(v); ok2 {
			limit = n
		}
	}
	if limit < 1 {
		limit = 1
	}
	if limit > 100 {
		limit = 100
	}
	q := db.Model(&Workout{}).Where("user_id = ? AND deleted_at IS NULL", userID)
	fromVal := asString(input["from"])
	if fromVal == "" {
		fromVal = asString(input["from_date"])
	}
	if fromVal != "" {
		if !isDateKey(fromVal) {
			return nil, toolErr("INVALID_INPUT", "from: YYYY-MM-DD")
		}
		q = q.Where("date >= ?", fromVal)
	}
	toVal := asString(input["to"])
	if toVal == "" {
		toVal = asString(input["to_date"])
	}
	if toVal != "" {
		if !isDateKey(toVal) {
			return nil, toolErr("INVALID_INPUT", "to: YYYY-MM-DD")
		}
		q = q.Where("date <= ?", toVal)
	}
	var rows []Workout
	if err := q.Order("date DESC, start_time DESC, created_at DESC").Limit(limit + 1).Find(&rows).Error; err != nil {
		return nil, err
	}
	hasMore := len(rows) > limit
	if hasMore {
		rows = rows[:limit]
	}
	bundles, err := assembleBundles(db, userID, rows, false)
	if err != nil {
		return nil, err
	}
	items := make([]map[string]any, 0, len(bundles))
	for _, bundle := range bundles {
		workout := bundle["workout"].(map[string]any)
		exercises := bundle["exercises"].([]map[string]any)
		refs := make([]any, 0, len(exercises))
		setCount := 0
		volume := 0.0
		for _, item := range exercises {
			refs = append(refs, item["exercise"])
			setsList := item["sets"].([]map[string]any)
			setCount += len(setsList)
			for _, s := range setsList {
				volume += s["weight"].(float64) * float64(s["reps"].(int))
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

func getExerciseHistory(db *gorm.DB, userID, exerciseInput string, limit int) (map[string]any, error) {
	resolved, err := resolveExercise(db, userID, exerciseInput)
	if err != nil {
		return nil, err
	}
	exerciseID := resolved.Row.ID
	var rows []struct {
		ID        string  `gorm:"column:id"`
		WorkoutID string  `gorm:"column:workout_id"`
		Date      string  `gorm:"column:date"`
		StartTime *string `gorm:"column:start_time"`
		WeightKg  float64 `gorm:"column:weight_kg"`
		Reps      int     `gorm:"column:reps"`
		Position  int     `gorm:"column:position"`
	}
	if err := db.Table("sets AS s").
		Select("s.id, s.workout_id, w.date, w.start_time, s.weight_kg, s.reps, s.position").
		Joins("JOIN workouts AS w ON w.id = s.workout_id").
		Where("w.user_id = ? AND w.deleted_at IS NULL AND s.exercise_id = ? AND s.deleted_at IS NULL", userID, exerciseID).
		Order("w.date DESC, s.position ASC").Scan(&rows).Error; err != nil {
		return nil, err
	}
	byWorkout := map[string][]struct {
		ID        string  `gorm:"column:id"`
		WorkoutID string  `gorm:"column:workout_id"`
		Date      string  `gorm:"column:date"`
		StartTime *string `gorm:"column:start_time"`
		WeightKg  float64 `gorm:"column:weight_kg"`
		Reps      int     `gorm:"column:reps"`
		Position  int     `gorm:"column:position"`
	}{}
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
		for _, s := range workoutSets[1:] {
			if s.WeightKg > top.WeightKg || (s.WeightKg == top.WeightKg && s.Reps > top.Reps) {
				top = s
			}
		}
		setItems := make([]map[string]any, 0, len(workoutSets))
		volume := 0.0
		for _, s := range workoutSets {
			setItems = append(setItems, map[string]any{"id": s.ID, "weight": s.WeightKg, "reps": s.Reps})
			volume += s.WeightKg * float64(s.Reps)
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

func getWeekSummary(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	profile, err := getOrCreateProfile(db, userID)
	if err != nil {
		return nil, err
	}
	fromVal := asString(input["from"])
	if fromVal == "" {
		fromVal = asString(input["from_date"])
	}
	toVal := asString(input["to"])
	if toVal == "" {
		toVal = asString(input["to_date"])
	}
	dates := weekRange(profile["timezone"].(string), fromVal, toVal)
	var totalRows struct {
		C0 int     `gorm:"column:c0"`
		C1 int     `gorm:"column:c1"`
		C2 float64 `gorm:"column:c2"`
	}
	if err := db.Table("workouts AS w").
		Select("COUNT(DISTINCT w.id) AS c0, COUNT(s.id) AS c1, COALESCE(SUM(s.weight_kg * s.reps), 0) AS c2").
		Joins("LEFT JOIN sets AS s ON s.workout_id = w.id").
		Where("w.user_id = ? AND w.deleted_at IS NULL AND s.deleted_at IS NULL AND w.date >= ? AND w.date <= ?",
			userID, dates["from"], dates["to"]).
		Scan(&totalRows).Error; err != nil {
		return nil, err
	}
	type groupRow struct {
		ID      string  `gorm:"column:id"`
		LabelRu string  `gorm:"column:label_ru"`
		Sets    int     `gorm:"column:sets"`
		Volume  float64 `gorm:"column:volume"`
	}
	var groupRows []groupRow
	if err := db.Table("sets AS s").
		Select("mg.id AS id, mg.label_ru AS label_ru, COUNT(s.id) AS sets, COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume").
		Joins("JOIN workouts AS w ON w.id = s.workout_id").
		Joins("JOIN exercises AS e ON e.id = s.exercise_id").
		Joins("JOIN muscle_groups AS mg ON mg.id = e.primary_muscle_group_id").
		Where("w.user_id = ? AND w.deleted_at IS NULL AND s.deleted_at IS NULL AND w.date >= ? AND w.date <= ?",
			userID, dates["from"], dates["to"]).
		Group("mg.id, mg.label_ru, mg.sort_order").Order("mg.sort_order").
		Scan(&groupRows).Error; err != nil {
		return nil, err
	}
	var equipRows []groupRow
	if err := db.Table("sets AS s").
		Select("eq.id AS id, eq.label_ru AS label_ru, COUNT(s.id) AS sets, COALESCE(SUM(s.weight_kg * s.reps), 0) AS volume").
		Joins("JOIN workouts AS w ON w.id = s.workout_id").
		Joins("JOIN exercises AS e ON e.id = s.exercise_id").
		Joins("JOIN equipment AS eq ON eq.id = e.equipment_id").
		Where("w.user_id = ? AND w.deleted_at IS NULL AND s.deleted_at IS NULL AND w.date >= ? AND w.date <= ?",
			userID, dates["from"], dates["to"]).
		Group("eq.id, eq.label_ru, eq.sort_order").Order("eq.sort_order").
		Scan(&equipRows).Error; err != nil {
		return nil, err
	}
	toGroups := func(rows []groupRow) []map[string]any {
		out := make([]map[string]any, 0, len(rows))
		for _, r := range rows {
			out = append(out, map[string]any{
				"id": r.ID, "label_ru": r.LabelRu, "sets": r.Sets, "volume": r.Volume,
			})
		}
		return out
	}
	return map[string]any{
		"ok": true, "from": dates["from"], "to": dates["to"],
		"timezone": profile["timezone"], "workouts": totalRows.C0, "sets": totalRows.C1,
		"volume": totalRows.C2, "by_muscle_group": toGroups(groupRows),
		"by_equipment": toGroups(equipRows),
	}, nil
}

func weekTotals(db *gorm.DB, userID, fromKey, toKey string) (map[string]any, error) {
	var row struct {
		C0 int     `gorm:"column:c0"`
		C1 int     `gorm:"column:c1"`
		C2 float64 `gorm:"column:c2"`
	}
	err := db.Table("workouts AS w").
		Select("COUNT(DISTINCT w.id) AS c0, COUNT(s.id) AS c1, COALESCE(SUM(s.weight_kg * s.reps), 0) AS c2").
		Joins("LEFT JOIN sets AS s ON s.workout_id = w.id").
		Where("w.user_id = ? AND w.deleted_at IS NULL AND s.deleted_at IS NULL AND w.date >= ? AND w.date <= ?",
			userID, fromKey, toKey).Scan(&row).Error
	if err != nil {
		return nil, err
	}
	return map[string]any{"workouts": row.C0, "sets": row.C1, "volume": row.C2}, nil
}

func getContext(db *gorm.DB, userID string) (map[string]any, error) {
	profile, err := getOrCreateProfile(db, userID)
	if err != nil {
		return nil, err
	}
	tz := profile["timezone"].(string)
	today := todayKey(tz)
	weekStart := startOfWeekKey(today)
	previousStart := shiftDateKey(weekStart, -7)
	previousEnd := shiftDateKey(weekStart, -1)
	current, err := weekTotals(db, userID, weekStart, today)
	if err != nil {
		return nil, err
	}
	previous, err := weekTotals(db, userID, previousStart, previousEnd)
	if err != nil {
		return nil, err
	}
	var latestRows []Workout
	if err := db.Where("user_id = ? AND deleted_at IS NULL", userID).
		Order("date DESC, start_time DESC, created_at DESC").Limit(1).Find(&latestRows).Error; err != nil {
		return nil, err
	}
	var latest any
	if len(latestRows) > 0 {
		bundles, err := assembleBundles(db, userID, latestRows, false)
		if err != nil {
			return nil, err
		}
		if len(bundles) > 0 {
			latest = bundles[0]
		}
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

func validateWeight(weight any) error {
	f, ok := asFloat(weight)
	if !ok || f < 0 || f > 500 {
		return toolErr("INVALID_INPUT", "Weight must be a number from 0 to 500 kg.")
	}
	return nil
}

func validateReps(reps any) error {
	f, ok := asFloat(reps)
	if !ok || f != math.Trunc(f) || f < 1 || f > 100 {
		return toolErr("INVALID_INPUT", "Reps must be an integer from 1 to 100.")
	}
	return nil
}

func validateSet(value map[string]any) error {
	if err := validateWeight(value["weight"]); err != nil {
		return err
	}
	return validateReps(value["reps"])
}

type resolvedLogExercise struct {
	ExerciseID string
	Ref        map[string]any
	Sets       []map[string]any
}

func logWorkout(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	profile, err := getOrCreateProfile(db, userID)
	if err != nil {
		return nil, err
	}
	date := asString(input["date"])
	if date == "" {
		date = todayKey(profile["timezone"].(string))
	}
	if !isDateKey(date) {
		return nil, toolErr("INVALID_INPUT", "date: YYYY-MM-DD")
	}
	exercisesRaw := asSlice(input["exercises"])
	if len(exercisesRaw) == 0 {
		return nil, toolErr("INVALID_INPUT", "Add at least one exercise.")
	}
	var mergedOrder []string
	merged := map[string]*resolvedLogExercise{}
	for _, raw := range exercisesRaw {
		item := asMap(raw)
		resolved, err := resolveExercise(db, userID, asString(item["exercise"]))
		if err != nil {
			return nil, err
		}
		rawSets := asSlice(item["sets"])
		setItems := make([]map[string]any, 0, len(rawSets))
		for _, sv := range rawSets {
			sm := asMap(sv)
			if err := validateSet(sm); err != nil {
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
	now := nowMS()
	workoutID := uuid.NewString()
	var note *string
	if v := asString(input["note"]); v != "" {
		note = &v
	} else if raw, ok := input["note"]; ok && raw != nil {
		// Preserve an explicitly supplied empty note string.
		if s, ok := raw.(string); ok && s == "" {
			empty := ""
			note = &empty
		}
	}
	workout := Workout{
		ID: workoutID, UserID: userID, Date: date, Note: note,
		CreatedAt: now, UpdatedAt: now, Source: "mcp",
	}
	err = db.Transaction(func(tx *gorm.DB) error {
		if err := tx.Create(&workout).Error; err != nil {
			return err
		}
		for i, eid := range mergedOrder {
			item := merged[eid]
			entry := WorkoutExercise{
				ID: uuid.NewString(), WorkoutID: workoutID, ExerciseID: eid,
				Position: i + 1, CreatedAt: now, UpdatedAt: now,
			}
			if err := tx.Create(&entry).Error; err != nil {
				return err
			}
			for j, sv := range item.Sets {
				w, _ := asFloat(sv["weight"])
				r, _ := asInt(sv["reps"])
				s := SetEntry{
					ID: uuid.NewString(), WorkoutID: workoutID, ExerciseID: eid,
					Position: j + 1, WeightKg: w, Reps: r, CreatedAt: now, UpdatedAt: now,
				}
				if err := tx.Create(&s).Error; err != nil {
					return err
				}
			}
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	bundles, err := assembleBundles(db, userID, []Workout{workout}, false)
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

func appendSets(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	workoutID := asString(input["workout_id"])
	var workout Workout
	err := db.Where("id = ? AND user_id = ? AND deleted_at IS NULL", workoutID, userID).Take(&workout).Error
	if err == gorm.ErrRecordNotFound {
		return nil, toolErr("WORKOUT_NOT_FOUND", "Workout not found.")
	}
	if err != nil {
		return nil, err
	}
	resolved, err := resolveExercise(db, userID, asString(input["exercise"]))
	if err != nil {
		return nil, err
	}
	setsRaw := asSlice(input["sets"])
	if len(setsRaw) == 0 {
		return nil, toolErr("INVALID_INPUT", "At least one set is required.")
	}
	var sets []map[string]any
	for _, sv := range setsRaw {
		sm := asMap(sv)
		if err := validateSet(sm); err != nil {
			return nil, err
		}
		sets = append(sets, sm)
	}
	var existingEntries []WorkoutExercise
	if err := db.Where("workout_id = ?", workout.ID).Find(&existingEntries).Error; err != nil {
		return nil, err
	}
	foundEntry := false
	for _, e := range existingEntries {
		if e.ExerciseID == resolved.Row.ID {
			foundEntry = true
			break
		}
	}
	now := nowMS()
	if !foundEntry {
		entry := WorkoutExercise{
			ID: uuid.NewString(), WorkoutID: workout.ID, ExerciseID: resolved.Row.ID,
			Position: len(existingEntries) + 1, CreatedAt: now, UpdatedAt: now,
		}
		if err := db.Create(&entry).Error; err != nil {
			return nil, err
		}
	}
	var existingSets []SetEntry
	if err := db.Where("workout_id = ? AND exercise_id = ? AND deleted_at IS NULL", workout.ID, resolved.Row.ID).Find(&existingSets).Error; err != nil {
		return nil, err
	}
	start := 0
	for _, s := range existingSets {
		if s.Position > start {
			start = s.Position
		}
	}
	err = db.Transaction(func(tx *gorm.DB) error {
		for i, sv := range sets {
			w, _ := asFloat(sv["weight"])
			r, _ := asInt(sv["reps"])
			s := SetEntry{
				ID: uuid.NewString(), WorkoutID: workout.ID, ExerciseID: resolved.Row.ID,
				Position: start + i + 1, WeightKg: w, Reps: r, CreatedAt: now, UpdatedAt: now,
			}
			if err := tx.Create(&s).Error; err != nil {
				return err
			}
		}
		return tx.Model(&Workout{}).Where("id = ?", workout.ID).Update("updated_at", now).Error
	})
	if err != nil {
		return nil, err
	}
	workout.UpdatedAt = now
	bundles, err := assembleBundles(db, userID, []Workout{workout}, false)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true, "duplicate": false, "workout": bundles[0], "exercise": resolved.Ref,
	}, nil
}

func findSetForUser(db *gorm.DB, userID, setID string) (*SetEntry, *Workout, error) {
	var row struct {
		SetEntry
		WID      string  `gorm:"column:w_id"`
		WUserID  string  `gorm:"column:w_user_id"`
		WDate    string  `gorm:"column:w_date"`
		WNote    *string `gorm:"column:w_note"`
		WSource  string  `gorm:"column:w_source"`
		WCreated int64   `gorm:"column:w_created_at"`
		WUpdated int64   `gorm:"column:w_updated_at"`
	}
	var set SetEntry
	err := db.Table("sets AS s").
		Select("s.*, w.id AS w_id, w.user_id AS w_user_id, w.date AS w_date, w.note AS w_note, w.source AS w_source, w.created_at AS w_created_at, w.updated_at AS w_updated_at").
		Joins("JOIN workouts AS w ON w.id = s.workout_id").
		Where("s.id = ? AND w.user_id = ? AND w.deleted_at IS NULL AND s.deleted_at IS NULL", setID, userID).
		Take(&row).Error
	if err == gorm.ErrRecordNotFound {
		return nil, nil, nil
	}
	if err != nil {
		return nil, nil, err
	}
	set = row.SetEntry
	workout := Workout{ID: row.WID, UserID: row.WUserID, Date: row.WDate, Note: row.WNote, Source: row.WSource, CreatedAt: row.WCreated, UpdatedAt: row.WUpdated}
	return &set, &workout, nil
}

func updateSet(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	setID := asString(input["set_id"])
	entry, workout, err := findSetForUser(db, userID, setID)
	if err != nil {
		return nil, err
	}
	if entry == nil {
		return nil, toolErr("SET_NOT_FOUND", "Set not found.")
	}
	weightRaw, hasWeight := input["weight"]
	repsRaw, hasReps := input["reps"]
	if (!hasWeight || weightRaw == nil) && (!hasReps || repsRaw == nil) {
		return nil, toolErr("INVALID_INPUT", "Provide weight and/or reps.")
	}
	if hasWeight && weightRaw != nil {
		if err := validateWeight(weightRaw); err != nil {
			return nil, err
		}
	}
	if hasReps && repsRaw != nil {
		if err := validateReps(repsRaw); err != nil {
			return nil, err
		}
	}
	before := map[string]any{"weight": entry.WeightKg, "reps": entry.Reps}
	now := nowMS()
	newWeight := entry.WeightKg
	if hasWeight && weightRaw != nil {
		newWeight, _ = asFloat(weightRaw)
	}
	newReps := entry.Reps
	if hasReps && repsRaw != nil {
		newReps, _ = asInt(repsRaw)
	}
	if err := db.Transaction(func(tx *gorm.DB) error {
		if err := tx.Model(&SetEntry{}).Where("id = ?", entry.ID).Updates(map[string]any{
			"weight_kg": newWeight, "reps": newReps, "updated_at": now,
		}).Error; err != nil {
			return err
		}
		return tx.Model(&Workout{}).Where("id = ?", workout.ID).Update("updated_at", now).Error
	}); err != nil {
		return nil, err
	}
	refs, err := loadExerciseRefs(db, []string{entry.ExerciseID}, userID)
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

func deleteSet(db *gorm.DB, userID, setID string) (map[string]any, error) {
	entry, workout, err := findSetForUser(db, userID, setID)
	if err != nil {
		return nil, err
	}
	if entry == nil {
		return nil, toolErr("SET_NOT_FOUND", "Set not found.")
	}
	now := nowMS()
	if err := db.Transaction(func(tx *gorm.DB) error {
		if err := tx.Model(&SetEntry{}).Where("id = ?", entry.ID).Updates(map[string]any{
			"deleted_at": now, "updated_at": now,
		}).Error; err != nil {
			return err
		}
		return tx.Model(&Workout{}).Where("id = ?", workout.ID).Update("updated_at", now).Error
	}); err != nil {
		return nil, err
	}
	refs, err := loadExerciseRefs(db, []string{entry.ExerciseID}, userID)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"ok": true, "deleted_set_id": setID, "workout_id": workout.ID,
		"exercise": refs[entry.ExerciseID], "deleted_at": now,
	}, nil
}

func softDeleteWorkout(db *gorm.DB, userID, workoutID string) (map[string]any, error) {
	var workout Workout
	err := db.Where("id = ? AND user_id = ? AND deleted_at IS NULL", workoutID, userID).Take(&workout).Error
	if err == gorm.ErrRecordNotFound {
		return nil, toolErr("WORKOUT_NOT_FOUND", "Workout not found.")
	}
	if err != nil {
		return nil, err
	}
	now := nowMS()
	if err := db.Model(&Workout{}).Where("id = ?", workout.ID).Updates(map[string]any{
		"deleted_at": now, "updated_at": now,
	}).Error; err != nil {
		return nil, err
	}
	workout.DeletedAt = &now
	workout.UpdatedAt = now
	bundles, err := assembleBundles(db, userID, []Workout{workout}, false)
	if err != nil {
		return nil, err
	}
	return map[string]any{"workout": bundles[0], "deleted_at": now}, nil
}

func workoutSnapshot(db *gorm.DB, userID, workoutID string) (map[string]any, error) {
	var rows []Workout
	if err := db.Where("id = ? AND user_id = ?", workoutID, userID).Limit(1).Find(&rows).Error; err != nil {
		return nil, err
	}
	if len(rows) == 0 {
		return nil, nil
	}
	bundles, err := assembleBundles(db, userID, rows, true)
	if err != nil {
		return nil, err
	}
	if len(bundles) == 0 {
		return nil, nil
	}
	return bundles[0], nil
}
