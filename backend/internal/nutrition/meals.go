package nutrition

import (
	"context"
	"math"
	"sort"
	"strings"

	"github.com/google/uuid"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

func nullableString(value *string) any {
	if value == nil || *value == "" {
		return nil
	}
	return *value
}

func nullableInt64(value *int64) any {
	if value == nil {
		return nil
	}
	return *value
}

func mealValue(row sqlc.Meal) map[string]any {
	return map[string]any{
		"id": row.ID, "date": row.Date, "time": nullableString(row.Time),
		"mealType": row.MealType, "note": nullableString(row.Note),
		"createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
		"deletedAt": nullableInt64(row.DeletedAt), "source": row.Source,
	}
}

// MealItemNutrient computes one nutrient for a meal item. Food values are per
// 100 g/ml for g/ml units and per piece for pcs; an item in another unit has
// unknown values because there is no density/conversion data.
func MealItemNutrient(food sqlc.FoodItem, item sqlc.MealItem, key string) *float64 {
	value := FoodItemNutrients(food).Get(key)
	if value == nil || food.DefaultUnit != item.Unit {
		return nil
	}
	factor := item.Amount
	if item.Unit != "pcs" {
		factor /= 100
	}
	result := math.Round(*value*factor*10) / 10
	return &result
}

func MealItemCalories(food sqlc.FoodItem, item sqlc.MealItem) *float64 {
	return MealItemNutrient(food, item, "calories")
}

func mealItemValue(item sqlc.MealItem, food sqlc.FoodItem) map[string]any {
	ref := FoodItemRef(food)
	if food.ID == "" {
		ref = map[string]any{
			"id": item.FoodItemID, "name": item.FoodItemID, "defaultUnit": item.Unit,
		}
		for _, key := range nutrientKeys {
			ref[key] = nil
		}
	}
	out := map[string]any{
		"id": item.ID, "mealId": item.MealID, "foodItemId": item.FoodItemID,
		"foodItem": ref, "position": item.Position, "amount": item.Amount, "unit": item.Unit,
		"createdAt": item.CreatedAt, "updatedAt": item.UpdatedAt, "deletedAt": nullableInt64(item.DeletedAt),
	}
	for _, key := range nutrientKeys {
		out[key] = nullableFloat(MealItemNutrient(food, item, key))
	}
	return out
}

func (s *Service) LoadFoodItemMap(ctx context.Context, ids []string) (map[string]sqlc.FoodItem, error) {
	unique := uniqueStrings(ids)
	rows, err := s.Store.FoodItemsByIDs(ctx, unique)
	if err != nil {
		return nil, err
	}
	out := make(map[string]sqlc.FoodItem, len(rows))
	for _, row := range rows {
		out[row.ID] = row
	}
	return out, nil
}

func uniqueStrings(items []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(items))
	for _, item := range items {
		if item != "" && !seen[item] {
			seen[item] = true
			out = append(out, item)
		}
	}
	return out
}

