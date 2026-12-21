package main

import (
	"context"

	"gymlog/internal/accounts"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/exercises"
	"gymlog/internal/jsonutil"
)

var DB *database.DB

func boolPtrValue(v *bool) bool { return v != nil && *v }

func asString(v any) string { return jsonutil.AsString(v) }

func containsString(list []string, v string) bool {
	for _, item := range list {
		if item == v {
			return true
		}
	}
	return false
}

func getUser(db *database.DB, id string) (*sqlc.User, error) {
	return accounts.New(db.Store(), nil).GetUserByID(context.Background(), id)
}

func getUserByEmail(db *database.DB, email string) (*sqlc.User, error) {
	return accounts.New(db.Store(), nil).GetUserByEmail(context.Background(), email)
}

func approvalStatus(db *database.DB, userID string) (string, error) {
	return accounts.New(db.Store(), nil).ApprovalStatus(context.Background(), userID)
}

func createUser(db *database.DB, email, password, name, role string, approved bool, reviewerID *string) (*sqlc.User, error) {
	var user *sqlc.User
	err := db.InTx(context.Background(), func(store *database.Store) error {
		var e error
		user, e = accounts.New(store, nil).CreateUser(context.Background(), email, password, name, role, approved, reviewerID)
		return e
	})
	return user, err
}

func loadExerciseRows(db *database.DB, ids []string, userID string) (map[string]exercises.ExerciseRow, error) {
	return exercises.New(db.Store()).LoadExerciseRows(context.Background(), ids, userID)
}
