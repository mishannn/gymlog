CREATE TABLE `equipment` (
	`id` text PRIMARY KEY NOT NULL,
	`label_ru` text NOT NULL,
	`label_en` text NOT NULL,
	`kind` text NOT NULL,
	`sort_order` integer DEFAULT 0 NOT NULL
);
--> statement-breakpoint
CREATE TABLE `exercise_aliases` (
	`id` text PRIMARY KEY NOT NULL,
	`exercise_id` text NOT NULL,
	`alias` text NOT NULL,
	`normalized_alias` text NOT NULL,
	`locale` text NOT NULL,
	`user_id` text,
	`source` text NOT NULL,
	FOREIGN KEY (`exercise_id`) REFERENCES `exercises`(`id`) ON UPDATE no action ON DELETE cascade
);
--> statement-breakpoint
CREATE INDEX `exercise_aliases_exercise_idx` ON `exercise_aliases` (`exercise_id`);--> statement-breakpoint
CREATE INDEX `exercise_aliases_normalized_idx` ON `exercise_aliases` (`normalized_alias`);--> statement-breakpoint
CREATE UNIQUE INDEX `exercise_aliases_unique_idx` ON `exercise_aliases` (`exercise_id`,`normalized_alias`,`user_id`);--> statement-breakpoint
CREATE TABLE `exercise_categories` (
	`id` text PRIMARY KEY NOT NULL,
	`label_ru` text NOT NULL,
	`label_en` text NOT NULL,
	`sort_order` integer DEFAULT 0 NOT NULL
);
--> statement-breakpoint
CREATE TABLE `exercise_secondary_muscle_groups` (
	`exercise_id` text NOT NULL,
	`muscle_group_id` text NOT NULL,
	`position` integer DEFAULT 0 NOT NULL,
	PRIMARY KEY(`exercise_id`, `muscle_group_id`),
	FOREIGN KEY (`exercise_id`) REFERENCES `exercises`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`muscle_group_id`) REFERENCES `muscle_groups`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `exercise_targets` (
	`id` text PRIMARY KEY NOT NULL,
	`label_ru` text NOT NULL,
	`label_en` text NOT NULL
);
--> statement-breakpoint
CREATE TABLE `exercises` (
	`id` text PRIMARY KEY NOT NULL,
	`dataset_id` text,
	`owner_id` text,
	`name_en` text NOT NULL,
	`name_ru` text NOT NULL,
	`search_text` text NOT NULL,
	`primary_muscle_group_id` text NOT NULL,
	`equipment_id` text NOT NULL,
	`category_id` text NOT NULL,
	`target_id` text,
	`instructions_ru` text,
	`media_url` text,
	`attribution` text,
	`is_custom` integer DEFAULT false NOT NULL,
	`is_active` integer DEFAULT true NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`primary_muscle_group_id`) REFERENCES `muscle_groups`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`equipment_id`) REFERENCES `equipment`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`category_id`) REFERENCES `exercise_categories`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`target_id`) REFERENCES `exercise_targets`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `exercises_primary_group_idx` ON `exercises` (`primary_muscle_group_id`);--> statement-breakpoint