// AssembleMealBundles returns meals with their items and food catalog refs.
// Output keys are camelCase, matching both the sync contract and MCP payloads.
func (s *Service) AssembleMealBundles(ctx context.Context, userID string, meals []sqlc.Meal, includeDeleted bool) ([]map[string]any, error) {
	if len(meals) == 0 {
		return []map[string]any{}, nil
	}
	ids := make([]string, 0, len(meals))
	for _, meal := range meals {
		ids = append(ids, meal.ID)
	}
	allItems, err := s.Store.MealItemsByMealIDs(ctx, ids, includeDeleted)
	if err != nil {
		return nil, err
	}
	foodIDs := make([]string, 0, len(allItems))
	for _, item := range allItems {
		foodIDs = append(foodIDs, item.FoodItemID)
	}
	foods, err := s.LoadFoodItemMap(ctx, foodIDs)
	if err != nil {
		return nil, err
	}
	itemsByMeal := map[string][]sqlc.MealItem{}
	for _, item := range allItems {
		itemsByMeal[item.MealID] = append(itemsByMeal[item.MealID], item)
	}
	bundles := make([]map[string]any, 0, len(meals))
	for _, meal := range meals {
		items := itemsByMeal[meal.ID]
		sort.SliceStable(items, func(i, j int) bool {
			if items[i].Position != items[j].Position {
				return items[i].Position < items[j].Position
			}
			return items[i].CreatedAt < items[j].CreatedAt
		})
		outItems := make([]map[string]any, 0, len(items))
		activeItems := 0
		known := map[string]int{}
		totals := map[string]float64{}
		for _, item := range items {
			food := foods[item.FoodItemID]
			outItems = append(outItems, mealItemValue(item, food))
			if item.DeletedAt != nil {
				continue
			}
			activeItems++
			for _, key := range nutrientKeys {
				if value := MealItemNutrient(food, item, key); value != nil {
					known[key]++
					totals[key] += *value
				}
			}
		}
		bundle := map[string]any{"meal": mealValue(meal), "items": outItems}
		for _, key := range nutrientKeys {
			var total any
			if known[key] > 0 {
				total = math.Round(totals[key]*10) / 10
			}
			bundle[key] = total
			bundle[key+"_complete"] = activeItems > 0 && known[key] == activeItems
		}
		bundles = append(bundles, bundle)
	}
	return bundles, nil
}

func (s *Service) GetMeal(ctx context.Context, userID, mealID string) (map[string]any, error) {
	row, err := s.Store.GetMealForUserActive(ctx, sqlc.GetMealForUserActiveParams{ID: mealID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.",
			apperr.WithHint("Check the meal id; list_meals returns available meals."))
	}
	if err != nil {
		return nil, err
	}
	bundles, err := s.AssembleMealBundles(ctx, userID, []sqlc.Meal{row}, false)
	if err != nil {
		return nil, err
	}
	return bundles[0], nil
}

func (s *Service) ListMeals(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	limit := 20
	if v, ok := input["limit"]; ok && jsonutil.Truthy(v) {
		if n, okInt := jsonutil.AsInt(v); okInt {
			limit = n
		}
	}
	if limit < 1 {
		limit = 1
	}
	if limit > 100 {
		limit = 100
	}
	from := jsonutil.AsString(input["from"])
	if from == "" {
		from = jsonutil.AsString(input["from_date"])
	}
	if from != "" && !timeutil.IsDateKey(from) {
		return nil, apperr.Tool("INVALID_INPUT", "from: YYYY-MM-DD")
	}
	to := jsonutil.AsString(input["to"])
	if to == "" {
		to = jsonutil.AsString(input["to_date"])
	}
	if to != "" && !timeutil.IsDateKey(to) {
		return nil, apperr.Tool("INVALID_INPUT", "to: YYYY-MM-DD")
	}
	rows, err := s.Store.ListMealsForUser(ctx, sqlc.ListMealsForUserParams{
		UserID: userID, Column2: from, Column3: to, Limit: int32(limit + 1),
	})
	if err != nil {
		return nil, err
	}
	hasMore := len(rows) > limit
	if hasMore {
		rows = rows[:limit]
	}
	bundles, err := s.AssembleMealBundles(ctx, userID, rows, false)
	if err != nil {
		return nil, err
	}
	items := make([]map[string]any, 0, len(bundles))
	for _, bundle := range bundles {
		meal := jsonutil.AsMap(bundle["meal"])
		rawItems, _ := bundle["items"].([]map[string]any)
		preview := make([]map[string]any, 0, len(rawItems))
		for _, item := range rawItems {
			food := jsonutil.AsMap(item["foodItem"])
			previewItem := map[string]any{
				"id": item["id"], "food_item_id": item["foodItemId"], "name": food["name"],
				"amount": item["amount"], "unit": item["unit"],
			}
			for _, key := range nutrientKeys {
				previewItem[key] = item[key]
			}
			preview = append(preview, previewItem)
		}
		itemOut := map[string]any{
			"id": meal["id"], "date": meal["date"], "time": meal["time"],
			"meal_type": meal["mealType"], "note": meal["note"],
			"item_count": len(preview), "items": preview,
		}
		for _, key := range nutrientKeys {
			itemOut[key] = bundle[key]
			itemOut[key+"_complete"] = bundle[key+"_complete"]
		}
		items = append(items, itemOut)
	}
	return map[string]any{"ok": true, "items": items, "has_more": hasMore}, nil
}

