package main

import (
	"encoding/json"
	"errors"
	"strings"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

const pendingIdempotency = "__pending__"

func requireRequestID(v any) (string, error) {
	s, ok := v.(string)
	if !ok || strings.TrimSpace(s) == "" {
		return "", toolErr("INVALID_INPUT", "request_id is required for any write tool.")
	}
	return strings.TrimSpace(s), nil
}

// withIdempotency runs fn in a transaction keyed by (user_id, request_id),
// replaying a stored successful result and rolling everything back on error.
func withIdempotency(db *gorm.DB, userID, requestID, tool string, fn func(tx *gorm.DB) (map[string]any, error)) (map[string]any, error) {
	var out map[string]any
	err := db.Transaction(func(tx *gorm.DB) error {
		result, err := withIdempotencyTx(tx, userID, requestID, tool, fn)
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

func withIdempotencyTx(tx *gorm.DB, userID, requestID, tool string, fn func(tx *gorm.DB) (map[string]any, error)) (map[string]any, error) {
	now := nowMS()
	var key IdempotencyKey
	err := tx.Where("user_id = ? AND request_id = ?", userID, requestID).Take(&key).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		newKey := IdempotencyKey{
			UserID: userID, RequestID: requestID, Tool: tool,
			ResponseJSON: pendingIdempotency, CreatedAt: now,
		}
		if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&newKey).Error; err != nil {
			return nil, err
		}
		result, err := fn(tx)
		if err != nil {
			return nil, err
		}
		stored := marshalJSON(result)
		if err := tx.Model(&IdempotencyKey{}).
			Where("user_id = ? AND request_id = ?", userID, requestID).
			Update("response_json", stored).Error; err != nil {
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
		return nil, toolErr("DUPLICATE_REQUEST_MISMATCH", "request_id has already been used for "+key.Tool+".")
	}
	if key.ResponseJSON == pendingIdempotency {
		if now-key.CreatedAt < 60_000 {
			return nil, toolErr("DUPLICATE_REQUEST_IN_PROGRESS",
				"A request with this request_id is already in progress. Try again later.")
		}
		if err := tx.Where("user_id = ? AND request_id = ?", userID, requestID).Delete(&IdempotencyKey{}).Error; err != nil {
			return nil, err
		}
		return withIdempotencyTx(tx, userID, requestID, tool, fn)
	}
	var stored map[string]any
	if err := json.Unmarshal([]byte(key.ResponseJSON), &stored); err != nil {
		return nil, err
	}
	if stored == nil {
		stored = map[string]any{}
	}
	stored["duplicate"] = true
	return stored, nil
}
