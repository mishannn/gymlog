package exercises

import (
	"context"
	"encoding/json"
	"sort"
	"strings"

	"gymlog/internal/catalog"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/timeutil"
)

func (s *Service) SeedReference(ctx context.Context, targets []string) error {
	defs := catalog.DefsData()
	if targets == nil {
		targets = defs.KnownTargets
		if len(targets) == 0 {
			targets = catalog.KnownTargets()
		}
	}
	for index, group := range defs.MuscleGroups {
		labelEn := defs.MuscleLabelsEn[group.ID]
		if labelEn == "" {
			labelEn = catalog.CapitalizeWords(group.ID)
		}
		var hint *string
		if group.Hint != "" {
			h := group.Hint
			hint = &h
		}
		gb := group.GrowthBase
		sw := group.SizeWeight
		if err := s.Store.UpsertMuscleGroup(ctx, sqlc.UpsertMuscleGroupParams{
			ID: group.ID, LabelRu: group.Label, LabelEn: labelEn, HintRu: hint,
			SortOrder: index + 1, GrowthBase: &gb, SizeWeight: &sw,
		}); err != nil {
			return err
		}
	}
	for index, identifier := range defs.EquipmentOrder {
		labelRu := defs.EquipmentLabels[identifier]
		if labelRu == "" {
			labelRu = catalog.CapitalizeWords(identifier)
		}
		kind := defs.EquipmentKinds[identifier]
		if kind == "" {
			kind = "other"
		}
		if err := s.Store.UpsertEquipment(ctx, sqlc.UpsertEquipmentParams{
			ID: identifier, LabelRu: labelRu, LabelEn: catalog.CapitalizeWords(identifier),
			Kind: kind, SortOrder: index + 1,
		}); err != nil {
			return err
		}
	}
	for index, identifier := range defs.CategoryOrder {
		labelRu := defs.CategoryLabels[identifier]
		if labelRu == "" {
			labelRu = catalog.CapitalizeWords(identifier)
		}
		if err := s.Store.UpsertExerciseCategory(ctx, sqlc.UpsertExerciseCategoryParams{
			ID: identifier, LabelRu: labelRu, LabelEn: catalog.CapitalizeWords(identifier),
			SortOrder: index + 1,
		}); err != nil {
			return err
		}
	}
	seen := map[string]bool{}
	var sorted []string
	for _, t := range targets {
		if t != "" && !seen[t] {
			seen[t] = true
			sorted = append(sorted, t)
		}
	}
	sort.Strings(sorted)
	for _, identifier := range sorted {
		labelRu := defs.TargetLabels[identifier]
		if labelRu == "" {
			labelRu = catalog.CapitalizeWords(identifier)
		}
		if err := s.Store.UpsertExerciseTarget(ctx, sqlc.UpsertExerciseTargetParams{
			ID: identifier, LabelRu: labelRu, LabelEn: catalog.CapitalizeWords(identifier),
		}); err != nil {
			return err
		}
	}
	return nil
}