type parsedItem struct {
	FoodItem sqlc.FoodItem
	Amount   float64
	Unit     string
}

func (s *Service) parseNewItems(ctx context.Context, userID string, raw any) ([]parsedItem, error) {
	list, ok := raw.([]any)
	if !ok || len(list) == 0 {
		return nil, apperr.Tool("INVALID_INPUT", "items must contain at least one item.")
	}
	if len(list) > MaxMealItems {
		return nil, apperr.Tool("INVALID_INPUT", "A meal can contain at most 100 items.")
	}
	out := make([]parsedItem, 0, len(list))
	seenFood := map[string]bool{}
	seenID := map[string]bool{}
	for _, value := range list {
		item := jsonutil.AsMap(value)
		var itemID string
		if id, okID := item["id"].(string); okID && strings.TrimSpace(id) != "" {
			itemID = strings.TrimSpace(id)
		}
		if itemID != "" {
			if seenID[itemID] {
				return nil, apperr.Tool("INVALID_INPUT", "Meal item id appears twice: "+itemID)
			}
			seenID[itemID] = true
		}
		foodRef := jsonutil.AsString(item["food_item"])
		if foodRef == "" {
			foodRef = jsonutil.AsString(item["food_item_id"])
		}
		food, err := s.ResolveFoodItem(ctx, userID, foodRef)
		if err != nil {
			return nil, err
		}
		if seenFood[food.ID] {
			return nil, apperr.Tool("INVALID_INPUT", "Food item appears twice in the meal; update its amount instead.")
		}
		seenFood[food.ID] = true
		amount, err := ValidateAmount(item["amount"])
		if err != nil {
			return nil, err
		}
		unit := strings.TrimSpace(jsonutil.AsString(item["unit"]))
		if unit == "" {
			unit = food.DefaultUnit
		}
		if !ValidUnit(unit) {
			return nil, apperr.Tool("INVALID_INPUT", "unit: g | ml | pcs")
		}
		out = append(out, parsedItem{FoodItem: food, Amount: amount, Unit: unit})
	}
	return out, nil
}

func (s *Service) LogMeal(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	date := strings.TrimSpace(jsonutil.AsString(input["date"]))
	if date == "" {
		date = s.UserToday(ctx, userID)
	}
	if !timeutil.IsDateKey(date) {
		return nil, apperr.Tool("INVALID_INPUT", "date: YYYY-MM-DD")
	}
	mealType := strings.TrimSpace(jsonutil.AsString(input["meal_type"]))
	if mealType == "" {
		mealType = strings.TrimSpace(jsonutil.AsString(input["mealType"]))
	}
	if !ValidMealType(mealType) {
		return nil, apperr.Tool("INVALID_INPUT", "meal_type: breakfast | lunch | dinner | snack")
	}
	timeValue := strings.TrimSpace(jsonutil.AsString(input["time"]))
	if timeValue != "" && !ValidTime(timeValue) {
		return nil, apperr.Tool("INVALID_INPUT", "time: HH:mm")
	}
	noteRaw, _ := ValidateNote(jsonutil.AsString(input["note"]))
	items, err := s.parseNewItems(ctx, userID, input["items"])
	if err != nil {
		return nil, err
	}
	now := timeutil.NowMS()
	mealID := uuid.NewString()
	var timePtr, notePtr *string
	if timeValue != "" {
		v := timeValue
		timePtr = &v
	}
	if noteRaw != "" {
		v := noteRaw
		notePtr = &v
	}
	if err := s.Store.InsertMeal(ctx, sqlc.InsertMealParams{
		ID: mealID, UserID: userID, Date: date, Time: timePtr, MealType: mealType,
		Note: notePtr, CreatedAt: now, UpdatedAt: now, Source: "mcp",
	}); err != nil {
		return nil, err
	}
	for i, item := range items {
		if err := s.Store.InsertMealItem(ctx, sqlc.InsertMealItemParams{
			ID: uuid.NewString(), MealID: mealID, FoodItemID: item.FoodItem.ID,
			Position: i + 1, Amount: item.Amount, Unit: item.Unit, CreatedAt: now, UpdatedAt: now,
		}); err != nil {
			return nil, err
		}
	}
	return s.GetMeal(ctx, userID, mealID)
}

