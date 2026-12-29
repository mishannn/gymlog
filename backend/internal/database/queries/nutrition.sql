-- name: InsertFoodItem :exec
INSERT INTO food_items (id, owner_id, name, normalized_name, default_unit, calories, protein, fat, carbs, is_active, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12);

-- name: GetFoodItemByID :one
SELECT * FROM food_items WHERE id = $1 LIMIT 1;

-- name: GetFoodItemForOwner :one
SELECT * FROM food_items WHERE id = $1 AND owner_id = $2 LIMIT 1;

-- name: FindFoodItemByNormalizedName :one
SELECT * FROM food_items WHERE owner_id = $1 AND normalized_name = $2 LIMIT 1;

-- name: ListAllFoodItemsByOwner :many
SELECT * FROM food_items WHERE owner_id = $1 ORDER BY is_active DESC, name ASC;

-- name: UpdateFoodItemFields :exec
UPDATE food_items
SET name = $2, normalized_name = $3, default_unit = $4, calories = $5,
    protein = $6, fat = $7, carbs = $8, updated_at = $9
WHERE id = $1 AND owner_id = $10;

-- name: SetFoodItemActive :exec
UPDATE food_items SET is_active = $3, updated_at = $4 WHERE id = $1 AND owner_id = $2;

-- name: UpdateFoodItemFull :exec
UPDATE food_items
SET name = $2, normalized_name = $3, default_unit = $4, calories = $5,
    protein = $6, fat = $7, carbs = $8, is_active = $9,
    created_at = $10, updated_at = $11
WHERE id = $1 AND owner_id = $12;

-- name: DeleteUserFoodItems :exec
DELETE FROM food_items WHERE owner_id = $1;

-- name: DeleteFoodItemByIDAndOwner :exec
DELETE FROM food_items WHERE id = $1 AND owner_id = $2;

-- name: CountFoodItemUses :one
SELECT COUNT(*) FROM meal_items mi
JOIN meals m ON m.id = mi.meal_id
JOIN food_items fi ON fi.id = mi.food_item_id
WHERE mi.food_item_id = $1 AND fi.owner_id = $2;

-- name: InsertMeal :exec
INSERT INTO meals (id, user_id, date, time, meal_type, note, created_at, updated_at, source)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);

-- name: InsertMealIgnoreConflict :exec
INSERT INTO meals (id, user_id, date, time, meal_type, note, created_at, updated_at, source)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
ON CONFLICT DO NOTHING;

-- name: GetMealByID :one
SELECT * FROM meals WHERE id = $1 LIMIT 1;

-- name: GetMealForUser :one
SELECT * FROM meals WHERE id = $1 AND user_id = $2 LIMIT 1;

-- name: GetMealForUserActive :one
SELECT * FROM meals WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL LIMIT 1;

-- name: ListMealsForUser :many
SELECT * FROM meals
WHERE user_id = $1 AND deleted_at IS NULL
  AND ($2 = '' OR date >= $2)
  AND ($3 = '' OR date <= $3)
ORDER BY date DESC, time DESC, created_at DESC
LIMIT $4;

-- name: ListAllMealsForUser :many
SELECT * FROM meals WHERE user_id = $1 ORDER BY date, created_at;

-- name: GetLatestMealForUser :one
SELECT * FROM meals
WHERE user_id = $1 AND deleted_at IS NULL
ORDER BY date DESC, time DESC, created_at DESC
LIMIT 1;

-- name: UpdateMealFields :exec
UPDATE meals
SET date = $2, time = $3, meal_type = $4, note = $5, updated_at = $6
WHERE id = $1 AND user_id = $7;

-- name: UpdateMealFull :exec
UPDATE meals
SET date = $2, time = $3, meal_type = $4, note = $5, created_at = $6,
    updated_at = $7, deleted_at = $8, source = $9
WHERE id = $1 AND user_id = $10;

-- name: UpdateMealUpdatedAt :exec
UPDATE meals SET updated_at = $2 WHERE id = $1;

-- name: SoftDeleteMealForUser :execrows
UPDATE meals SET deleted_at = $3, updated_at = $3
WHERE id = $1 AND user_id = $2 AND deleted_at IS NULL;

-- name: DeleteMealByIDAndUser :execrows
DELETE FROM meals WHERE id = $1 AND user_id = $2;

-- name: DeleteUserMealItems :exec
DELETE FROM meal_items WHERE meal_id IN (SELECT id FROM meals WHERE user_id = $1);

-- name: DeleteUserMeals :exec
DELETE FROM meals WHERE user_id = $1;

-- name: ListMealItemsByMealIDAll :many
SELECT * FROM meal_items WHERE meal_id = $1 ORDER BY position, created_at;

-- name: ListMealItemsByMealIDActive :many
SELECT * FROM meal_items WHERE meal_id = $1 AND deleted_at IS NULL ORDER BY position, created_at;

-- name: GetMealItemByID :one
SELECT * FROM meal_items WHERE id = $1 LIMIT 1;

-- name: GetActiveMealItemForUser :one
SELECT mi.* FROM meal_items mi
JOIN meals m ON m.id = mi.meal_id
WHERE mi.id = $1 AND m.user_id = $2 AND m.deleted_at IS NULL AND mi.deleted_at IS NULL
LIMIT 1;

-- name: InsertMealItem :exec
INSERT INTO meal_items (id, meal_id, food_item_id, position, amount, unit, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8);

-- name: InsertMealItemIgnoreConflict :exec
INSERT INTO meal_items (id, meal_id, food_item_id, position, amount, unit, created_at, updated_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
ON CONFLICT DO NOTHING;

-- name: InsertMealItemFull :exec
INSERT INTO meal_items (id, meal_id, food_item_id, position, amount, unit, created_at, updated_at, deleted_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9);

-- name: UpdateMealItemAmountUnit :exec
UPDATE meal_items SET amount = $2, unit = $3, updated_at = $4 WHERE id = $1;

-- name: UpdateMealItemSync :exec
UPDATE meal_items
SET food_item_id = $2, position = $3, amount = $4, unit = $5, updated_at = $6, deleted_at = $7
WHERE id = $1;

-- name: UpdateMealItemFull :exec
UPDATE meal_items
SET meal_id = $2, food_item_id = $3, position = $4, amount = $5, unit = $6,
    created_at = $7, updated_at = $8, deleted_at = $9
WHERE id = $1;

-- name: SoftDeleteMealItemByID :exec
UPDATE meal_items SET deleted_at = $2, updated_at = $2 WHERE id = $1;

-- name: SoftDeleteMealItemForUser :execrows
UPDATE meal_items mi SET deleted_at = $3, updated_at = $3
WHERE mi.id = $1 AND mi.meal_id IN (
  SELECT m.id FROM meals m WHERE m.user_id = $2 AND m.deleted_at IS NULL
) AND mi.deleted_at IS NULL;

-- name: HardDeleteMealItemsByMealID :exec
DELETE FROM meal_items WHERE meal_id = $1;
