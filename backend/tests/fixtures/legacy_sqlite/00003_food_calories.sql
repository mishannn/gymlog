-- +goose Up

ALTER TABLE food_items ADD COLUMN calories DOUBLE PRECISION;

-- +goose Down

ALTER TABLE food_items DROP COLUMN calories;
