package main

import (
	"context"
	"fmt"
	"strings"
	"testing"
)

func TestFoodItemsMealsMCPAndUndo(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("nutrition-mcp")
	createAdminUser(t, adminCookie, email, "password12345", "Nutrition MCP", "user")
	cookie := signIn(t, email, "password12345")
	token := oauthToken(t, cookie, testBase+"/mcp", "")["access_token"].(string)
	readOnly := oauthToken(t, cookie, testBase+"/mcp", "gymlog:read")["access_token"].(string)

	status, payload := mcpCall(t, token, "tools/list", map[string]any{})
	if status != 200 {
		t.Fatalf("tools/list: %d", status)
	}
	listed := map[string]bool{}
	for _, raw := range mapAt(payload, "result", "tools").([]any) {
		listed[asString(mapAt(raw.(map[string]any), "name"))] = true
	}
	for _, name := range []string{
		"search_food_items", "list_meals", "get_meal", "create_food_item",
		"update_food_item", "delete_food_item", "log_meal", "update_meal", "delete_meal",
	} {
		if !listed[name] {
			t.Fatalf("missing tool %s", name)
		}
	}

	curd := tool(t, token, "create_food_item", map[string]any{
		"request_id": "food-curd-1", "name": "Творог", "default_unit": "g", "calories": 121,
	})
	if curd["ok"] != true || curd["duplicate"] != false || mapAt(curd, "food_item", "calories") != float64(121) {
		t.Fatalf("create curd: %v", curd)
	}
	curdID := asString(mapAt(curd, "food_item", "id"))
	replay := tool(t, token, "create_food_item", map[string]any{
		"request_id": "food-curd-1", "name": "Творог", "default_unit": "g", "calories": 121,
	})
	if replay["duplicate"] != true || asString(mapAt(replay, "food_item", "id")) != curdID {
		t.Fatalf("create replay: %v", replay)
	}
	duplicate := tool(t, token, "create_food_item", map[string]any{
		"request_id": "food-curd-2", "name": "  творог ", "default_unit": "g",
	})
	if duplicate["ok"] != false || asString(mapAt(duplicate, "error", "code")) != "FOOD_ITEM_EXISTS" {
		t.Fatalf("duplicate name: %v", duplicate)
	}
	egg := tool(t, token, "create_food_item", map[string]any{
		"request_id": "food-egg-1", "name": "Яйцо", "default_unit": "pcs", "calories": 70,
	})
	eggID := asString(mapAt(egg, "food_item", "id"))
	milk := tool(t, token, "create_food_item", map[string]any{
		"request_id": "food-milk-1", "name": "Молоко", "default_unit": "ml", "calories": 60,
	})
	milkID := asString(mapAt(milk, "food_item", "id"))
	badCalories := tool(t, token, "create_food_item", map[string]any{
		"request_id": "food-bad-cal-1", "name": "Ошибка", "default_unit": "g", "calories": -1,
	})
	if badCalories["ok"] != false || asString(mapAt(badCalories, "error", "code")) != "INVALID_INPUT" {
		t.Fatalf("invalid calories accepted: %v", badCalories)
	}

	search := tool(t, token, "search_food_items", map[string]any{"query": "твор"})
	if search["ok"] != true || len(search["items"].([]any)) != 1 {
		t.Fatalf("search: %v", search)
	}

	meal := tool(t, token, "log_meal", map[string]any{
		"request_id": "meal-1", "date": "2026-12-01", "time": "08:30",
		"meal_type": "breakfast", "note": "Дома",
		"items": []any{
			map[string]any{"food_item": "творог", "amount": 150},
			map[string]any{"food_item": eggID, "amount": 2, "unit": "pcs"},
		},
	})
	if meal["ok"] != true || meal["duplicate"] != false {
		t.Fatalf("log meal: %v", meal)
	}
	mealID := asString(mapAt(meal, "meal", "meal", "id"))
	if mapAt(meal, "meal", "calories") != float64(321.5) || mapAt(meal, "meal", "calories_complete") != true {
		t.Fatalf("meal calories: %v", meal)
	}
	items := mapAt(meal, "meal", "items").([]any)
	if len(items) != 2 {
		t.Fatalf("meal items: %v", meal)
	}
	curdItemID := ""
	for _, raw := range items {
		it := raw.(map[string]any)
		if asString(mapAt(it, "foodItem", "id")) == curdID {
			curdItemID = asString(it["id"])
			if it["amount"] != float64(150) || it["unit"] != "g" || it["calories"] != float64(181.5) {
				t.Fatalf("curd item: %v", it)
			}
		}
	}
	if curdItemID == "" {
		t.Fatalf("curd item missing: %v", items)
	}
	again := tool(t, token, "log_meal", map[string]any{
		"request_id": "meal-1", "date": "2026-12-01", "meal_type": "breakfast",
		"items": []any{map[string]any{"food_item": curdID, "amount": 150}},
	})
	if again["duplicate"] != true || asString(mapAt(again, "meal", "meal", "id")) != mealID {
		t.Fatalf("meal replay: %v", again)
	}
	unknown := tool(t, token, "log_meal", map[string]any{
		"request_id": "meal-unknown", "meal_type": "snack",
		"items": []any{map[string]any{"food_item": "Неизвестный продукт", "amount": 1}},
	})
	if unknown["ok"] != false || asString(mapAt(unknown, "error", "code")) != "FOOD_ITEM_NOT_FOUND" {
		t.Fatalf("unknown food: %v", unknown)
	}

	updated := tool(t, token, "update_meal", map[string]any{
		"request_id": "meal-update-1", "meal_id": mealID, "note": "Обновлено",
		"items": []any{
			map[string]any{"id": curdItemID, "food_item": curdID, "amount": 200, "unit": "g"},
			map[string]any{"food_item": "Молоко", "amount": 250},
		},
	})
	if updated["ok"] != true || mapAt(updated, "meal", "meal", "note") != "Обновлено" {
		t.Fatalf("update meal: %v", updated)
	}
	updatedItems := mapAt(updated, "meal", "items").([]any)
	if len(updatedItems) != 2 {
		t.Fatalf("updated items: %v", updatedItems)
	}
	if mapAt(updated, "meal", "calories") != float64(392) {
		t.Fatalf("updated meal calories: %v", updated)
	}
	kept := false
	for _, raw := range updatedItems {
		it := raw.(map[string]any)
		if it["id"] == curdItemID && it["amount"] == float64(200) {
			kept = true
		}
	}
	if !kept {
		t.Fatalf("existing item id was not preserved: %v", updatedItems)
	}

	// Rename and calories change update history; deleted items are refused for new meals.
	renamed := tool(t, token, "update_food_item", map[string]any{
		"request_id": "food-rename-1", "food_item_id": curdID, "name": "Творог 5%", "calories": 130,
	})
	if renamed["ok"] != true || mapAt(renamed, "food_item", "calories") != float64(130) {
		t.Fatalf("rename food: %v", renamed)
	}
	got := tool(t, token, "get_meal", map[string]any{"meal_id": mealID})
	if !strings.Contains(fmt.Sprint(got["meal"]), "Творог 5%") || mapAt(got, "meal", "calories") != float64(410) {
		t.Fatalf("renamed food not reflected: %v", got)
	}
	searched := tool(t, token, "search_food_items", map[string]any{"query": "творог"})
	searchItems := searched["items"].([]any)
	if len(searchItems) != 1 || mapAt(searchItems[0].(map[string]any), "calories") != float64(130) {
		t.Fatalf("search calories: %v", searched)
	}
	cleared := tool(t, token, "update_food_item", map[string]any{
		"request_id": "food-clear-cal-1", "food_item_id": curdID, "calories": nil,
	})
	if cleared["ok"] != true || mapAt(cleared, "food_item", "calories") != nil {
		t.Fatalf("clear calories: %v", cleared)
	}
	restoredCal := tool(t, token, "update_food_item", map[string]any{
		"request_id": "food-restore-cal-1", "food_item_id": curdID, "calories": 130,
	})
	if restoredCal["ok"] != true {
		t.Fatalf("restore calories: %v", restoredCal)
	}
	preview := tool(t, token, "delete_food_item", map[string]any{
		"request_id": "food-delete-preview", "food_item_id": milkID,
	})
	if preview["requires_confirmation"] != true || preview["usage_count"] != float64(1) {
		t.Fatalf("food delete preview: %v", preview)
	}
	deletedFood := tool(t, token, "delete_food_item", map[string]any{
		"request_id": "food-delete-exec", "food_item_id": milkID,
		"confirm_token": preview["confirm_token"],
	})
	if deletedFood["ok"] != true || deletedFood["deleted"] != true {
		t.Fatalf("delete food: %v", deletedFood)
	}
	deletedSearch := tool(t, token, "search_food_items", map[string]any{"query": "молоко"})
	if deletedSearch["ok"] != true || len(deletedSearch["items"].([]any)) != 0 {
		t.Fatalf("deleted food still searchable: %v", deletedSearch)
	}
	pastMeal := tool(t, token, "get_meal", map[string]any{"meal_id": mealID})
	if !strings.Contains(fmt.Sprint(pastMeal["meal"]), "Молоко") {
		t.Fatalf("deleted food name lost in meal history: %v", pastMeal)
	}
	refused := tool(t, token, "log_meal", map[string]any{
		"request_id": "meal-deleted-food", "meal_type": "snack",
		"items": []any{map[string]any{"food_item": milkID, "amount": 100}},
	})
	if refused["ok"] != false || asString(mapAt(refused, "error", "code")) != "FOOD_ITEM_NOT_FOUND" {
		t.Fatalf("deleted food accepted: %v", refused)
	}
	undoneDelete := tool(t, token, "undo_last_change", map[string]any{"request_id": "undo-food-delete"})
	if undoneDelete["ok"] != true || undoneDelete["undone_tool"] != "delete_food_item" {
		t.Fatalf("undo food delete: %v", undoneDelete)
	}
	restoredLog := tool(t, token, "log_meal", map[string]any{
		"request_id": "meal-with-restored", "date": "2026-12-02", "meal_type": "snack",
		"items": []any{map[string]any{"food_item": milkID, "amount": 100}},
	})
	if restoredLog["ok"] != true {
		t.Fatalf("restored food rejected: %v", restoredLog)
	}
	secondMealID := asString(mapAt(restoredLog, "meal", "meal", "id"))

	listedMeals := tool(t, token, "list_meals", map[string]any{"from": "2026-12-01", "to": "2026-12-02"})
	if listedMeals["ok"] != true || len(listedMeals["items"].([]any)) != 2 {
		t.Fatalf("list meals: %v", listedMeals)
	}

	delPreview := tool(t, token, "delete_meal", map[string]any{
		"request_id": "meal-delete-preview", "meal_id": secondMealID,
	})
	if delPreview["requires_confirmation"] != true {
		t.Fatalf("meal preview: %v", delPreview)
	}
	deleted := tool(t, token, "delete_meal", map[string]any{
		"request_id": "meal-delete-exec", "meal_id": secondMealID,
		"confirm_token": delPreview["confirm_token"],
	})
	if deleted["ok"] != true || deleted["requires_confirmation"] != false {
		t.Fatalf("delete meal: %v", deleted)
	}
	if got := tool(t, token, "get_meal", map[string]any{"meal_id": secondMealID}); got["ok"] != false {
		t.Fatalf("deleted meal visible: %v", got)
	}
	undoneMeal := tool(t, token, "undo_last_change", map[string]any{"request_id": "undo-meal-delete"})
	if undoneMeal["ok"] != true || undoneMeal["undone_tool"] != "delete_meal" {
		t.Fatalf("undo meal delete: %v", undoneMeal)
	}
	if got := tool(t, token, "get_meal", map[string]any{"meal_id": secondMealID}); got["ok"] != true {
		t.Fatalf("meal not restored: %v", got)
	}

	status, payload = mcpCall(t, readOnly, "tools/call", map[string]any{
		"name": "log_meal",
		"arguments": map[string]any{
			"request_id": "read-only-meal", "meal_type": "snack",
			"items": []any{map[string]any{"food_item": curdID, "amount": 1}},
		},
	})
	if status != 403 || !strings.Contains(asString(mapAt(payload, "error")), "insufficient_scope") {
		t.Fatalf("read-only nutrition write: %d %v", status, payload)
	}

	// Account deletion must clean every new table.
	user, err := getUserByEmail(DB, email)
	if err != nil || user == nil {
		t.Fatalf("get nutrition user: %v", err)
	}
	if err := testSvcs.Accounts.DeleteUserData(context.Background(), user.ID, user.ID, "account.delete", nil); err != nil {
		t.Fatalf("delete user data: %v", err)
	}
	for _, table := range []string{"food_items", "meals", "meal_items"} {
		var count int64
		column := "user_id"
		if table == "food_items" {
			column = "owner_id"
		}
		query := fmt.Sprintf("SELECT COUNT(*) FROM %s WHERE %s = $1", table, column)
		if table == "meal_items" {
			query = "SELECT COUNT(*) FROM meal_items WHERE meal_id IN (SELECT id FROM meals WHERE user_id = $1)"
		}
		if err := DB.Store().QueryRowContext(context.Background(), query, user.ID).Scan(&count); err != nil {
			t.Fatalf("count %s: %v", table, err)
		}
		if count != 0 {
			t.Fatalf("%s left %d rows after account deletion", table, count)
		}
	}
}

