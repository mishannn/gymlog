package syncsvc

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"unicode/utf8"

	"github.com/google/uuid"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/exercises"
	"gymlog/internal/jsonutil"
	"gymlog/internal/nutrition"
	"gymlog/internal/timeutil"
	"gymlog/internal/workouts"
)

type Service struct {
	Store     *database.Store
	Exercises *exercises.Service
	Workouts  *workouts.Service
	Nutrition *nutrition.Service
}

func New(store *database.Store) *Service {
	return &Service{
		Store: store, Exercises: exercises.New(store), Workouts: workouts.New(store),
		Nutrition: nutrition.New(store),
	}
}

func ValidateShape(payload map[string]any) error {
	workoutsList, ok := payload["workouts"].([]any)
	if !ok || len(workoutsList) > 5000 {
		return apperr.Tool("INVALID_INPUT", "workouts must be an array of at most 5000 items.")
	}
	for _, bundleRaw := range workoutsList {
		bundle, ok := bundleRaw.(map[string]any)
		if !ok {
			return apperr.Tool("INVALID_INPUT", "Invalid workout bundle.")
		}
		exercisesList, ok := bundle["exercises"].([]any)
		if !ok || len(exercisesList) > 200 {
			return apperr.Tool("INVALID_INPUT", "exercises must be an array of at most 200 items.")
		}
		for _, itemRaw := range exercisesList {
			item, ok := itemRaw.(map[string]any)
			if !ok {
				return apperr.Tool("INVALID_INPUT", "sets must be an array of at most 500 items.")
			}
			sets, ok := item["sets"].([]any)
			if !ok || len(sets) > 500 {
				return apperr.Tool("INVALID_INPUT", "sets must be an array of at most 500 items.")
			}
		}
	}
	for _, key := range []string{
		"deletedWorkoutIds", "deletedSetIds", "deletedExerciseIds",
		"deletedMealIds", "deletedMealItemIds",
	} {
		value, present := payload[key]
		if !present || value == nil {
			continue
		}
		list, ok := value.([]any)
		if !ok || len(list) > 5000 {
			return apperr.Tool("INVALID_INPUT", key+" must be an array of ids.")
		}
		for _, item := range list {
			sv, ok := item.(string)
			if !ok || utf8.RuneCountInString(sv) < 1 || utf8.RuneCountInString(sv) > 200 {
				return apperr.Tool("INVALID_INPUT", key+" must be an array of ids.")
			}
		}
	}
	if value, present := payload["customExercises"]; present && value != nil {
		list, ok := value.([]any)
		if !ok || len(list) > 5000 {
			return apperr.Tool("INVALID_INPUT", "customExercises must be an array of at most 5000 items.")
		}
	}
	if value, present := payload["foodItems"]; present && value != nil {
		list, ok := value.([]any)
		if !ok || len(list) > 5000 {
			return apperr.Tool("INVALID_INPUT", "foodItems must be an array of at most 5000 items.")
		}
	}
	if value, present := payload["meals"]; present && value != nil {
		list, ok := value.([]any)
		if !ok || len(list) > 5000 {
			return apperr.Tool("INVALID_INPUT", "meals must be an array of at most 5000 items.")
		}
		for _, raw := range list {
			meal, ok := raw.(map[string]any)
			if !ok {
				return apperr.Tool("INVALID_INPUT", "Invalid meal bundle.")
			}
			items, ok := meal["items"].([]any)
			if !ok || len(items) > nutrition.MaxMealItems {
				return apperr.Tool("INVALID_INPUT", "meal items must be an array of at most 100 items.")
			}
		}
	}
	return nil
}

func jsNumberString(v any) string {
	f, ok := jsonutil.AsFloat(v)
	if !ok {
		return jsonutil.AsString(v)
	}
	if f == float64(int64(f)) {
		return fmt.Sprintf("%d", int64(f))
	}
	return strings.TrimRight(strings.TrimRight(fmt.Sprintf("%.10f", f), "0"), ".")
}

