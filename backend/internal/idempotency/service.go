package idempotency

import (
	"context"
	"encoding/json"
	"strings"

	"github.com/google/uuid"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

const pendingIdempotency = "__pending__"
const pendingTTLMS = 5 * 60 * 1000

type Service struct {
	DB    *database.DB
	Store *database.Store
}

func New(db *database.DB) *Service {
	return &Service{DB: db, Store: db.Store()}
}

func RequireRequestID(v any) (string, error) {
	sv, ok := v.(string)
	if !ok || strings.TrimSpace(sv) == "" {
		return "", apperr.Tool("INVALID_INPUT", "request_id is required for any write tool.")
	}
	return strings.TrimSpace(sv), nil
}

// WithIdempotency runs fn in a transaction keyed by (user_id, request_id),
// replaying a stored successful result and rolling everything back on error.
func (s *Service) WithIdempotency(ctx context.Context, userID, requestID, tool string, fn func(tx *database.Store) (map[string]any, error)) (map[string]any, error) {
	var out map[string]any
	err := s.DB.InTx(ctx, func(tx *database.Store) error {
		result, err := s.withIdempotencyTx(ctx, tx, userID, requestID, tool, fn)
		if err != nil {
			return err
		}
		out = result
		return nil
	})
	if err != nil {
		return nil, err
	}
	return out, nil
}

func (s *Service) withIdempotencyTx(ctx context.Context, tx *database.Store, userID, requestID, tool string, fn func(tx *database.Store) (map[string]any, error)) (map[string]any, error) {
	now := timeutil.NowMS()
	key, err := tx.GetIdempotencyKey(ctx, sqlc.GetIdempotencyKeyParams{UserID: userID, RequestID: requestID})
	if database.IsNotFound(err) {
		if err := tx.InsertIdempotencyKeyIgnoreConflict(ctx, sqlc.InsertIdempotencyKeyIgnoreConflictParams{
			UserID: userID, RequestID: requestID, Tool: tool,
			ResponseJson: pendingIdempotency, CreatedAt: now,
		}); err != nil {
			return nil, err
		}
		result, err := fn(tx)
		if err != nil {
			return nil, err
		}
		stored := jsonutil.Marshal(result)
		if err := tx.UpdateIdempotencyKeyResponse(ctx, sqlc.UpdateIdempotencyKeyResponseParams{
			UserID: userID, RequestID: requestID, ResponseJson: stored,
		}); err != nil {
			return nil, err
		}
		out := map[string]any{}
		for k, v := range result {
			out[k] = v
		}
		out["duplicate"] = false
		return out, nil
	}
	if err != nil {
		return nil, err
	}
	if key.Tool != tool {
		return nil, apperr.Tool("DUPLICATE_REQUEST_MISMATCH", "request_id has already been used for "+key.Tool+".")
	}
	if key.ResponseJson == pendingIdempotency {
		if now-key.CreatedAt < 60_000 {
			return nil, apperr.Tool("DUPLICATE_REQUEST_IN_PROGRESS",
				"A request with this request_id is already in progress. Try again later.")
		}
		if err := tx.DeleteIdempotencyKey(ctx, sqlc.DeleteIdempotencyKeyParams{UserID: userID, RequestID: requestID}); err != nil {
			return nil, err
		}
		return s.withIdempotencyTx(ctx, tx, userID, requestID, tool, fn)
	}
	var stored map[string]any
	if err := json.Unmarshal([]byte(key.ResponseJson), &stored); err != nil {
		return nil, err
	}
	if stored == nil {
		stored = map[string]any{}
	}
	stored["duplicate"] = true
	return stored, nil
}

func (s *Service) CreateDeleteWorkoutConfirm(ctx context.Context, userID, workoutID string) (map[string]any, error) {
	return s.CreateConfirm(ctx, userID, "delete_workout", map[string]any{"workoutId": workoutID})
}

// CreateConfirm issues a one-time token bound to an action and payload.
func (s *Service) CreateConfirm(ctx context.Context, userID, action string, payload map[string]any) (map[string]any, error) {
	token := uuid.NewString()
	now := timeutil.NowMS()
	expiresAt := now + pendingTTLMS
	raw, _ := json.Marshal(payload)
	if err := s.Store.InsertPendingAction(ctx, sqlc.InsertPendingActionParams{
		ID: token, UserID: userID, Action: action,
		PayloadJson: string(raw), ExpiresAt: expiresAt,
	}); err != nil {
		return nil, err
	}
	return map[string]any{"token": token, "expiresAt": expiresAt}, nil
}

func (s *Service) ConsumeConfirmToken(ctx context.Context, userID, token, action string) (map[string]any, error) {
	row, err := s.Store.GetPendingAction(ctx, sqlc.GetPendingActionParams{ID: token, UserID: userID})
	if database.IsNotFound(err) || (err == nil && row.Action != action) {
		return nil, apperr.Tool("CONFIRM_INVALID", "The confirmation token is invalid.")
	}
	if err != nil {
		return nil, err
	}
	if row.ConsumedAt != nil {
		return nil, apperr.Tool("CONFIRM_INVALID", "The confirmation token has already been used.")
	}
	if row.ExpiresAt < timeutil.NowMS() {
		return nil, apperr.Tool("CONFIRM_EXPIRED", "The confirmation token has expired (TTL 5 minutes).")
	}
	now := timeutil.NowMS()
	affected, err := s.Store.ConsumePendingAction(ctx, sqlc.ConsumePendingActionParams{
		ID: token, UserID: userID, ConsumedAt: &now,
	})
	if err != nil {
		return nil, err
	}
	if affected == 0 {
		return nil, apperr.Tool("CONFIRM_INVALID", "The confirmation token has already been used.")
	}
	var payload map[string]any
	_ = json.Unmarshal([]byte(row.PayloadJson), &payload)
	return payload, nil
}
