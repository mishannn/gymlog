package main

import (
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"
	_ "time/tzdata"
)

var dateKeyRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

func isDateKey(v any) bool {
	s, ok := v.(string)
	if !ok || !dateKeyRe.MatchString(s) {
		return false
	}
	_, err := time.Parse("2006-01-02", s)
	return err == nil
}

func dateKeyInTimezone(tz string, timestampMs *int64) string {
	var instant time.Time
	if timestampMs == nil {
		instant = time.Now().UTC()
	} else {
		instant = time.UnixMilli(*timestampMs).UTC()
	}
	loc, err := time.LoadLocation(tz)
	if err != nil {
		loc, _ = time.LoadLocation("Europe/Moscow")
	}
	return instant.In(loc).Format("2006-01-02")
}

func todayKey(tz string) string { return dateKeyInTimezone(tz, nil) }

func shiftDateKey(dateKey string, days int) string {
	t, err := time.Parse("2006-01-02", dateKey)
	if err != nil {
		return dateKey
	}
	return t.AddDate(0, 0, days).Format("2006-01-02")
}

func startOfWeekKey(dateKey string) string {
	t, err := time.Parse("2006-01-02", dateKey)
	if err != nil {
		return dateKey
	}
	weekday := int(t.Weekday())
	if weekday == 0 {
		weekday = 7
	}
	return t.AddDate(0, 0, -(weekday - 1)).Format("2006-01-02")
}

func weekRange(tz string, fromKey, toKey string) map[string]string {
	today := todayKey(tz)
	start := startOfWeekKey(today)
	if fromKey != "" && isDateKey(fromKey) {
		start = fromKey
	}
	end := today
	if toKey != "" && isDateKey(toKey) {
		end = toKey
	}
	return map[string]string{"from": start, "to": end, "today": today}
}

func validTimezone(value string) bool {
	_, err := time.LoadLocation(value)
	return err == nil
}

func parseDateKeyStrict(value string) (time.Time, error) {
	if !dateKeyRe.MatchString(value) {
		return time.Time{}, fmt.Errorf("invalid date")
	}
	return time.Parse("2006-01-02", value)
}

func isoDate(t time.Time) string { return t.Format("2006-01-02") }

func unescapeQueryValue(s string) string {
	v, err := url.QueryUnescape(s)
	if err != nil {
		return s
	}
	return v
}

func trimSpacePtr(s *string) string {
	if s == nil {
		return ""
	}
	return strings.TrimSpace(*s)
}
