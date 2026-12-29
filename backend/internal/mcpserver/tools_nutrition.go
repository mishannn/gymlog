package mcpserver

import (
	"context"

	"gymlog/internal/apperr"
	"gymlog/internal/audit"
	"gymlog/internal/database"
	"gymlog/internal/jsonutil"
	"gymlog/internal/oauth"
	"gymlog/internal/services"
)

func nutritionNutrientSchema(description string, maximum int) map[string]any {
	return map[string]any{
		"type":        []string{"number", "null"},
		"minimum":     0,
		"maximum":     maximum,
		"description": description,
	}
}

func nutritionMacroSchema(name string) map[string]any {
	return nutritionNutrientSchema(
		"Optional "+name+" in grams per 100 g or 100 ml for g/ml units, or grams per piece for pcs. Null clears it on update.",
		1000,
	)
}

func withNutritionSchemas(fields map[string]any) map[string]any {
	fields["calories"] = nutritionNutrientSchema(
		"Optional calories: kcal per 100 g or 100 ml for g/ml units, or kcal per piece for pcs. Null clears it on update.",
		10000,
	)
	fields["protein"] = nutritionMacroSchema("protein")
	fields["fat"] = nutritionMacroSchema("fat")
	fields["carbs"] = nutritionMacroSchema("carbs")
	return fields
}

func nutritionItemSchema() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"id":        prop("string", "Existing meal item id when updating"),
			"food_item": prop("string", "Food item id or exact name"),
			"amount":    map[string]any{"type": "number", "exclusiveMinimum": 0, "maximum": 100000},
			"unit":      map[string]any{"type": "string", "enum": []string{"g", "ml", "pcs"}},
		},
		"required": []string{"food_item", "amount"},
	}
}

var nutritionToolSpecs = []ToolSpec{
	{
		Name: "search_food_items", Title: "Search food catalog",
		Description: "Search the user's personal food catalog by name. Includes calories and macros (protein, fat, carbs) per 100 g/ml or per piece. Use it before log_meal when you do not know an id or exact name.",
		Schema: schemaObject(map[string]any{
			"query": prop("string", "Name fragment; empty lists the catalog"),
			"limit": map[string]any{"type": "integer", "minimum": 1, "maximum": 50},
		}),
	},
	{
		Name: "list_meals", Title: "Meal history",
		Description: "List meals for a date range with item counts, compact item previews, calories, macros (protein, fat, carbs) and their _complete flags.",
		Schema: schemaObject(map[string]any{
			"from":  prop("string", "YYYY-MM-DD"),
			"to":    prop("string", "YYYY-MM-DD"),
			"limit": map[string]any{"type": "integer", "minimum": 1, "maximum": 100},
		}),
	},
	{
		Name: "get_meal", Title: "Meal",
		Description: "Get a meal with its items, amounts, units, food catalog references, computed item calories and macros, and meal totals.",
		Schema: schemaObject(map[string]any{
			"meal_id": prop("string", ""),
		}, "meal_id"),
	},
	{
		Name: "create_food_item", Title: "Create food item",
		Description: "Create a personal food catalog item. default_unit is g, ml or pcs (default g). calories (kcal) and macros protein, fat, carbs (g) are optional, per 100 g/ml for g/ml or per piece for pcs. request_id is required.",
		Schema: schemaObject(withNutritionSchemas(map[string]any{
			"request_id":   prop("string", ""),
			"name":         prop("string", ""),
			"default_unit": map[string]any{"type": "string", "enum": []string{"g", "ml", "pcs"}},
		}), "request_id", "name"),
	},
	{
		Name: "update_food_item", Title: "Update food item",
		Description: "Rename a food item, change its default unit, or set/clear calories and macros (protein, fat, carbs). request_id is required.",
		Schema: schemaObject(withNutritionSchemas(map[string]any{
			"request_id":   prop("string", ""),
			"food_item_id": prop("string", ""),
			"name":         prop("string", ""),
			"default_unit": map[string]any{"type": "string", "enum": []string{"g", "ml", "pcs"}},
		}), "request_id", "food_item_id"),
	},
	{
		Name: "delete_food_item", Title: "Delete food item",
		Description: "Delete a food item from the catalog. Without confirm_token returns a preview and one-time token valid for 5 minutes; with it deletes the item from the catalog and picker. Past meals keep its name.",
		Schema: schemaObject(map[string]any{
			"request_id":    prop("string", ""),
			"food_item_id":  prop("string", ""),
			"confirm_token": prop("string", ""),
		}, "request_id", "food_item_id"),
	},
	{
		Name: "log_meal", Title: "Log meal",
		Description: "Create a meal with one or more food items. food_item accepts an id or exact name; unit defaults to the catalog default. request_id is required.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
			"date":       prop("string", "YYYY-MM-DD; defaults to today in the profile timezone"),
			"time":       prop("string", "HH:mm"),
			"meal_type":  map[string]any{"type": "string", "enum": []string{"breakfast", "lunch", "dinner", "snack"}},
			"note":       prop("string", ""),
			"items": map[string]any{
				"type": "array", "minItems": 1, "maxItems": 100, "items": nutritionItemSchema(),
			},
		}, "request_id", "meal_type", "items"),
	},
	{
		Name: "update_meal", Title: "Update meal",
		Description: "Update meal fields and/or replace its items. When items is passed it is the complete desired list; omitted existing items are deleted. request_id is required.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
			"meal_id":    prop("string", ""),
			"date":       prop("string", "YYYY-MM-DD"),
			"time":       prop("string", "HH:mm, empty string clears"),
			"meal_type":  map[string]any{"type": "string", "enum": []string{"breakfast", "lunch", "dinner", "snack"}},
			"note":       prop("string", "Empty string clears"),
			"items": map[string]any{
				"type": "array", "minItems": 1, "maxItems": 100, "items": nutritionItemSchema(),
			},
		}, "request_id", "meal_id"),
	},
	{
		Name: "delete_meal", Title: "Delete meal",
		Description: "Two-step meal deletion: without confirm_token returns a preview and a one-time token valid for 5 minutes; with the token soft-deletes the meal.",
		Schema: schemaObject(map[string]any{
			"request_id":    prop("string", ""),
			"meal_id":       prop("string", ""),
			"confirm_token": prop("string", ""),
		}, "request_id", "meal_id"),
	},
}

