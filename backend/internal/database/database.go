package database

import (
	"context"
	"database/sql"
	"fmt"
	"strings"
	"time"

	_ "github.com/jackc/pgx/v5/stdlib"
	_ "modernc.org/sqlite"

	"gymlog/internal/config"
	"gymlog/internal/database/sqlc"
)

type Dialect string

const (
	SQLite   Dialect = "sqlite"
	Postgres Dialect = "postgres"
)

// Store wraps sqlc's generated Queries with the underlying DBTX and dialect.
// It is safe to derive a transaction-bound Store with WithTx and pass it to
// any service, so every service works both inside and outside transactions
// without extra repository boilerplate.
type Store struct {
	*sqlc.Queries
	sqlc.DBTX
	dialect Dialect
}

func NewStore(db sqlc.DBTX, dialect Dialect) *Store {
	return &Store{Queries: sqlc.New(db), DBTX: db, dialect: dialect}
}

func (s *Store) WithTx(tx *sql.Tx) *Store {
	return &Store{Queries: s.Queries.WithTx(tx), DBTX: tx, dialect: s.dialect}
}

func (s *Store) Dialect() Dialect { return s.dialect }

// DB owns the connection pool and runs transactions against Store.
type DB struct {
	sqlDB   *sql.DB
	dialect Dialect
	store   *Store
}

func Open(settings *config.Settings) (*DB, error) {
	url := config.NormalizeDatabaseURL(settings.DatabaseURL)
	var sqlDB *sql.DB
	var dialect Dialect
	var err error
	switch {
	case strings.HasPrefix(url, "sqlite://"):
		dsn := strings.TrimPrefix(url, "sqlite://")
		// sqlite:////tmp/x -> //tmp/x; collapse to /tmp/x
		if strings.HasPrefix(dsn, "//") {
			dsn = dsn[1:]
		}
		if q := strings.Index(dsn, "?"); q >= 0 {
			dsn = dsn[:q]
		}
		sqlDB, err = sql.Open("sqlite", dsn)
		if err != nil {
			return nil, err
		}
		sqlDB.SetMaxOpenConns(1)
		if _, err := sqlDB.Exec("PRAGMA foreign_keys=ON"); err != nil {
			_ = sqlDB.Close()
			return nil, fmt.Errorf("enable sqlite foreign keys: %w", err)
		}
		dialect = SQLite
	default:
		if strings.HasPrefix(url, "postgres://") {
			url = "postgresql://" + strings.TrimPrefix(url, "postgres://")
		}
		sqlDB, err = sql.Open("pgx", url)
		if err != nil {
			return nil, err
		}
		sqlDB.SetMaxOpenConns(10)
		sqlDB.SetMaxIdleConns(5)
		sqlDB.SetConnMaxLifetime(4 * time.Minute)
		dialect = Postgres
	}
	if err := sqlDB.Ping(); err != nil {
		_ = sqlDB.Close()
		return nil, err
	}
	return &DB{sqlDB: sqlDB, dialect: dialect, store: NewStore(sqlDB, dialect)}, nil
}

func (db *DB) Close() error { return db.sqlDB.Close() }

func (db *DB) SQLDB() *sql.DB { return db.sqlDB }

func (db *DB) Store() *Store { return db.store }

func (db *DB) Dialect() Dialect { return db.dialect }

// InTx runs fn inside a database transaction. Returning an error rolls back.
func (db *DB) InTx(ctx context.Context, fn func(store *Store) error) error {
	tx, err := db.sqlDB.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	if err := fn(db.store.WithTx(tx)); err != nil {
		_ = tx.Rollback()
		return err
	}
	return tx.Commit()
}
