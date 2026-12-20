package main

import (
	"crypto/sha256"

	"encoding/json"

	"fmt"
	"strings"

	"github.com/google/uuid"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

var muscleGroupsFallback = map[string]string{
	"chest": "chest", "back": "back", "shoulders": "shoulders",
	"biceps": "upper arms", "triceps": "upper arms", "forearms": "lower arms",
	"core": "waist", "quads": "upper legs", "hamstrings": "upper legs",
	"glutes": "upper legs", "calves": "lower legs",
}

func jsNumberString(v any) string {
	f, ok := asFloat(v)
	if !ok {
		return asString(v)
	}
	if f == float64(int64(f)) {
		return fmt.Sprintf("%d", int64(f))
	}
	return strings.TrimRight(strings.TrimRight(fmt.Sprintf("%.10f", f), "0"), ".")
}

func deterministicID(parts ...string) string {
	sum := sha256.Sum256([]byte(strings.Join(parts, "\x00")))
	data := make([]byte, 16)
	copy(data, sum[:16])
	data[6] = (data[6] & 0x0F) | 0x40
	data[8] = (data[8] & 0x3F) | 0x80
	return uuid.UUID(data).String()
}

func mergeNotes(server, client *string) *string {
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

func numberValue(v any) (any, bool) {
	switch x := v.(type) {
	case bool:
		return nil, false
	case float64:
		return x, true
	case float32:
		return float64(x), true
	case int:
		return x, true
	case int64:
		return x, true
	case json.Number:
		f, err := x.Float64()
		if err == nil {
			return f, true
		}
	}
	return nil, false
}

func normalizeIncomingWorkout(db *gorm.DB, input map[string]any) (*syncBundle, error) {
	workout := asMap(input["workout"])
	workoutID, ok := workout["id"].(string)
	if !ok || workoutID == "" {
		return nil, toolErr("INVALID_INPUT", "The workout has no id.")
	}
	if !isDateKey(workout["date"]) {
		return nil, toolErr("INVALID_INPUT", "Invalid workout date "+workoutID+": YYYY-MM-DD")
	}
	seenExercises := map[string]bool{}
	var exercises []syncExercise
	rawExercises := asSlice(input["exercises"])
	for _, exRaw := range rawExercises {
		item := asMap(exRaw)
		exerciseID, ok := item["exerciseId"].(string)
		if !ok || exerciseID == "" {
			return nil, toolErr("INVALID_INPUT", "The exercise has no exerciseId.")
		}
		if seenExercises[exerciseID] {
			return nil, toolErr("INVALID_INPUT", "Exercise "+exerciseID+" appears twice in the workout; merge the sets.")
		}
		seenExercises[exerciseID] = true
		seenSets := map[string]bool{}
		var sets []map[string]any
		for _, setRaw := range asSlice(item["sets"]) {
			setValue := asMap(setRaw)
			setID, ok := setValue["id"].(string)
			if !ok || setID == "" {
				return nil, toolErr("INVALID_INPUT", "The set has no id.")
			}
			if seenSets[setID] {
				return nil, toolErr("INVALID_INPUT", "Set "+setID+" appears twice.")
			}
			seenSets[setID] = true
			weight, okW := numberValue(setValue["weight"])
			reps, okR := numberValue(setValue["reps"])
			if !okW || !okR {
				return nil, toolErr("INVALID_INPUT", "Set weight and reps are required.")
			}
			repsFloat, _ := asFloat(reps)
			if err := validateSet(map[string]any{"weight": weight, "reps": float64(int(repsFloat))}); err != nil {
				return nil, err
			}
			sets = append(sets, setValue)
		}
		exercises = append(exercises, syncExercise{ID: item["id"], Sets: sets, Raw: item})
	}
	return &syncBundle{Workout: workout, Exercises: exercises}, nil
}

type syncLookups struct {
	equipmentIds map[string]bool
	categoryIds  map[string]bool
	targetIds    map[string]bool
	groupIds     map[string]bool
}

func loadSyncLookups(tx *gorm.DB) (syncLookups, error) {
	l := syncLookups{
		equipmentIds: map[string]bool{}, categoryIds: map[string]bool{},
		targetIds: map[string]bool{}, groupIds: map[string]bool{},
	}
	var ids []string
	if err := tx.Model(&Equipment{}).Pluck("id", &ids).Error; err != nil {
		return l, err
	}
	for _, id := range ids {
		l.equipmentIds[id] = true
	}
	ids = nil
	if err := tx.Model(&ExerciseCategory{}).Pluck("id", &ids).Error; err != nil {
		return l, err
	}
	for _, id := range ids {
		l.categoryIds[id] = true
	}
	ids = nil
	if err := tx.Model(&ExerciseTarget{}).Pluck("id", &ids).Error; err != nil {
		return l, err
	}
	for _, id := range ids {
		l.targetIds[id] = true
	}
	ids = nil
	if err := tx.Model(&MuscleGroup{}).Pluck("id", &ids).Error; err != nil {
		return l, err
	}
	for _, id := range ids {
		l.groupIds[id] = true
	}
	return l, nil
}

func normalizeEquipment(value string, l syncLookups) string {
	loadCatalogDefs()
	if value != "" && l.equipmentIds[value] {
		return value
	}
	normalized := normalizeText(value)
	for _, candidate := range catalogDefs.EquipmentOrder {
		if normalizeText(candidate) == normalized && l.equipmentIds[candidate] {
			return candidate
		}
	}
	return "body weight"
}

func chooseCategory(category, groupID string, l syncLookups) string {
	if category != "" && l.categoryIds[category] {
		return category
	}
	if mapped, ok := muscleGroupsFallback[groupID]; ok && l.categoryIds[mapped] {
		return mapped
	}
	if l.categoryIds["waist"] {
		return "waist"
	}
	for id := range l.categoryIds {
		return id
	}
	return "waist"
}

func insertExerciseExtras(tx *gorm.DB, exerciseID, userID, aliasRu, nameRu string, secondary []string) error {
	var aliases []string
	for _, v := range []string{aliasRu, nameRu} {
		if v != "" && !containsString(aliases, v) {
			aliases = append(aliases, v)
		}
	}
	for _, alias := range aliases {
		locale := "en"
		if cyrillicRe.MatchString(alias) {
			locale = "ru"
		}
		uid := userID
		row := ExerciseAlias{
			ID: uuid.NewString(), ExerciseID: exerciseID, Alias: alias,
			NormalizedAlias: normalizeText(alias), Locale: locale, UserID: &uid, Source: "user",
		}
		if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&row).Error; err != nil {
			return err
		}
	}
	for i, gid := range secondary {
		row := ExerciseSecondaryMuscleGroup{ExerciseID: exerciseID, MuscleGroupID: gid, Position: i + 1}
		if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&row).Error; err != nil {
			return err
		}
	}
	return nil
}