func dispatchNutritionTool(ctx context.Context, svcs *services.Set, identity *oauth.Identity, name string, args map[string]any) (bool, map[string]any, error) {
	userID := identity.UserID
	clientPtr := identity.ClientID
	switch name {
	case "search_food_items":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return true, nil, err
		}
		limit := 20
		if v, ok := jsonutil.AsInt(args["limit"]); ok && v > 0 {
			limit = v
		}
		items, err := svcs.Nutrition.SearchFoodItems(ctx, userID, strArg(args, "query"), limit)
		if err != nil {
			return true, nil, err
		}
		return true, map[string]any{"ok": true, "items": items}, nil

	case "list_meals":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return true, nil, err
		}
		payload, err := svcs.Nutrition.ListMeals(ctx, userID, args)
		return true, payload, err

	case "get_meal":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return true, nil, err
		}
		mealID := strArg(args, "meal_id")
		if mealID == "" {
			return true, nil, apperr.Tool("INVALID_INPUT", "meal_id is required.")
		}
		meal, err := svcs.Nutrition.GetMeal(ctx, userID, mealID)
		if err != nil {
			return true, nil, err
		}
		return true, map[string]any{"ok": true, "meal": meal}, nil

	case "create_food_item":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return true, nil, err
		}
		nameArg := strArg(args, "name")
		unitArg := strArg(args, "default_unit")
		payload, err := mcpWrite(ctx, svcs, identity, "create_food_item", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			created, err := txSvcs.Nutrition.CreateFoodItem(ctx, userID, nameArg, unitArg, args)
			if err != nil {
				return nil, err
			}
			itemID := jsonutil.AsString(created["id"])
			after, err := txSvcs.Nutrition.FoodItemSnapshot(ctx, userID, itemID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "create_food_item", map[string]any{
				"request_id": args["request_id"], "name": nameArg, "default_unit": unitArg,
				"calories": args["calories"], "protein": args["protein"],
				"fat": args["fat"], "carbs": args["carbs"],
			}, "food_item "+itemID, nil, after); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "food_item": created}, nil
		})
		return true, payload, err

	case "update_food_item":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return true, nil, err
		}
		itemID := strArg(args, "food_item_id")
		payload, err := mcpWrite(ctx, svcs, identity, "update_food_item", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Nutrition.FoodItemSnapshot(ctx, userID, itemID)
			if err != nil {
				return nil, err
			}
			if before == nil {
				return nil, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.")
			}
			patch := map[string]any{}
			for _, key := range []string{"name", "default_unit", "calories", "protein", "fat", "carbs"} {
				if value, ok := args[key]; ok {
					patch[key] = value
				}
			}
			updated, err := txSvcs.Nutrition.UpdateFoodItem(ctx, userID, itemID, patch)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Nutrition.FoodItemSnapshot(ctx, userID, itemID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "update_food_item", map[string]any{
				"request_id": args["request_id"], "food_item_id": itemID,
				"name": args["name"], "default_unit": args["default_unit"],
				"calories": args["calories"], "protein": args["protein"],
				"fat": args["fat"], "carbs": args["carbs"],
			}, "food_item "+itemID, before, after); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "food_item": updated}, nil
		})
		return true, payload, err

	case "delete_food_item":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return true, nil, err
		}
		itemID := strArg(args, "food_item_id")
		confirmToken := strArg(args, "confirm_token")
		payload, err := mcpWrite(ctx, svcs, identity, "delete_food_item", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Nutrition.FoodItemSnapshot(ctx, userID, itemID)
			if err != nil {
				return nil, err
			}
			if before == nil {
				return nil, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.")
			}
			if beforeItem := jsonutil.AsMap(before["foodItem"]); beforeItem["isActive"] == false {
				return nil, apperr.Tool("FOOD_ITEM_NOT_FOUND", "Food item not found.")
			}
			if confirmToken == "" {
				uses, err := txSvcs.Nutrition.FoodItemUses(ctx, userID, itemID)
				if err != nil {
					return nil, err
				}
				confirm, err := txSvcs.Idempotency.CreateConfirm(ctx, userID, "delete_food_item", map[string]any{"foodItemId": itemID})
				if err != nil {
					return nil, err
				}
				return map[string]any{
					"ok": true, "requires_confirmation": true, "preview": before,
					"usage_count": uses, "confirm_token": confirm["token"], "expires_at": confirm["expiresAt"],
					"hint": "Show the preview to the user. To proceed, call delete_food_item with confirm_token.",
				}, nil
			}
			action, err := txSvcs.Idempotency.ConsumeConfirmToken(ctx, userID, confirmToken, "delete_food_item")
			if err != nil {
				return nil, err
			}
			if jsonutil.AsString(action["foodItemId"]) != itemID {
				return nil, apperr.Tool("CONFIRM_INVALID", "The token was issued for a different food item.")
			}
			deleted, err := txSvcs.Nutrition.DeleteFoodItem(ctx, userID, itemID)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Nutrition.FoodItemSnapshot(ctx, userID, itemID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "delete_food_item", map[string]any{
				"request_id": args["request_id"], "food_item_id": itemID, "confirm_token": confirmToken,
			}, "food_item "+itemID, before, after); err != nil {
				return nil, err
			}
			return map[string]any{
				"ok": true, "requires_confirmation": false, "deleted": true,
				"food_item": deleted,
			}, nil
		})
		return true, payload, err

	case "log_meal":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return true, nil, err
		}
		payload, err := mcpWrite(ctx, svcs, identity, "log_meal", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			created, err := txSvcs.Nutrition.LogMeal(ctx, userID, args)
			if err != nil {
				return nil, err
			}
			mealMap := jsonutil.AsMap(created["meal"])
			mealID := jsonutil.AsString(mealMap["id"])
			after, err := txSvcs.Nutrition.MealSnapshot(ctx, userID, mealID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "log_meal", args,
				"meal "+mealID, nil, after); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "meal": created}, nil
		})
		return true, payload, err

	case "update_meal":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return true, nil, err
		}
		mealID := strArg(args, "meal_id")
		payload, err := mcpWrite(ctx, svcs, identity, "update_meal", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Nutrition.MealSnapshot(ctx, userID, mealID)
			if err != nil {
				return nil, err
			}
			if before == nil {
				return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
			}
			if meal := jsonutil.AsMap(before["meal"]); meal["deletedAt"] != nil {
				return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
			}
			patch := map[string]any{"meal_id": mealID}
			for _, key := range []string{"date", "time", "meal_type", "note", "items"} {
				if v, ok := args[key]; ok {
					patch[key] = v
				}
			}
			updated, err := txSvcs.Nutrition.UpdateMeal(ctx, userID, mealID, patch)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Nutrition.MealSnapshot(ctx, userID, mealID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "update_meal", args,
				"meal "+mealID, before, after); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "meal": updated}, nil
		})
		return true, payload, err

	case "delete_meal":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return true, nil, err
		}
		mealID := strArg(args, "meal_id")
		confirmToken := strArg(args, "confirm_token")
		payload, err := mcpWrite(ctx, svcs, identity, "delete_meal", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Nutrition.MealSnapshot(ctx, userID, mealID)
			if err != nil {
				return nil, err
			}
			if before == nil {
				return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
			}
			beforeMeal := jsonutil.AsMap(before["meal"])
			if beforeMeal["deletedAt"] != nil {
				return nil, apperr.Tool("MEAL_NOT_FOUND", "Meal not found.")
			}
			if confirmToken == "" {
				confirm, err := txSvcs.Idempotency.CreateConfirm(ctx, userID, "delete_meal", map[string]any{"mealId": mealID})
				if err != nil {
					return nil, err
				}
				return map[string]any{
					"ok": true, "requires_confirmation": true, "preview": before,
					"confirm_token": confirm["token"], "expires_at": confirm["expiresAt"],
					"hint": "Show the preview to the user. To proceed, call delete_meal with confirm_token.",
				}, nil
			}
			action, err := txSvcs.Idempotency.ConsumeConfirmToken(ctx, userID, confirmToken, "delete_meal")
			if err != nil {
				return nil, err
			}
			if jsonutil.AsString(action["mealId"]) != mealID {
				return nil, apperr.Tool("CONFIRM_INVALID", "The token was issued for a different meal.")
			}
			deleted, err := txSvcs.Nutrition.SoftDeleteMeal(ctx, userID, mealID)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Nutrition.MealSnapshot(ctx, userID, mealID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "delete_meal", map[string]any{
				"request_id": args["request_id"], "meal_id": mealID, "confirm_token": confirmToken,
			}, "meal "+mealID, before, after); err != nil {
				return nil, err
			}
			return map[string]any{
				"ok": true, "requires_confirmation": false, "deleted_meal_id": mealID,
				"deleted_at": deleted["deleted_at"], "meal": deleted["meal"],
			}, nil
		})
		return true, payload, err
	}
	return false, nil, nil
}