CREATE INDEX `exercises_equipment_idx` ON `exercises` (`equipment_id`);--> statement-breakpoint
CREATE INDEX `exercises_category_idx` ON `exercises` (`category_id`);--> statement-breakpoint
CREATE INDEX `exercises_owner_idx` ON `exercises` (`owner_id`);--> statement-breakpoint
CREATE UNIQUE INDEX `exercises_dataset_id_uidx` ON `exercises` (`dataset_id`);--> statement-breakpoint
CREATE TABLE `idempotency_keys` (
	`user_id` text NOT NULL,
	`request_id` text NOT NULL,
	`tool` text NOT NULL,
	`response_json` text NOT NULL,
	`created_at` integer NOT NULL,
	PRIMARY KEY(`user_id`, `request_id`)
);
--> statement-breakpoint
CREATE TABLE `mcp_audit` (
	`id` text PRIMARY KEY NOT NULL,
	`user_id` text NOT NULL,
	`client_id` text,
	`tool` text NOT NULL,
	`args_json` text NOT NULL,
	`result_summary` text,
	`before_json` text,
	`after_json` text,
	`created_at` integer NOT NULL
);
--> statement-breakpoint
CREATE INDEX `mcp_audit_user_created_idx` ON `mcp_audit` (`user_id`,`created_at`);--> statement-breakpoint
CREATE TABLE `muscle_groups` (
	`id` text PRIMARY KEY NOT NULL,
	`label_ru` text NOT NULL,
	`label_en` text NOT NULL,
	`hint_ru` text,
	`sort_order` integer DEFAULT 0 NOT NULL,
	`growth_base` integer,
	`size_weight` real
);
--> statement-breakpoint
CREATE TABLE `pending_actions` (
	`id` text PRIMARY KEY NOT NULL,
	`user_id` text NOT NULL,
	`action` text NOT NULL,
	`payload_json` text NOT NULL,
	`expires_at` integer NOT NULL,
	`consumed_at` integer
);
--> statement-breakpoint
CREATE TABLE `sets` (
	`id` text PRIMARY KEY NOT NULL,
	`workout_id` text NOT NULL,
	`exercise_id` text NOT NULL,
	`position` integer DEFAULT 0 NOT NULL,
	`weight_kg` real NOT NULL,
	`reps` integer NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	`deleted_at` integer,
	FOREIGN KEY (`workout_id`) REFERENCES `workouts`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`exercise_id`) REFERENCES `exercises`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `sets_workout_idx` ON `sets` (`workout_id`);--> statement-breakpoint
CREATE INDEX `sets_exercise_idx` ON `sets` (`exercise_id`);--> statement-breakpoint
CREATE INDEX `sets_workout_exercise_idx` ON `sets` (`workout_id`,`exercise_id`);--> statement-breakpoint
CREATE TABLE `user_exercise_prefs` (
	`user_id` text NOT NULL,
	`exercise_id` text NOT NULL,
	`hidden` integer DEFAULT false NOT NULL,
	PRIMARY KEY(`user_id`, `exercise_id`),
	FOREIGN KEY (`exercise_id`) REFERENCES `exercises`(`id`) ON UPDATE no action ON DELETE cascade
);
--> statement-breakpoint
CREATE TABLE `user_profiles` (
	`user_id` text PRIMARY KEY NOT NULL,
	`timezone` text DEFAULT 'Europe/Moscow' NOT NULL,
	`units` text DEFAULT 'metric' NOT NULL,
	`experience` text DEFAULT 'intermediate' NOT NULL,
	`mode` text DEFAULT 'growth' NOT NULL,
	`days_per_week` integer DEFAULT 4 NOT NULL,
	`focus_groups` text DEFAULT '[]' NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
--> statement-breakpoint
CREATE TABLE `workout_exercises` (
	`id` text PRIMARY KEY NOT NULL,
	`workout_id` text NOT NULL,
	`exercise_id` text NOT NULL,
	`position` integer DEFAULT 0 NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`workout_id`) REFERENCES `workouts`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`exercise_id`) REFERENCES `exercises`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `workout_exercises_workout_idx` ON `workout_exercises` (`workout_id`);--> statement-breakpoint
CREATE INDEX `workout_exercises_exercise_idx` ON `workout_exercises` (`exercise_id`);--> statement-breakpoint
CREATE UNIQUE INDEX `workout_exercises_unique_idx` ON `workout_exercises` (`workout_id`,`exercise_id`);--> statement-breakpoint
CREATE TABLE `workouts` (
	`id` text PRIMARY KEY NOT NULL,
	`user_id` text NOT NULL,
	`date` text NOT NULL,
	`start_time` text,
	`end_time` text,
	`note` text,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	`deleted_at` integer,
	`source` text DEFAULT 'web' NOT NULL
);
--> statement-breakpoint
CREATE INDEX `workouts_user_date_idx` ON `workouts` (`user_id`,`date`);--> statement-breakpoint
CREATE INDEX `workouts_user_updated_idx` ON `workouts` (`user_id`,`updated_at`);