func MergeNotes(server, client *string) *string {
	left := ""
	if server != nil {
		left = strings.TrimSpace(*server)
	}
	right := ""
	if client != nil {
		right = strings.TrimSpace(*client)
	}
	if left == "" {
		if right == "" {
			return nil
		}
		return &right
	}
	if right == "" {
		return &left
	}
	if left == right {
		return &left
	}
	if strings.Contains(left, right) {
		return &left
	}
	if strings.Contains(right, left) {
		return &right
	}
	merged := left + "\n\n---\n\n" + right
	return &merged
}

type syncExercise struct {
	ID   any
	Sets []map[string]any
	Raw  map[string]any
}

type syncBundle struct {
	Workout   map[string]any
	Exercises []syncExercise
}

func normalizeIncomingWorkout(input map[string]any) (*syncBundle, error) {
	workout := jsonutil.AsMap(input["workout"])
	workoutID, ok := workout["id"].(string)
	if !ok || workoutID == "" {
		return nil, apperr.Tool("INVALID_INPUT", "The workout has no id.")
	}
	if !timeutil.IsDateKey(workout["date"]) {
		return nil, apperr.Tool("INVALID_INPUT", "Invalid workout date "+workoutID+": YYYY-MM-DD")
	}
	seenExercises := map[string]bool{}
	var exercisesOut []syncExercise
	rawExercises := jsonutil.AsSlice(input["exercises"])
	for _, exRaw := range rawExercises {
		item := jsonutil.AsMap(exRaw)
		exerciseID, ok := item["exerciseId"].(string)
		if !ok || exerciseID == "" {
			return nil, apperr.Tool("INVALID_INPUT", "The exercise has no exerciseId.")
		}
		if seenExercises[exerciseID] {
			return nil, apperr.Tool("INVALID_INPUT", "Exercise "+exerciseID+" appears twice in the workout; merge the sets.")
		}
		seenExercises[exerciseID] = true
		seenSets := map[string]bool{}
		var sets []map[string]any
		for _, setRaw := range jsonutil.AsSlice(item["sets"]) {
			setValue := jsonutil.AsMap(setRaw)
			setID, ok := setValue["id"].(string)
			if !ok || setID == "" {
				return nil, apperr.Tool("INVALID_INPUT", "The set has no id.")
			}
			if seenSets[setID] {
				return nil, apperr.Tool("INVALID_INPUT", "Set "+setID+" appears twice.")
			}
			seenSets[setID] = true
			weight, okW := jsonutil.NumberValue(setValue["weight"])
			reps, okR := jsonutil.NumberValue(setValue["reps"])
			if !okW || !okR {
				return nil, apperr.Tool("INVALID_INPUT", "Set weight and reps are required.")
			}
			repsFloat, _ := jsonutil.AsFloat(reps)
			if err := workouts.ValidateSet(map[string]any{"weight": weight, "reps": float64(int(repsFloat))}); err != nil {
				return nil, err
			}
			sets = append(sets, setValue)
		}
		exercisesOut = append(exercisesOut, syncExercise{ID: item["id"], Sets: sets, Raw: item})
	}
	return &syncBundle{Workout: workout, Exercises: exercisesOut}, nil
}

func stringPtrIf(v any) *string {
	if v == nil {
		return nil
	}
	if sv, ok := v.(string); ok {
		return &sv
	}
	return nil
}

func ptrEqual(a, b *string) bool {
	if a == nil || b == nil {
		return a == nil && b == nil
	}
	return *a == *b
}

func stringList(v any) []string {
	sl := jsonutil.AsSlice(v)
	out := make([]string, 0, len(sl))
	for _, item := range sl {
		if sv, ok := item.(string); ok {
			out = append(out, sv)
		} else if item != nil {
			out = append(out, jsonutil.AsString(item))
		}
	}
	return out
}

