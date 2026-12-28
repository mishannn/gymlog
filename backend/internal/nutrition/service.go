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

const (
	MaxFoodNameLength = 120
	MaxNoteLength     = 2000
	MaxAmount         = 100000
	MaxCalories       = 10000
	MaxMealItems      = 100
)

var validUnits = map[string]bool{"g": true, "ml": true, "pcs": true}
var validMealTypes = map[string]bool{"breakfast": true, "lunch": true, "dinner": true, "snack": true}

type Service struct {
	Store *database.Store
}

func New(store *database.Store) *Service { return &Service{Store: store} }

func NormalizeFoodName(value string) string {
	value = strings.ToLower(strings.TrimSpace(value))
	value = strings.ReplaceAll(value, "ё", "е")
	return strings.Join(strings.Fields(value), " ")
}

func ValidUnit(unit string) bool { return validUnits[unit] }

func ValidMealType(mealType string) bool { return validMealTypes[mealType] }

func ValidTime(value string) bool {
	if len(value) != 5 || value[2] != ':' {
		return false
	}
	hour := int(value[0]-'0')*10 + int(value[1]-'0')
	minute := int(value[3]-'0')*10 + int(value[4]-'0')
	return value[0] >= '0' && value[0] <= '9' && value[1] >= '0' && value[1] <= '9' &&
		value[3] >= '0' && value[3] <= '9' && value[4] >= '0' && value[4] <= '9' &&
		hour >= 0 && hour <= 23 && minute >= 0 && minute <= 59
}

func ValidateName(value string) (string, string, error) {
	name := strings.Join(strings.Fields(strings.TrimSpace(value)), " ")
	if name == "" {
		return "", "", apperr.Tool("INVALID_INPUT", "Food item name is required.")
	}
	if len([]rune(name)) > MaxFoodNameLength {
		return "", "", apperr.Tool("INVALID_INPUT", "Food item name must be at most 120 characters.")
	}
	return name, NormalizeFoodName(name), nil
}

func ValidateAmount(value any) (float64, error) {
	amount, ok := jsonutil.AsFloat(value)
	if !ok || math.IsNaN(amount) || math.IsInf(amount, 0) || amount <= 0 || amount > MaxAmount {
		return 0, apperr.Tool("INVALID_INPUT", "amount must be greater than 0 and at most 100000.")
	}
	return math.Round(amount*100) / 100, nil
}

func ValidateNote(value string) (string, error) {
	note := strings.TrimSpace(value)
	if len([]rune(note)) > MaxNoteLength {
		return "", apperr.Tool("INVALID_INPUT", "note must be at most 2000 characters.")
	}
	return note, nil
}

// ValidateCalories accepts nil (unknown calories) or a number from 0 to 10000.
// Calories are stored per 100 g/ml for g/ml units or per piece for pcs.
func ValidateCalories(value any) (*float64, error) {
	if value == nil {
		return nil, nil
	}
	calories, ok := jsonutil.AsFloat(value)
	if !ok || math.IsNaN(calories) || math.IsInf(calories, 0) || calories < 0 || calories > MaxCalories {
		return nil, apperr.Tool("INVALID_INPUT", "calories must be between 0 and 10000.")
	}
	rounded := math.Round(calories*10) / 10
	return &rounded, nil
}

func nullableFloat(value *float64) any {
	if value == nil {
		return nil
	}
	return *value
}

func FoodItemValue(row sqlc.FoodItem) map[string]any {
	return map[string]any{
		"id": row.ID, "name": row.Name, "normalized_name": row.NormalizedName,
		"default_unit": row.DefaultUnit, "calories": nullableFloat(row.Calories),
		"is_active": row.IsActive, "created_at": row.CreatedAt, "updated_at": row.UpdatedAt,
	}
}

func FoodItemSyncValue(row sqlc.FoodItem) map[string]any {
	return map[string]any{
		"id": row.ID, "name": row.Name, "normalizedName": row.NormalizedName,
		"defaultUnit": row.DefaultUnit, "calories": nullableFloat(row.Calories),
		"isActive": row.IsActive, "createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
	}
}

func FoodItemRef(row sqlc.FoodItem) map[string]any {
	return map[string]any{
		"id": row.ID, "name": row.Name, "defaultUnit": row.DefaultUnit,
		"calories": nullableFloat(row.Calories), "isActive": row.IsActive,
	}
}

