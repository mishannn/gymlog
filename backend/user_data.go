package main

import (
	"time"

	"github.com/google/uuid"
	"gorm.io/gorm"
)

func recordAdminAudit(db *gorm.DB, actorUserID *string, action, targetType string, targetID *string, detail map[string]any, ipAddress *string) error {
	var detailJSON *string
	if detail != nil {
		d := marshalJSON(detail)
		detailJSON = &d
	}
	row := AdminAudit{
		ID: uuid.NewString(), ActorUserID: actorUserID, Action: action,
		TargetType: targetType, TargetID: targetID, DetailJSON: detailJSON,
		IPAddress: ipAddress, CreatedAt: time.Now().UnixMilli(),
	}
	return db.Create(&row).Error
}

func deleteUserData(db *gorm.DB, userID string, actorUserID string, action string, ipAddress *string) error {
	workoutIDs := db.Model(&Workout{}).Select("id").Where("user_id = ?", userID)
	exerciseIDs := db.Model(&Exercise{}).Select("id").Where("owner_id = ?", userID)

	if err := db.Where("workout_id IN (?)", workoutIDs).Delete(&SetEntry{}).Error; err != nil {
		return err
	}
	if err := db.Where("workout_id IN (?)", workoutIDs).Delete(&WorkoutExercise{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ?", userID).Delete(&Workout{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ? OR exercise_id IN (?)", userID, exerciseIDs).Delete(&ExerciseAlias{}).Error; err != nil {
		return err
	}
	if err := db.Where("exercise_id IN (?)", exerciseIDs).Delete(&ExerciseSecondaryMuscleGroup{}).Error; err != nil {
		return err
	}
	if err := db.Where("owner_id = ?", userID).Delete(&Exercise{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ?", userID).Delete(&UserProfile{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ?", userID).Delete(&IdempotencyKey{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ?", userID).Delete(&PendingAction{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ?", userID).Delete(&McpAudit{}).Error; err != nil {
		return err
	}
	if err := db.Where("user_id = ?", userID).Delete(&UserApproval{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthAccessToken{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthRefreshToken{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthConsent{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthAuthorizationCode{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&AuthSession{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&AuthAccount{}).Error; err != nil {
		return err
	}
	if err := db.Model(&AdminAudit{}).
		Where("actor_user_id = ? OR (target_type = ? AND target_id = ?)", userID, "user", userID).
		Updates(map[string]any{
			"actor_user_id": nil, "target_id": nil, "detail_json": nil, "ip_address": nil,
		}).Error; err != nil {
		return err
	}
	if err := recordAdminAudit(db, &actorUserID, action, "user", &userID, nil, ipAddress); err != nil {
		return err
	}
	return db.Where("id = ?", userID).Delete(&User{}).Error
}
