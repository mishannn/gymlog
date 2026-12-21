package database

import (
	"context"
	"database/sql"
	"embed"
	"fmt"
	"sync"

	"github.com/pressly/goose/v3"
)

//go:embed migrations
var migrationsFS embed.FS

var migrateMu sync.Mutex

// Migrate applies all embedded goose migrations for the database dialect.
func Migrate(ctx context.Context, db *DB) error {
	migrateMu.Lock()
	defer migrateMu.Unlock()
	return migrate(ctx, db.sqlDB, db.dialect)
}

func migrate(ctx context.Context, sqlDB *sql.DB, dialect Dialect) error {
	goose.SetLogger(goose.NopLogger())
	goose.SetBaseFS(migrationsFS)
	dir := "migrations/sqlite"
	dialectName := "sqlite3"
	if dialect == Postgres {
		dir = "migrations/postgres"
		dialectName = "postgres"
	}
	if err := goose.SetDialect(dialectName); err != nil {
		return err
	}
	if err := goose.UpContext(ctx, sqlDB, dir); err != nil {
		return fmt.Errorf("migrate %s: %w", dialect, err)
	}
	return nil
}