func (s *Service) ListFoodItems(ctx context.Context, userID string) ([]sqlc.FoodItem, error) {
	return s.Store.ListAllFoodItemsByOwner(ctx, userID)
}

func (s *Service) SearchFoodItems(ctx context.Context, userID, query string, includeArchived bool, limit int) ([]map[string]any, error) {
	if limit <= 0 {
		limit = 20
	}
	if limit > 50 {
		limit = 50
	}
	rows, err := s.ListFoodItems(ctx, userID)
	if err != nil {
		return nil, err
	}
	needle := NormalizeFoodName(query)
	type scored struct {
		row   sqlc.FoodItem
		score int
	}
	var matches []scored
	for _, row := range rows {
		if !includeArchived && !row.IsActive {
			continue
		}
		score := 10
		if needle != "" {
			if row.NormalizedName == needle {
				score = 0
			} else if strings.HasPrefix(row.NormalizedName, needle) {
				score = 1
			} else if strings.Contains(row.NormalizedName, needle) {
				score = 2
			} else {
				tokens := strings.Fields(needle)
				all := len(tokens) > 0
				for _, token := range tokens {
					if !strings.Contains(row.NormalizedName, token) {
						all = false
						break
					}
				}
				if !all {
					continue
				}
				score = 3
			}
		}
		matches = append(matches, scored{row: row, score: score})
	}
	sort.SliceStable(matches, func(i, j int) bool {
		if matches[i].score != matches[j].score {
			return matches[i].score < matches[j].score
		}
		if matches[i].row.IsActive != matches[j].row.IsActive {
			return matches[i].row.IsActive
		}
		return strings.ToLower(matches[i].row.Name) < strings.ToLower(matches[j].row.Name)
	})
	if len(matches) > limit {
		matches = matches[:limit]
	}
	items := make([]map[string]any, 0, len(matches))
	for _, match := range matches {
		items = append(items, map[string]any{
			"id": match.row.ID, "name": match.row.Name, "default_unit": match.row.DefaultUnit,
			"calories":  nullableFloat(match.row.Calories),
			"is_active": match.row.IsActive, "created_at": match.row.CreatedAt, "updated_at": match.row.UpdatedAt,
		})
	}
	return items, nil
}

func (s *Service) CreateFoodItem(ctx context.Context, userID, nameRaw, unitRaw string, caloriesRaw any) (map[string]any, error) {
	name, normalized, err := ValidateName(nameRaw)
	if err != nil {
		return nil, err
	}
	unit := strings.TrimSpace(unitRaw)
	if unit == "" {
		unit = "g"
	}
	if !ValidUnit(unit) {
		return nil, apperr.Tool("INVALID_INPUT", "default_unit: g | ml | pcs")
	}
	calories, err := ValidateCalories(caloriesRaw)
	if err != nil {
		return nil, err
	}
	if existing, err := s.Store.FindFoodItemByNormalizedName(ctx, sqlc.FindFoodItemByNormalizedNameParams{
		OwnerID: userID, NormalizedName: normalized,
	}); err == nil {
		hint := "Use update_food_item to edit the existing item."
		if !existing.IsActive {
			hint = "This item is archived; restore it with update_food_item is_active=true."
		}
		return nil, apperr.Tool("FOOD_ITEM_EXISTS", "A food item with this name already exists.",
			apperr.WithHint(hint), apperr.WithCandidates(FoodItemRef(existing)))
	} else if !database.IsNotFound(err) {
		return nil, err
	}
	now := timeutil.NowMS()
	row := sqlc.FoodItem{
		ID: uuid.NewString(), OwnerID: userID, Name: name, NormalizedName: normalized,
		DefaultUnit: unit, Calories: calories, IsActive: true, CreatedAt: now, UpdatedAt: now,
	}
	if err := s.Store.InsertFoodItem(ctx, sqlc.InsertFoodItemParams{
		ID: row.ID, OwnerID: row.OwnerID, Name: row.Name, NormalizedName: row.NormalizedName,
		DefaultUnit: row.DefaultUnit, Calories: row.Calories, IsActive: row.IsActive,
		CreatedAt: row.CreatedAt, UpdatedAt: row.UpdatedAt,
	}); err != nil {
		return nil, err
	}
	return FoodItemValue(row), nil
}

