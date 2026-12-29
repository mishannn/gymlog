package nutrition

import (
	"context"
	"fmt"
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
	MaxMacro          = 1000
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

var nutrientKeys = []string{"calories", "protein", "fat", "carbs"}

// Nutrients holds optional food values: calories in kcal and macros in grams,
// per 100 g/ml for g/ml units or per piece for pcs.
type Nutrients struct {
	Calories *float64
	Protein  *float64
	Fat      *float64
	Carbs    *float64
}

func (n Nutrients) Get(key string) *float64 {
	switch key {
	case "calories":
		return n.Calories
	case "protein":
		return n.Protein
	case "fat":
		return n.Fat
	case "carbs":
		return n.Carbs
	}
	return nil
}

func (n *Nutrients) Set(key string, value *float64) {
	switch key {
	case "calories":
		n.Calories = value
	case "protein":
		n.Protein = value
	case "fat":
		n.Fat = value
	case "carbs":
		n.Carbs = value
	}
}

func FoodItemNutrients(row sqlc.FoodItem) Nutrients {
	return Nutrients{Calories: row.Calories, Protein: row.Protein, Fat: row.Fat, Carbs: row.Carbs}
}

func (n Nutrients) AssignTo(row *sqlc.FoodItem) {
	row.Calories = n.Calories
	row.Protein = n.Protein
	row.Fat = n.Fat
	row.Carbs = n.Carbs
}

// NutrientPatch contains only fields present in an update, so absent fields
// keep their current value while an explicit null clears it.
type NutrientPatch map[string]*float64

func ParseNutrientPatch(raw map[string]any) (NutrientPatch, error) {
	patch := NutrientPatch{}
	for _, key := range nutrientKeys {
		value, present := raw[key]
		if !present {
			continue
		}
		parsed, err := ValidateNutrient(key, value)
		if err != nil {
			return nil, err
		}
		patch[key] = parsed
	}
	return patch, nil
}

func (p NutrientPatch) Apply(base Nutrients) Nutrients {
	for key, value := range p {
		base.Set(key, value)
	}
	return base
}

// ValidateNutrient accepts nil (unknown value) or a number from 0 to the
// nutrient limit: 10000 for calories and 1000 for macros.
func ValidateNutrient(key string, value any) (*float64, error) {
	if value == nil {
		return nil, nil
	}
	limit := float64(MaxMacro)
	if key == "calories" {
		limit = MaxCalories
	}
	number, ok := jsonutil.AsFloat(value)
	if !ok || math.IsNaN(number) || math.IsInf(number, 0) || number < 0 || number > limit {
		return nil, apperr.Tool("INVALID_INPUT", fmt.Sprintf("%s must be between 0 and %g.", key, limit))
	}
	rounded := math.Round(number*10) / 10
	return &rounded, nil
}

func ValidateCalories(value any) (*float64, error) {
	return ValidateNutrient("calories", value)
}

func nullableFloat(value *float64) any {
	if value == nil {
		return nil
	}
	return *value
}

func addNutrients(target map[string]any, row sqlc.FoodItem) map[string]any {
	nutrients := FoodItemNutrients(row)
	for _, key := range nutrientKeys {
		target[key] = nullableFloat(nutrients.Get(key))
	}
	return target
}

func FoodItemValue(row sqlc.FoodItem) map[string]any {
	return addNutrients(map[string]any{
		"id": row.ID, "name": row.Name, "normalized_name": row.NormalizedName,
		"default_unit": row.DefaultUnit,
		"created_at":   row.CreatedAt, "updated_at": row.UpdatedAt,
	}, row)
}

func FoodItemSyncValue(row sqlc.FoodItem) map[string]any {
	return addNutrients(map[string]any{
		"id": row.ID, "name": row.Name, "normalizedName": row.NormalizedName,
		"defaultUnit": row.DefaultUnit,
		"isActive":    row.IsActive, "createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
	}, row)
}

func FoodItemRef(row sqlc.FoodItem) map[string]any {
	return addNutrients(map[string]any{
		"id": row.ID, "name": row.Name, "defaultUnit": row.DefaultUnit,
	}, row)
}

func (s *Service) ListFoodItems(ctx context.Context, userID string) ([]sqlc.FoodItem, error) {
	return s.Store.ListAllFoodItemsByOwner(ctx, userID)
}

func (s *Service) SearchFoodItems(ctx context.Context, userID, query string, limit int) ([]map[string]any, error) {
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
		if !row.IsActive {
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
		return strings.ToLower(matches[i].row.Name) < strings.ToLower(matches[j].row.Name)
	})
	if len(matches) > limit {
		matches = matches[:limit]
	}
	items := make([]map[string]any, 0, len(matches))
	for _, match := range matches {
		items = append(items, addNutrients(map[string]any{
			"id": match.row.ID, "name": match.row.Name, "default_unit": match.row.DefaultUnit,
			"created_at": match.row.CreatedAt, "updated_at": match.row.UpdatedAt,
		}, match.row))
	}
	return items, nil
}

