package exercises

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"strings"

	"github.com/google/uuid"

	"gymlog/internal/catalog"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

var muscleGroupsFallback = map[string]string{
	"chest": "chest", "back": "back", "shoulders": "shoulders",
	"biceps": "upper arms", "triceps": "upper arms", "forearms": "lower arms",
	"core": "waist", "quads": "upper legs", "hamstrings": "upper legs",
	"glutes": "upper legs", "calves": "lower legs",
}

func DeterministicID(parts ...string) string {
	sum := sha256.Sum256([]byte(strings.Join(parts, "\x00")))
	data := make([]byte, 16)
	copy(data, sum[:16])
	data[6] = (data[6] & 0x0F) | 0x40
	data[8] = (data[8] & 0x3F) | 0x80
	return uuid.UUID(data).String()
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
	if f, ok := jsonutil.AsFloat(v); ok && f != 0 {
		return int64(f)
	}
	return now
}

func isFalseStrict(v any) bool {
	b, ok := v.(bool)
	return ok && !b
}

type syncLookups struct {
	equipmentIds map[string]bool
	categoryIds  map[string]bool
	targetIds    map[string]bool
	groupIds     map[string]bool
}

func makeSyncLookups(facets Facets) syncLookups {
	l := syncLookups{
		equipmentIds: map[string]bool{}, categoryIds: map[string]bool{},
		targetIds: map[string]bool{}, groupIds: map[string]bool{},
	}
	for _, e := range facets.Equipment {
		l.equipmentIds[e.ID] = true
	}
	for _, c := range facets.Categories {
		l.categoryIds[c.ID] = true
	}
	for _, t := range facets.Targets {
		l.targetIds[t.ID] = true
	}
	for _, g := range facets.MuscleGroups {
		l.groupIds[g.ID] = true
	}
	return l
}

func normalizeEquipment(value string, l syncLookups) string {
	defs := catalog.DefsData()
	if value != "" && l.equipmentIds[value] {
		return value
	}
	normalized := catalog.NormalizeText(value)
	for _, candidate := range defs.EquipmentOrder {
		if catalog.NormalizeText(candidate) == normalized && l.equipmentIds[candidate] {
			return candidate
		}
	}
	return "body weight"
}

func chooseCategory(category, groupID string, l syncLookups, facets Facets) string {
	if category != "" && l.categoryIds[category] {
		return category
	}
	if mapped, ok := muscleGroupsFallback[groupID]; ok && l.categoryIds[mapped] {
		return mapped
	}
	if l.categoryIds["waist"] {
		return "waist"
	}
	for _, c := range facets.Categories {
		return c.ID
	}
	return "waist"
}

func (s *Service) insertExerciseExtras(ctx context.Context, exerciseID, userID, aliasRu, nameRu string, secondary []string) error {
	var aliases []string
	for _, v := range []string{aliasRu, nameRu} {
		if v != "" && !containsString(aliases, v) {
			aliases = append(aliases, v)
		}
	}
	for _, alias := range aliases {
		locale := "en"
		if CyrillicRe.MatchString(alias) {
			locale = "ru"
		}
		uid := userID
		if err := s.Store.InsertExerciseAliasIgnoreConflict(ctx, sqlc.InsertExerciseAliasIgnoreConflictParams{
			ID: uuid.NewString(), ExerciseID: exerciseID, Alias: alias,
			NormalizedAlias: catalog.NormalizeText(alias), Locale: locale, UserID: &uid, Source: "user",
		}); err != nil {
			return err
		}
	}
	for i, gid := range secondary {
		if err := s.Store.InsertSecondaryGroupIgnoreConflict(ctx, sqlc.InsertSecondaryGroupIgnoreConflictParams{
			ExerciseID: exerciseID, MuscleGroupID: gid, Position: i + 1,
		}); err != nil {
			return err
		}
	}
	return nil
}