func TestNutritionSyncAndOwnership(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("nutrition-sync")
	createAdminUser(t, adminCookie, email, "password12345", "Nutrition Sync", "user")
	cookie := signIn(t, email, "password12345")
	apiToken := oauthToken(t, cookie, testBase+"/api", "")["access_token"].(string)
	push := func(token string, body map[string]any) (int, map[string]any) {
		resp, out := apiCall(t, token, "POST", "/api/sync", body)
		return resp.StatusCode, out
	}
	foodID := "11111111-2222-4333-8444-555555555551"
	aliasFoodID := "11111111-2222-4333-8444-555555555552"
	mealID := "11111111-2222-4333-8444-555555555553"
	aliasMealID := "11111111-2222-4333-8444-555555555554"
	itemID := "11111111-2222-4333-8444-555555555555"
	aliasItemID := "11111111-2222-4333-8444-555555555556"

	status, state := push(apiToken, map[string]any{
		"workouts": []any{},
		"foodItems": []any{
			map[string]any{"id": foodID, "name": "Гречка", "defaultUnit": "g", "calories": 343, "isActive": true, "createdAt": 100, "updatedAt": 100},
		},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": mealID, "date": "2026-12-03", "time": "13:00", "mealType": "lunch", "note": "sync", "createdAt": 100, "updatedAt": 100},
			"items": []any{map[string]any{"id": itemID, "foodItemId": foodID, "position": 1, "amount": 180, "unit": "g", "createdAt": 100, "updatedAt": 100}},
		}},
	})
	if status != 200 {
		t.Fatalf("nutrition sync create: %d %v", status, state)
	}
	foods, _ := state["foodItems"].([]any)
	meals, _ := state["meals"].([]any)
	if len(foods) != 1 || len(meals) != 1 {
		t.Fatalf("nutrition sync state: %v", state)
	}
	if mapAt(foods[0].(map[string]any), "calories") != float64(343) {
		t.Fatalf("synced food calories: %v", foods[0])
	}
	syncedBundle := meals[0].(map[string]any)
	syncedItems := syncedBundle["items"].([]any)
	if mapAt(syncedBundle, "calories") != float64(617.4) ||
		len(syncedItems) != 1 ||
		mapAt(syncedItems[0].(map[string]any), "calories") != float64(617.4) {
		t.Fatalf("synced meal calories: %v", syncedBundle)
	}

	// Same normalized name from another device is remapped to the canonical item.
	status, state = push(apiToken, map[string]any{
		"workouts": []any{},
		"foodItems": []any{
			map[string]any{"id": aliasFoodID, "name": "  гречка ", "defaultUnit": "g", "isActive": true, "createdAt": 110, "updatedAt": 110},
		},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": aliasMealID, "date": "2026-12-03", "mealType": "dinner", "createdAt": 110, "updatedAt": 110},
			"items": []any{map[string]any{"id": aliasItemID, "foodItemId": aliasFoodID, "position": 1, "amount": 120, "unit": "g", "createdAt": 110, "updatedAt": 110}},
		}},
	})
	if status != 200 {
		t.Fatalf("nutrition sync alias: %d %v", status, state)
	}
	foundAlias := false
	for _, raw := range state["meals"].([]any) {
		bundle := raw.(map[string]any)
		if asString(mapAt(bundle, "meal", "id")) != aliasMealID {
			continue
		}
		items := bundle["items"].([]any)
		if len(items) != 1 || asString(mapAt(items[0].(map[string]any), "foodItemId")) != foodID {
			t.Fatalf("alias meal was not remapped: %v", bundle)
		}
		foundAlias = true
	}
	if !foundAlias || len(state["foodItems"].([]any)) != 1 {
		t.Fatalf("alias state: %v", state)
	}

	// Tombstones win over stale copies of the same meal.
	status, state = push(apiToken, map[string]any{
		"workouts": []any{}, "deletedMealIds": []any{mealID},
	})
	if status != 200 {
		t.Fatalf("delete meal sync: %d %v", status, state)
	}
	status, state = push(apiToken, map[string]any{
		"workouts": []any{},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": mealID, "date": "2026-12-03", "mealType": "lunch", "createdAt": 100, "updatedAt": 105},
			"items": []any{map[string]any{"id": itemID, "foodItemId": foodID, "position": 1, "amount": 180, "unit": "g", "createdAt": 100, "updatedAt": 105}},
		}},
	})
	if status != 200 {
		t.Fatalf("stale meal push: %d %v", status, state)
	}
	for _, raw := range state["meals"].([]any) {
		bundle := raw.(map[string]any)
		if asString(mapAt(bundle, "meal", "id")) == mealID {
			if mapAt(bundle, "meal", "deletedAt") == nil {
				t.Fatalf("deleted meal resurrected: %v", bundle)
			}
		}
	}

	// An id owned by another user is rejected with 409.
	otherEmail := uniqueEmail("nutrition-sync-other")
	createAdminUser(t, adminCookie, otherEmail, "password12345", "Nutrition Sync Other", "user")
	otherCookie := signIn(t, otherEmail, "password12345")
	otherToken := oauthToken(t, otherCookie, testBase+"/api", "")["access_token"].(string)
	status, state = push(otherToken, map[string]any{
		"workouts": []any{},
		"foodItems": []any{
			map[string]any{"id": foodID, "name": "Чужая гречка", "defaultUnit": "g", "isActive": true, "createdAt": 1, "updatedAt": 1},
		},
	})
	if status != 409 || asString(mapAt(state, "error", "code")) != "FOOD_ITEM_ID_CONFLICT" {
		t.Fatalf("foreign food conflict: %d %v", status, state)
	}

	// Older clients that send only workouts keep working and receive additive fields.
	status, state = push(apiToken, map[string]any{"workouts": []any{}})
	if status != 200 || state["foodItems"] == nil || state["meals"] == nil {
		t.Fatalf("legacy sync compatibility: %d %v", status, state)
	}
}

