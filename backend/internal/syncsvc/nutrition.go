package syncsvc

import (
	"context"
	"strings"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/exercises"
	"gymlog/internal/jsonutil"
	"gymlog/internal/nutrition"
	"gymlog/internal/timeutil"
)

func (s *Service) syncNutrition(ctx context.Context, userID string, payload map[string]any) error {
	now := timeutil.NowMS()

	// 1. Food catalog. IDs are merged first, then meals can reference canonical IDs.
	rawFoods := jsonutil.AsSlice(payload["foodItems"])
	ids := make([]string, 0, len(rawFoods))
	for _, raw := range rawFoods {
		item := jsonutil.AsMap(raw)
		if id, ok := item["id"].(string); ok && id != "" {
			ids = append(ids, id)
		}
	}
	existingFoodRows, err := s.Store.FoodItemsByIDs(ctx, exercises.UniqueStrings(ids))
	if err != nil {
		return err
	}
	existingFoodByID := map[string]*sqlc.FoodItem{}
	for i := range existingFoodRows {
		row := &existingFoodRows[i]
		if row.OwnerID != userID {
			return &apperr.ToolError{
				Code:    "FOOD_ITEM_ID_CONFLICT",
				Message: "Food item " + row.ID + " already belongs to another user.",
				Hint:    "Importing another user's food item is not allowed. Change the id or clear local data.",
			}
		}
		existingFoodByID[row.ID] = row
	}
	remapFood := map[string]string{}
	canonicalByNorm := map[string]*sqlc.FoodItem{}
	for _, raw := range rawFoods {
		item := jsonutil.AsMap(raw)
		id, _ := item["id"].(string)
		if id == "" {
			continue
		}
		name, normalized, err := nutrition.ValidateName(jsonutil.AsString(item["name"]))
		if err != nil {
			return err
		}
		unit := strings.TrimSpace(jsonutil.AsString(item["defaultUnit"]))
		if unit == "" {
			unit = strings.TrimSpace(jsonutil.AsString(item["default_unit"]))
		}
		if unit == "" {
			unit = "g"
		}
		if !nutrition.ValidUnit(unit) {
			return apperr.Tool("INVALID_INPUT", "Invalid food item unit: "+unit)
		}
		nutrientPatch, err := nutrition.ParseNutrientPatch(item)
		if err != nil {
			return err
		}
		isActive := true
		if v, ok := item["isActive"].(bool); ok {
			isActive = v
		}
		createdAt := intOrNowValue(item["createdAt"], now)
		updatedAt := intOrNowValue(item["updatedAt"], now)

		existing := existingFoodByID[id]
		canonical := canonicalByNorm[normalized]
		if canonical == nil {
			row, findErr := s.Store.FindFoodItemByNormalizedName(ctx, sqlc.FindFoodItemByNormalizedNameParams{
				OwnerID: userID, NormalizedName: normalized,
			})
			if findErr == nil {
				copyRow := row
				canonical = &copyRow
				canonicalByNorm[normalized] = canonical
				existingFoodByID[row.ID] = canonical
			} else if !database.IsNotFound(findErr) {
				return findErr
			}
		}
		if existing != nil {
			// Existing row can be edited as long as its name does not collide
			// with a different catalog item.
			if canonical != nil && canonical.ID != existing.ID {
				continue
			}
			if updatedAt > existing.UpdatedAt {
				nutrients := nutrientPatch.Apply(nutrition.FoodItemNutrients(*existing))
				if err := s.Store.UpdateFoodItemFields(ctx, sqlc.UpdateFoodItemFieldsParams{
					ID: existing.ID, Name: name, NormalizedName: normalized,
					DefaultUnit: unit, Calories: nutrients.Calories, Protein: nutrients.Protein,
					Fat: nutrients.Fat, Carbs: nutrients.Carbs, UpdatedAt: updatedAt, OwnerID: userID,
				}); err != nil {
					return err
				}
				if err := s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
					ID: existing.ID, OwnerID: userID, IsActive: isActive, UpdatedAt: updatedAt,
				}); err != nil {
					return err
				}
				existing.Name = name
				existing.NormalizedName = normalized
				existing.DefaultUnit = unit
				nutrients.AssignTo(existing)
				existing.IsActive = isActive
				existing.UpdatedAt = updatedAt
				canonicalByNorm[normalized] = existing
			}
			continue
		}
		if canonical != nil {
			// Another device already created the same normalized name. Keep
			// the canonical row and remap references from this device.
			remapFood[id] = canonical.ID
			if updatedAt > canonical.UpdatedAt {
				nutrients := nutrientPatch.Apply(nutrition.FoodItemNutrients(*canonical))
				if err := s.Store.UpdateFoodItemFields(ctx, sqlc.UpdateFoodItemFieldsParams{
					ID: canonical.ID, Name: name, NormalizedName: normalized,
					DefaultUnit: unit, Calories: nutrients.Calories, Protein: nutrients.Protein,
					Fat: nutrients.Fat, Carbs: nutrients.Carbs, UpdatedAt: updatedAt, OwnerID: userID,
				}); err != nil {
					return err
				}
				if err := s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
					ID: canonical.ID, OwnerID: userID, IsActive: isActive, UpdatedAt: updatedAt,
				}); err != nil {
					return err
				}
				canonical.Name = name
				canonical.DefaultUnit = unit
				nutrients.AssignTo(canonical)
				canonical.IsActive = isActive
				canonical.UpdatedAt = updatedAt
			}
			continue
		}
		row := sqlc.FoodItem{
			ID: id, OwnerID: userID, Name: name, NormalizedName: normalized,
			DefaultUnit: unit, IsActive: isActive, CreatedAt: createdAt, UpdatedAt: updatedAt,
		}
		nutrientPatch.Apply(nutrition.Nutrients{}).AssignTo(&row)
		if err := s.Store.InsertFoodItem(ctx, sqlc.InsertFoodItemParams{
			ID: row.ID, OwnerID: row.OwnerID, Name: row.Name, NormalizedName: row.NormalizedName,
			DefaultUnit: row.DefaultUnit, Calories: row.Calories, Protein: row.Protein,
			Fat: row.Fat, Carbs: row.Carbs, IsActive: row.IsActive,
			CreatedAt: row.CreatedAt, UpdatedAt: row.UpdatedAt,
		}); err != nil {
			return err
		}
		copyRow := row
		existingFoodByID[id] = &copyRow
		canonicalByNorm[normalized] = &copyRow
	}

	// Meal items may reference food items that already exist on the server but
	// were not included in this payload (for example, created through MCP).
	foodIDForMeal := func(original string) string {
		if mapped, ok := remapFood[original]; ok {
			return mapped
		}
		return original
	}
	var referencedFoodIDs []string
	seenReferencedFood := map[string]bool{}
	for _, raw := range jsonutil.AsSlice(payload["meals"]) {
		for _, rawItem := range jsonutil.AsSlice(jsonutil.AsMap(raw)["items"]) {
			foodID := foodIDForMeal(jsonutil.AsString(jsonutil.AsMap(rawItem)["foodItemId"]))
			if foodID == "" || seenReferencedFood[foodID] {
				continue
			}
			if _, ok := existingFoodByID[foodID]; ok {
				continue
			}
			seenReferencedFood[foodID] = true
			referencedFoodIDs = append(referencedFoodIDs, foodID)
		}
	}
	foreignFoodIDs := map[string]bool{}
	if len(referencedFoodIDs) > 0 {
		referencedRows, err := s.Store.FoodItemsByIDs(ctx, referencedFoodIDs)
		if err != nil {
			return err
		}
		for i := range referencedRows {
			row := &referencedRows[i]
			if row.OwnerID != userID {
				foreignFoodIDs[row.ID] = true
				continue
			}
			existingFoodByID[row.ID] = row
		}
	}

	// 2. Tombstones for meals and meal items with ownership checks.
	deletedMealIDs := exercises.UniqueStrings(stringList(payload["deletedMealIds"]))
	deletedMeals, err := s.Store.MealsByIDs(ctx, deletedMealIDs)
	if err != nil {
		return err
	}
	for _, row := range deletedMeals {
		if row.UserID != userID {
			return &apperr.ToolError{
				Code:    "MEAL_ID_CONFLICT",
				Message: "Meal " + row.ID + " already belongs to another user.",
				Hint:    "Deleting another user's meal is not allowed.",
			}
		}
	}
	deletedItemIDs := exercises.UniqueStrings(stringList(payload["deletedMealItemIds"]))
	deletedItems, err := s.Store.MealItemsWithOwnersByIDs(ctx, deletedItemIDs)
	if err != nil {
		return err
	}
	for _, row := range deletedItems {
		if row.UserID != userID {
			return &apperr.ToolError{
				Code:    "MEAL_ITEM_ID_CONFLICT",
				Message: "Meal item " + row.Item.ID + " belongs to another user's meal.",
				Hint:    "Deleting another user's meal items is not allowed.",
			}
		}
	}
	for _, id := range deletedMealIDs {
		if _, err := s.Store.SoftDeleteMealForUser(ctx, sqlc.SoftDeleteMealForUserParams{
			ID: id, UserID: userID, DeletedAt: &now,
		}); err != nil {
			return err
		}
	}
	deletedItemSet := map[string]bool{}
	for _, id := range deletedItemIDs {
		deletedItemSet[id] = true
		if err := s.Store.SoftDeleteMealItemByID(ctx, sqlc.SoftDeleteMealItemByIDParams{
			ID: id, DeletedAt: &now,
		}); err != nil {
			return err
		}
	}

	// 3. Incoming meals: ownership first, then timestamp-based merge.
	rawMeals := jsonutil.AsSlice(payload["meals"])
	mealIDs := make([]string, 0, len(rawMeals))
	seenMeals := map[string]bool{}
	for _, raw := range rawMeals {
		mealMap := jsonutil.AsMap(jsonutil.AsMap(raw)["meal"])
		id, _ := mealMap["id"].(string)
		if id == "" {
			return apperr.Tool("INVALID_INPUT", "A meal has no id.")
		}
		if seenMeals[id] {
			return apperr.Tool("INVALID_INPUT", "Meal "+id+" appears twice in the request.")
		}
		seenMeals[id] = true
		mealIDs = append(mealIDs, id)
	}
	existingMealRows, err := s.Store.MealsByIDs(ctx, mealIDs)
	if err != nil {
		return err
	}
	existingMealByID := map[string]*sqlc.Meal{}
	for i := range existingMealRows {
		row := &existingMealRows[i]
		if row.UserID != userID {
			return &apperr.ToolError{
				Code:    "MEAL_ID_CONFLICT",
				Message: "Meal " + row.ID + " already belongs to another user.",
				Hint:    "Importing another user's meal is not allowed. Change the id or clear local data.",
			}
		}
		existingMealByID[row.ID] = row
	}

	var incomingItemIDs []string
	seenItems := map[string]bool{}
	for _, raw := range rawMeals {
		for _, rawItem := range jsonutil.AsSlice(jsonutil.AsMap(raw)["items"]) {
			item := jsonutil.AsMap(rawItem)
			id, _ := item["id"].(string)
			if id == "" {
				return apperr.Tool("INVALID_INPUT", "A meal item has no id.")
			}
			if seenItems[id] {
				return apperr.Tool("INVALID_INPUT", "Meal item "+id+" appears twice.")
			}
			seenItems[id] = true
			incomingItemIDs = append(incomingItemIDs, id)
		}
	}
	itemRows, err := s.Store.MealItemsWithOwnersByIDs(ctx, incomingItemIDs)
	if err != nil {
		return err
	}
	itemByID := map[string]*sqlc.MealItem{}
	for i := range itemRows {
		row := &itemRows[i]
		if row.UserID != userID {
			return &apperr.ToolError{
				Code:    "MEAL_ITEM_ID_CONFLICT",
				Message: "Meal item " + row.Item.ID + " belongs to another user's meal.",
				Hint:    "Importing another user's meal item is not allowed.",
			}
		}
		item := row.Item
		itemByID[item.ID] = &item
	}
	deletedMealSet := map[string]bool{}
	for _, id := range deletedMealIDs {
		deletedMealSet[id] = true
	}

	for _, raw := range rawMeals {
		bundle := jsonutil.AsMap(raw)
		incoming := jsonutil.AsMap(bundle["meal"])
		mealID := jsonutil.AsString(incoming["id"])
		if deletedMealSet[mealID] {
			continue
		}
		existing := existingMealByID[mealID]
		if existing != nil && existing.DeletedAt != nil {
			continue
		}
		date := jsonutil.AsString(incoming["date"])
		if !timeutil.IsDateKey(date) {
			return apperr.Tool("INVALID_INPUT", "Invalid meal date "+mealID+": YYYY-MM-DD")
		}
		mealType := jsonutil.AsString(incoming["mealType"])
		if !nutrition.ValidMealType(mealType) {
			return apperr.Tool("INVALID_INPUT", "Invalid meal type "+mealType+".")
		}
		timeValue := jsonutil.AsString(incoming["time"])
		if timeValue != "" && !nutrition.ValidTime(timeValue) {
			return apperr.Tool("INVALID_INPUT", "Invalid meal time "+mealID+": HH:mm")
		}
		note, err := nutrition.ValidateNote(jsonutil.AsString(incoming["note"]))
		if err != nil {
			return err
		}
		if existing == nil {
			var timePtr, notePtr *string
			if timeValue != "" {
				v := timeValue
				timePtr = &v
			}
			if note != "" {
				v := note
				notePtr = &v
			}
			row := sqlc.Meal{
				ID: mealID, UserID: userID, Date: date, Time: timePtr, MealType: mealType,
				Note: notePtr, CreatedAt: intOrNowValue(incoming["createdAt"], now),
				UpdatedAt: intOrNowValue(incoming["updatedAt"], now), Source: "web",
			}
			if err := s.Store.InsertMealIgnoreConflict(ctx, sqlc.InsertMealIgnoreConflictParams{
				ID: row.ID, UserID: row.UserID, Date: row.Date, Time: row.Time,
				MealType: row.MealType, Note: row.Note, CreatedAt: row.CreatedAt,
				UpdatedAt: row.UpdatedAt, Source: row.Source,
			}); err != nil {
				return err
			}
			existingMealByID[mealID] = &row
		} else {
			incomingUpdated := existing.UpdatedAt + 1
			if rawUpd, ok := incoming["updatedAt"]; ok && rawUpd != nil {
				if f, okF := jsonutil.AsFloat(rawUpd); okF {
					incomingUpdated = int64(f)
				}
			}
			if incomingUpdated > existing.UpdatedAt {
				var timePtr, notePtr *string
				if timeValue != "" {
					v := timeValue
					timePtr = &v
				}
				if note != "" {
					v := note
					notePtr = &v
				}
				mergedNote := MergeNotes(existing.Note, notePtr)
				existing.Date = date
				existing.Time = timePtr
				existing.MealType = mealType
				existing.Note = mergedNote
				existing.UpdatedAt = intOrNowValue(incoming["updatedAt"], now)
				if err := s.Store.UpdateMealFields(ctx, sqlc.UpdateMealFieldsParams{
					ID: existing.ID, Date: existing.Date, Time: existing.Time,
					MealType: existing.MealType, Note: existing.Note,
					UpdatedAt: existing.UpdatedAt, UserID: userID,
				}); err != nil {
					return err
				}
			}
		}

		allItems, err := s.Store.ListMealItemsByMealIDAll(ctx, mealID)
		if err != nil {
			return err
		}
		nextPosition := 0
		for _, item := range allItems {
			if item.Position > nextPosition {
				nextPosition = item.Position
			}
			copyItem := item
			itemByID[item.ID] = &copyItem
		}
		seenFood := map[string]bool{}
		for _, rawItem := range jsonutil.AsSlice(bundle["items"]) {
			value := jsonutil.AsMap(rawItem)
			itemID := jsonutil.AsString(value["id"])
			if deletedItemSet[itemID] {
				continue
			}
			if existingItem := itemByID[itemID]; existingItem != nil && existingItem.DeletedAt != nil {
				continue
			}
			foodID := foodIDForMeal(jsonutil.AsString(value["foodItemId"]))
			if _, okFood := existingFoodByID[foodID]; !okFood {
				if foreignFoodIDs[foodID] {
					return &apperr.ToolError{
						Code:    "FOOD_ITEM_ID_CONFLICT",
						Message: "Food item " + foodID + " already belongs to another user.",
						Hint:    "Referencing another user's food item is not allowed. Change the id or clear local data.",
					}
				}
				return apperr.Tool("INVALID_INPUT", "Unknown food item "+foodID+". Pass it in foodItems.")
			}
			if seenFood[foodID] {
				return apperr.Tool("INVALID_INPUT", "Food item "+foodID+" appears twice in meal "+mealID+".")
			}
			seenFood[foodID] = true
			amount, err := nutrition.ValidateAmount(value["amount"])
			if err != nil {
				return err
			}
			unit := jsonutil.AsString(value["unit"])
			if !nutrition.ValidUnit(unit) {
				return apperr.Tool("INVALID_INPUT", "Invalid meal item unit: "+unit)
			}
			position := nextPosition + 1
			if p, okP := jsonutil.AsInt(value["position"]); okP && p > 0 {
				position = p
			}
			createdAt := intOrNowValue(value["createdAt"], now)
			updatedAt := intOrNowValue(value["updatedAt"], now)
			existingItem := itemByID[itemID]
			if existingItem != nil {
				if existingItem.MealID == mealID {
					if existingItem.FoodItemID == foodID && existingItem.Position == position &&
						existingItem.Amount == amount && existingItem.Unit == unit {
						continue
					}
					if updatedAt >= existingItem.UpdatedAt {
						if err := s.Store.UpdateMealItemSync(ctx, sqlc.UpdateMealItemSyncParams{
							ID: existingItem.ID, FoodItemID: foodID, Position: position,
							Amount: amount, Unit: unit, UpdatedAt: updatedAt, DeletedAt: nil,
						}); err != nil {
							return err
						}
						existingItem.FoodItemID = foodID
						existingItem.Position = position
						existingItem.Amount = amount
						existingItem.Unit = unit
						existingItem.UpdatedAt = updatedAt
					}
					continue
				}
				itemID = exercises.DeterministicID("meal_item", userID, mealID, itemID,
					foodID, jsNumberString(amount), unit)
				if _, exists := itemByID[itemID]; exists {
					continue
				}
			}
			nextPosition++
			if err := s.Store.InsertMealItemIgnoreConflict(ctx, sqlc.InsertMealItemIgnoreConflictParams{
				ID: itemID, MealID: mealID, FoodItemID: foodID, Position: position,
				Amount: amount, Unit: unit, CreatedAt: createdAt, UpdatedAt: updatedAt,
			}); err != nil {
				return err
			}
			itemByID[itemID] = &sqlc.MealItem{
				ID: itemID, MealID: mealID, FoodItemID: foodID, Position: position,
				Amount: amount, Unit: unit, CreatedAt: createdAt, UpdatedAt: updatedAt,
			}
		}
	}
	return nil
}