func (s *Service) UpdateFoodItem(ctx context.Context, userID, itemID string, patch map[string]any) (map[string]any, error) {
	row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: itemID, OwnerID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.")
	}
	if err != nil {
		return nil, err
	}
	name := row.Name
	if v, ok := patch["name"]; ok && v != nil {
		name, _, err = ValidateName(jsonutil.AsString(v))
		if err != nil {
			return nil, err
		}
	}
	normalized := NormalizeFoodName(name)
	unit := row.DefaultUnit
	if v, ok := patch["default_unit"]; ok && v != nil {
		unit = strings.TrimSpace(jsonutil.AsString(v))
		if !ValidUnit(unit) {
			return nil, apperr.Tool("INVALID_INPUT", "default_unit: g | ml | pcs")
		}
	}
	calories := row.Calories
	if v, ok := patch["calories"]; ok {
		parsed, err := ValidateCalories(v)
		if err != nil {
			return nil, err
		}
		calories = parsed
	}
	isActive := row.IsActive
	if v, ok := patch["is_active"]; ok && v != nil {
		b, okB := v.(bool)
		if !okB {
			return nil, apperr.Tool("INVALID_INPUT", "is_active must be boolean.")
		}
		isActive = b
	}
	if existing, err := s.Store.FindFoodItemByNormalizedName(ctx, sqlc.FindFoodItemByNormalizedNameParams{
		OwnerID: userID, NormalizedName: normalized,
	}); err == nil && existing.ID != row.ID {
		return nil, apperr.Tool("FOOD_ITEM_EXISTS", "Another food item with this name already exists.",
			apperr.WithCandidates(FoodItemRef(existing)))
	} else if err != nil && !database.IsNotFound(err) {
		return nil, err
	}
	now := timeutil.NowMS()
	if err := s.Store.UpdateFoodItemFields(ctx, sqlc.UpdateFoodItemFieldsParams{
		ID: row.ID, Name: name, NormalizedName: normalized, DefaultUnit: unit,
		Calories: calories, UpdatedAt: now, OwnerID: userID,
	}); err != nil {
		return nil, err
	}
	if err := s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
		ID: row.ID, OwnerID: userID, IsActive: isActive, UpdatedAt: now,
	}); err != nil {
		return nil, err
	}
	updated, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: row.ID, OwnerID: userID})
	if err != nil {
		return nil, err
	}
	return FoodItemValue(updated), nil
}

func (s *Service) FoodItemUses(ctx context.Context, userID, itemID string) (int64, error) {
	return s.Store.CountFoodItemUses(ctx, sqlc.CountFoodItemUsesParams{FoodItemID: itemID, OwnerID: userID})
}

func (s *Service) ArchiveFoodItem(ctx context.Context, userID, itemID string) (map[string]any, error) {
	row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: itemID, OwnerID: userID})
	if database.IsNotFound(err) {
		return nil, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.")
	}
	if err != nil {
		return nil, err
	}
	if row.IsActive {
		now := timeutil.NowMS()
		if err := s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
			ID: row.ID, OwnerID: userID, IsActive: false, UpdatedAt: now,
		}); err != nil {
			return nil, err
		}
		row.IsActive = false
		row.UpdatedAt = now
	}
	return FoodItemValue(row), nil
}