func pyStrOr(m map[string]any, key, fallback string) string {
	if v, ok := m[key]; ok {
		if s, okS := v.(string); okS && s != "" {
			return s
		}
	}
	return fallback
}

func intOrNow(v any, now int64) int64 {
	if v == nil {
		return now
	}
	if f, ok := asFloat(v); ok && f != 0 {
		return int64(f)
	}
	return now
}

func isFalseStrict(v any) bool {
	b, ok := v.(bool)
	return ok && !b
}

func mergeCustomExercises(tx *gorm.DB, userID string, incoming []any) (map[string]string, error) {
	lookups, err := loadSyncLookups(tx)
	if err != nil {
		return nil, err
	}
	remap := map[string]string{}
	now := nowMS()
	var ids []string
	for _, raw := range incoming {
		item := asMap(raw)
		if id, ok := item["id"].(string); ok && id != "" {
			ids = append(ids, id)
		}
	}
	ids = uniqueStrings(ids)
	existingByID := map[string]*Exercise{}
	for _, part := range chunkStrings(ids, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []Exercise
		if err := tx.Where("id IN ?", part).Find(&rows).Error; err != nil {
			return nil, err
		}
		for i := range rows {
			existingByID[rows[i].ID] = &rows[i]
		}
	}
	for _, raw := range incoming {
		item := asMap(raw)
		itemID, ok := item["id"].(string)
		name, okName := item["name"].(string)
		if !ok || itemID == "" || !okName || name == "" {
			continue
		}
		existing := existingByID[itemID]
		existingName := ""
		if existing != nil {
			src := existing.NameRu
			if src == "" {
				src = existing.NameEn
			}
			existingName = normalizeText(src)
		}
		incomingNameRaw := pyStrOr(item, "nameRu", name)
		incomingName := normalizeText(incomingNameRaw)
		canReuse := false
		if existing == nil {
			canReuse = true
		} else {
			ownerMatches := existing.OwnerID != nil && *existing.OwnerID == userID || existing.OwnerID == nil
			nameMatches := existingName == "" || existingName == incomingName
			canReuse = ownerMatches && nameMatches
		}
		targetID := itemID
		if existing != nil && !canReuse {
			targetID = deterministicID("exercise", userID, itemID, incomingName)
			remap[itemID] = targetID
		}
		if existing != nil && canReuse && (existing.OwnerID == nil || *existing.OwnerID != userID) {
			targetID = deterministicID("exercise", userID, itemID, incomingName)
			remap[itemID] = targetID
		}
		category := pyStrOr(item, "category", "")
		equipment := pyStrOr(item, "equipment", "body weight")
		target := pyStrOr(item, "target", "")
		pyOrEmpty := func(key string) string {
			if s, ok := item[key].(string); ok {
				return s
			}
			return ""
		}
		muscleGroup := pyStrOr(item, "muscleGroup", "")
		secondaryInput := asSlice(item["secondaryMuscles"])
		secondaryStrings := make([]string, 0, len(secondaryInput))
		for _, v := range secondaryInput {
			if s, ok := v.(string); ok {
				secondaryStrings = append(secondaryStrings, s)
			}
		}
		rawEx := ExerciseData{
			Name: name, NameRu: incomingNameRaw, Category: category,
			Equipment: equipment, Target: target,
			SecondaryMuscles: secondaryStrings,
		}
		primary := ""
		if muscleGroup != "" && lookups.groupIds[muscleGroup] {
			primary = muscleGroup
		} else {
			primary = resolveExerciseMuscleGroup(rawEx)
		}
		secondary := secondaryMuscleGroups(rawEx, primary)
		cat := chooseCategory(category, primary, lookups)
		equipmentID := normalizeEquipment(equipment, lookups)
		var targetIDVal *string
		if target != "" && lookups.targetIds[target] {
			t := target
			targetIDVal = &t
		}
		aliasRu := ""
		if v, ok := item["aliasRu"].(string); ok {
			aliasRu = strings.TrimSpace(v)
		}
		if aliasRu == "" {
			if a, ok := getAlias(name); ok {
				aliasRu = a
			}
		}
		nameRu := ""
		if v, ok := item["nameRu"].(string); ok && v != "" {
			nameRu = v
		}
		if nameRu == "" {
			nameRu = aliasRu
		}
		if nameRu == "" {
			nameRu = name
		}
		nameRu = strings.TrimSpace(nameRu)
		var instructions []any
		if v, ok := item["instructionStepsRu"]; ok && truthy(v) {
			if sl, okS := v.([]any); okS {
				instructions = sl
			}
		}
		if instructions == nil {
			instructions = []any{}
		}
		instructionsRaw, _ := json.Marshal(instructions)
		var mediaURL *string
		if v, ok := item["mediaUrl"]; ok && v != nil {
			if s, okS := v.(string); okS {
				mediaURL = &s
			}
		}
		var attribution *string
		if v, ok := item["attribution"]; ok {
			if s, okS := v.(string); okS {
				attribution = &s
			}
		}
		isActive := !isFalseStrict(item["isActive"])
		updatedAt := intOrNow(item["updatedAt"], now)
		createdAt := intOrNow(item["createdAt"], now)
		rawNameRu := pyOrEmpty("nameRu")
		alreadyOwned := existing != nil && existing.OwnerID != nil && *existing.OwnerID == userID && canReuse
		if alreadyOwned {
			incomingUpdated, _ := asInt64(item["updatedAt"])
			if item["updatedAt"] == nil {
				incomingUpdated = 0
			}
			if incomingUpdated <= existing.UpdatedAt {
				continue
			}
			if err := tx.Model(&Exercise{}).Where("id = ?", existing.ID).Updates(map[string]any{
				"name_en": name, "name_ru": nameRu,
				"search_text":             buildSearchText(name, nameRu, aliasRu),
				"primary_muscle_group_id": primary, "equipment_id": equipmentID,
				"category_id": cat, "target_id": targetIDVal,
				"instructions_ru": string(instructionsRaw), "media_url": mediaURL,
				"attribution": attribution, "is_active": isActive, "updated_at": updatedAt,
			}).Error; err != nil {
				return nil, err
			}
			if err := tx.Where("exercise_id = ?", existing.ID).Delete(&ExerciseSecondaryMuscleGroup{}).Error; err != nil {
				return nil, err
			}
			if err := insertExerciseExtras(tx, existing.ID, userID, aliasRu, rawNameRu, secondary); err != nil {
				return nil, err
			}
			continue
		}
		// Insert custom exercise (ignore conflict).
		var ownerID *string
		uid := userID
		ownerID = &uid
		var datasetID *string
		instr := string(instructionsRaw)
		row := Exercise{
			ID: targetID, DatasetID: datasetID, OwnerID: ownerID, NameEn: name, NameRu: nameRu,
			SearchText: buildSearchText(name, nameRu, aliasRu), PrimaryMuscleGroupID: primary,
			EquipmentID: equipmentID, CategoryID: cat, TargetID: targetIDVal,
			InstructionsRu: &instr, MediaURL: mediaURL, Attribution: attribution,
			IsCustom: true, IsActive: isActive, CreatedAt: createdAt, UpdatedAt: updatedAt,
		}
		if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&row).Error; err != nil {
			return nil, err
		}
		if err := insertExerciseExtras(tx, targetID, userID, aliasRu, rawNameRu, secondary); err != nil {
			return nil, err
		}
	}
	return remap, nil
}