func (s *Service) SeedDataset(ctx context.Context, dataset []catalog.ExerciseData) (map[string]int, error) {
	targetSet := map[string]bool{}
	for _, item := range dataset {
		if item.Target != "" {
			targetSet[item.Target] = true
		}
	}
	targets := make([]string, 0, len(targetSet))
	for t := range targetSet {
		targets = append(targets, t)
	}
	knownTargetsSet := map[string]bool{}
	for _, t := range targets {
		knownTargetsSet[t] = true
	}
	for _, kt := range catalog.KnownTargets() {
		targetSet[kt] = true
	}
	refTargets := make([]string, 0, len(targetSet))
	for t := range targetSet {
		refTargets = append(refTargets, t)
	}
	if err := s.SeedReference(ctx, refTargets); err != nil {
		return nil, err
	}
	defs := catalog.DefsData()
	knownEquipment := map[string]bool{}
	for _, e := range defs.EquipmentOrder {
		knownEquipment[e] = true
	}
	knownCategories := map[string]bool{}
	for _, c := range defs.CategoryOrder {
		knownCategories[c] = true
	}
	aliases, secondaryCount, chunks := 0, 0, 0
	now := timeutil.NowMS()

	for offset := 0; offset < len(dataset); offset += 25 {
		end := offset + 25
		if end > len(dataset) {
			end = len(dataset)
		}
		chunk := dataset[offset:end]
		chunks++
		ids := make([]string, 0, len(chunk))
		for _, item := range chunk {
			ids = append(ids, "ds-"+item.ID)
		}
		for _, id := range ids {
			if err := s.Store.DeleteDatasetAliasesByExerciseID(ctx, id); err != nil {
				return nil, err
			}
			if err := s.Store.DeleteSecondaryGroupsByExerciseID(ctx, id); err != nil {
				return nil, err
			}
		}
		for _, item := range chunk {
			aliasRu, _ := catalog.GetAlias(item.Name)
			item.AliasRu = aliasRu
			nameRu := strings.TrimSpace(item.NameRu)
			if nameRu == "" {
				nameRu = strings.TrimSpace(item.Name)
			}
			primary := catalog.ResolveExerciseMuscleGroup(item)
			secondaryGroups := catalog.SecondaryMuscleGroups(item, primary)
			equipmentID := item.Equipment
			if !knownEquipment[equipmentID] {
				equipmentID = "body weight"
			}
			categoryID := item.Category
			if !knownCategories[categoryID] {
				categoryID = "waist"
			}
			var targetID *string
			if item.Target != "" && knownTargetsSet[item.Target] {
				t := item.Target
				targetID = &t
			}
			media := item.Gif
			if media == "" {
				media = item.Image
			}
			exerciseID := "ds-" + item.ID
			stepsRaw, _ := json.Marshal(item.StepsRu)
			if item.StepsRu == nil {
				stepsRaw = []byte("[]")
			}
			var mediaURL *string
			if media != "" {
				base := defs.MediaBase
				if base == "" {
					base = catalog.MediaBaseConst
				}
				m := base + media
				mediaURL = &m
			}
			var attribution *string
			if item.Attribution != "" {
				a := item.Attribution
				attribution = &a
			}
			instr := strings.TrimSpace(string(stepsRaw))
			searchText := catalog.BuildSearchText(item.Name, nameRu, aliasRu)
			_, err := s.Store.GetExerciseByID(ctx, exerciseID)
			if database.IsNotFound(err) {
				if err := s.Store.InsertExercise(ctx, sqlc.InsertExerciseParams{
					ID: exerciseID, DatasetID: &item.ID, OwnerID: nil, NameEn: item.Name, NameRu: nameRu,
					SearchText: searchText, PrimaryMuscleGroupID: primary, EquipmentID: equipmentID,
					CategoryID: categoryID, TargetID: targetID, InstructionsRu: &instr,
					MediaUrl: mediaURL, Attribution: attribution, IsCustom: false, IsActive: true,
					CreatedAt: now, UpdatedAt: now,
				}); err != nil {
					return nil, err
				}
			} else if err != nil {
				return nil, err
			} else {
				if err := s.Store.UpdateSeededExercise(ctx, sqlc.UpdateSeededExerciseParams{
					ID: exerciseID, DatasetID: &item.ID, OwnerID: nil, NameEn: item.Name, NameRu: nameRu,
					SearchText: searchText, PrimaryMuscleGroupID: primary, EquipmentID: equipmentID,
					CategoryID: categoryID, TargetID: targetID, InstructionsRu: &instr,
					MediaUrl: mediaURL, Attribution: attribution, IsCustom: false, IsActive: true,
					UpdatedAt: now,
				}); err != nil {
					return nil, err
				}
			}
			if aliasRu != "" {
				aliases++
				if err := s.Store.InsertExerciseAliasIgnoreConflict(ctx, sqlc.InsertExerciseAliasIgnoreConflictParams{
					ID: "dsa-" + item.ID + "-ru", ExerciseID: exerciseID, Alias: aliasRu,
					NormalizedAlias: catalog.NormalizeText(aliasRu), Locale: "ru", Source: "dataset",
				}); err != nil {
					return nil, err
				}
			}
			for i, gid := range secondaryGroups {
				secondaryCount++
				if err := s.Store.InsertSecondaryGroupIgnoreConflict(ctx, sqlc.InsertSecondaryGroupIgnoreConflictParams{
					ExerciseID: exerciseID, MuscleGroupID: gid, Position: i + 1,
				}); err != nil {
					return nil, err
				}
			}
		}
	}
	return map[string]int{
		"exercises": len(dataset), "aliases": aliases, "secondary": secondaryCount, "chunks": chunks,
	}, nil
}
