package main

import (
	"fmt"
	"log"
	"os"
	"strings"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

var DB *gorm.DB

func nowUTC() time.Time { return time.Now().UTC() }
func nowMS() int64      { return time.Now().UnixMilli() }

func openDatabase() (*gorm.DB, error) {
	settings := getSettings()
	url := normalizeSyncURL(settings.DatabaseURL)
	gcfg := &gorm.Config{Logger: logger.Default.LogMode(logger.Silent)}
	var dialector gorm.Dialector
	isSQLite := strings.HasPrefix(url, "sqlite://")
	if strings.HasPrefix(url, "postgres://") || strings.HasPrefix(url, "postgresql://") {
		if strings.Contains(url, "pooler") {
			dialector = postgres.Open(url)
		} else {
			dialector = postgres.Open(url)
		}
		gcfg.PrepareStmt = false
	} else if isSQLite {
		dsn := strings.TrimPrefix(url, "sqlite://")
		// sqlite:////tmp/x -> //tmp/x; collapse to /tmp/x
		if strings.HasPrefix(dsn, "//") {
			dsn = dsn[1:]
		}
		if q := strings.Index(dsn, "?"); q >= 0 {
			dsn = dsn[:q]
		}
		dialector = sqlite.Open(dsn)
	} else {
		dialector = postgres.Open(url)
	}
	db, err := gorm.Open(dialector, gcfg)
	if err != nil {
		return nil, err
	}
	sqlDB, err := db.DB()
	if err != nil {
		return nil, err
	}
	if isSQLite {
		sqlDB.SetMaxOpenConns(1)
		db.Exec("PRAGMA foreign_keys=ON")
	} else {
		sqlDB.SetMaxOpenConns(10)
		sqlDB.SetMaxIdleConns(5)
		sqlDB.SetConnMaxLifetime(4 * time.Minute)
	}
	DB = db
	return db, nil
}

func mustJSON(v any) string {
	return marshalJSON(v)
}

func initDB() *gorm.DB {
	if DB != nil {
		return DB
	}
	db, err := openDatabase()
	if err != nil {
		log.Fatal(err)
	}
	return db
}

func ensureSchema(db *gorm.DB) error {
	var statements []string
	if db.Dialector.Name() == "sqlite" {
		statements = sqliteSchema
	} else {
		statements = postgresSchema
	}
	for _, stmt := range statements {
		if err := db.Exec(stmt).Error; err != nil {
			return fmt.Errorf("schema statement failed: %s: %w", stmt, err)
		}
	}
	return nil
}

var sqliteSchema = []string{
	`CREATE TABLE IF NOT EXISTS "user" (
		id TEXT NOT NULL,
		name TEXT NOT NULL,
		email TEXT NOT NULL,
		"emailVerified" BOOLEAN NOT NULL,
		image TEXT,
		"createdAt" DATETIME NOT NULL,
		"updatedAt" DATETIME NOT NULL,
		role TEXT,
		banned BOOLEAN,
		"banReason" TEXT,
		"banExpires" DATETIME,
		PRIMARY KEY (id),
		UNIQUE (email)
	)`,
	`CREATE TABLE IF NOT EXISTS session (
		id TEXT NOT NULL,
		"expiresAt" DATETIME NOT NULL,
		token TEXT NOT NULL,
		"createdAt" DATETIME NOT NULL,
		"updatedAt" DATETIME NOT NULL,
		"ipAddress" TEXT,
		"userAgent" TEXT,
		"userId" TEXT NOT NULL,
		"impersonatedBy" TEXT,
		PRIMARY KEY (id),
		UNIQUE (token),
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE CASCADE
	)`,
	`CREATE TABLE IF NOT EXISTS account (
		id TEXT NOT NULL,
		"accountId" TEXT NOT NULL,
		"providerId" TEXT NOT NULL,
		"userId" TEXT NOT NULL,
		"accessToken" TEXT,
		"refreshToken" TEXT,
		"idToken" TEXT,
		"accessTokenExpiresAt" DATETIME,
		"refreshTokenExpiresAt" DATETIME,
		scope TEXT,
		password TEXT,
		"createdAt" DATETIME NOT NULL,
		"updatedAt" DATETIME NOT NULL,
		PRIMARY KEY (id),
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE CASCADE
	)`,
	`CREATE TABLE IF NOT EXISTS verification (
		id TEXT NOT NULL,
		identifier TEXT NOT NULL,
		value TEXT NOT NULL,
		"expiresAt" DATETIME NOT NULL,
		"createdAt" DATETIME NOT NULL,
		"updatedAt" DATETIME NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS jwks (
		id TEXT NOT NULL,
		"publicKey" TEXT NOT NULL,
		"privateKey" TEXT NOT NULL,
		"createdAt" DATETIME NOT NULL,
		"expiresAt" DATETIME,
		alg TEXT,
		crv TEXT,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthClient" (
		id TEXT NOT NULL,
		"clientId" TEXT NOT NULL,
		"clientSecret" TEXT,
		"clientDiscoveryId" TEXT,
		disabled BOOLEAN,
		"skipConsent" BOOLEAN,
		"enableEndSession" BOOLEAN,
		"subjectType" TEXT,
		scopes JSON,
		"clientCredentialsScopes" JSON,
		"userId" TEXT,
		"createdAt" DATETIME,
		"updatedAt" DATETIME,
		name TEXT,
		uri TEXT,
		icon TEXT,
		contacts JSON,
		tos TEXT,
		policy TEXT,
		"softwareId" TEXT,
		"softwareVersion" TEXT,
		"softwareStatement" TEXT,
		"redirectUris" JSON NOT NULL,
		"postLogoutRedirectUris" JSON,
		"backchannelLogoutUri" TEXT,
		"backchannelLogoutSessionRequired" BOOLEAN,
		"tokenEndpointAuthMethod" TEXT,
		"applicationType" TEXT,
		jwks JSON,
		"jwksUri" TEXT,
		"grantTypes" JSON,
		"responseTypes" JSON,
		"requirePKCE" BOOLEAN,
		"dpopBoundAccessTokens" BOOLEAN,
		"referenceId" TEXT,
		metadata JSON,
		PRIMARY KEY (id),
		UNIQUE ("clientId"),
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE SET NULL
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthResource" (
		id TEXT NOT NULL,
		identifier TEXT NOT NULL,
		name TEXT NOT NULL,
		"accessTokenTtl" INTEGER,
		"refreshTokenTtl" INTEGER,
		"signingAlgorithm" TEXT,
		"signingKeyId" TEXT,
		"allowedScopes" JSON,
		"customClaims" JSON,
		"dpopBoundAccessTokensRequired" BOOLEAN,
		disabled BOOLEAN,
		"createdAt" DATETIME,
		"updatedAt" DATETIME,
		"policyVersion" INTEGER,
		metadata JSON,
		PRIMARY KEY (id),
		UNIQUE (identifier)
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthClientResource" (
		id TEXT NOT NULL,
		"clientId" TEXT NOT NULL,
		"resourceId" TEXT NOT NULL,
		metadata JSON,
		"createdAt" DATETIME,
		PRIMARY KEY (id),
		CONSTRAINT "oauthClientResource_clientId_resourceId_uidx" UNIQUE ("clientId", "resourceId"),
		FOREIGN KEY("clientId") REFERENCES "oauthClient" ("clientId") ON DELETE CASCADE,
		FOREIGN KEY("resourceId") REFERENCES "oauthResource" (identifier) ON DELETE CASCADE
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthRefreshToken" (
		id TEXT NOT NULL,
		token TEXT NOT NULL,
		"clientId" TEXT NOT NULL,
		"sessionId" TEXT,
		"userId" TEXT NOT NULL,
		"referenceId" TEXT,
		"authorizationCodeId" TEXT,
		resources JSON,
		"requestedUserInfoClaims" JSON,
		"expiresAt" DATETIME,
		"createdAt" DATETIME,
		revoked DATETIME,
		"rotatedAt" DATETIME,
		"rotationReplayResponse" TEXT,
		"rotationReplayExpiresAt" DATETIME,
		"authTime" DATETIME,
		confirmation JSON,
		scopes JSON NOT NULL,
		PRIMARY KEY (id),
		UNIQUE (token),
		FOREIGN KEY("clientId") REFERENCES "oauthClient" ("clientId") ON DELETE CASCADE,
		FOREIGN KEY("sessionId") REFERENCES session (id) ON DELETE SET NULL,
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE CASCADE
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthAccessToken" (
		id TEXT NOT NULL,
		token TEXT,
		"clientId" TEXT NOT NULL,
		"sessionId" TEXT,
		"userId" TEXT,
		"referenceId" TEXT,
		"authorizationCodeId" TEXT,
		resources JSON,
		"requestedUserInfoClaims" JSON,
		"refreshId" TEXT,
		"expiresAt" DATETIME,
		"createdAt" DATETIME,
		revoked DATETIME,
		confirmation JSON,
		scopes JSON NOT NULL,
		PRIMARY KEY (id),
		UNIQUE (token),
		FOREIGN KEY("clientId") REFERENCES "oauthClient" ("clientId") ON DELETE CASCADE,
		FOREIGN KEY("sessionId") REFERENCES session (id) ON DELETE SET NULL,
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE CASCADE,
		FOREIGN KEY("refreshId") REFERENCES "oauthRefreshToken" (id) ON DELETE SET NULL
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthConsent" (
		id TEXT NOT NULL,
		"clientId" TEXT NOT NULL,
		"userId" TEXT,
		"referenceId" TEXT,
		resources JSON,
		"requestedUserInfoClaims" JSON,
		scopes JSON NOT NULL,
		"createdAt" DATETIME,
		"updatedAt" DATETIME,
		PRIMARY KEY (id),
		FOREIGN KEY("clientId") REFERENCES "oauthClient" ("clientId") ON DELETE CASCADE,
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE CASCADE
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthClientAssertion" (
		id TEXT NOT NULL,
		"expiresAt" DATETIME NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS oauth_authorization_codes (
		id TEXT NOT NULL,
		"clientId" TEXT NOT NULL,
		"userId" TEXT NOT NULL,
		"sessionId" TEXT,
		"redirectUri" TEXT NOT NULL,
		scopes JSON NOT NULL,
		resources JSON,
		"codeChallenge" TEXT NOT NULL,
		"codeChallengeMethod" TEXT NOT NULL,
		"expiresAt" DATETIME NOT NULL,
		"createdAt" DATETIME NOT NULL,
		"consumedAt" DATETIME,
		PRIMARY KEY (id),
		FOREIGN KEY("clientId") REFERENCES "oauthClient" ("clientId") ON DELETE CASCADE,
		FOREIGN KEY("userId") REFERENCES "user" (id) ON DELETE CASCADE,
		FOREIGN KEY("sessionId") REFERENCES session (id) ON DELETE SET NULL
	)`,
	`CREATE TABLE IF NOT EXISTS muscle_groups (
		id TEXT NOT NULL,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		hint_ru TEXT,
		sort_order INTEGER NOT NULL,
		growth_base INTEGER,
		size_weight FLOAT,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS equipment (
		id TEXT NOT NULL,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		kind TEXT NOT NULL,
		sort_order INTEGER NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_categories (
		id TEXT NOT NULL,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		sort_order INTEGER NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_targets (
		id TEXT NOT NULL,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS exercises (
		id TEXT NOT NULL,
		dataset_id TEXT,
		owner_id TEXT,
		name_en TEXT NOT NULL,
		name_ru TEXT NOT NULL,
		search_text TEXT NOT NULL,
		primary_muscle_group_id TEXT NOT NULL,
		equipment_id TEXT NOT NULL,
		category_id TEXT NOT NULL,
		target_id TEXT,
		instructions_ru TEXT,
		media_url TEXT,
		attribution TEXT,
		is_custom BOOLEAN NOT NULL,
		is_active BOOLEAN NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		PRIMARY KEY (id),
		FOREIGN KEY(primary_muscle_group_id) REFERENCES muscle_groups (id),
		FOREIGN KEY(equipment_id) REFERENCES equipment (id),
		FOREIGN KEY(category_id) REFERENCES exercise_categories (id),
		FOREIGN KEY(target_id) REFERENCES exercise_targets (id)
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_secondary_muscle_groups (
		exercise_id TEXT NOT NULL,
		muscle_group_id TEXT NOT NULL,
		position INTEGER NOT NULL,
		PRIMARY KEY (exercise_id, muscle_group_id),
		FOREIGN KEY(exercise_id) REFERENCES exercises (id) ON DELETE CASCADE,
		FOREIGN KEY(muscle_group_id) REFERENCES muscle_groups (id)
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_aliases (
		id TEXT NOT NULL,
		exercise_id TEXT NOT NULL,
		alias TEXT NOT NULL,
		normalized_alias TEXT NOT NULL,
		locale TEXT NOT NULL,
		user_id TEXT,
		source TEXT NOT NULL,
		PRIMARY KEY (id),
		FOREIGN KEY(exercise_id) REFERENCES exercises (id) ON DELETE CASCADE
	)`,
	`CREATE TABLE IF NOT EXISTS workouts (
		id TEXT NOT NULL,
		user_id TEXT NOT NULL,
		date TEXT NOT NULL,
		start_time TEXT,
		end_time TEXT,
		note TEXT,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		deleted_at BIGINT,
		source TEXT NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS workout_exercises (
		id TEXT NOT NULL,
		workout_id TEXT NOT NULL,
		exercise_id TEXT NOT NULL,
		position INTEGER NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		PRIMARY KEY (id),
		FOREIGN KEY(workout_id) REFERENCES workouts (id) ON DELETE CASCADE,
		FOREIGN KEY(exercise_id) REFERENCES exercises (id)
	)`,
	`CREATE TABLE IF NOT EXISTS sets (
		id TEXT NOT NULL,
		workout_id TEXT NOT NULL,
		exercise_id TEXT NOT NULL,
		position INTEGER NOT NULL,
		weight_kg FLOAT NOT NULL,
		reps INTEGER NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		deleted_at BIGINT,
		PRIMARY KEY (id),
		FOREIGN KEY(workout_id) REFERENCES workouts (id) ON DELETE CASCADE,
		FOREIGN KEY(exercise_id) REFERENCES exercises (id)
	)`,
	`CREATE TABLE IF NOT EXISTS user_profiles (
		user_id TEXT NOT NULL,
		timezone TEXT NOT NULL,
		units TEXT NOT NULL,
		experience TEXT NOT NULL,
		mode TEXT NOT NULL,
		days_per_week INTEGER NOT NULL,
		focus_groups TEXT NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		PRIMARY KEY (user_id)
	)`,
	`CREATE TABLE IF NOT EXISTS idempotency_keys (
		user_id TEXT NOT NULL,
		request_id TEXT NOT NULL,
		tool TEXT NOT NULL,
		response_json TEXT NOT NULL,
		created_at BIGINT NOT NULL,
		PRIMARY KEY (user_id, request_id)
	)`,
	`CREATE TABLE IF NOT EXISTS pending_actions (
		id TEXT NOT NULL,
		user_id TEXT NOT NULL,
		action TEXT NOT NULL,
		payload_json TEXT NOT NULL,
		expires_at BIGINT NOT NULL,
		consumed_at BIGINT,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS mcp_audit (
		id TEXT NOT NULL,
		user_id TEXT NOT NULL,
		client_id TEXT,
		tool TEXT NOT NULL,
		args_json TEXT NOT NULL,
		result_summary TEXT,
		before_json TEXT,
		after_json TEXT,
		created_at BIGINT NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE TABLE IF NOT EXISTS user_approval (
		user_id TEXT NOT NULL,
		status TEXT NOT NULL,
		requested_at BIGINT NOT NULL,
		reviewed_at BIGINT,
		reviewed_by TEXT,
		note TEXT,
		PRIMARY KEY (user_id)
	)`,
	`CREATE TABLE IF NOT EXISTS rate_limits (
		"key" TEXT NOT NULL,
		attempts15 INTEGER NOT NULL,
		window15_start BIGINT NOT NULL,
		attempts60 INTEGER NOT NULL,
		window60_start BIGINT NOT NULL,
		attempts1440 INTEGER NOT NULL,
		window1440_start BIGINT NOT NULL,
		blocked_until BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		PRIMARY KEY ("key")
	)`,
	`CREATE TABLE IF NOT EXISTS admin_audit (
		id TEXT NOT NULL,
		actor_user_id TEXT,
		action TEXT NOT NULL,
		target_type TEXT NOT NULL,
		target_id TEXT,
		detail_json TEXT,
		ip_address TEXT,
		created_at BIGINT NOT NULL,
		PRIMARY KEY (id)
	)`,
	`CREATE INDEX IF NOT EXISTS "session_userId_idx" ON session ("userId")`,
	`CREATE INDEX IF NOT EXISTS "account_userId_idx" ON account ("userId")`,
	`CREATE INDEX IF NOT EXISTS verification_identifier_idx ON verification (identifier)`,
	`CREATE INDEX IF NOT EXISTS "oauthClient_userId_idx" ON "oauthClient" ("userId")`,
	`CREATE INDEX IF NOT EXISTS "oauthConsent_clientId_idx" ON "oauthConsent" ("clientId")`,
	`CREATE INDEX IF NOT EXISTS "oauthConsent_userId_idx" ON "oauthConsent" ("userId")`,
	`CREATE INDEX IF NOT EXISTS exercises_primary_group_idx ON exercises (primary_muscle_group_id)`,
	`CREATE INDEX IF NOT EXISTS exercises_equipment_idx ON exercises (equipment_id)`,
	`CREATE INDEX IF NOT EXISTS exercises_category_idx ON exercises (category_id)`,
	`CREATE INDEX IF NOT EXISTS exercises_owner_idx ON exercises (owner_id)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS exercises_dataset_id_uidx ON exercises (dataset_id)`,
	`CREATE INDEX IF NOT EXISTS exercise_aliases_exercise_idx ON exercise_aliases (exercise_id)`,
	`CREATE INDEX IF NOT EXISTS exercise_aliases_normalized_idx ON exercise_aliases (normalized_alias)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS exercise_aliases_unique_idx ON exercise_aliases (exercise_id, normalized_alias, user_id)`,
	`CREATE INDEX IF NOT EXISTS workouts_user_date_idx ON workouts (user_id, date)`,
	`CREATE INDEX IF NOT EXISTS workouts_user_updated_idx ON workouts (user_id, updated_at)`,
	`CREATE INDEX IF NOT EXISTS workout_exercises_workout_idx ON workout_exercises (workout_id)`,
	`CREATE INDEX IF NOT EXISTS workout_exercises_exercise_idx ON workout_exercises (exercise_id)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS workout_exercises_unique_idx ON workout_exercises (workout_id, exercise_id)`,
	`CREATE INDEX IF NOT EXISTS sets_workout_idx ON sets (workout_id)`,
	`CREATE INDEX IF NOT EXISTS sets_exercise_idx ON sets (exercise_id)`,
	`CREATE INDEX IF NOT EXISTS sets_workout_exercise_idx ON sets (workout_id, exercise_id)`,
	`CREATE INDEX IF NOT EXISTS mcp_audit_user_created_idx ON mcp_audit (user_id, created_at)`,
	`CREATE INDEX IF NOT EXISTS user_approval_status_idx ON user_approval (status)`,
	`CREATE INDEX IF NOT EXISTS rate_limits_blocked_idx ON rate_limits (blocked_until)`,
	`CREATE INDEX IF NOT EXISTS admin_audit_created_idx ON admin_audit (created_at)`,
	`CREATE INDEX IF NOT EXISTS admin_audit_target_idx ON admin_audit (target_type, target_id)`,
}

var postgresSchema = []string{
	`CREATE TABLE IF NOT EXISTS "user" (
		id TEXT PRIMARY KEY,
		name TEXT NOT NULL,
		email TEXT NOT NULL UNIQUE,
		"emailVerified" BOOLEAN NOT NULL,
		image TEXT,
		"createdAt" TIMESTAMPTZ NOT NULL,
		"updatedAt" TIMESTAMPTZ NOT NULL,
		role TEXT,
		banned BOOLEAN,
		"banReason" TEXT,
		"banExpires" TIMESTAMPTZ
	)`,
	`CREATE TABLE IF NOT EXISTS session (
		id TEXT PRIMARY KEY,
		"expiresAt" TIMESTAMPTZ NOT NULL,
		token TEXT NOT NULL UNIQUE,
		"createdAt" TIMESTAMPTZ NOT NULL,
		"updatedAt" TIMESTAMPTZ NOT NULL,
		"ipAddress" TEXT,
		"userAgent" TEXT,
		"userId" TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
		"impersonatedBy" TEXT
	)`,
	`CREATE TABLE IF NOT EXISTS account (
		id TEXT PRIMARY KEY,
		"accountId" TEXT NOT NULL,
		"providerId" TEXT NOT NULL,
		"userId" TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
		"accessToken" TEXT,
		"refreshToken" TEXT,
		"idToken" TEXT,
		"accessTokenExpiresAt" TIMESTAMPTZ,
		"refreshTokenExpiresAt" TIMESTAMPTZ,
		scope TEXT,
		password TEXT,
		"createdAt" TIMESTAMPTZ NOT NULL,
		"updatedAt" TIMESTAMPTZ NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS verification (
		id TEXT PRIMARY KEY,
		identifier TEXT NOT NULL,
		value TEXT NOT NULL,
		"expiresAt" TIMESTAMPTZ NOT NULL,
		"createdAt" TIMESTAMPTZ NOT NULL,
		"updatedAt" TIMESTAMPTZ NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS jwks (
		id TEXT PRIMARY KEY,
		"publicKey" TEXT NOT NULL,
		"privateKey" TEXT NOT NULL,
		"createdAt" TIMESTAMPTZ NOT NULL,
		"expiresAt" TIMESTAMPTZ,
		alg TEXT,
		crv TEXT
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthClient" (
		id TEXT PRIMARY KEY,
		"clientId" TEXT NOT NULL UNIQUE,
		"clientSecret" TEXT,
		"clientDiscoveryId" TEXT,
		disabled BOOLEAN,
		"skipConsent" BOOLEAN,
		"enableEndSession" BOOLEAN,
		"subjectType" TEXT,
		scopes JSON,
		"clientCredentialsScopes" JSON,
		"userId" TEXT REFERENCES "user"(id) ON DELETE SET NULL,
		"createdAt" TIMESTAMPTZ,
		"updatedAt" TIMESTAMPTZ,
		name TEXT,
		uri TEXT,
		icon TEXT,
		contacts JSON,
		tos TEXT,
		policy TEXT,
		"softwareId" TEXT,
		"softwareVersion" TEXT,
		"softwareStatement" TEXT,
		"redirectUris" JSON NOT NULL,
		"postLogoutRedirectUris" JSON,
		"backchannelLogoutUri" TEXT,
		"backchannelLogoutSessionRequired" BOOLEAN,
		"tokenEndpointAuthMethod" TEXT,
		"applicationType" TEXT,
		jwks JSON,
		"jwksUri" TEXT,
		"grantTypes" JSON,
		"responseTypes" JSON,
		"requirePKCE" BOOLEAN,
		"dpopBoundAccessTokens" BOOLEAN,
		"referenceId" TEXT,
		metadata JSON
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthResource" (
		id TEXT PRIMARY KEY,
		identifier TEXT NOT NULL UNIQUE,
		name TEXT NOT NULL,
		"accessTokenTtl" INTEGER,
		"refreshTokenTtl" INTEGER,
		"signingAlgorithm" TEXT,
		"signingKeyId" TEXT,
		"allowedScopes" JSON,
		"customClaims" JSON,
		"dpopBoundAccessTokensRequired" BOOLEAN,
		disabled BOOLEAN,
		"createdAt" TIMESTAMPTZ,
		"updatedAt" TIMESTAMPTZ,
		"policyVersion" INTEGER,
		metadata JSON
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthClientResource" (
		id TEXT PRIMARY KEY,
		"clientId" TEXT NOT NULL REFERENCES "oauthClient"("clientId") ON DELETE CASCADE,
		"resourceId" TEXT NOT NULL REFERENCES "oauthResource"(identifier) ON DELETE CASCADE,
		metadata JSON,
		"createdAt" TIMESTAMPTZ,
		CONSTRAINT "oauthClientResource_clientId_resourceId_uidx" UNIQUE ("clientId", "resourceId")
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthRefreshToken" (
		id TEXT PRIMARY KEY,
		token TEXT NOT NULL UNIQUE,
		"clientId" TEXT NOT NULL REFERENCES "oauthClient"("clientId") ON DELETE CASCADE,
		"sessionId" TEXT REFERENCES session(id) ON DELETE SET NULL,
		"userId" TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
		"referenceId" TEXT,
		"authorizationCodeId" TEXT,
		resources JSON,
		"requestedUserInfoClaims" JSON,
		"expiresAt" TIMESTAMPTZ,
		"createdAt" TIMESTAMPTZ,
		revoked TIMESTAMPTZ,
		"rotatedAt" TIMESTAMPTZ,
		"rotationReplayResponse" TEXT,
		"rotationReplayExpiresAt" TIMESTAMPTZ,
		"authTime" TIMESTAMPTZ,
		confirmation JSON,
		scopes JSON NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthAccessToken" (
		id TEXT PRIMARY KEY,
		token TEXT UNIQUE,
		"clientId" TEXT NOT NULL REFERENCES "oauthClient"("clientId") ON DELETE CASCADE,
		"sessionId" TEXT REFERENCES session(id) ON DELETE SET NULL,
		"userId" TEXT REFERENCES "user"(id) ON DELETE CASCADE,
		"referenceId" TEXT,
		"authorizationCodeId" TEXT,
		resources JSON,
		"requestedUserInfoClaims" JSON,
		"refreshId" TEXT REFERENCES "oauthRefreshToken"(id) ON DELETE SET NULL,
		"expiresAt" TIMESTAMPTZ,
		"createdAt" TIMESTAMPTZ,
		revoked TIMESTAMPTZ,
		confirmation JSON,
		scopes JSON NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthConsent" (
		id TEXT PRIMARY KEY,
		"clientId" TEXT NOT NULL REFERENCES "oauthClient"("clientId") ON DELETE CASCADE,
		"userId" TEXT REFERENCES "user"(id) ON DELETE CASCADE,
		"referenceId" TEXT,
		resources JSON,
		"requestedUserInfoClaims" JSON,
		scopes JSON NOT NULL,
		"createdAt" TIMESTAMPTZ,
		"updatedAt" TIMESTAMPTZ
	)`,
	`CREATE TABLE IF NOT EXISTS "oauthClientAssertion" (
		id TEXT PRIMARY KEY,
		"expiresAt" TIMESTAMPTZ NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS oauth_authorization_codes (
		id TEXT PRIMARY KEY,
		"clientId" TEXT NOT NULL REFERENCES "oauthClient"("clientId") ON DELETE CASCADE,
		"userId" TEXT NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
		"sessionId" TEXT REFERENCES session(id) ON DELETE SET NULL,
		"redirectUri" TEXT NOT NULL,
		scopes JSON NOT NULL,
		resources JSON,
		"codeChallenge" TEXT NOT NULL,
		"codeChallengeMethod" TEXT NOT NULL,
		"expiresAt" TIMESTAMPTZ NOT NULL,
		"createdAt" TIMESTAMPTZ NOT NULL,
		"consumedAt" TIMESTAMPTZ
	)`,
	`CREATE TABLE IF NOT EXISTS muscle_groups (
		id TEXT PRIMARY KEY,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		hint_ru TEXT,
		sort_order INTEGER NOT NULL,
		growth_base INTEGER,
		size_weight DOUBLE PRECISION
	)`,
	`CREATE TABLE IF NOT EXISTS equipment (
		id TEXT PRIMARY KEY,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		kind TEXT NOT NULL,
		sort_order INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_categories (
		id TEXT PRIMARY KEY,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL,
		sort_order INTEGER NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_targets (
		id TEXT PRIMARY KEY,
		label_ru TEXT NOT NULL,
		label_en TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS exercises (
		id TEXT PRIMARY KEY,
		dataset_id TEXT,
		owner_id TEXT,
		name_en TEXT NOT NULL,
		name_ru TEXT NOT NULL,
		search_text TEXT NOT NULL,
		primary_muscle_group_id TEXT NOT NULL REFERENCES muscle_groups(id),
		equipment_id TEXT NOT NULL REFERENCES equipment(id),
		category_id TEXT NOT NULL REFERENCES exercise_categories(id),
		target_id TEXT REFERENCES exercise_targets(id),
		instructions_ru TEXT,
		media_url TEXT,
		attribution TEXT,
		is_custom BOOLEAN NOT NULL,
		is_active BOOLEAN NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_secondary_muscle_groups (
		exercise_id TEXT NOT NULL REFERENCES exercises(id) ON DELETE CASCADE,
		muscle_group_id TEXT NOT NULL REFERENCES muscle_groups(id),
		position INTEGER NOT NULL,
		PRIMARY KEY (exercise_id, muscle_group_id)
	)`,
	`CREATE TABLE IF NOT EXISTS exercise_aliases (
		id TEXT PRIMARY KEY,
		exercise_id TEXT NOT NULL REFERENCES exercises(id) ON DELETE CASCADE,
		alias TEXT NOT NULL,
		normalized_alias TEXT NOT NULL,
		locale TEXT NOT NULL,
		user_id TEXT,
		source TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS workouts (
		id TEXT PRIMARY KEY,
		user_id TEXT NOT NULL,
		date TEXT NOT NULL,
		start_time TEXT,
		end_time TEXT,
		note TEXT,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		deleted_at BIGINT,
		source TEXT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS workout_exercises (
		id TEXT PRIMARY KEY,
		workout_id TEXT NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
		exercise_id TEXT NOT NULL REFERENCES exercises(id),
		position INTEGER NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS sets (
		id TEXT PRIMARY KEY,
		workout_id TEXT NOT NULL REFERENCES workouts(id) ON DELETE CASCADE,
		exercise_id TEXT NOT NULL REFERENCES exercises(id),
		position INTEGER NOT NULL,
		weight_kg DOUBLE PRECISION NOT NULL,
		reps INTEGER NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL,
		deleted_at BIGINT
	)`,
	`CREATE TABLE IF NOT EXISTS user_profiles (
		user_id TEXT PRIMARY KEY,
		timezone TEXT NOT NULL,
		units TEXT NOT NULL,
		experience TEXT NOT NULL,
		mode TEXT NOT NULL,
		days_per_week INTEGER NOT NULL,
		focus_groups TEXT NOT NULL,
		created_at BIGINT NOT NULL,
		updated_at BIGINT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS idempotency_keys (
		user_id TEXT NOT NULL,
		request_id TEXT NOT NULL,
		tool TEXT NOT NULL,
		response_json TEXT NOT NULL,
		created_at BIGINT NOT NULL,
		PRIMARY KEY (user_id, request_id)
	)`,
	`CREATE TABLE IF NOT EXISTS pending_actions (
		id TEXT PRIMARY KEY,
		user_id TEXT NOT NULL,
		action TEXT NOT NULL,
		payload_json TEXT NOT NULL,
		expires_at BIGINT NOT NULL,
		consumed_at BIGINT
	)`,
	`CREATE TABLE IF NOT EXISTS mcp_audit (
		id TEXT PRIMARY KEY,
		user_id TEXT NOT NULL,
		client_id TEXT,
		tool TEXT NOT NULL,
		args_json TEXT NOT NULL,
		result_summary TEXT,
		before_json TEXT,
		after_json TEXT,
		created_at BIGINT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS user_approval (
		user_id TEXT PRIMARY KEY,
		status TEXT NOT NULL,
		requested_at BIGINT NOT NULL,
		reviewed_at BIGINT,
		reviewed_by TEXT,
		note TEXT
	)`,
	`CREATE TABLE IF NOT EXISTS rate_limits (
		"key" TEXT PRIMARY KEY,
		attempts15 INTEGER NOT NULL,
		window15_start BIGINT NOT NULL,
		attempts60 INTEGER NOT NULL,
		window60_start BIGINT NOT NULL,
		attempts1440 INTEGER NOT NULL,
		window1440_start BIGINT NOT NULL,
		blocked_until BIGINT NOT NULL,
		updated_at BIGINT NOT NULL
	)`,
	`CREATE TABLE IF NOT EXISTS admin_audit (
		id TEXT PRIMARY KEY,
		actor_user_id TEXT,
		action TEXT NOT NULL,
		target_type TEXT NOT NULL,
		target_id TEXT,
		detail_json TEXT,
		ip_address TEXT,
		created_at BIGINT NOT NULL
	)`,
	`CREATE INDEX IF NOT EXISTS "session_userId_idx" ON session ("userId")`,
	`CREATE INDEX IF NOT EXISTS "account_userId_idx" ON account ("userId")`,
	`CREATE INDEX IF NOT EXISTS verification_identifier_idx ON verification (identifier)`,
	`CREATE INDEX IF NOT EXISTS "oauthClient_userId_idx" ON "oauthClient" ("userId")`,
	`CREATE INDEX IF NOT EXISTS "oauthConsent_clientId_idx" ON "oauthConsent" ("clientId")`,
	`CREATE INDEX IF NOT EXISTS "oauthConsent_userId_idx" ON "oauthConsent" ("userId")`,
	`CREATE INDEX IF NOT EXISTS exercises_primary_group_idx ON exercises (primary_muscle_group_id)`,
	`CREATE INDEX IF NOT EXISTS exercises_equipment_idx ON exercises (equipment_id)`,
	`CREATE INDEX IF NOT EXISTS exercises_category_idx ON exercises (category_id)`,
	`CREATE INDEX IF NOT EXISTS exercises_owner_idx ON exercises (owner_id)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS exercises_dataset_id_uidx ON exercises (dataset_id)`,
	`CREATE INDEX IF NOT EXISTS exercise_aliases_exercise_idx ON exercise_aliases (exercise_id)`,
	`CREATE INDEX IF NOT EXISTS exercise_aliases_normalized_idx ON exercise_aliases (normalized_alias)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS exercise_aliases_unique_idx ON exercise_aliases (exercise_id, normalized_alias, user_id)`,
	`CREATE INDEX IF NOT EXISTS workouts_user_date_idx ON workouts (user_id, date)`,
	`CREATE INDEX IF NOT EXISTS workouts_user_updated_idx ON workouts (user_id, updated_at)`,
	`CREATE INDEX IF NOT EXISTS workout_exercises_workout_idx ON workout_exercises (workout_id)`,
	`CREATE INDEX IF NOT EXISTS workout_exercises_exercise_idx ON workout_exercises (exercise_id)`,
	`CREATE UNIQUE INDEX IF NOT EXISTS workout_exercises_unique_idx ON workout_exercises (workout_id, exercise_id)`,
	`CREATE INDEX IF NOT EXISTS sets_workout_idx ON sets (workout_id)`,
	`CREATE INDEX IF NOT EXISTS sets_exercise_idx ON sets (exercise_id)`,
	`CREATE INDEX IF NOT EXISTS sets_workout_exercise_idx ON sets (workout_id, exercise_id)`,
	`CREATE INDEX IF NOT EXISTS mcp_audit_user_created_idx ON mcp_audit (user_id, created_at)`,
	`CREATE INDEX IF NOT EXISTS user_approval_status_idx ON user_approval (status)`,
	`CREATE INDEX IF NOT EXISTS rate_limits_blocked_idx ON rate_limits (blocked_until)`,
	`CREATE INDEX IF NOT EXISTS admin_audit_created_idx ON admin_audit (created_at)`,
	`CREATE INDEX IF NOT EXISTS admin_audit_target_idx ON admin_audit (target_type, target_id)`,
}

func warnIf(err error, msg string) {
	if err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", msg, err)
	}
}