func (s *Service) SyncAll(ctx context.Context, userID string, payload map[string]any) (map[string]any, error) {
	if _, err := s.Workouts.GetOrCreateProfile(ctx, userID); err != nil {
		return nil, err
	}
	rawWorkouts := jsonutil.AsSlice(payload["workouts"])
	incomingWorkouts := make([]*syncBundle, 0, len(rawWorkouts))
	for _, raw := range rawWorkouts {
		bundle, err := normalizeIncomingWorkout(jsonutil.AsMap(raw))
		if err != nil {
			return nil, err
		}
		incomingWorkouts = append(incomingWorkouts, bundle)
	}
	seenWorkoutIDs := map[string]bool{}
	for _, bundle := range incomingWorkouts {
		wid := jsonutil.AsString(bundle.Workout["id"])
		if seenWorkoutIDs[wid] {
			return nil, apperr.Tool("INVALID_INPUT", "Workout "+wid+" appears twice in the request; send it as a single bundle.")
		}
		seenWorkoutIDs[wid] = true
	}
	workoutIDs := make([]string, 0, len(incomingWorkouts))
	for _, b := range incomingWorkouts {
		workoutIDs = append(workoutIDs, jsonutil.AsString(b.Workout["id"]))
	}
	existingRows, err := s.Store.WorkoutsByIDs(ctx, workoutIDs)
	if err != nil {
		return nil, err
	}
	for _, row := range existingRows {
		if row.UserID != userID {
			return nil, &apperr.ToolError{
				Code:    "WORKOUT_ID_CONFLICT",
				Message: "Workout " + row.ID + " already belongs to another user.",
				Hint:    "Importing another user's workout is not allowed. Change the id or clear local data.",
			}
		}
	}
	deletedWorkoutIDs := exercises.UniqueStrings(stringList(payload["deletedWorkoutIds"]))
	deletionRows, err := s.Store.WorkoutsByIDs(ctx, deletedWorkoutIDs)
	if err != nil {
		return nil, err
	}
	for _, row := range deletionRows {
		if row.UserID != userID {
			return nil, &apperr.ToolError{
				Code:    "WORKOUT_ID_CONFLICT",
				Message: "Workout " + row.ID + " already belongs to another user.",
				Hint:    "Deleting another user's workouts is not allowed.",
			}
		}
	}
	deletedSetIDs := exercises.UniqueStrings(stringList(payload["deletedSetIds"]))
	setDeletionRows, err := s.Store.SetsWithOwnersByIDs(ctx, deletedSetIDs)
	if err != nil {
		return nil, err
	}
	for _, row := range setDeletionRows {
		if row.UserID != userID {
			return nil, &apperr.ToolError{
				Code:    "SET_ID_CONFLICT",
				Message: "Set " + row.Set.ID + " belongs to another user's workout.",
				Hint:    "Deleting another user's sets is not allowed.",
			}
		}
	}
	if err := s.Store.SoftDeleteWorkoutsByIDs(ctx, userID, deletedWorkoutIDs, timeutil.NowMS()); err != nil {
		return nil, err
	}
	if err := s.Store.SoftDeleteSetsByIDs(ctx, deletedSetIDs, timeutil.NowMS()); err != nil {
		return nil, err
	}
	deletedSetIDSet := map[string]bool{}
	for _, id := range deletedSetIDs {
		deletedSetIDSet[id] = true
	}
	deletedWorkoutIDSet := map[string]bool{}
	for _, id := range deletedWorkoutIDs {
		deletedWorkoutIDSet[id] = true
	}
	alreadyDeleted := map[string]bool{}
	for _, row := range existingRows {
		if row.DeletedAt != nil {
			alreadyDeleted[row.ID] = true
		}
	}
	var activeIncoming []*syncBundle
	for _, b := range incomingWorkouts {
		wid := jsonutil.AsString(b.Workout["id"])
		if !deletedWorkoutIDSet[wid] && !alreadyDeleted[wid] {
			activeIncoming = append(activeIncoming, b)
		}
	}
	remap, err := s.Exercises.MergeCustomFromSync(ctx, userID, jsonutil.AsSlice(payload["customExercises"]))
	if err != nil {
		return nil, err
	}
	existingByID := map[string]*sqlc.Workout{}
	for i := range existingRows {
		existingByID[existingRows[i].ID] = &existingRows[i]
	}
	var allExerciseIDsOrder []string
	allExerciseIDs := map[string]bool{}
	for _, bundle := range activeIncoming {
		for _, item := range bundle.Exercises {
			orig := jsonutil.AsString(item.Raw["exerciseId"])
			eid := orig
			if mapped, ok := remap[orig]; ok {
				eid = mapped
			}
			if !allExerciseIDs[eid] {
				allExerciseIDs[eid] = true
				allExerciseIDsOrder = append(allExerciseIDsOrder, eid)
			}
		}
	}
	knownIDsSlice, err := s.Store.ExerciseIDsByIDs(ctx, allExerciseIDsOrder)
	if err != nil {
		return nil, err
	}
	knownIDs := map[string]bool{}
	for _, id := range knownIDsSlice {
		knownIDs[id] = true
	}
	var missing []string
	for _, id := range allExerciseIDsOrder {
		if !knownIDs[id] {
			missing = append(missing, id)
		}
	}
	if len(missing) > 0 {
		shown := missing
		if len(shown) > 10 {
			shown = shown[:10]
		}
		return nil, apperr.Tool("INVALID_INPUT", "Unknown exercises: "+strings.Join(shown, ", ")+". Pass them in customExercises.")
	}
	var incomingSetIDs []string
	seenSet := map[string]bool{}
	for _, bundle := range activeIncoming {
		for _, item := range bundle.Exercises {
			for _, sv := range item.Sets {
				id := jsonutil.AsString(sv["id"])
				if !seenSet[id] {
					seenSet[id] = true
					incomingSetIDs = append(incomingSetIDs, id)
				}
			}
		}
	}
	existingSetByID := map[string]*sqlc.Set{}
	setOwnerByID := map[string]string{}
	setRows, err := s.Store.SetsWithOwnersByIDs(ctx, incomingSetIDs)
	if err != nil {
		return nil, err
	}
	for i := range setRows {
		row := &setRows[i]
		set := row.Set
		existingSetByID[set.ID] = &set
		setOwnerByID[set.ID] = row.UserID
	}
	var incomingEntryIDs []string
	seenEntry := map[string]bool{}
	for _, bundle := range activeIncoming {
		for _, item := range bundle.Exercises {
			if sv, ok := item.ID.(string); ok && sv != "" && !seenEntry[sv] {
				seenEntry[sv] = true
				incomingEntryIDs = append(incomingEntryIDs, sv)
			}
		}
	}
	knownEntryIDsSlice, err := s.Store.ExerciseEntryIDsByIDs(ctx, incomingEntryIDs)
	if err != nil {
		return nil, err
	}
	knownEntryIDs := map[string]bool{}
	for _, id := range knownEntryIDsSlice {
		knownEntryIDs[id] = true
	}
	now := timeutil.NowMS()
	for _, bundle := range activeIncoming {
		incoming := bundle.Workout
		workoutID := jsonutil.AsString(incoming["id"])
		existing := existingByID[workoutID]
		if existing == nil {
			var notePtr *string
			if sv, ok := incoming["note"]; ok {
				if str, okS := sv.(string); okS && str != "" {
					v := str
					notePtr = &v
				}
			}
			mergedNote := MergeNotes(nil, notePtr)
			workoutRow := sqlc.Workout{
				ID: workoutID, UserID: userID, Date: jsonutil.AsString(incoming["date"]),
				StartTime: stringPtrIf(incoming["startTime"]), EndTime: stringPtrIf(incoming["endTime"]),
				Note: mergedNote, CreatedAt: intOrNowValue(incoming["createdAt"], now),
				UpdatedAt: intOrNowValue(incoming["updatedAt"], now), Source: "web",
			}
			if err := s.Store.InsertWorkoutIgnoreConflict(ctx, sqlc.InsertWorkoutIgnoreConflictParams{
				ID: workoutRow.ID, UserID: workoutRow.UserID, Date: workoutRow.Date,
				StartTime: workoutRow.StartTime, EndTime: workoutRow.EndTime, Note: workoutRow.Note,
				CreatedAt: workoutRow.CreatedAt, UpdatedAt: workoutRow.UpdatedAt, Source: workoutRow.Source,
			}); err != nil {
				return nil, err
			}
			existing = &workoutRow
			existingByID[workoutID] = existing
		} else {
			incomingUpdatedRaw, hasUpdated := incoming["updatedAt"]
			incomingIsNewer := !hasUpdated || incomingUpdatedRaw == nil
			if !incomingIsNewer {
				if f, ok := jsonutil.AsFloat(incomingUpdatedRaw); ok {
					incomingIsNewer = f > float64(existing.UpdatedAt)
				}
			}
			date := existing.Date
			if incomingIsNewer {
				date = jsonutil.AsString(incoming["date"])
			}
			startTime := existing.StartTime
			if incomingIsNewer {
				startTime = stringPtrIf(incoming["startTime"])
			}
			endTime := existing.EndTime
			if incomingIsNewer {
				endTime = stringPtrIf(incoming["endTime"])
			}
			incomingNote := stringPtrIf(incoming["note"])
			note := MergeNotes(existing.Note, incomingNote)
			changed := !ptrEqual(note, existing.Note) || date != existing.Date ||
				!ptrEqual(startTime, existing.StartTime) || !ptrEqual(endTime, existing.EndTime)
			if changed {
				if err := s.Store.UpdateWorkoutFields(ctx, sqlc.UpdateWorkoutFieldsParams{
					ID: existing.ID, Date: date, StartTime: startTime, EndTime: endTime,
					Note: note, UpdatedAt: now,
				}); err != nil {
					return nil, err
				}
				existing.Date = date
				existing.Note = note
				existing.StartTime = startTime
				existing.EndTime = endTime
				existing.UpdatedAt = now
			}
		}
		existingEntries, err := s.Store.ListEntriesByWorkoutID(ctx, workoutID)
		if err != nil {
			return nil, err
		}
		entryByExercise := map[string]*sqlc.WorkoutExercise{}
		nextEntryPosition := 0
		for i := range existingEntries {
			entry := &existingEntries[i]
			entryByExercise[entry.ExerciseID] = entry
			if entry.Position > nextEntryPosition {
				nextEntryPosition = entry.Position
			}
		}
		type newEntry struct {
			ID         string
			WorkoutID  string
			ExerciseID string
			Position   int
			CreatedAt  int64
			UpdatedAt  int64
		}
		var newEntries []newEntry
		for _, item := range bundle.Exercises {
			orig := jsonutil.AsString(item.Raw["exerciseId"])
			exerciseID := orig
			if mapped, ok := remap[orig]; ok {
				exerciseID = mapped
			}
			if _, exists := entryByExercise[exerciseID]; exists {
				continue
			}
			nextEntryPosition++
			candidate, _ := item.ID.(string)
			entryID := ""
			if candidate != "" && !knownEntryIDs[candidate] {
				entryID = candidate
			} else {
				entryID = uuid.NewString()
			}
			knownEntryIDs[entryID] = true
			position := nextEntryPosition
			if p, exists := item.Raw["position"]; exists && p != nil {
				if n, ok := jsonutil.AsInt(p); ok {
					position = n
				}
			} else {
				position = nextEntryPosition
			}
			ne := newEntry{entryID, workoutID, exerciseID, position, now, now}
			newEntries = append(newEntries, ne)
			entryByExercise[exerciseID] = &sqlc.WorkoutExercise{
				ID: ne.ID, WorkoutID: ne.WorkoutID, ExerciseID: ne.ExerciseID,
				Position: ne.Position, CreatedAt: ne.CreatedAt, UpdatedAt: ne.UpdatedAt,
			}
		}
		for _, ne := range newEntries {
			if err := s.Store.InsertWorkoutExerciseIgnoreConflict(ctx, sqlc.InsertWorkoutExerciseIgnoreConflictParams{
				ID: ne.ID, WorkoutID: ne.WorkoutID, ExerciseID: ne.ExerciseID,
				Position: ne.Position, CreatedAt: ne.CreatedAt, UpdatedAt: ne.UpdatedAt,
			}); err != nil {
				return nil, err
			}
		}
		allSets, err := s.Store.ListSetsByWorkoutIDAll(ctx, workoutID)
		if err != nil {
			return nil, err
		}
		setsByExercise := map[string][]sqlc.Set{}
		for _, set := range allSets {
			setsByExercise[set.ExerciseID] = append(setsByExercise[set.ExerciseID], set)
		}
		type newSet struct {
			ID         string
			WorkoutID  string
			ExerciseID string
			Position   int
			WeightKg   float64
			Reps       int
			CreatedAt  int64
			UpdatedAt  int64
		}
		var newSets []newSet
		for _, item := range bundle.Exercises {
			orig := jsonutil.AsString(item.Raw["exerciseId"])
			exerciseID := orig
			if mapped, ok := remap[orig]; ok {
				exerciseID = mapped
			}
			exerciseSets := append([]sqlc.Set{}, setsByExercise[exerciseID]...)
			nextPosition := 0
			for _, set := range exerciseSets {
				if set.Position > nextPosition {
					nextPosition = set.Position
				}
			}
			for _, setValue := range item.Sets {
				setID := jsonutil.AsString(setValue["id"])
				if deletedSetIDSet[setID] {
					continue
				}
				existingSet := existingSetByID[setID]
				if existingSet != nil && existingSet.DeletedAt != nil {
					continue
				}
				weightF, _ := jsonutil.AsFloat(setValue["weight"])
				repsF, _ := jsonutil.AsFloat(setValue["reps"])
				repsI := int(repsF)
				if existingSet != nil && setOwnerByID[setID] == userID &&
					existingSet.WorkoutID == workoutID && existingSet.ExerciseID == exerciseID {
					samePosition := true
					if rawPos, exists := setValue["position"]; exists && rawPos != nil {
						if n, ok := jsonutil.AsInt(rawPos); ok {
							samePosition = n == existingSet.Position
						}
					}
					if existingSet.WeightKg == weightF && existingSet.Reps == repsI && samePosition {
						continue
					}
					canApply := true
					if rawUpd, exists := setValue["updatedAt"]; exists && rawUpd != nil {
						if f, ok := jsonutil.AsFloat(rawUpd); ok {
							canApply = f >= float64(existingSet.UpdatedAt)
						}
					}
					if canApply {
						position := existingSet.Position
						if rawPos, exists := setValue["position"]; exists && rawPos != nil {
							if n, ok := jsonutil.AsInt(rawPos); ok {
								position = n
							}
						}
						updatedAt := intOrNowValue(setValue["updatedAt"], now)
						if err := s.Store.UpdateSetSync(ctx, sqlc.UpdateSetSyncParams{
							ID: existingSet.ID, Position: position, WeightKg: weightF,
							Reps: repsI, UpdatedAt: updatedAt,
						}); err != nil {
							return nil, err
						}
					}
					continue
				}
				createdAt := intOrNowValue(setValue["createdAt"], now)
				updatedAt := intOrNowValue(setValue["updatedAt"], now)
				if existingSet != nil {
					nextPosition++
					newSets = append(newSets, newSet{
						ID: exercises.DeterministicID("set", userID, workoutID, setID,
							jsNumberString(setValue["weight"]), jsNumberString(setValue["reps"])),
						WorkoutID: workoutID, ExerciseID: exerciseID, Position: nextPosition,
						WeightKg: weightF, Reps: repsI, CreatedAt: createdAt, UpdatedAt: updatedAt,
					})
					continue
				}
				nextPosition++
				position := nextPosition
				if rawPos, exists := setValue["position"]; exists && rawPos != nil {
					if n, ok := jsonutil.AsInt(rawPos); ok {
						position = n
					}
				}
				newSets = append(newSets, newSet{
					ID: setID, WorkoutID: workoutID, ExerciseID: exerciseID, Position: position,
					WeightKg: weightF, Reps: repsI, CreatedAt: createdAt, UpdatedAt: updatedAt,
				})
			}
		}
		for _, ns := range newSets {
			if err := s.Store.InsertSetIgnoreConflict(ctx, sqlc.InsertSetIgnoreConflictParams{
				ID: ns.ID, WorkoutID: ns.WorkoutID, ExerciseID: ns.ExerciseID,
				Position: ns.Position, WeightKg: ns.WeightKg, Reps: ns.Reps,
				CreatedAt: ns.CreatedAt, UpdatedAt: ns.UpdatedAt,
			}); err != nil {
				return nil, err
			}
		}
	}
	for _, exerciseID := range exercises.UniqueStrings(stringList(payload["deletedExerciseIds"])) {
		if err := s.Store.DeactivateOwnedExercise(ctx, sqlc.DeactivateOwnedExerciseParams{
			ID: exerciseID, OwnerID: &userID, UpdatedAt: timeutil.NowMS(),
		}); err != nil {
			return nil, err
		}
	}
	if err := s.syncNutrition(ctx, userID, payload); err != nil {
		return nil, err
	}
	return s.GetFullSyncState(ctx, userID)
}