// MergeCustomFromSync merges custom exercises from a sync payload and returns
// the id remapping (original -> server id) for collisions.
func (s *Service) MergeCustomFromSync(ctx context.Context, userID string, incoming []any) (map[string]string, error) {
	facets, err := s.LoadFacets(ctx)
	if err != nil {
		return nil, err
	}
	lookups := makeSyncLookups(facets)
	remap := map[string]string{}
	now := timeutil.NowMS()
	var ids []string
	for _, raw := range incoming {
		item := jsonutil.AsMap(raw)
		if id, ok := item["id"].(string); ok && id != "" {
			ids = append(ids, id)
		}
	}
	ids = UniqueStrings(ids)
	existingRows, err := s.Store.ExercisesByIDs(ctx, ids)
	if err != nil {
		return nil, err
	}
	existingByID := map[string]*sqlc.Exercise{}
	for i := range existingRows {
		existingByID[existingRows[i].ID] = &existingRows[i]
	}
	for _, raw := range incoming {
		item := jsonutil.AsMap(raw)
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
			existingName = catalog.NormalizeText(src)
		}
		incomingNameRaw := pyStrOr(item, "nameRu", name)
		incomingName := catalog.NormalizeText(incomingNameRaw)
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
			targetID = DeterministicID("exercise", userID, itemID, incomingName)
			remap[itemID] = targetID
		}
		if existing != nil && canReuse && (existing.OwnerID == nil || *existing.OwnerID != userID) {
			targetID = DeterministicID("exercise", userID, itemID, incomingName)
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
		secondaryInput := jsonutil.AsSlice(item["secondaryMuscles"])
		secondaryStrings := make([]string, 0, len(secondaryInput))
		for _, v := range secondaryInput {
			if sv, ok := v.(string); ok {
				secondaryStrings = append(secondaryStrings, sv)
			}
		}
		rawEx := catalog.ExerciseData{
			Name: name, NameRu: incomingNameRaw, Category: category,
			Equipment: equipment, Target: target, SecondaryMuscles: secondaryStrings,
		}
		primary := ""
		if muscleGroup != "" && lookups.groupIds[muscleGroup] {
			primary = muscleGroup
		} else {
			primary = catalog.ResolveExerciseMuscleGroup(rawEx)
		}
		secondary := catalog.SecondaryMuscleGroups(rawEx, primary)
		cat := chooseCategory(category, primary, lookups, facets)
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
			if a, ok := catalog.GetAlias(name); ok {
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
		if v, ok := item["instructionStepsRu"]; ok && jsonutil.Truthy(v) {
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
			if sVal, okS := v.(string); okS {
				mediaURL = &sVal
			}
		}
		var attribution *string
		if v, ok := item["attribution"]; ok {
			if sVal, okS := v.(string); okS {
				attribution = &sVal
			}
		}
		isActive := !isFalseStrict(item["isActive"])
		updatedAt := intOrNow(item["updatedAt"], now)
		createdAt := intOrNow(item["createdAt"], now)
		rawNameRu := pyOrEmpty("nameRu")
		alreadyOwned := existing != nil && existing.OwnerID != nil && *existing.OwnerID == userID && canReuse
		if alreadyOwned {
			incomingUpdated, _ := jsonutil.AsInt64(item["updatedAt"])
			if item["updatedAt"] == nil {
				incomingUpdated = 0
			}
			if incomingUpdated <= existing.UpdatedAt {
				continue
			}
			instr := string(instructionsRaw)
			if err := s.Store.UpdateCustomExercise(ctx, sqlc.UpdateCustomExerciseParams{
				ID: existing.ID, NameEn: name, NameRu: nameRu,
				SearchText:           catalog.BuildSearchText(name, nameRu, aliasRu),
				PrimaryMuscleGroupID: primary, EquipmentID: equipmentID,
				CategoryID: cat, TargetID: targetIDVal, InstructionsRu: &instr,
				MediaUrl: mediaURL, Attribution: attribution, IsActive: isActive, UpdatedAt: updatedAt,
			}); err != nil {
				return nil, err
			}
			if err := s.Store.DeleteSecondaryGroupsByExerciseID(ctx, existing.ID); err != nil {
				return nil, err
			}
			if err := s.insertExerciseExtras(ctx, existing.ID, userID, aliasRu, rawNameRu, secondary); err != nil {
				return nil, err
			}
			continue
		}
		uid := userID
		ownerID := &uid
		instr := string(instructionsRaw)
		if err := s.Store.InsertExerciseIgnoreConflict(ctx, sqlc.InsertExerciseIgnoreConflictParams{
			ID: targetID, DatasetID: nil, OwnerID: ownerID, NameEn: name, NameRu: nameRu,
			SearchText:           catalog.BuildSearchText(name, nameRu, aliasRu),
			PrimaryMuscleGroupID: primary, EquipmentID: equipmentID, CategoryID: cat,
			TargetID: targetIDVal, InstructionsRu: &instr, MediaUrl: mediaURL,
			Attribution: attribution, IsCustom: true, IsActive: isActive,
			CreatedAt: createdAt, UpdatedAt: updatedAt,
		}); err != nil {
			return nil, err
		}
		if err := s.insertExerciseExtras(ctx, targetID, userID, aliasRu, rawNameRu, secondary); err != nil {
			return nil, err
		}
	}
	return remap, nil
}