func (s *Service) CreateFoodItem(ctx context.Context, userID, nameRaw, unitRaw string, nutrientInput map[string]any) (map[string]any, error) {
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
	patch, err := ParseNutrientPatch(nutrientInput)
	if err != nil {
		return nil, err
	}
	nutrients := patch.Apply(Nutrients{})
	now := timeutil.NowMS()
	if existing, err := s.Store.FindFoodItemByNormalizedName(ctx, sqlc.FindFoodItemByNormalizedNameParams{
		OwnerID: userID, NormalizedName: normalized,
	}); err == nil {
		if existing.IsActive {
			return nil, apperr.Tool("FOOD_ITEM_EXISTS", "A food item with this name already exists.",
				apperr.WithHint("Use update_food_item to edit the existing item."),
				apperr.WithCandidates(FoodItemRef(existing)))
		}
		// A deleted row is reused so historical meals keep resolving this id.
		if err := s.Store.UpdateFoodItemFields(ctx, sqlc.UpdateFoodItemFieldsParams{
			ID: existing.ID, Name: name, NormalizedName: normalized,
			DefaultUnit: unit, Calories: nutrients.Calories, Protein: nutrients.Protein,
			Fat: nutrients.Fat, Carbs: nutrients.Carbs, UpdatedAt: now, OwnerID: userID,
		}); err != nil {
			return nil, err
		}
		if err := s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
			ID: existing.ID, OwnerID: userID, IsActive: true, UpdatedAt: now,
		}); err != nil {
			return nil, err
		}
		existing.Name = name
		existing.NormalizedName = normalized
		existing.DefaultUnit = unit
		nutrients.AssignTo(&existing)
		existing.IsActive = true
		existing.UpdatedAt = now
		return FoodItemValue(existing), nil
	} else if !database.IsNotFound(err) {
		return nil, err
	}
	row := sqlc.FoodItem{
		ID: uuid.NewString(), OwnerID: userID, Name: name, NormalizedName: normalized,
		DefaultUnit: unit, IsActive: true, CreatedAt: now, UpdatedAt: now,
	}
	nutrients.AssignTo(&row)
	if err := s.Store.InsertFoodItem(ctx, sqlc.InsertFoodItemParams{
		ID: row.ID, OwnerID: row.OwnerID, Name: row.Name, NormalizedName: row.NormalizedName,
		DefaultUnit: row.DefaultUnit, Calories: row.Calories, Protein: row.Protein,
		Fat: row.Fat, Carbs: row.Carbs, IsActive: row.IsActive,
		CreatedAt: row.CreatedAt, UpdatedAt: row.UpdatedAt,
	}); err != nil {
		return nil, err
	}
	return FoodItemValue(row), nil
}

func (s *Service) UpdateFoodItem(ctx context.Context, userID, itemID string, patch map[string]any) (map[string]any, error) {
	row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: itemID, OwnerID: userID})
	if database.IsNotFound(err) || (err == nil && !row.IsActive) {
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
	nutrientPatch, err := ParseNutrientPatch(patch)
	if err != nil {
		return nil, err
	}
	nutrients := nutrientPatch.Apply(FoodItemNutrients(row))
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
		Calories: nutrients.Calories, Protein: nutrients.Protein, Fat: nutrients.Fat,
		Carbs: nutrients.Carbs, UpdatedAt: now, OwnerID: userID,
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

func (s *Service) DeleteFoodItem(ctx context.Context, userID, itemID string) (map[string]any, error) {
	row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: itemID, OwnerID: userID})
	if database.IsNotFound(err) || (err == nil && !row.IsActive) {
		return nil, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.")
	}
	if err != nil {
		return nil, err
	}
	now := timeutil.NowMS()
	if err := s.Store.SetFoodItemActive(ctx, sqlc.SetFoodItemActiveParams{
		ID: row.ID, OwnerID: userID, IsActive: false, UpdatedAt: now,
	}); err != nil {
		return nil, err
	}
	row.IsActive = false
	row.UpdatedAt = now
	return FoodItemValue(row), nil
}

func (s *Service) ResolveFoodItem(ctx context.Context, userID, value string) (sqlc.FoodItem, error) {
	value = strings.TrimSpace(value)
	if value == "" {
		return sqlc.FoodItem{}, apperr.Tool("INVALID_INPUT", "food_item is required.")
	}
	if row, err := s.Store.GetFoodItemForOwner(ctx, sqlc.GetFoodItemForOwnerParams{ID: value, OwnerID: userID}); err == nil {
		if !row.IsActive {
			return sqlc.FoodItem{}, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.",
				apperr.WithHint("Create it with create_food_item or search_food_items first."))
		}
		return row, nil
	} else if !database.IsNotFound(err) {
		return sqlc.FoodItem{}, err
	}
	normalized := NormalizeFoodName(value)
	if row, err := s.Store.FindFoodItemByNormalizedName(ctx, sqlc.FindFoodItemByNormalizedNameParams{
		OwnerID: userID, NormalizedName: normalized,
	}); err == nil {
		if !row.IsActive {
			return sqlc.FoodItem{}, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.",
				apperr.WithHint("Create it with create_food_item or search_food_items first."))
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
		if !row.IsActive {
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
			candidates = append(candidates, FoodItemRef(row))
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
		"foodItem": addNutrients(map[string]any{
			"id": row.ID, "name": row.Name, "defaultUnit": row.DefaultUnit,
			"isActive": row.IsActive, "createdAt": row.CreatedAt, "updatedAt": row.UpdatedAt,
		}, row),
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
	patch, err := ParseNutrientPatch(item)
	if err != nil {
		return err
	}
	nutrients := patch.Apply(FoodItemNutrients(row))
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
		Calories: nutrients.Calories, Protein: nutrients.Protein, Fat: nutrients.Fat,
		Carbs: nutrients.Carbs, IsActive: isActive, CreatedAt: createdAt, UpdatedAt: updatedAt, OwnerID: userID,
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