func applyWorkoutDeletions(tx *gorm.DB, userID string, ids []string) error {
	if len(ids) == 0 {
		return nil
	}
	now := nowMS()
	for _, part := range chunkStrings(ids, 50) {
		if len(part) == 0 {
			continue
		}
		if err := tx.Model(&Workout{}).
			Where("id IN ? AND user_id = ? AND deleted_at IS NULL", part, userID).
			Updates(map[string]any{"deleted_at": now, "updated_at": now}).Error; err != nil {
			return err
		}
	}
	return nil
}

func applySetDeletions(tx *gorm.DB, ids []string) error {
	if len(ids) == 0 {
		return nil
	}
	now := nowMS()
	for _, part := range chunkStrings(ids, 50) {
		if len(part) == 0 {
			continue
		}
		if err := tx.Model(&SetEntry{}).
			Where("id IN ? AND deleted_at IS NULL", part).
			Updates(map[string]any{"deleted_at": now, "updated_at": now}).Error; err != nil {
			return err
		}
	}
	return nil
}

func applyExerciseDeletions(tx *gorm.DB, userID string, ids []string) error {
	if len(ids) == 0 {
		return nil
	}
	unique := uniqueStrings(ids)
	for _, part := range chunkStrings(unique, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []Exercise
		if err := tx.Where("id IN ? AND owner_id = ?", part, userID).Find(&rows).Error; err != nil {
			return err
		}
		for _, row := range rows {
			if !row.IsActive {
				continue
			}
			if err := tx.Model(&Exercise{}).Where("id = ?", row.ID).Updates(map[string]any{
				"is_active": false, "updated_at": nowMS(),
			}).Error; err != nil {
				return err
			}
		}
	}
	return nil
}

