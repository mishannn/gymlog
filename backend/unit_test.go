package main

import (
	"encoding/hex"
	"sort"
	"strings"
	"testing"

	"golang.org/x/crypto/scrypt"
	"golang.org/x/text/unicode/norm"
)

func boolPtr(b bool) *bool { return &b }

func TestUnitMuscleGroupResolver(t *testing.T) {
	base := ExerciseData{
		Name: "", NameRu: "", Category: "upper legs", Target: "glutes",
		MuscleGroup: "glutes", SecondaryMuscles: []string{},
	}
	cases := []struct {
		name string
		ex   ExerciseData
		want string
	}{
		{"leg extension", ExerciseData{Name: "leg extension", NameRu: "Разгибание ног", Category: "upper legs", Target: "quads"}, "quads"},
		{"barbell full squat", ExerciseData{Name: "barbell full squat", NameRu: "Приседания со штангой", Category: "upper legs", Target: "glutes"}, "quads"},
		{"barbell curl", ExerciseData{Category: "upper arms", Name: "barbell curl", NameRu: "Подъём штанги на бицепс", Target: "biceps"}, "biceps"},
		{"3/4 sit-up", ExerciseData{Category: "waist", Name: "3/4 sit-up", NameRu: "Скручивания 3/4", Target: "abs"}, "core"},
	}
	for _, tc := range cases {
		ex := base
		ex.Category = tc.ex.Category
		ex.Name = tc.ex.Name
		ex.NameRu = tc.ex.NameRu
		ex.Target = tc.ex.Target
		if got := resolveExerciseMuscleGroup(ex); got != tc.want {
			t.Errorf("%s: got %q want %q", tc.name, got, tc.want)
		}
	}
	secondary := secondaryMuscleGroups(ExerciseData{Target: "glutes", SecondaryMuscles: []string{"quads", "hamstrings"}}, "quads")
	sort.Strings(secondary)
	if strings.Join(secondary, ",") != "glutes,hamstrings" {
		t.Errorf("secondary groups: %v", secondary)
	}
}

func TestUnitNormalizationAndDates(t *testing.T) {
	if got := normalizeText("  ЖИМ  Штанги — лёжа!  "); got != "жим штанги лежа" {
		t.Errorf("normalizeText: %q", got)
	}
	instant := int64(1767268800000) // 2026-01-01T12:00:00Z
	if got := dateKeyInTimezone("Pacific/Kiritimati", &instant); got != "2026-01-02" {
		t.Errorf("Kiritimati: %q", got)
	}
	if got := dateKeyInTimezone("America/Los_Angeles", &instant); got != "2026-01-01" {
		t.Errorf("LA: %q", got)
	}
	if got := shiftDateKey("2026-12-01", -1); got != "2026-11-30" {
		t.Errorf("shift: %q", got)
	}
	if got := startOfWeekKey("2026-12-01"); got != "2026-11-30" {
		t.Errorf("week 1: %q", got)
	}
	if got := startOfWeekKey("2026-11-30"); got != "2026-11-30" {
		t.Errorf("week 2: %q", got)
	}
}

func TestUnitMergeNotes(t *testing.T) {
	if got := mergeNotes(strPtr(""), strPtr("new")); got == nil || *got != "new" {
		t.Errorf("empty/new: %v", got)
	}
	if got := mergeNotes(strPtr("old"), strPtr("")); got == nil || *got != "old" {
		t.Errorf("old/empty: %v", got)
	}
	if got := mergeNotes(strPtr("bench 80"), strPtr("bench 80 x5")); got == nil || *got != "bench 80 x5" {
		t.Errorf("contains: %v", got)
	}
	if got := mergeNotes(strPtr("a"), strPtr("b")); got == nil || *got != "a\n\n---\n\nb" {
		t.Errorf("merge: %v", got)
	}
}

func TestUnitPrivateHostnameGuard(t *testing.T) {
	private := []string{
		"localhost", "app.local", "127.0.0.1", "10.1.2.3", "192.168.1.1",
		"172.20.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
		"[::1]", "[::ffff:127.0.0.1]", "[fe80::1]", "[fd00::1]",
	}
	for _, host := range private {
		if !isPrivateHostname(host) {
			t.Errorf("expected private: %s", host)
		}
	}
	for _, host := range []string{"example.com", "opencode.ai", "8.8.8.8"} {
		if isPrivateHostname(host) {
			t.Errorf("expected public: %s", host)
		}
	}
}