func TestNutritionSyncReferencesMCPFoodAndOwnership(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("nutrition-sync-mcp-food")
	createAdminUser(t, adminCookie, email, "password12345", "Nutrition Sync MCP Food", "user")
	cookie := signIn(t, email, "password12345")
	apiToken := oauthToken(t, cookie, testBase+"/api", "")["access_token"].(string)
	mcpToken := oauthToken(t, cookie, testBase+"/mcp", "")["access_token"].(string)

	created := tool(t, mcpToken, "create_food_item", map[string]any{
		"request_id": "sync-mcp-food-1", "name": "Овсянка", "default_unit": "g", "calories": 370,
	})
	if created["ok"] != true {
		t.Fatalf("create food via MCP: %v", created)
	}
	foodID := asString(mapAt(created, "food_item", "id"))
	mealID := "22222222-3333-4444-8555-666666666661"
	itemID := "22222222-3333-4444-8555-666666666662"
	unknownMealID := "22222222-3333-4444-8555-666666666663"
	unknownItemID := "22222222-3333-4444-8555-666666666664"
	foreignMealID := "22222222-3333-4444-8555-666666666665"
	foreignItemID := "22222222-3333-4444-8555-666666666666"

	push := func(token string, body map[string]any) (int, map[string]any) {
		resp, out := apiCall(t, token, "POST", "/api/sync", body)
		return resp.StatusCode, out
	}

	// A meal created after a pull may reference an existing MCP food item
	// without sending that food item in foodItems again.
	status, state := push(apiToken, map[string]any{
		"workouts": []any{},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": mealID, "date": "2026-12-04", "mealType": "breakfast", "createdAt": 200, "updatedAt": 200},
			"items": []any{map[string]any{"id": itemID, "foodItemId": foodID, "position": 1, "amount": 50, "unit": "g", "createdAt": 200, "updatedAt": 200}},
		}},
	})
	if status != 200 {
		t.Fatalf("sync meal referencing MCP food: %d %v", status, state)
	}
	meals, _ := state["meals"].([]any)
	if len(meals) != 1 {
		t.Fatalf("meals after sync: %v", state["meals"])
	}
	bundle := meals[0].(map[string]any)
	items := bundle["items"].([]any)
	if len(items) != 1 || asString(mapAt(items[0].(map[string]any), "foodItemId")) != foodID ||
		mapAt(bundle, "calories") != float64(185) {
		t.Fatalf("MCP food meal after sync: %v", bundle)
	}

	// Updating the meal still does not need to resend the food item.
	status, state = push(apiToken, map[string]any{
		"workouts": []any{},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": mealID, "date": "2026-12-04", "mealType": "breakfast", "note": "updated", "createdAt": 200, "updatedAt": 300},
			"items": []any{map[string]any{"id": itemID, "foodItemId": foodID, "position": 1, "amount": 80, "unit": "g", "createdAt": 200, "updatedAt": 300}},
		}},
	})
	if status != 200 {
		t.Fatalf("update meal referencing MCP food: %d %v", status, state)
	}
	meals, _ = state["meals"].([]any)
	bundle = meals[0].(map[string]any)
	if mapAt(bundle, "calories") != float64(296) {
		t.Fatalf("updated MCP food meal: %v", bundle)
	}

	// A genuinely unknown food item is still rejected.
	status, state = push(apiToken, map[string]any{
		"workouts": []any{},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": unknownMealID, "date": "2026-12-04", "mealType": "snack", "createdAt": 200, "updatedAt": 200},
			"items": []any{map[string]any{"id": unknownItemID, "foodItemId": "22222222-3333-4444-8555-666666666669", "position": 1, "amount": 10, "unit": "g", "createdAt": 200, "updatedAt": 200}},
		}},
	})
	if status != 400 || asString(mapAt(state, "error", "code")) != "INVALID_INPUT" {
		t.Fatalf("unknown food sync: %d %v", status, state)
	}

	// Another user's food item cannot be referenced by id either.
	otherEmail := uniqueEmail("nutrition-sync-mcp-food-other")
	createAdminUser(t, adminCookie, otherEmail, "password12345", "Nutrition Sync MCP Food Other", "user")
	otherCookie := signIn(t, otherEmail, "password12345")
	otherMCP := oauthToken(t, otherCookie, testBase+"/mcp", "")["access_token"].(string)
	otherFood := tool(t, otherMCP, "create_food_item", map[string]any{
		"request_id": "sync-mcp-food-other-1", "name": "Чужая овсянка", "default_unit": "g",
	})
	if otherFood["ok"] != true {
		t.Fatalf("create other food via MCP: %v", otherFood)
	}
	otherFoodID := asString(mapAt(otherFood, "food_item", "id"))
	status, state = push(apiToken, map[string]any{
		"workouts": []any{},
		"meals": []any{map[string]any{
			"meal":  map[string]any{"id": foreignMealID, "date": "2026-12-04", "mealType": "snack", "createdAt": 200, "updatedAt": 200},
			"items": []any{map[string]any{"id": foreignItemID, "foodItemId": otherFoodID, "position": 1, "amount": 10, "unit": "g", "createdAt": 200, "updatedAt": 200}},
		}},
	})
	if status != 409 || asString(mapAt(state, "error", "code")) != "FOOD_ITEM_ID_CONFLICT" {
		t.Fatalf("foreign food reference sync: %d %v", status, state)
	}
}