func (s *Service) ResolveFoodItem(ctx context.Context, userID, value string, allowArchived bool) (sqlc.FoodItem, error) {
	value = strings.TrimSpace(value)
	if value == "" {
		return sqlc.FoodItem{}, apperr.Tool("INVALID_INPUT", "food_item is required.")
	}
	if row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: value, OwnerID: userID}); err == nil {
		if !row.IsActive && !allowArchived {
			return sqlc.FoodItem{}, apperr.Tool("FOOD_ITEM_ARCHIVED", "Food item is archived.",
				apperr.WithHint("Restore it with update_food_item is_active=true."), apperr.WithCandidates(FoodItemRef(row)))
		}
		return row, nil
	} else if !database.IsNotFound(err) {
		return sqlc.FoodItem{}, err
	}
	normalized := NormalizeFoodName(value)
	if row, err := s.Store.FindFoodItemByNormalizedName(ctx, sqlc.FindFoodItemByNormalizedNameParams{
		OwnerID: userID, NormalizedName: normalized,
	}); err == nil {
		if !row.IsActive && !allowArchived {
			return sqlc.FoodItem{}, apperr.Tool("FOOD_ITEM_ARCHIVED", "Food item is archived.",
				apperr.WithHint("Restore it with update_food_item is_active=true."), apperr.WithCandidates(FoodItemRef(row)))
		}
		return row, nil
	} else if !database.IsNotFound(err) {
		return sqlc.FoodItem{}, err
	}
	rows, err := s.Store.ListAllFoodItemsByOwner(ctx, userID)
	if err != nil {
		return sqlc.FoodItem{}, err
	}
	tokens := strings.Fields(normalized)
	var matches []sqlc.FoodItem
	for _, row := range rows {
		if !row.IsActive && !allowArchived {
			continue
		}
		all := len(tokens) > 0
		for _, token := range tokens {
			if !strings.Contains(row.NormalizedName, token) {
				all = false
				break
			}
		}
		if all {
			matches = append(matches, row)
		}
	}
	if len(matches) == 1 {
		return matches[0], nil
	}
	if len(matches) > 1 {
		candidates := make([]map[string]any, 0, len(matches))
		for _, row := range matches {
			candidates = append(candidates, map[string]any{
				"id": row.ID, "name": row.Name, "default_unit": row.DefaultUnit, "is_active": row.IsActive,
			})
		}
		if len(candidates) > 10 {
			candidates = candidates[:10]
		}
		return sqlc.FoodItem{}, apperr.Tool("AMBIGUOUS_FOOD_ITEM", "Several food items match this name.",
			apperr.WithHint("Use the exact id or a more specific name."), apperr.WithCandidates(candidates))
	}
	return sqlc.FoodItem{}, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.",
		apperr.WithHint("Create it with create_food_item or search_food_items first."))
}

func (s *Service) FoodItemSnapshot(ctx context.Context, userID, itemID string) (map[string]any, error) {
	row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: itemID, OwnerID: userID})
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return map[string]any{
		"kind": "food_item",
		"foodItem": map[string]any{
			"id": row.ID, "name": row.Name, "defaultUnit": row.DefaultUnit,
			"calories": nullableFloat(row.Calories), "isActive": row.IsActive,
			"createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
		},
	}, nil
}

func (s *Service) RestoreFoodItemSnapshot(ctx context.Context, userID string, snapshot map[string]any) error {
	item := jsonutil.AsMap(snapshot["foodItem"])
	id := jsonutil.AsString(item["id"])
	if id == "" {
		return nil
	}
	row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: id, OwnerID: userID})
	if database.IsNotFound(err) {
		return nil
	}
	if err != nil {
		return err
	}
	name := jsonutil.AsString(item["name"])
	if name == "" {
		name = row.Name
	}
	unit := jsonutil.AsString(item["defaultUnit"])
	if !ValidUnit(unit) {
		unit = row.DefaultUnit
	}
	calories := row.Calories
	if raw, present := item["calories"]; present {
		parsed, err := ValidateCalories(raw)
		if err != nil {
			return err
		}
		calories = parsed
	}
	isActive, ok := item["isActive"].(bool)
	if !ok {
		isActive = row.IsActive
	}
	createdAt, _ := jsonutil.AsInt64(item["createdAt"])
	updatedAt, _ := jsonutil.AsInt64(item["updatedAt"])
	if createdAt == 0 {
		createdAt = row.CreatedAt
	}
	if updatedAt == 0 {
		updatedAt = timeutil.NowMS()
	}
	return s.Store.UpdateFoodItemFull(ctx, sqlc.UpdateFoodItemFullParams{
		ID: row.ID, Name: name, NormalizedName: NormalizeFoodName(name), DefaultUnit: unit,
		Calories: calories, IsActive: isActive, CreatedAt: createdAt, UpdatedAt: updatedAt, OwnerID: userID,
	})
}

func (s *Service) UndoCreateFoodItem(ctx context.Context, userID, itemID string) error {
	uses, err := s.FoodItemUses(ctx, userID, itemID)
	if err != nil {
		return err
	}
	if uses > 0 {
		return s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
			ID: itemID, OwnerID: userID, IsActive: false, UpdatedAt: timeutil.NowMS(),
		})
	}
	return s.Store.DeleteFoodItemByIDAndOwner(ctx, sqlc.DeleteFoodItemByIDAndOwnerParams{
		ID: itemID, OwnerID: userID,
	})
}

func (s *Service) UserToday(ctx context.Context, userID string) string {
	tz := "Europe/Moscow"
	if row, err := s.Store.GetProfileByUserID(ctx, userID); err == nil && row.Timezone != "" {
		tz = row.Timezone
	}
	return timeutil.TodayKey(tz)
}