func TestUnitLocaleDetection(t *testing.T) {
	cases := map[string]string{
		"ru-RU,ru;q=0.9,en;q=0.8": "ru",
		"en-US,en;q=0.9,ru;q=0.8": "en",
		"de-DE,de;q=0.9,ru;q=0.4": "ru",
		"de-DE,de;q=0.9":          "en",
		"ru;q=0,en;q=0.5":         "en",
		"":                        "en",
	}
	for header, want := range cases {
		if got := detectLocale(header); got != want {
			t.Errorf("detectLocale(%q)=%q want %q", header, got, want)
		}
	}
	if got := resolveLocale("en", "ru", "ru-RU"); got != "en" {
		t.Errorf("explicit: %q", got)
	}
	if got := resolveLocale("", "ru", "en-US"); got != "ru" {
		t.Errorf("cookie: %q", got)
	}
	if got := resolveLocale("de", "de", "ru-RU"); got != "ru" {
		t.Errorf("invalid: %q", got)
	}
}

func TestUnitSafeNextAndAppHome(t *testing.T) {
	for input, want := range map[string]string{
		"/admin/panel":           "/admin/panel",
		"/admin/panel?tab=users": "/admin/panel?tab=users",
		"https://evil.example":   "/",
		"//evil.example/path":    "/",
		"/\\evil.example":        "/",
		"javascript:alert(1)":    "/",
		"/path\nSet-Cookie: x=1": "/",
		"":                       "/",
	} {
		if got := safeNext(strPtr(input), "/"); got != want {
			t.Errorf("safeNext(%q)=%q want %q", input, got, want)
		}
	}
	if got := safeNext(nil, "/"); got != "/" {
		t.Errorf("nil next: %q", got)
	}
	if got := (&Settings{AppHomeURL: "https://mishannn.github.io/gymlog/"}).AppHome(); got != "https://mishannn.github.io/gymlog/" {
		t.Errorf("app home: %q", got)
	}
	if got := (&Settings{AppHomeURL: "  ", AppOrigin: "http://localhost:5173"}).AppHome(); got != "http://localhost:5173" {
		t.Errorf("app home fallback: %q", got)
	}
}

func TestUnitLegacyScrypt(t *testing.T) {
	password := "legacy-password-123"
	salt := "00112233445566778899aabbccddeeff"
	key, err := scrypt.Key([]byte(norm.NFKC.String(password)), []byte(salt), 16384, 16, 1, 64)
	if err != nil {
		t.Fatal(err)
	}
	stored := salt + ":" + hex.EncodeToString(key)
	valid, needsRehash := verifyPassword(password, &stored)
	if !valid || !needsRehash {
		t.Fatalf("legacy valid: %v %v", valid, needsRehash)
	}
	wrong, _ := verifyPassword("wrong", &stored)
	if wrong {
		t.Fatal("wrong password accepted")
	}
}

func TestUnitApprovalState(t *testing.T) {
	if got := userState(nil, boolPtr(true), nil, "pending"); got != "pending" {
		t.Errorf("pending: %q", got)
	}
	if got := userState(nil, boolPtr(true), nil, "rejected"); got != "rejected" {
		t.Errorf("rejected: %q", got)
	}
	reason := PENDING_APPROVAL_REASON
	if got := userState(nil, boolPtr(true), &reason, ""); got != "pending" {
		t.Errorf("legacy pending: %q", got)
	}
	if got := userState(nil, boolPtr(true), nil, "approved"); got != "banned" {
		t.Errorf("banned: %q", got)
	}
	adminRole := "admin"
	if got := userState(&adminRole, boolPtr(false), nil, "approved"); got != "admin" {
		t.Errorf("admin: %q", got)
	}
	userRole := "user"
	if got := userState(&userRole, boolPtr(false), nil, ""); got != "approved" {
		t.Errorf("approved: %q", got)
	}
}
