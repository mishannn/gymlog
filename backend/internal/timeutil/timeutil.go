package timeutil

import (
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"
	_ "time/tzdata"
)

var dateKeyRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)

func NowUTC() time.Time { return time.Now().UTC() }
func NowMS() int64      { return time.Now().UnixMilli() }

func IsDateKey(v any) bool {
	s, ok := v.(string)
	if !ok || !dateKeyRe.MatchString(s) {
		return false
	}
	_, err := time.Parse("2006-01-02", s)
	return err == nil
}

func DateKeyInTimezone(tz string, timestampMs *int64) string {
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

func TodayKey(tz string) string { return DateKeyInTimezone(tz, nil) }

func ShiftDateKey(dateKey string, days int) string {
	t, err := time.Parse("2006-01-02", dateKey)
	if err != nil {
		return dateKey
	}
	return t.AddDate(0, 0, days).Format("2006-01-02")
}

func StartOfWeekKey(dateKey string) string {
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

func WeekRange(tz, fromKey, toKey string) map[string]string {
	today := TodayKey(tz)
	start := StartOfWeekKey(today)
	if fromKey != "" && IsDateKey(fromKey) {
		start = fromKey
	}
	end := today
	if toKey != "" && IsDateKey(toKey) {
		end = toKey
	}
	return map[string]string{"from": start, "to": end, "today": today}
}

func ValidTimezone(value string) bool {
	_, err := time.LoadLocation(value)
	return err == nil
}

func ParseDateKeyStrict(value string) (time.Time, error) {
	if !dateKeyRe.MatchString(value) {
		return time.Time{}, fmt.Errorf("invalid date")
	}
	return time.Parse("2006-01-02", value)
}

func ISODate(t time.Time) string { return t.Format("2006-01-02") }

func UnescapeQueryValue(s string) string {
	v, err := url.QueryUnescape(s)
	if err != nil {
		return s
	}
	return v
}

func TrimSpacePtr(s *string) string {
	if s == nil {
		return ""
	}
	return strings.TrimSpace(*s)
}
