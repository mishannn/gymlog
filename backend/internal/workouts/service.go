package workouts

import (
	"context"

	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/exercises"
)

// Service implements workout, set, history and profile operations.
type Service struct {
	Store     *database.Store
	Exercises *exercises.Service
}

func New(store *database.Store) *Service {
	return &Service{Store: store, Exercises: exercises.New(store)}
}

func (s *Service) AssembleBundles(ctx context.Context, userID string, items []sqlc.Workout, includeDeleted bool) ([]map[string]any, error) {
	return s.assembleBundles(ctx, userID, items, includeDeleted)
}
