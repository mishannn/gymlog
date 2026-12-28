// Package services wires all domain services around one database store so
// handlers and MCP tools can create a transaction-bound copy with WithStore.
package services

import (
	"context"

	"gymlog/internal/accounts"
	"gymlog/internal/admin"
	"gymlog/internal/audit"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/exercises"
	"gymlog/internal/idempotency"
	"gymlog/internal/nutrition"
	"gymlog/internal/oauth"
	"gymlog/internal/ratelimit"
	"gymlog/internal/syncsvc"
	"gymlog/internal/workouts"
)

type Set struct {
	DB          *database.DB
	Store       *database.Store
	Settings    *config.Settings
	Accounts    *accounts.Service
	OAuth       *oauth.Service
	RateLimit   *ratelimit.Service
	Audit       *audit.Service
	Exercises   *exercises.Service
	Workouts    *workouts.Service
	Nutrition   *nutrition.Service
	Sync        *syncsvc.Service
	Idempotency *idempotency.Service
	Admin       *admin.Service
}

func New(db *database.DB, settings *config.Settings) *Set {
	s := &Set{DB: db, Settings: settings}
	return s.WithStore(db.Store())
}

func (s *Set) WithStore(store *database.Store) *Set {
	return &Set{
		DB:          s.DB,
		Store:       store,
		Settings:    s.Settings,
		Accounts:    accounts.New(store, s.Settings),
		OAuth:       oauth.New(store, s.Settings),
		RateLimit:   ratelimit.New(store),
		Audit:       audit.New(store),
		Exercises:   exercises.New(store),
		Workouts:    workouts.New(store),
		Nutrition:   nutrition.New(store),
		Sync:        syncsvc.New(store),
		Idempotency: &idempotency.Service{DB: s.DB, Store: store},
		Admin:       admin.New(store, s.Settings),
	}
}

// InTx runs fn inside a database transaction with all services bound to it.
func (s *Set) InTx(ctx context.Context, fn func(tx *Set) error) error {
	return s.DB.InTx(ctx, func(store *database.Store) error {
		return fn(s.WithStore(store))
	})
}