func stringList(v any) []string {
	sl := asSlice(v)
	out := make([]string, 0, len(sl))
	for _, item := range sl {
		if s, ok := item.(string); ok {
			out = append(out, s)
		} else if item != nil {
			// Non-string ids are rejected by the shape validator; keep a best effort.
			out = append(out, asString(item))
		}
	}
	return out
}

func syncAll(tx *gorm.DB, userID string, payload map[string]any) (map[string]any, error) {
	if _, err := getOrCreateProfile(tx, userID); err != nil {
		return nil, err
	}
	rawWorkouts := asSlice(payload["workouts"])
	incomingWorkouts := make([]*syncBundle, 0, len(rawWorkouts))
	for _, raw := range rawWorkouts {
		b, err := normalizeIncomingWorkout(tx, asMap(raw))
		if err != nil {
			return nil, err
		}
		incomingWorkouts = append(incomingWorkouts, b)
	}
	seenWorkoutIDs := map[string]bool{}
	for _, bundle := range incomingWorkouts {
		wid := asString(bundle.Workout["id"])
		if seenWorkoutIDs[wid] {
			return nil, toolErr("INVALID_INPUT", "Workout "+wid+" appears twice in the request; send it as a single bundle.")
		}
		seenWorkoutIDs[wid] = true
	}
	workoutIDs := make([]string, 0, len(incomingWorkouts))
	for _, b := range incomingWorkouts {
		workoutIDs = append(workoutIDs, asString(b.Workout["id"]))
	}
	var existingRows []Workout
	for _, part := range chunkStrings(workoutIDs, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []Workout
		if err := tx.Where("id IN ?", part).Find(&rows).Error; err != nil {
			return nil, err
		}
		existingRows = append(existingRows, rows...)
	}
	for _, row := range existingRows {
		if row.UserID != userID {
			return nil, &ToolError{
				Code:    "WORKOUT_ID_CONFLICT",
				Message: "Workout " + row.ID + " already belongs to another user.",
				Hint:    "Importing another user's workout is not allowed. Change the id or clear local data.",
			}
		}
	}
	deletedWorkoutIDs := uniqueStrings(stringList(payload["deletedWorkoutIds"]))
	var deletionRows []Workout
	for _, part := range chunkStrings(deletedWorkoutIDs, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []Workout
		if err := tx.Where("id IN ?", part).Find(&rows).Error; err != nil {
			return nil, err
		}
		deletionRows = append(deletionRows, rows...)
	}
	for _, row := range deletionRows {
		if row.UserID != userID {
			return nil, &ToolError{
				Code:    "WORKOUT_ID_CONFLICT",
				Message: "Workout " + row.ID + " already belongs to another user.",
				Hint:    "Deleting another user's workouts is not allowed.",
			}
		}
	}
	deletedSetIDs := uniqueStrings(stringList(payload["deletedSetIds"]))
	var setDeletionRows []struct {
		ID     string `gorm:"column:id"`
		UserID string `gorm:"column:user_id"`
	}
	for _, part := range chunkStrings(deletedSetIDs, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []struct {
			ID     string `gorm:"column:id"`
			UserID string `gorm:"column:user_id"`
		}
		if err := tx.Table("sets AS s").Select("s.id, w.user_id").
			Joins("JOIN workouts AS w ON w.id = s.workout_id").
			Where("s.id IN ?", part).Scan(&rows).Error; err != nil {
			return nil, err
		}
		setDeletionRows = append(setDeletionRows, rows...)
	}
	for _, row := range setDeletionRows {
		if row.UserID != userID {
			return nil, &ToolError{
				Code:    "SET_ID_CONFLICT",
				Message: "Set " + row.ID + " belongs to another user's workout.",
				Hint:    "Deleting another user's sets is not allowed.",
			}
		}
	}
	if err := applyWorkoutDeletions(tx, userID, deletedWorkoutIDs); err != nil {
		return nil, err
	}
	if err := applySetDeletions(tx, deletedSetIDs); err != nil {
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
		wid := asString(b.Workout["id"])
		if !deletedWorkoutIDSet[wid] && !alreadyDeleted[wid] {
			activeIncoming = append(activeIncoming, b)
		}
	}
	remap, err := mergeCustomExercises(tx, userID, asSlice(payload["customExercises"]))
	if err != nil {
		return nil, err
	}
	existingByID := map[string]*Workout{}
	for i := range existingRows {
		existingByID[existingRows[i].ID] = &existingRows[i]
	}
	var allExerciseIDsOrder []string
	allExerciseIDs := map[string]bool{}
	for _, bundle := range activeIncoming {
		for _, item := range bundle.Exercises {
			orig := asString(item.Raw["exerciseId"])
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
	knownIDs := map[string]bool{}
	for _, part := range chunkStrings(allExerciseIDsOrder, 50) {
		if len(part) == 0 {
			continue
		}
		var ids []string
		if err := tx.Model(&Exercise{}).Where("id IN ?", part).Pluck("id", &ids).Error; err != nil {
			return nil, err
		}
		for _, id := range ids {
			knownIDs[id] = true
		}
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
		return nil, toolErr("INVALID_INPUT", "Unknown exercises: "+strings.Join(shown, ", ")+". Pass them in customExercises.")
	}
	var incomingSetIDs []string
	seenSet := map[string]bool{}
	for _, bundle := range activeIncoming {
		for _, item := range bundle.Exercises {
			for _, sv := range item.Sets {
				id := asString(sv["id"])
				if !seenSet[id] {
					seenSet[id] = true
					incomingSetIDs = append(incomingSetIDs, id)
				}
			}
		}
	}
	existingSetByID := map[string]*SetEntry{}
	setOwnerByID := map[string]string{}
	for _, part := range chunkStrings(incomingSetIDs, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []struct {
			SetEntry
			WUserID string `gorm:"column:w_user_id"`
		}
		// Explicit scan avoids ambiguous id columns.
		var rawRows []struct {
			ID         string  `gorm:"column:id"`
			WorkoutID  string  `gorm:"column:workout_id"`
			ExerciseID string  `gorm:"column:exercise_id"`
			Position   int     `gorm:"column:position"`
			WeightKg   float64 `gorm:"column:weight_kg"`
			Reps       int     `gorm:"column:reps"`
			CreatedAt  int64   `gorm:"column:created_at"`
			UpdatedAt  int64   `gorm:"column:updated_at"`
			DeletedAt  *int64  `gorm:"column:deleted_at"`
			WUserID    string  `gorm:"column:w_user_id"`
		}
		_ = rows
		if err := tx.Table("sets AS s").
			Select("s.id, s.workout_id, s.exercise_id, s.position, s.weight_kg, s.reps, s.created_at, s.updated_at, s.deleted_at, w.user_id AS w_user_id").
			Joins("JOIN workouts AS w ON w.id = s.workout_id").
			Where("s.id IN ?", part).Scan(&rawRows).Error; err != nil {
			return nil, err
		}
		for i := range rawRows {
			row := rawRows[i]
			set := &SetEntry{
				ID: row.ID, WorkoutID: row.WorkoutID, ExerciseID: row.ExerciseID,
				Position: row.Position, WeightKg: row.WeightKg, Reps: row.Reps,
				CreatedAt: row.CreatedAt, UpdatedAt: row.UpdatedAt, DeletedAt: row.DeletedAt,
			}
			existingSetByID[set.ID] = set
			setOwnerByID[set.ID] = row.WUserID
		}
	}
	var incomingEntryIDs []string
	seenEntry := map[string]bool{}
	for _, bundle := range activeIncoming {
		for _, item := range bundle.Exercises {
			if s, ok := item.ID.(string); ok && s != "" && !seenEntry[s] {
				seenEntry[s] = true
				incomingEntryIDs = append(incomingEntryIDs, s)
			}
		}
	}
	knownEntryIDs := map[string]bool{}
	for _, part := range chunkStrings(incomingEntryIDs, 50) {
		if len(part) == 0 {
			continue
		}
		var ids []string
		if err := tx.Model(&WorkoutExercise{}).Where("id IN ?", part).Pluck("id", &ids).Error; err != nil {
			return nil, err
		}
		for _, id := range ids {
			knownEntryIDs[id] = true
		}
	}
	now := nowMS()
	for _, bundle := range activeIncoming {
		incoming := bundle.Workout
		workoutID := asString(incoming["id"])
		existing := existingByID[workoutID]
		if existing == nil {
			var notePtr *string
			if s, ok := incoming["note"]; ok {
				if str, okS := s.(string); okS && str != "" {
					v := str
					notePtr = &v
				}
			}
			mergedNote := mergeNotes(nil, notePtr)
			workoutRow := Workout{
				ID: workoutID, UserID: userID, Date: asString(incoming["date"]),
				StartTime: stringPtrIf(incoming["startTime"]), EndTime: stringPtrIf(incoming["endTime"]),
				Note: mergedNote, CreatedAt: intOrNow(incoming["createdAt"], now),
				UpdatedAt: intOrNow(incoming["updatedAt"], now), Source: "web",
			}
			if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&workoutRow).Error; err != nil {
				return nil, err
			}
			existing = &workoutRow
			existingByID[workoutID] = existing
		} else {
			incomingUpdatedRaw, hasUpdated := incoming["updatedAt"]
			incomingIsNewer := !hasUpdated || incomingUpdatedRaw == nil
			if !incomingIsNewer {
				if f, ok := asFloat(incomingUpdatedRaw); ok {
					incomingIsNewer = f > float64(existing.UpdatedAt)
				}
			}
			date := existing.Date
			if incomingIsNewer {
				date = asString(incoming["date"])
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
			note := mergeNotes(existing.Note, incomingNote)
			changed := !ptrEqual(note, existing.Note) || date != existing.Date ||
				!ptrEqual(startTime, existing.StartTime) || !ptrEqual(endTime, existing.EndTime)
			if changed {
				if err := tx.Model(&Workout{}).Where("id = ?", existing.ID).Updates(map[string]any{
					"date": date, "note": note, "start_time": startTime,
					"end_time": endTime, "updated_at": now,
				}).Error; err != nil {
					return nil, err
				}
				existing.Date = date
				existing.Note = note
				existing.StartTime = startTime
				existing.EndTime = endTime
				existing.UpdatedAt = now
			}
		}
		var existingEntries []WorkoutExercise
		if err := tx.Where("workout_id = ?", workoutID).Find(&existingEntries).Error; err != nil {
			return nil, err
		}
		entryByExercise := map[string]*WorkoutExercise{}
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
			orig := asString(item.Raw["exerciseId"])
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
				if n, ok := asInt(p); ok {
					position = n
				}
			} else {
				position = nextEntryPosition
			}
			ne := newEntry{entryID, workoutID, exerciseID, position, now, now}
			newEntries = append(newEntries, ne)
			entryByExercise[exerciseID] = &WorkoutExercise{
				ID: ne.ID, WorkoutID: ne.WorkoutID, ExerciseID: ne.ExerciseID,
				Position: ne.Position, CreatedAt: ne.CreatedAt, UpdatedAt: ne.UpdatedAt,
			}
		}
		for _, ne := range newEntries {
			row := WorkoutExercise{
				ID: ne.ID, WorkoutID: ne.WorkoutID, ExerciseID: ne.ExerciseID,
				Position: ne.Position, CreatedAt: ne.CreatedAt, UpdatedAt: ne.UpdatedAt,
			}
			if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&row).Error; err != nil {
				return nil, err
			}
		}
		var allSets []SetEntry
		if err := tx.Where("workout_id = ?", workoutID).Find(&allSets).Error; err != nil {
			return nil, err
		}
		setsByExercise := map[string][]SetEntry{}
		for _, s := range allSets {
			setsByExercise[s.ExerciseID] = append(setsByExercise[s.ExerciseID], s)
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
			orig := asString(item.Raw["exerciseId"])
			exerciseID := orig
			if mapped, ok := remap[orig]; ok {
				exerciseID = mapped
			}
			exerciseSets := append([]SetEntry{}, setsByExercise[exerciseID]...)
			nextPosition := 0
			for _, s := range exerciseSets {
				if s.Position > nextPosition {
					nextPosition = s.Position
				}
			}
			for _, setValue := range item.Sets {
				setID := asString(setValue["id"])
				if deletedSetIDSet[setID] {
					continue
				}
				existingSet := existingSetByID[setID]
				if existingSet != nil && existingSet.DeletedAt != nil {
					continue
				}
				weightF, _ := asFloat(setValue["weight"])
				repsF, _ := asFloat(setValue["reps"])
				repsI := int(repsF)
				if existingSet != nil && setOwnerByID[setID] == userID &&
					existingSet.WorkoutID == workoutID && existingSet.ExerciseID == exerciseID {
					samePosition := true
					if rawPos, exists := setValue["position"]; exists && rawPos != nil {
						if n, ok := asInt(rawPos); ok {
							samePosition = n == existingSet.Position
						}
					}
					if existingSet.WeightKg == weightF && existingSet.Reps == repsI && samePosition {
						continue
					}
					canApply := true
					if rawUpd, exists := setValue["updatedAt"]; exists && rawUpd != nil {
						if f, ok := asFloat(rawUpd); ok {
							canApply = f >= float64(existingSet.UpdatedAt)
						}
					}
					if canApply {
						position := existingSet.Position
						if rawPos, exists := setValue["position"]; exists && rawPos != nil {
							if n, ok := asInt(rawPos); ok {
								position = n
							}
						}
						updatedAt := intOrNow(setValue["updatedAt"], now)
						if err := tx.Model(&SetEntry{}).Where("id = ?", existingSet.ID).Updates(map[string]any{
							"position": position, "weight_kg": weightF, "reps": repsI, "updated_at": updatedAt,
						}).Error; err != nil {
							return nil, err
						}
					}
					continue
				}
				createdAt := intOrNow(setValue["createdAt"], now)
				updatedAt := intOrNow(setValue["updatedAt"], now)
				if existingSet != nil {
					nextPosition++
					newSets = append(newSets, newSet{
						ID:        deterministicID("set", userID, workoutID, setID, jsNumberString(setValue["weight"]), jsNumberString(setValue["reps"])),
						WorkoutID: workoutID, ExerciseID: exerciseID, Position: nextPosition,
						WeightKg: weightF, Reps: repsI, CreatedAt: createdAt, UpdatedAt: updatedAt,
					})
					continue
				}
				nextPosition++
				position := nextPosition
				if rawPos, exists := setValue["position"]; exists && rawPos != nil {
					if n, ok := asInt(rawPos); ok {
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
			row := SetEntry{
				ID: ns.ID, WorkoutID: ns.WorkoutID, ExerciseID: ns.ExerciseID,
				Position: ns.Position, WeightKg: ns.WeightKg, Reps: ns.Reps,
				CreatedAt: ns.CreatedAt, UpdatedAt: ns.UpdatedAt,
			}
			if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&row).Error; err != nil {
				return nil, err
			}
		}
	}
	if err := applyExerciseDeletions(tx, userID, stringList(payload["deletedExerciseIds"])); err != nil {
		return nil, err
	}
	return getFullSyncState(tx, userID)
}

func stringPtrIf(v any) *string {
	if v == nil {
		return nil
	}
	if s, ok := v.(string); ok {
		return &s
	}
	return nil
}

func ptrEqual(a, b *string) bool {
	if a == nil || b == nil {
		return a == nil && b == nil
	}
	return *a == *b
}

func getFullSyncState(db *gorm.DB, userID string) (map[string]any, error) {
	var workoutRows []Workout
	if err := db.Where("user_id = ?", userID).Order("date, created_at").Find(&workoutRows).Error; err != nil {
		return nil, err
	}
	var customRows []Exercise
	if err := db.Where("owner_id = ? AND is_custom = ?", userID, true).Order("created_at").Find(&customRows).Error; err != nil {
		return nil, err
	}
	bundles, err := assembleBundles(db, userID, workoutRows, true)
	if err != nil {
		return nil, err
	}
	customIDs := make([]string, 0, len(customRows))
	for _, row := range customRows {
		customIDs = append(customIDs, row.ID)
	}
	secondary, err := loadSecondaryGroups(db, customIDs)
	if err != nil {
		return nil, err
	}
	refRows, err := loadExerciseRows(db, customIDs, userID)
	if err != nil {
		return nil, err
	}
	customExercises := make([]map[string]any, 0, len(customRows))
	for _, row := range customRows {
		var ref any
		if refRow, ok := refRows[row.ID]; ok {
			ref = toExerciseRef(refRow, secondary[row.ID])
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
			secondaryIDs = append(secondaryIDs, asString(item["id"]))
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
		if row.MediaURL != nil && *row.MediaURL != "" {
			value["mediaUrl"] = *row.MediaURL
		}
		if row.Attribution != nil && *row.Attribution != "" {
			value["attribution"] = *row.Attribution
		}
		customExercises = append(customExercises, value)
	}
	return map[string]any{
		"workouts": bundles, "customExercises": customExercises, "syncedAt": nowMS(),
	}, nil
}
