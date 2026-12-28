-- +goose Up

CREATE TABLE IF NOT EXISTS food_items (
	id TEXT PRIMARY KEY,
	owner_id TEXT NOT NULL,
	name TEXT NOT NULL,
	normalized_name TEXT NOT NULL,
	default_unit TEXT NOT NULL,
	is_active BOOLEAN NOT NULL DEFAULT 1,
	created_at BIGINT NOT NULL,
	updated_at BIGINT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS food_items_owner_name_uidx ON food_items (owner_id, normalized_name);
CREATE INDEX IF NOT EXISTS food_items_owner_active_idx ON food_items (owner_id, is_active);

CREATE TABLE IF NOT EXISTS meals (
	id TEXT PRIMARY KEY,
	user_id TEXT NOT NULL,
	date TEXT NOT NULL,
	time TEXT,
	meal_type TEXT NOT NULL,
	note TEXT,
	created_at BIGINT NOT NULL,
	updated_at BIGINT NOT NULL,
	deleted_at BIGINT,
	source TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS meals_user_date_idx ON meals (user_id, date);
CREATE INDEX IF NOT EXISTS meals_user_updated_idx ON meals (user_id, updated_at);

CREATE TABLE IF NOT EXISTS meal_items (
	id TEXT PRIMARY KEY,
	meal_id TEXT NOT NULL,
	food_item_id TEXT NOT NULL,
	position INTEGER NOT NULL,
	amount FLOAT NOT NULL,
	unit TEXT NOT NULL,
	created_at BIGINT NOT NULL,
	updated_at BIGINT NOT NULL,
	deleted_at BIGINT,
	FOREIGN KEY(meal_id) REFERENCES meals (id) ON DELETE CASCADE,
	FOREIGN KEY(food_item_id) REFERENCES food_items (id)
);

CREATE INDEX IF NOT EXISTS meal_items_meal_idx ON meal_items (meal_id);
CREATE INDEX IF NOT EXISTS meal_items_food_item_idx ON meal_items (food_item_id);
CREATE UNIQUE INDEX IF NOT EXISTS meal_items_active_food_uidx
	ON meal_items (meal_id, food_item_id) WHERE deleted_at IS NULL;

-- +goose Down

DROP TABLE IF EXISTS meal_items;
DROP TABLE IF EXISTS meals;
DROP TABLE IF EXISTS food_items;
