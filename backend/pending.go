package main

import (
	"encoding/json"
	"time"

	"github.com/google/uuid"
	"gorm.io/gorm"
)

const pendingTTLMS = 5 * 60 * 1000

func createDeleteWorkoutConfirm(tx *gorm.DB, userID, workoutID string) (map[string]any, error) {
	token := uuid.NewString()
	now := nowMS()
	expiresAt := now + pendingTTLMS
	payload, _ := json.Marshal(map[string]any{"workoutId": workoutID})
	row := PendingAction{
		ID: token, UserID: userID, Action: "delete_workout",
		PayloadJSON: string(payload), ExpiresAt: expiresAt,
	}
	if err := tx.Create(&row).Error; err != nil {
		return nil, err
	}
	return map[string]any{"token": token, "expiresAt": expiresAt}, nil
}

func consumeConfirmToken(tx *gorm.DB, userID, token, action string) (map[string]any, error) {
	var row PendingAction
	err := tx.Where("id = ? AND user_id = ?", token, userID).Limit(1).Take(&row).Error
	if err == gorm.ErrRecordNotFound || (err == nil && row.Action != action) {
		return nil, toolErr("CONFIRM_INVALID", "The confirmation token is invalid.")
	}
	if err != nil {
		return nil, err
	}
	if row.ConsumedAt != nil {
		return nil, toolErr("CONFIRM_INVALID", "The confirmation token has already been used.")
	}
	if row.ExpiresAt < time.Now().UnixMilli() {
		return nil, toolErr("CONFIRM_EXPIRED", "The confirmation token has expired (TTL 5 minutes).")
	}
	res := tx.Model(&PendingAction{}).Where("id = ? AND consumed_at IS NULL", token).Update("consumed_at", nowMS())
	if res.Error != nil {
		return nil, res.Error
	}
	if res.RowsAffected == 0 {
		return nil, toolErr("CONFIRM_INVALID", "The confirmation token has already been used.")
	}
	var payload map[string]any
	_ = json.Unmarshal([]byte(row.PayloadJSON), &payload)
	return payload, nil
}