func intOrNowValue(v any, now int64) int64 {
	if v == nil {
		return now
	}
	if f, ok := jsonutil.AsFloat(v); ok && f != 0 {
		return int64(f)
	}
	return now
}

func (s *Service) GetFullSyncState(ctx context.Context, userID string) (map[string]any, error) {
	workoutRows, err := s.Store.ListAllWorkoutsForUser(ctx, userID)
	if err != nil {
		return nil, err
	}
	uid := userID
	customRows, err := s.Store.ListCustomExercisesByOwner(ctx, &uid)
	if err != nil {
		return nil, err
	}
	bundles, err := s.Workouts.AssembleBundles(ctx, userID, workoutRows, true)
	if err != nil {
		return nil, err
	}
	customIDs := make([]string, 0, len(customRows))
	for _, row := range customRows {
		customIDs = append(customIDs, row.ID)
	}
	secondary, err := s.Exercises.LoadSecondaryGroups(ctx, customIDs)
	if err != nil {
		return nil, err
	}
	refRows, err := s.Exercises.LoadExerciseRows(ctx, customIDs, userID)
	if err != nil {
		return nil, err
	}
	customExercises := make([]map[string]any, 0, len(customRows))
	for _, row := range customRows {
		var ref any
		if refRow, ok := refRows[row.ID]; ok {
			ref = exercises.ToExerciseRef(refRow, secondary[row.ID])
		} else {
			sec := []map[string]any{}
			var target any
			if row.TargetID != nil && *row.TargetID != "" {
				target = map[string]any{"id": *row.TargetID, "label_ru": *row.TargetID}
			}
			ref = map[string]any{
				"id": row.ID, "name_ru": row.NameRu, "name_en": row.NameEn,
				"primary_muscle_group":    map[string]any{"id": row.PrimaryMuscleGroupID, "label_ru": row.PrimaryMuscleGroupID},
				"secondary_muscle_groups": sec,
				"equipment":               map[string]any{"id": row.EquipmentID, "label_ru": row.EquipmentID, "kind": "other"},
				"category":                map[string]any{"id": row.CategoryID, "label_ru": row.CategoryID},
				"target":                  target,
			}
		}
		secondaryIDs := make([]string, 0, len(secondary[row.ID]))
		for _, item := range secondary[row.ID] {
			secondaryIDs = append(secondaryIDs, jsonutil.AsString(item["id"]))
		}
		targetOut := ""
		if row.TargetID != nil {
			targetOut = *row.TargetID
		}
		var instructions any = []any{}
		if row.InstructionsRu != nil && *row.InstructionsRu != "" {
			var parsed any
			if err := json.Unmarshal([]byte(*row.InstructionsRu), &parsed); err == nil {
				instructions = parsed
			}
		}
		value := map[string]any{
			"id": row.ID, "source": "custom", "name": row.NameEn, "nameRu": row.NameRu,
			"category": row.CategoryID, "equipment": row.EquipmentID, "target": targetOut,
			"muscleGroup": row.PrimaryMuscleGroupID, "secondaryMuscles": secondaryIDs,
			"instructionStepsRu": instructions, "isActive": row.IsActive,
			"searchText": row.SearchText, "createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
			"exerciseRef": ref,
		}
		if row.DatasetID != nil && *row.DatasetID != "" {
			value["datasetId"] = *row.DatasetID
		}
		if row.MediaUrl != nil && *row.MediaUrl != "" {
			value["mediaUrl"] = *row.MediaUrl
		}
		if row.Attribution != nil && *row.Attribution != "" {
			value["attribution"] = *row.Attribution
		}
		customExercises = append(customExercises, value)
	}
	foodRows, err := s.Store.ListAllFoodItemsByOwner(ctx, userID)
	if err != nil {
		return nil, err
	}
	foodItems := make([]map[string]any, 0, len(foodRows))
	for _, row := range foodRows {
		foodItems = append(foodItems, nutrition.FoodItemSyncValue(row))
	}
	mealRows, err := s.Store.ListAllMealsForUser(ctx, userID)
	if err != nil {
		return nil, err
	}
	mealBundles, err := s.Nutrition.AssembleMealBundles(ctx, userID, mealRows, true)
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"workouts": bundles, "customExercises": customExercises,
		"foodItems": foodItems, "meals": mealBundles, "syncedAt": timeutil.NowMS(),
	}, nil
}
