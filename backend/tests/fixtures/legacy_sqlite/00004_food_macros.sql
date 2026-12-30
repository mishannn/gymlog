-- +goose Up

ALTER TABLE food_items ADD COLUMN protein DOUBLE PRECISION;
ALTER TABLE food_items ADD COLUMN fat DOUBLE PRECISION;
ALTER TABLE food_items ADD COLUMN carbs DOUBLE PRECISION;

-- +goose Down

ALTER TABLE food_items DROP COLUMN carbs;
ALTER TABLE food_items DROP COLUMN fat;
ALTER TABLE food_items DROP COLUMN protein;
