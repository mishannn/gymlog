-- Registration approval, durable rate limiting and administrator audit.
-- These tables are deliberately separate from Better Auth's generated
-- schema: the auth adapter does not need to know about them, and the
-- `banned` flag remains the authoritative session gate.
CREATE TABLE `user_approval` (
  `user_id` text PRIMARY KEY NOT NULL,
  `status` text NOT NULL DEFAULT 'pending',
  `requested_at` integer NOT NULL,
  `reviewed_at` integer,
  `reviewed_by` text,
  `note` text
);
CREATE INDEX `user_approval_status_idx` ON `user_approval` (`status`);

CREATE TABLE `rate_limits` (
  `key` text PRIMARY KEY NOT NULL,
  `attempts15` integer NOT NULL DEFAULT 0,
  `window15_start` integer NOT NULL DEFAULT 0,
  `attempts60` integer NOT NULL DEFAULT 0,
  `window60_start` integer NOT NULL DEFAULT 0,
  `attempts1440` integer NOT NULL DEFAULT 0,
  `window1440_start` integer NOT NULL DEFAULT 0,
  `blocked_until` integer NOT NULL DEFAULT 0,
  `updated_at` integer NOT NULL
);
CREATE INDEX `rate_limits_blocked_idx` ON `rate_limits` (`blocked_until`);

CREATE TABLE `admin_audit` (
  `id` text PRIMARY KEY NOT NULL,
  `actor_user_id` text,
  `action` text NOT NULL,
  `target_type` text NOT NULL,
  `target_id` text,
  `detail_json` text,
  `ip_address` text,
  `created_at` integer NOT NULL
);
CREATE INDEX `admin_audit_created_idx` ON `admin_audit` (`created_at`);
CREATE INDEX `admin_audit_target_idx` ON `admin_audit` (`target_type`, `target_id`);
