package main

import (
	"encoding/json"
	"errors"
	"sort"
	"strings"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

func upsertRow(db *gorm.DB, model any, pk any, values map[string]any) error {
	var count int64
	if err := db.Model(model).Where(map[string]any{"id": pk}).Count(&count).Error; err != nil {
		return err
	}
	if count == 0 {
		return db.Model(model).Create(values).Error
	}
	return db.Model(model).Where(map[string]any{"id": pk}).Updates(values).Error
}

func seedReference(db *gorm.DB, targets []string) error {
	loadCatalogDefs()
	if targets == nil {
		targets = catalogDefs.KnownTargets
		if len(targets) == 0 {
			targets = knownTargetsConst
		}
	}
	for index, group := range catalogDefs.MuscleGroups {
		labelEn := catalogDefs.MuscleLabelsEn[group.ID]
		if labelEn == "" {
			labelEn = capitalizeWords(group.ID)
		}
		var hint any
		if group.Hint != "" {
			hint = group.Hint
		}
		values := map[string]any{
			"id":          group.ID,
			"label_ru":    group.Label,
			"label_en":    labelEn,
			"hint_ru":     hint,
			"sort_order":  index + 1,
			"growth_base": group.GrowthBase,
			"size_weight": group.SizeWeight,
		}
		if err := upsertRow(db, &MuscleGroup{}, group.ID, values); err != nil {
			return err
		}
	}
	for index, identifier := range catalogDefs.EquipmentOrder {
		labelRu := catalogDefs.EquipmentLabels[identifier]
		if labelRu == "" {
			labelRu = capitalizeWords(identifier)
		}
		kind := catalogDefs.EquipmentKinds[identifier]
		if kind == "" {
			kind = "other"
		}
		if err := upsertRow(db, &Equipment{}, identifier, map[string]any{
			"id": identifier, "label_ru": labelRu, "label_en": capitalizeWords(identifier),
			"kind": kind, "sort_order": index + 1,
		}); err != nil {
			return err
		}
	}
	for index, identifier := range catalogDefs.CategoryOrder {
		labelRu := catalogDefs.CategoryLabels[identifier]
		if labelRu == "" {
			labelRu = capitalizeWords(identifier)
		}
		if err := upsertRow(db, &ExerciseCategory{}, identifier, map[string]any{
			"id": identifier, "label_ru": labelRu, "label_en": capitalizeWords(identifier),
			"sort_order": index + 1,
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
		labelRu := catalogDefs.TargetLabels[identifier]
		if labelRu == "" {
			labelRu = capitalizeWords(identifier)
		}
		if err := upsertRow(db, &ExerciseTarget{}, identifier, map[string]any{
			"id": identifier, "label_ru": labelRu, "label_en": capitalizeWords(identifier),
		}); err != nil {
			return err
		}
	}
	return nil
}

func seedDataset(db *gorm.DB, dataset []ExerciseData) (map[string]int, error) {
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
	knownTargets := append([]string{}, targets...)
	for _, kt := range knownTargetsConst {
		targetSet[kt] = true
	}
	refTargets := make([]string, 0, len(targetSet))
	for t := range targetSet {
		refTargets = append(refTargets, t)
	}
	if err := seedReference(db, refTargets); err != nil {
		return nil, err
	}
	knownEquipment := map[string]bool{}
	for _, e := range catalogDefs.EquipmentOrder {
		knownEquipment[e] = true
	}
	knownCategories := map[string]bool{}
	for _, c := range catalogDefs.CategoryOrder {
		knownCategories[c] = true
	}
	knownTargetsSet := map[string]bool{}
	for _, t := range knownTargets {
		knownTargetsSet[t] = true
	}
	aliases, secondary, chunks := 0, 0, 0
	now := nowMS()

	err := db.Transaction(func(tx *gorm.DB) error {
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
			if err := tx.Where("exercise_id IN ? AND source = ?", ids, "dataset").Delete(&ExerciseAlias{}).Error; err != nil {
				return err
			}
			if err := tx.Where("exercise_id IN ?", ids).Delete(&ExerciseSecondaryMuscleGroup{}).Error; err != nil {
				return err
			}
			for _, item := range chunk {
				aliasRu, _ := getAlias(item.Name)
				item.AliasRu = aliasRu
				nameRu := strings.TrimSpace(item.NameRu)
				if nameRu == "" {
					nameRu = strings.TrimSpace(item.Name)
				}
				primary := resolveExerciseMuscleGroup(item)
				secondaryGroups := secondaryMuscleGroups(item, primary)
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
					base := catalogDefs.MediaBase
					if base == "" {
						base = mediaBaseConst
					}
					m := base + media
					mediaURL = &m
				}
				var attribution *string
				if item.Attribution != "" {
					a := item.Attribution
					attribution = &a
				}
				values := map[string]any{
					"id":                      exerciseID,
					"dataset_id":              item.ID,
					"owner_id":                nil,
					"name_en":                 item.Name,
					"name_ru":                 nameRu,
					"search_text":             buildSearchText(item.Name, nameRu, aliasRu),
					"primary_muscle_group_id": primary,
					"equipment_id":            equipmentID,
					"category_id":             categoryID,
					"target_id":               targetID,
					"instructions_ru":         string(stepsRaw),
					"media_url":               mediaURL,
					"attribution":             attribution,
					"is_custom":               false,
					"is_active":               true,
					"updated_at":              now,
				}
				var existing Exercise
				err := tx.Where("id = ?", exerciseID).Take(&existing).Error
				if errors.Is(err, gorm.ErrRecordNotFound) {
					row := Exercise{
						ID: exerciseID, DatasetID: &item.ID, NameEn: item.Name, NameRu: nameRu,
						SearchText:           buildSearchText(item.Name, nameRu, aliasRu),
						PrimaryMuscleGroupID: primary, EquipmentID: equipmentID,
						CategoryID: categoryID, TargetID: targetID,
						InstructionsRu: func() *string { s := strings.TrimSpace(string(stepsRaw)); return &s }(),
						MediaURL:       mediaURL, Attribution: attribution,
						IsCustom: false, IsActive: true, CreatedAt: now, UpdatedAt: now,
					}
					if err := tx.Create(&row).Error; err != nil {
						return err
					}
				} else if err != nil {
					return err
				} else {
					if err := tx.Model(&Exercise{}).Where("id = ?", exerciseID).Updates(values).Error; err != nil {
						return err
					}
				}
				if aliasRu != "" {
					aliases++
					alias := ExerciseAlias{
						ID: "dsa-" + item.ID + "-ru", ExerciseID: exerciseID, Alias: aliasRu,
						NormalizedAlias: normalizeText(aliasRu), Locale: "ru", Source: "dataset",
					}
					if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&alias).Error; err != nil {
						return err
					}
				}
				for i, gid := range secondaryGroups {
					secondary++
					smg := ExerciseSecondaryMuscleGroup{ExerciseID: exerciseID, MuscleGroupID: gid, Position: i + 1}
					if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&smg).Error; err != nil {
						return err
					}
				}
			}
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	return map[string]int{
		"exercises": len(dataset), "aliases": aliases, "secondary": secondary, "chunks": chunks,
	}, nil
}