func (s *Service) UpdateMeal(ctx context.Context, userID, mealID string, patch map[string]any) (map[string]any, error) {
	row, err := s.Store.GetMealForUserActive(ctx, sqlc.GetMealForUserActiveParams{ID: mealID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
	}
	if err != nil {
		return nil, err
	}
	date := row.Date
	if v, ok := patch["date"]; ok && v != nil {
		date = strings.TrimSpace(jsonutil.AsString(v))
		if !timeutil.IsDateKey(date) {
			return nil, apperr.Tool("INVALID_INPUT", "date: YYYY-MM-DD")
		}
	}
	timePtr := row.Time
	if v, ok := patch["time"]; ok && v != nil {
		timeValue := strings.TrimSpace(jsonutil.AsString(v))
		if timeValue == "" {
			timePtr = nil
		} else if !ValidTime(timeValue) {
			return nil, apperr.Tool("INVALID_INPUT", "time: HH:mm")
		} else {
			timePtr = &timeValue
		}
	}
	mealType := row.MealType
	if v, ok := patch["meal_type"]; ok && v != nil {
		mealType = strings.TrimSpace(jsonutil.AsString(v))
		if !ValidMealType(mealType) {
			return nil, apperr.Tool("INVALID_INPUT", "meal_type: breakfast | lunch | dinner | snack")
		}
	}
	notePtr := row.Note
	if v, ok := patch["note"]; ok && v != nil {
		note, err := ValidateNote(jsonutil.AsString(v))
		if err != nil {
			return nil, err
		}
		if note == "" {
			notePtr = nil
		} else {
			notePtr = &note
		}
	}
	now := timeutil.NowMS()
	rawItems, hasItems := patch["items"]
	rawItemsPresent := hasItems && rawItems != nil
	var parsed []parsedItem
	if rawItemsPresent {
		parsed, err = s.parseNewItems(ctx, userID, rawItems)
		if err != nil {
			return nil, err
		}
		for _, item := range parsed {
			if item.FoodItem.ID == "" {
				continue
			}
		}
	}
	if rawItemsPresent {
		if err := s.replaceMealItems(ctx, userID, row.ID, parsed, now); err != nil {
			return nil, err
		}
	}
	if err := s.Store.UpdateMealFields(ctx, sqlc.UpdateMealFieldsParams{
		ID: row.ID, Date: date, Time: timePtr, MealType: mealType, Note: notePtr,
		UpdatedAt: now, UserID: userID,
	}); err != nil {
		return nil, err
	}
	return s.GetMeal(ctx, userID, row.ID)
}

func (s *Service) replaceMealItems(ctx context.Context, userID, mealID string, parsed []parsedItem, now int64) error {
	existing, err := s.Store.ListMealItemsByMealIDActive(ctx, mealID)
	if err != nil {
		return err
	}
	byID := map[string]sqlc.MealItem{}
	activeFood := map[string]string{}
	for _, item := range existing {
		byID[item.ID] = item
		activeFood[item.FoodItemID] = item.ID
	}
	// Preserve row ids by food identity: an item's stable public identity is
	// its row within the meal, even when MCP replaces the full list.
	finalFood := map[string]string{}
	for _, item := range parsed {
		foodID := item.FoodItem.ID
		if _, ok := finalFood[foodID]; ok {
			return apperr.Tool("INVALID_INPUT", "Food item appears twice in the meal.")
		}
		finalFood[foodID] = activeFood[foodID]
	}
	keep := map[string]bool{}
	for _, item := range parsed {
		if id := finalFood[item.FoodItem.ID]; id != "" {
			keep[id] = true
		}
	}
	for _, item := range existing {
		if keep[item.ID] {
			continue
		}
		if err := s.Store.SoftDeleteMealItemByID(ctx, sqlc.SoftDeleteMealItemByIDParams{
			ID: item.ID, DeletedAt: &now,
		}); err != nil {
			return err
		}
	}
	positionByFood := map[string]int{}
	for i, item := range parsed {
		positionByFood[item.FoodItem.ID] = i + 1
	}
	for _, item := range parsed {
		id := finalFood[item.FoodItem.ID]
		if id == "" {
			continue
		}
		row := byID[id]
		if err := s.Store.UpdateMealItemSync(ctx, sqlc.UpdateMealItemSyncParams{
			ID: id, FoodItemID: row.FoodItemID, Position: positionByFood[item.FoodItem.ID],
			Amount: item.Amount, Unit: item.Unit, UpdatedAt: now, DeletedAt: nil,
		}); err != nil {
			return err
		}
	}
	for _, item := range parsed {
		if finalFood[item.FoodItem.ID] != "" {
			continue
		}
		if err := s.Store.InsertMealItem(ctx, sqlc.InsertMealItemParams{
			ID: uuid.NewString(), MealID: mealID, FoodItemID: item.FoodItem.ID,
			Position: positionByFood[item.FoodItem.ID], Amount: item.Amount, Unit: item.Unit,
			CreatedAt: now, UpdatedAt: now,
		}); err != nil {
			return err
		}
	}
	return nil
}

func (s *Service) SoftDeleteMeal(ctx context.Context, userID, mealID string) (map[string]any, error) {
	row, err := s.Store.GetMealForUserActive(ctx, sqlc.GetMealForUserActiveParams{ID: mealID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
	}
	if err != nil {
		return nil, err
	}
	now := timeutil.NowMS()
	affected, err := s.Store.SoftDeleteMealForUser(ctx, sqlc.SoftDeleteMealForUserParams{
		ID: row.ID, UserID: userID, DeletedAt: &now,
	})
	if err != nil {
		return nil, err
	}
	if affected == 0 {
		return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
	}
	row.DeletedAt = &now
	row.UpdatedAt = now
	return map[string]any{"meal_id": row.ID, "deleted_at": now, "meal": mealValue(row)}, nil
}

func (s *Service) MealSnapshot(ctx context.Context, userID, mealID string) (map[string]any, error) {
	row, err := s.Store.GetMealForUser(ctx, sqlc.GetMealForUserParams{ID: mealID, UserID: userID})
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	items, err := s.Store.ListMealItemsByMealIDAll(ctx, row.ID)
	if err != nil {
		return nil, err
	}
	outItems := make([]map[string]any, 0, len(items))
	for _, item := range items {
		outItems = append(outItems, map[string]any{
			"id": item.ID, "mealId": item.MealID, "foodItemId": item.FoodItemID,
			"position": item.Position, "amount": item.Amount, "unit": item.Unit,
			"createdAt": item.CreatedAt, "updatedAt": item.UpdatedAt,
			"deletedAt": nullableInt64(item.DeletedAt),
		})
	}
	return map[string]any{"kind": "meal", "meal": mealValue(row), "items": outItems}, nil
}

func snapshotStringPtr(m map[string]any, key string) *string {
	if v, ok := m[key]; ok && v != nil {
		if s, okS := v.(string); okS && s != "" {
			return &s
		}
	}
	return nil
}

func snapshotInt64Ptr(m map[string]any, key string) *int64 {
	if v, ok := m[key]; ok && v != nil {
		if n, okN := jsonutil.AsInt64(v); okN {
			return &n
		}
	}
	return nil
}

func (s *Service) RestoreMealSnapshot(ctx context.Context, userID string, snapshot map[string]any) error {
	meal := jsonutil.AsMap(snapshot["meal"])
	mealID := jsonutil.AsString(meal["id"])
	if mealID == "" {
		return nil
	}
	if _, err := s.Store.GetMealForUser(ctx, sqlc.GetMealForUserParams{ID: mealID, UserID: userID}); database.IsNotFound(err) {
		return apperr.Tool("MEAL_NOT_FOUND", "Cannot undo: meal not found.")
	} else if err != nil {
		return err
	}
	if err := s.Store.HardDeleteMealItemsByMealID(ctx, mealID); err != nil {
		return err
	}
	createdAt, _ := jsonutil.AsInt64(meal["createdAt"])
	updatedAt, _ := jsonutil.AsInt64(meal["updatedAt"])
	if err := s.Store.UpdateMealFull(ctx, sqlc.UpdateMealFullParams{
		ID: mealID, Date: jsonutil.AsString(meal["date"]), Time: snapshotStringPtr(meal, "time"),
		MealType: jsonutil.AsString(meal["mealType"]), Note: snapshotStringPtr(meal, "note"),
		CreatedAt: createdAt, UpdatedAt: updatedAt, DeletedAt: snapshotInt64Ptr(meal, "deletedAt"),
		Source: jsonutil.AsString(meal["source"]), UserID: userID,
	}); err != nil {
		return err
	}
	rawItems, _ := snapshot["items"].([]any)
	for _, raw := range rawItems {
		item := jsonutil.AsMap(raw)
		amount, _ := jsonutil.AsFloat(item["amount"])
		created, _ := jsonutil.AsInt64(item["createdAt"])
		updated, _ := jsonutil.AsInt64(item["updatedAt"])
		position, _ := jsonutil.AsInt(item["position"])
		if err := s.Store.InsertMealItemFull(ctx, sqlc.InsertMealItemFullParams{
			ID: jsonutil.AsString(item["id"]), MealID: mealID,
			FoodItemID: jsonutil.AsString(item["foodItemId"]), Position: position,
			Amount: amount, Unit: jsonutil.AsString(item["unit"]), CreatedAt: created,
			UpdatedAt: updated, DeletedAt: snapshotInt64Ptr(item, "deletedAt"),
		}); err != nil {
			return err
		}
	}
	return nil
}

func (s *Service) HardDeleteMeal(ctx context.Context, userID, mealID string) error {
	if _, err := s.Store.GetMealForUser(ctx, sqlc.GetMealForUserParams{ID: mealID, UserID: userID}); database.IsNotFound(err) {
		return nil
	} else if err != nil {
		return err
	}
	if err := s.Store.HardDeleteMealItemsByMealID(ctx, mealID); err != nil {
		return err
	}
	_, err := s.Store.DeleteMealByIDAndUser(ctx, sqlc.DeleteMealByIDAndUserParams{ID: mealID, UserID: userID})
	return err
}

func (s *Service) LatestMeal(ctx context.Context, userID string) (map[string]any, error) {
	row, err := s.Store.GetLatestMealForUser(ctx, userID)
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	bundles, err := s.AssembleMealBundles(ctx, userID, []sqlc.Meal{row}, false)
	if err != nil {
		return nil, err
	}
	return bundles[0], nil
}
