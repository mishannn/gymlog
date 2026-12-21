package ratelimit

import (
	"context"

	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/timeutil"
)

const (
	RLMinute = 60 * 1000
	RLHour   = 60 * RLMinute
	RLDay    = 24 * RLHour
)

type window struct {
	ms     int64
	max    int
	lockMs int64
}

func shortWindow() window  { return window{15 * RLMinute, 5, 15 * RLMinute} }
func mediumWindow() window { return window{RLHour, 10, RLHour} }
func longWindow() window   { return window{RLDay, 20, RLDay} }

func lockDuration(attempts15, attempts60, attempts1440 int) int64 {
	if attempts1440 >= longWindow().max {
		return longWindow().lockMs
	}
	if attempts60 >= mediumWindow().max {
		return mediumWindow().lockMs
	}
	if attempts15 >= shortWindow().max {
		return shortWindow().lockMs
	}
	return 0
}

type Check struct {
	Blocked      bool
	RetryAfter   int64
	BlockedUntil int64
}

type Service struct {
	Store *database.Store
}

func New(store *database.Store) *Service { return &Service{Store: store} }

func (s *Service) Check(ctx context.Context, keys []string, now int64) (Check, error) {
	if len(keys) == 0 {
		return Check{}, nil
	}
	if now == 0 {
		now = timeutil.NowMS()
	}
	var blockedUntil int64
	for _, key := range keys {
		row, err := s.Store.GetRateLimitByKey(ctx, key)
		if database.IsNotFound(err) {
			continue
		}
		if err != nil {
			return Check{}, err
		}
		if row.BlockedUntil > blockedUntil {
			blockedUntil = row.BlockedUntil
		}
	}
	if blockedUntil > now {
		retry := (blockedUntil - now + 999) / 1000
		if retry < 1 {
			retry = 1
		}
		return Check{Blocked: true, RetryAfter: retry, BlockedUntil: blockedUntil}, nil
	}
	return Check{Blocked: false, BlockedUntil: blockedUntil}, nil
}

func (s *Service) RecordHit(ctx context.Context, keys []string, now int64) error {
	if len(keys) == 0 {
		return nil
	}
	if now == 0 {
		now = timeutil.NowMS()
	}
	cutoff15 := now - shortWindow().ms
	cutoff60 := now - mediumWindow().ms
	cutoff1440 := now - longWindow().ms
	for _, key := range keys {
		row, err := s.Store.GetRateLimitByKey(ctx, key)
		if database.IsNotFound(err) {
			row = sqlc.RateLimit{
				Key: key, Attempts15: 1, Window15Start: now,
				Attempts60: 1, Window60Start: now,
				Attempts1440: 1, Window1440Start: now,
				BlockedUntil: 0, UpdatedAt: now,
			}
			if err := s.Store.InsertRateLimit(ctx, sqlc.InsertRateLimitParams{
				Key: row.Key, Attempts15: row.Attempts15, Window15Start: row.Window15Start,
				Attempts60: row.Attempts60, Window60Start: row.Window60Start,
				Attempts1440: row.Attempts1440, Window1440Start: row.Window1440Start,
				BlockedUntil: row.BlockedUntil, UpdatedAt: row.UpdatedAt,
			}); err != nil {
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
			if err := s.Store.UpdateRateLimitAttempts(ctx, sqlc.UpdateRateLimitAttemptsParams{
				Key: key, Attempts15: row.Attempts15, Window15Start: row.Window15Start,
				Attempts60: row.Attempts60, Window60Start: row.Window60Start,
				Attempts1440: row.Attempts1440, Window1440Start: row.Window1440Start,
				UpdatedAt: now,
			}); err != nil {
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
				if err := s.Store.ExtendRateLimitBlockedUntil(ctx, sqlc.ExtendRateLimitBlockedUntilParams{
					Key: key, BlockedUntil: blocked,
				}); err != nil {
					return err
				}
			}
		}
	}
	return nil
}

func (s *Service) Reset(ctx context.Context, keys []string) error {
	for _, key := range keys {
		if err := s.Store.DeleteRateLimitByKey(ctx, key); err != nil {
			return err
		}
	}
	return nil
}

func IPKey(scope, ip string) string        { return scope + ":ip:" + ip }
func EmailKey(scope, digest string) string { return scope + ":email:" + digest }
func UserKey(scope, digest string) string  { return scope + ":user:" + digest }
func TokenKey(scope, digest string) string { return scope + ":token:" + digest }