func TestFoodMacrosValidationMCPAndSync(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("nutrition-macros")
	createAdminUser(t, adminCookie, email, "password12345", "Nutrition Macros", "user")
	cookie := signIn(t, email, "password12345")
	mcpToken := oauthToken(t, cookie, testBase+"/mcp", "")["access_token"].(string)
	apiToken := oauthToken(t, cookie, testBase+"/api", "")["access_token"].(string)

	created := tool(t, mcpToken, "create_food_item", map[string]any{
		"request_id": "macro-food-1", "name": "Гречка", "default_unit": "g",
		"calories": 300, "protein": 20, "fat": 5, "carbs": 10,
	})
	if created["ok"] != true ||
		mapAt(created, "food_item", "calories") != float64(300) ||
		mapAt(created, "food_item", "protein") != float64(20) ||
		mapAt(created, "food_item", "fat") != float64(5) ||
		mapAt(created, "food_item", "carbs") != float64(10) {
		t.Fatalf("create food with macros: %v", created)
	}
	foodID := asString(mapAt(created, "food_item", "id"))

	for _, test := range []struct {
		requestID string
		field     string
		value     any
	}{
		{"macro-food-bad-1", "protein", -1},
		{"macro-food-bad-2", "fat", 1001},
		{"macro-food-bad-3", "carbs", "ten"},
	} {
		bad := tool(t, mcpToken, "create_food_item", map[string]any{
			"request_id": test.requestID, "name": "Ошибка " + test.requestID,
			"default_unit": "g", test.field: test.value,
		})
		if bad["ok"] != false || asString(mapAt(bad, "error", "code")) != "INVALID_INPUT" {
			t.Fatalf("invalid %s accepted: %v", test.field, bad)
		}
	}

	meal := tool(t, mcpToken, "log_meal", map[string]any{
		"request_id": "macro-meal-1", "date": "2026-12-05", "meal_type": "lunch",
		"items": []any{map[string]any{"food_item": foodID, "amount": 150, "unit": "g"}},
	})
	if meal["ok"] != true ||
		mapAt(meal, "meal", "calories") != float64(450) ||
		mapAt(meal, "meal", "protein") != float64(30) ||
		mapAt(meal, "meal", "fat") != float64(7.5) ||
		mapAt(meal, "meal", "carbs") != float64(15) ||
		mapAt(meal, "meal", "protein_complete") != true {
		t.Fatalf("meal macros: %v", meal)
	}
	item := mapAt(meal, "meal", "items").([]any)[0].(map[string]any)
	if item["protein"] != float64(30) || item["fat"] != float64(7.5) || item["carbs"] != float64(15) {
		t.Fatalf("meal item macros: %v", item)
	}

	renamed := tool(t, mcpToken, "update_food_item", map[string]any{
		"request_id": "macro-food-update-1", "food_item_id": foodID,
		"protein": 22, "fat": nil,
	})
	if renamed["ok"] != true ||
		mapAt(renamed, "food_item", "protein") != float64(22) ||
		mapAt(renamed, "food_item", "fat") != nil ||
		mapAt(renamed, "food_item", "carbs") != float64(10) {
		t.Fatalf("update food macros: %v", renamed)
	}

	syncFoodID := "33333333-4444-4555-8666-777777777771"
	syncMealID := "33333333-4444-4555-8666-777777777772"
	syncItemID := "33333333-4444-4555-8666-777777777773"
	resp, state := apiCall(t, apiToken, "POST", "/api/sync", map[string]any{
		"workouts": []any{},
		"foodItems": []any{map[string]any{
			"id": syncFoodID, "name": "Овсянка", "defaultUnit": "g",
			"calories": 100, "protein": 10, "fat": 2, "carbs": 20,
			"isActive": true, "createdAt": 100, "updatedAt": 100,
		}},
		"meals": []any{map[string]any{
			"meal": map[string]any{"id": syncMealID, "date": "2026-12-05", "mealType": "breakfast", "createdAt": 100, "updatedAt": 100},
			"items": []any{map[string]any{
				"id": syncItemID, "foodItemId": syncFoodID, "position": 1, "amount": 200,
				"unit": "g", "createdAt": 100, "updatedAt": 100,
			}},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("macros sync: %d %v", resp.StatusCode, state)
	}
	var syncedFood map[string]any
	for _, raw := range state["foodItems"].([]any) {
		food := raw.(map[string]any)
		if asString(food["id"]) == syncFoodID {
			syncedFood = food
		}
	}
	if syncedFood == nil || syncedFood["protein"] != float64(10) ||
		syncedFood["fat"] != float64(2) || syncedFood["carbs"] != float64(20) {
		t.Fatalf("synced food macros: %v", state["foodItems"])
	}
	var bundle map[string]any
	for _, raw := range state["meals"].([]any) {
		candidate := raw.(map[string]any)
		if asString(mapAt(candidate, "meal", "id")) == syncMealID {
			bundle = candidate
		}
	}
	if bundle == nil || mapAt(bundle, "calories") != float64(200) ||
		mapAt(bundle, "protein") != float64(20) ||
		mapAt(bundle, "fat") != float64(4) ||
		mapAt(bundle, "carbs") != float64(40) ||
		mapAt(bundle, "carbs_complete") != true {
		t.Fatalf("synced meal macros: %v", state["meals"])
	}
	syncItem := bundle["items"].([]any)[0].(map[string]any)
	if mapAt(syncItem, "foodItem", "protein") != float64(10) ||
		syncItem["protein"] != float64(20) {
		t.Fatalf("synced meal item macros: %v", syncItem)
	}

	resp, state = apiCall(t, apiToken, "POST", "/api/sync", map[string]any{
		"workouts": []any{},
		"foodItems": []any{map[string]any{
			"id": "33333333-4444-4555-8666-777777777774", "name": "Плохая",
			"defaultUnit": "g", "protein": -5, "updatedAt": 100,
		}},
	})
	if resp.StatusCode != 400 || asString(mapAt(state, "error", "code")) != "INVALID_INPUT" {
		t.Fatalf("invalid synced macro accepted: %d %v", resp.StatusCode, state)
	}
}
