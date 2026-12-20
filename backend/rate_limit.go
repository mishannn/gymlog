package main

import (
	"errors"

	"gorm.io/gorm"
)

const (
	RLMinute = 60 * 1000
	RLHour   = 60 * RLMinute
	RLDay    = 24 * RLHour
)

type rlWindow struct {
	ms     int64
	max    int
	lockMs int64
}

func rlShort() rlWindow  { return rlWindow{15 * RLMinute, 5, 15 * RLMinute} }
func rlMedium() rlWindow { return rlWindow{RLHour, 10, RLHour} }
func rlLong() rlWindow   { return rlWindow{RLDay, 20, RLDay} }

func lockDuration(attempts15, attempts60, attempts1440 int) int64 {
	if attempts1440 >= rlLong().max {
		return rlLong().lockMs
	}
	if attempts60 >= rlMedium().max {
		return rlMedium().lockMs
	}
	if attempts15 >= rlShort().max {
		return rlShort().lockMs
	}
	return 0
}

type rateLimitCheck struct {
	Blocked      bool
	RetryAfter   int64
	BlockedUntil int64
}

func checkRateLimit(db *gorm.DB, keys []string, now int64) (rateLimitCheck, error) {
	if len(keys) == 0 {
		return rateLimitCheck{}, nil
	}
	if now == 0 {
		now = nowMS()
	}
	var rows []int64
	err := db.Model(&RateLimit{}).Where("\"key\" IN ?", keys).Pluck("blocked_until", &rows).Error
	if err != nil {
		return rateLimitCheck{}, err
	}
	var blockedUntil int64
	for _, v := range rows {
		if v > blockedUntil {
			blockedUntil = v
		}
	}
	if blockedUntil > now {
		retry := (blockedUntil - now + 999) / 1000
		if retry < 1 {
			retry = 1
		}
		return rateLimitCheck{Blocked: true, RetryAfter: retry, BlockedUntil: blockedUntil}, nil
	}
	return rateLimitCheck{Blocked: false, BlockedUntil: blockedUntil}, nil
}

func recordRateLimitHit(db *gorm.DB, keys []string, now int64) error {
	if len(keys) == 0 {
		return nil
	}
	if now == 0 {
		now = nowMS()
	}
	cutoff15 := now - rlShort().ms
	cutoff60 := now - rlMedium().ms
	cutoff1440 := now - rlLong().ms
	for _, key := range keys {
		var row RateLimit
		err := db.Where("\"key\" = ?", key).Take(&row).Error
		if errors.Is(err, gorm.ErrRecordNotFound) {
			row = RateLimit{
				Key: key, Attempts15: 1, Window15Start: now,
				Attempts60: 1, Window60Start: now,
				Attempts1440: 1, Window1440Start: now,
				BlockedUntil: 0, UpdatedAt: now,
			}
			if err := db.Create(&row).Error; err != nil {
				return err
			}
		} else if err != nil {
			return err
		} else {
			if row.Window15Start <= cutoff15 {
				row.Attempts15 = 1
				row.Window15Start = now
			} else {
				row.Attempts15++
			}
			if row.Window60Start <= cutoff60 {
				row.Attempts60 = 1
				row.Window60Start = now
			} else {
				row.Attempts60++
			}
			if row.Window1440Start <= cutoff1440 {
				row.Attempts1440 = 1
				row.Window1440Start = now
			} else {
				row.Attempts1440++
			}
			row.UpdatedAt = now
			if err := db.Model(&RateLimit{}).Where("\"key\" = ?", key).Updates(map[string]any{
				"attempts15": row.Attempts15, "window15_start": row.Window15Start,
				"attempts60": row.Attempts60, "window60_start": row.Window60Start,
				"attempts1440": row.Attempts1440, "window1440_start": row.Window1440Start,
				"updated_at": now,
			}).Error; err != nil {
				return err
			}
		}
		duration := lockDuration(row.Attempts15, row.Attempts60, row.Attempts1440)
		if duration > 0 {
			blocked := row.BlockedUntil
			if now+duration > blocked {
				blocked = now + duration
			}
			if blocked > row.BlockedUntil {
				if err := db.Model(&RateLimit{}).Where("\"key\" = ? AND blocked_until < ?", key, blocked).
					Update("blocked_until", blocked).Error; err != nil {
					return err
				}
			}
		}
	}
	return nil
}

func resetRateLimit(db *gorm.DB, keys []string) error {
	if len(keys) == 0 {
		return nil
	}
	return db.Where("\"key\" IN ?", keys).Delete(&RateLimit{}).Error
}

func ipRateLimitKey(scope, ip string) string        { return scope + ":ip:" + ip }
func emailRateLimitKey(scope, digest string) string { return scope + ":email:" + digest }
func userRateLimitKey(scope, digest string) string  { return scope + ":user:" + digest }
func tokenRateLimitKey(scope, digest string) string { return scope + ":token:" + digest }
