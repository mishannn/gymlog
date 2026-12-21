package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
)

func uniqueEmail(prefix string) string {
	return fmt.Sprintf("%s-%d@example.com", prefix, time.Now().UnixNano())
}

func formPost(t *testing.T, path string, data url.Values, cookie string, origin string) (*http.Response, string) {
	t.Helper()
	headers := map[string]string{
		"cookie":       cookie,
		"content-type": "application/x-www-form-urlencoded",
	}
	if origin != "" {
		headers["origin"] = origin
	}
	return doRequest(t, "POST", path, data.Encode(), headers)
}

func TestAdminSelfProtectionLastAdminAndPatch(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	// Admin panel pages render successfully.
	resp, raw := doRequest(t, "GET", "/admin/panel", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, "Gymlog") {
		t.Fatalf("dashboard: %d %s", resp.StatusCode, raw)
	}
	resp, raw = doRequest(t, "GET", "/admin/panel/workouts", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 {
		t.Fatalf("workouts page: %d %s", resp.StatusCode, raw)
	}
	// Perform an admin action first so the audit feed is populated.
	email := uniqueEmail("patch")
	created := createAdminUser(t, adminCookie, email, "password12345", "Patch User", "user")
	id := asString(created["id"])
	resp, raw = doRequest(t, "GET", "/admin/panel/audit", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, "user.create") || !strings.Contains(raw, id) {
		t.Fatalf("audit page: %d %s", resp.StatusCode, raw)
	}
	resp, _ = doRequest(t, "GET", "/admin/panel/workouts/does-not-exist", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 404 {
		t.Fatalf("missing workout detail: %d", resp.StatusCode)
	}

	// Admin JSON endpoint guards.
	resp, _ = doRequest(t, "GET", "/admin/users", "", nil)
	if resp.StatusCode != 401 {
		t.Fatalf("admin json unauth: %d", resp.StatusCode)
	}
	userCookie := signIn(t, "a@example.com", "password12345")
	resp, _ = doRequest(t, "GET", "/admin/users", "", map[string]string{"cookie": userCookie})
	if resp.StatusCode != 403 {
		t.Fatalf("admin json non-admin: %d", resp.StatusCode)
	}
	resp, _ = doRequest(t, "GET", "/admin/users", "", map[string]string{
		"cookie": adminCookie, "origin": "https://evil.example",
	})
	if resp.StatusCode != 403 {
		t.Fatalf("admin json cross-origin: %d", resp.StatusCode)
	}
	resp, _ = doRequest(t, "GET", "/admin/panel", "", nil)
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "/sign-in?next=") {
		t.Fatalf("anonymous panel redirect: %d %s", resp.StatusCode, resp.Header.Get("Location"))
	}
	resp, _ = doRequest(t, "GET", "/admin/panel", "", map[string]string{"cookie": userCookie})
	if resp.StatusCode != 403 {
		t.Fatalf("non-admin panel: %d", resp.StatusCode)
	}

	admin, _ := getUserByEmail(DB, "admin@example.com")
	if admin == nil {
		t.Fatal("admin missing")
	}
	// Panel self-protection.
	resp, page := doRequest(t, "GET", "/admin/panel/users?q=admin%40example.com", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(page, "admin@example.com") {
		t.Fatalf("admin users page: %d %s", resp.StatusCode, page)
	}
	csrf := htmlValue(t, page, "csrf")
	pageCookie := cookieHeader(resp)
	panelForm := func(path string, data url.Values) (*http.Response, string) {
		return formPost(t, path, data, adminCookie+"; "+pageCookie, testBase)
	}
	resp, _ = panelForm("/admin/panel/users/"+admin.ID+"/role", url.Values{"csrf": {csrf}, "role": {"user"}, "lang": {"en"}})
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=actionFailed") {
		t.Fatalf("self demote: %d %s", resp.StatusCode, resp.Header.Get("Location"))
	}
	resp, _ = panelForm("/admin/panel/users/"+admin.ID+"/delete", url.Values{
		"csrf": {csrf}, "confirm_email": {"admin@example.com"}, "lang": {"en"},
	})
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=actionFailed") {
		t.Fatalf("self delete: %d %s", resp.StatusCode, resp.Header.Get("Location"))
	}

	// JSON PATCH self-protection and validation.
	adminCSRF := waitAdminCSRF(t, adminCookie)
	patch := func(userID string, body map[string]any) (*http.Response, map[string]any) {
		b, _ := json.Marshal(body)
		r, out := doRequest(t, "PATCH", "/admin/users/"+userID, string(b), adminHeaders(adminCookie, adminCSRF.token, adminCSRF.cookie))
		var m map[string]any
		_ = json.Unmarshal([]byte(out), &m)
		return r, m
	}
	resp, out := patch(admin.ID, map[string]any{"role": "user"})
	if resp.StatusCode != 400 || asString(mapAt(out, "error", "message")) != "You cannot remove your own admin role." {
		t.Fatalf("patch self demote: %d %v", resp.StatusCode, out)
	}
	resp, out = patch(admin.ID, map[string]any{"banned": true})
	if resp.StatusCode != 400 || asString(mapAt(out, "error", "message")) != "You cannot ban your own account." {
		t.Fatalf("patch self ban: %d %v", resp.StatusCode, out)
	}
	resp, _ = patch(admin.ID, map[string]any{"role": "boss"})
	if resp.StatusCode != 400 {
		t.Fatalf("patch bad role: %d", resp.StatusCode)
	}
	resp, _ = patch(admin.ID, map[string]any{"banned": "yes"})
	if resp.StatusCode != 400 {
		t.Fatalf("patch bad banned: %d", resp.StatusCode)
	}
	resp, _ = patch("missing-user-id", map[string]any{"role": "user"})
	if resp.StatusCode != 404 {
		t.Fatalf("patch missing: %d", resp.StatusCode)
	}

	resp, out = patch(id, map[string]any{"banned": true, "banReason": "testing"})
	if resp.StatusCode != 200 || mapAt(out, "user", "banned") != true || asString(mapAt(out, "user", "ban_reason")) != "testing" {
		t.Fatalf("patch ban: %d %v", resp.StatusCode, out)
	}
	bannedCookie := signInExpectFail(t, email, "password12345")
	_ = bannedCookie
	resp, out = patch(id, map[string]any{"banned": false})
	if resp.StatusCode != 200 || mapAt(out, "user", "banned") != false {
		t.Fatalf("patch unban: %d %v", resp.StatusCode, out)
	}
	_ = signIn(t, email, "password12345")
	resp, out = patch(id, map[string]any{"role": "admin"})
	if resp.StatusCode != 200 || asString(mapAt(out, "user", "role")) != "admin" {
		t.Fatalf("patch role admin: %d %v", resp.StatusCode, out)
	}
	resp, out = patch(id, map[string]any{"role": "user"})
	if resp.StatusCode != 200 || asString(mapAt(out, "user", "role")) != "user" {
		t.Fatalf("patch role user: %d %v", resp.StatusCode, out)
	}

	// Unbanning a pending registration must be rejected.
	pendEmail := uniqueEmail("pend")
	pend, err := createUser(DB, pendEmail, "password12345", "Pending", "user", false, nil)
	if err != nil {
		t.Fatal(err)
	}
	resp, out = patch(pend.ID, map[string]any{"banned": false})
	if resp.StatusCode != 409 {
		t.Fatalf("patch unban pending: %d %v", resp.StatusCode, out)
	}

	// Last admin cannot delete account without explicit confirmation checkbox.
	resp, page = doRequest(t, "GET", "/account", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 {
		t.Fatalf("admin account: %d", resp.StatusCode)
	}
	accCSRF := htmlValue(t, page, "csrf")
	accCookie := cookieHeader(resp)
	delForm := url.Values{
		"csrf": {accCSRF}, "current_password": {"password12345"},
		"confirm_email": {"admin@example.com"}, "lang": {"en"},
	}
	resp, raw = formPost(t, "/account/delete", delForm, adminCookie+"; "+accCookie, testBase)
	if resp.StatusCode != 400 || !strings.Contains(raw, "Confirm that you understand") {
		t.Fatalf("last admin delete guard: %d %s", resp.StatusCode, raw)
	}
	if u, _ := getUser(DB, admin.ID); u == nil {
		t.Fatal("last admin was deleted")
	}
}

type csrfPair struct{ token, cookie string }

func waitAdminCSRF(t *testing.T, adminCookie string) csrfPair {
	t.Helper()
	tok, ck := adminCSRF(t, adminCookie)
	return csrfPair{tok, ck}
}

func signInExpectFail(t *testing.T, email, password string) string {
	t.Helper()
	body, _ := json.Marshal(map[string]any{"email": email, "password": password})
	resp, raw := doRequest(t, "POST", "/api/auth/sign-in/email", string(body), map[string]string{
		"content-type": "application/json", "origin": testBase,
	})
	if resp.StatusCode != 401 && resp.StatusCode != 403 {
		t.Fatalf("expected sign-in failure for %s: %d %s", email, resp.StatusCode, raw)
	}
	return raw
}

func TestSyncParityEdgeCases(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("sync-edge")
	createAdminUser(t, adminCookie, email, "password12345", "Sync Edge", "user")
	cookie := signIn(t, email, "password12345")
	token := oauthToken(t, cookie, testBase+"/api", "")["access_token"].(string)

	push := func(body map[string]any) (*http.Response, map[string]any) {
		return apiCall(t, token, "POST", "/api/sync", body)
	}
	findWorkout := func(state map[string]any, wid string) map[string]any {
		list, _ := state["workouts"].([]any)
		for _, item := range list {
			m := item.(map[string]any)
			if asString(mapAt(m, "workout", "id")) == wid {
				return m
			}
		}
		return nil
	}
	findSet := func(w map[string]any, sid string) map[string]any {
		exs, _ := w["exercises"].([]any)
		for _, ex := range exs {
			sets, _ := ex.(map[string]any)["sets"].([]any)
			for _, s := range sets {
				sm := s.(map[string]any)
				if asString(sm["id"]) == sid {
					return sm
				}
			}
		}
		return nil
	}

	wid := uuid.NewString()
	s1 := wid + "-s1"
	s2 := wid + "-s2"
	resp, state := push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": wid, "date": "2026-11-23", "note": "first", "createdAt": 10, "updatedAt": 10},
			"exercises": []any{map[string]any{
				"id": wid + "-entry", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{
					map[string]any{"id": s1, "position": 1, "weight": 70, "reps": 5, "createdAt": 10, "updatedAt": 10},
					map[string]any{"id": s2, "position": 2, "weight": 70, "reps": 5, "createdAt": 10, "updatedAt": 10},
				},
			}},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("sync create: %d %v", resp.StatusCode, state)
	}
	w := findWorkout(state, wid)
	if w == nil || findSet(w, s1) == nil || findSet(w, s2) == nil {
		t.Fatalf("sync create state: %v", state)
	}

	// Notes merge once; repeated push does not duplicate separator.
	resp, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout":   map[string]any{"id": wid, "date": "2026-11-23", "note": "second", "createdAt": 10, "updatedAt": 20},
			"exercises": []any{},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("sync note: %d %v", resp.StatusCode, state)
	}
	w = findWorkout(state, wid)
	note := asString(mapAt(w, "workout", "note"))
	if strings.Count(note, "---") != 1 || !strings.Contains(note, "first") || !strings.Contains(note, "second") {
		t.Fatalf("note merge: %q", note)
	}
	resp, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout":   map[string]any{"id": wid, "date": "2026-11-23", "note": "second", "createdAt": 10, "updatedAt": 20},
			"exercises": []any{},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("sync note repeat: %d %v", resp.StatusCode, state)
	}
	if got := asString(mapAt(findWorkout(state, wid), "workout", "note")); strings.Count(got, "---") != 1 {
		t.Fatalf("note duplicated: %q", got)
	}

	// Tombstones: deleting a set is stable on repeat and blocks stale updates.
	resp, state = push(map[string]any{"workouts": []any{}, "deletedSetIds": []any{s1}})
	if resp.StatusCode != 200 {
		t.Fatalf("delete set: %d %v", resp.StatusCode, state)
	}
	deletedAt := findSet(findWorkout(state, wid), s1)["deletedAt"]
	if deletedAt == nil {
		t.Fatalf("set tombstone missing: %v", state)
	}
	resp, state = push(map[string]any{"workouts": []any{}, "deletedSetIds": []any{s1}})
	if resp.StatusCode != 200 {
		t.Fatalf("delete set repeat: %d %v", resp.StatusCode, state)
	}
	if findSet(findWorkout(state, wid), s1)["deletedAt"] != deletedAt {
		t.Fatalf("set tombstone changed: %v", state)
	}
	resp, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": wid, "date": "2026-11-23", "createdAt": 10, "updatedAt": 30},
			"exercises": []any{map[string]any{
				"id": wid + "-entry", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{
					map[string]any{"id": s1, "position": 1, "weight": 99, "reps": 5, "createdAt": 10, "updatedAt": 30},
					map[string]any{"id": s2, "position": 2, "weight": 70, "reps": 5, "createdAt": 10, "updatedAt": 10},
				},
			}},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("stale set: %d %v", resp.StatusCode, state)
	}
	staleSet := findSet(findWorkout(state, wid), s1)
	if staleSet["deletedAt"] == nil || staleSet["weight"] != float64(70) {
		t.Fatalf("stale set overwritten: %v", staleSet)
	}

	// Editing a live set applies only when updatedAt is not older.
	resp, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": wid, "date": "2026-11-23", "createdAt": 10, "updatedAt": 31},
			"exercises": []any{map[string]any{
				"id": wid + "-entry", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{
					map[string]any{"id": s2, "position": 2, "weight": 80, "reps": 5, "createdAt": 10, "updatedAt": 5},
				},
			}},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("older live set: %d %v", resp.StatusCode, state)
	}
	if got := findSet(findWorkout(state, wid), s2)["weight"]; got != float64(70) {
		t.Fatalf("older live set applied: %v", got)
	}
	resp, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": wid, "date": "2026-11-23", "createdAt": 10, "updatedAt": 32},
			"exercises": []any{map[string]any{
				"id": wid + "-entry", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{
					map[string]any{"id": s2, "position": 2, "weight": 85.5, "reps": 5, "createdAt": 10, "updatedAt": 20},
				},
			}},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("newer live set: %d %v", resp.StatusCode, state)
	}
	if got := findSet(findWorkout(state, wid), s2)["weight"]; got != float64(85.5) {
		t.Fatalf("newer live set not applied: %v", got)
	}

	// Workout deletion tombstone ignores newer incoming bundles.
	resp, state = push(map[string]any{"workouts": []any{}, "deletedWorkoutIds": []any{wid}})
	if resp.StatusCode != 200 {
		t.Fatalf("delete workout: %d %v", resp.StatusCode, state)
	}
	resp, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout":   map[string]any{"id": wid, "date": "2026-11-24", "createdAt": 10, "updatedAt": 99},
			"exercises": []any{},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("stale deleted workout: %d %v", resp.StatusCode, state)
	}
	w = findWorkout(state, wid)
	if mapAt(w, "workout", "deletedAt") == nil || asString(mapAt(w, "workout", "date")) != "2026-11-23" {
		t.Fatalf("deleted workout resurrected: %v", w)
	}

	// Unknown exercise.
	resp, out := push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": uuid.NewString(), "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{map[string]any{
				"exerciseId": "not-an-exercise",
				"sets":       []any{map[string]any{"id": "unknown-set-" + uuid.NewString(), "weight": 10, "reps": 5}},
			}},
		}},
	})
	if resp.StatusCode != 400 || !strings.Contains(asString(mapAt(out, "error", "message")), "Unknown exercises") {
		t.Fatalf("unknown exercise: %d %v", resp.StatusCode, out)
	}

	// Duplicate sets in one workout.
	resp, out = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": uuid.NewString(), "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{map[string]any{
				"exerciseId": "ds-0025",
				"sets": []any{
					map[string]any{"id": "dup-set", "weight": 10, "reps": 5},
					map[string]any{"id": "dup-set", "weight": 10, "reps": 5},
				},
			}},
		}},
	})
	if resp.StatusCode != 400 || !strings.Contains(asString(mapAt(out, "error", "message")), "appears twice") {
		t.Fatalf("duplicate sets: %d %v", resp.StatusCode, out)
	}

	// Foreign ids cannot be touched by another user.
	otherEmail := uniqueEmail("sync-other")
	createAdminUser(t, adminCookie, otherEmail, "password12345", "Other Sync", "user")
	otherCookie := signIn(t, otherEmail, "password12345")
	otherToken := oauthToken(t, otherCookie, testBase+"/api", "")["access_token"].(string)
	foreignWID := uuid.NewString()
	foreignSet := foreignWID + "-set"
	resp, state = apiCall(t, token, "POST", "/api/sync", map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": foreignWID, "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{map[string]any{
				"id": "a-entry", "exerciseId": "ds-0025",
				"sets": []any{map[string]any{"id": foreignSet, "weight": 60, "reps": 5, "position": 1}},
			}},
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("foreign setup: %d %v", resp.StatusCode, state)
	}
	resp, out = apiCall(t, otherToken, "POST", "/api/sync", map[string]any{
		"workouts": []any{map[string]any{
			"workout":   map[string]any{"id": foreignWID, "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{},
		}},
	})
	if resp.StatusCode != 409 || asString(mapAt(out, "error", "code")) != "WORKOUT_ID_CONFLICT" {
		t.Fatalf("foreign workout conflict: %d %v", resp.StatusCode, out)
	}
	resp, out = apiCall(t, otherToken, "POST", "/api/sync", map[string]any{
		"workouts": []any{}, "deletedWorkoutIds": []any{foreignWID},
	})
	if resp.StatusCode != 409 {
		t.Fatalf("foreign workout delete: %d %v", resp.StatusCode, out)
	}
	resp, out = apiCall(t, otherToken, "POST", "/api/sync", map[string]any{
		"workouts": []any{}, "deletedSetIds": []any{foreignSet},
	})
	if resp.StatusCode != 409 || asString(mapAt(out, "error", "code")) != "SET_ID_CONFLICT" {
		t.Fatalf("foreign set delete: %d %v", resp.StatusCode, out)
	}

	// Custom exercise create, update in place, rename via id conflict, deactivate.
	customID := "custom-" + uuid.NewString()
	customBody := func(name, nameRu string, updatedAt int64, steps []any) map[string]any {
		return map[string]any{
			"id": customID, "name": name, "nameRu": nameRu, "category": "chest",
			"equipment": "barbell", "target": "pectorals", "muscleGroup": "chest",
			"secondaryMuscles": []any{}, "instructionStepsRu": steps,
			"isActive": true, "createdAt": 1, "updatedAt": updatedAt,
		}
	}
	findCustom := func(state map[string]any, name string) map[string]any {
		items, _ := state["customExercises"].([]any)
		for _, it := range items {
			m := it.(map[string]any)
			if asString(m["name"]) == name {
				return m
			}
		}
		return nil
	}
	resp, state = push(map[string]any{"workouts": []any{}, "customExercises": []any{customBody("My Press", "Мой жим", 1, []any{"step"})}})
	if resp.StatusCode != 200 {
		t.Fatalf("custom create: %d %v", resp.StatusCode, state)
	}
	if findCustom(state, "My Press") == nil {
		t.Fatalf("custom missing: %v", state["customExercises"])
	}
	resp, state = push(map[string]any{"workouts": []any{}, "customExercises": []any{customBody("My Press", "Мой жим", 2, []any{"new step"})}})
	if resp.StatusCode != 200 {
		t.Fatalf("custom update: %d %v", resp.StatusCode, state)
	}
	updatedCustom := findCustom(state, "My Press")
	if updatedCustom == nil || asString(updatedCustom["id"]) != customID {
		t.Fatalf("custom update id changed: %v", state["customExercises"])
	}
	steps, _ := updatedCustom["instructionStepsRu"].([]any)
	if len(steps) != 1 || asString(steps[0]) != "new step" {
		t.Fatalf("custom update steps: %v", updatedCustom)
	}
	resp, state = push(map[string]any{"workouts": []any{}, "customExercises": []any{customBody("Other Press", "Другой жим", 2, []any{"step"})}})
	if resp.StatusCode != 200 {
		t.Fatalf("custom rename: %d %v", resp.StatusCode, state)
	}
	if findCustom(state, "My Press") == nil || findCustom(state, "Other Press") == nil {
		t.Fatalf("custom rename lost original: %v", state["customExercises"])
	}
	resp, state = push(map[string]any{"workouts": []any{}, "deletedExerciseIds": []any{customID}})
	if resp.StatusCode != 200 {
		t.Fatalf("custom deactivate: %d %v", resp.StatusCode, state)
	}
	deactivated := findCustom(state, "My Press")
	if deactivated == nil || deactivated["isActive"] != false {
		t.Fatalf("custom not deactivated: %v", state["customExercises"])
	}
}

func TestOAuthEndpointErrorsRevokeAndRefreshReplay(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("oauth-edge")
	createAdminUser(t, adminCookie, email, "password12345", "OAuth Edge", "user")
	cookie := signIn(t, email, "password12345")

	// Obtain an authorization code directly (handling the consent step when required).
	getCode := func(verifier, scope string) string {
		q := url.Values{}
		q.Set("client_id", "gymlog-spa")
		q.Set("redirect_uri", testRedirect)
		q.Set("response_type", "code")
		q.Set("scope", scope)
		q.Set("state", "s1")
		q.Set("code_challenge", pkceChallengeFor(verifier))
		q.Set("code_challenge_method", "S256")
		q.Set("resource", testBase+"/api")
		resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
		if resp.StatusCode != 302 {
			t.Fatalf("authorize: %d %s", resp.StatusCode, raw)
		}
		loc := resp.Header.Get("Location")
		if strings.HasPrefix(loc, "/consent?") {
			oauthQuery := strings.TrimPrefix(loc, "/consent?")
			body, _ := json.Marshal(map[string]any{"oauth_query": oauthQuery, "accept": true})
			cresp, craw := doRequest(t, "POST", "/api/auth/oauth2/consent", string(body), map[string]string{
				"cookie": cookie, "content-type": "application/json",
			})
			if cresp.StatusCode != 200 {
				t.Fatalf("consent json: %d %s", cresp.StatusCode, craw)
			}
			var cmap map[string]any
			_ = json.Unmarshal([]byte(craw), &cmap)
			loc = asString(cmap["url"])
		}
		if !strings.HasPrefix(loc, testRedirect) {
			t.Fatalf("expected callback redirect, got %s", loc)
		}
		u, _ := url.Parse(loc)
		code := u.Query().Get("code")
		if code == "" || u.Query().Get("state") != "s1" {
			t.Fatalf("bad redirect: %s", loc)
		}
		return code
	}
	tokenForm := func(ip string, values url.Values) (*http.Response, map[string]any, string) {
		resp, raw := doRequest(t, "POST", "/api/auth/oauth2/token", values.Encode(), map[string]string{
			"content-type":     "application/x-www-form-urlencoded",
			"cf-connecting-ip": ip,
		})
		var m map[string]any
		_ = json.Unmarshal([]byte(raw), &m)
		return resp, m, raw
	}
	verifier := strings.Repeat("a", 43)
	code := getCode(verifier, "openid profile email gymlog:read gymlog:write offline_access")
	form := url.Values{
		"grant_type": {"authorization_code"}, "code": {code}, "client_id": {"gymlog-spa"},
		"redirect_uri": {testRedirect}, "code_verifier": {verifier},
	}
	resp, out, raw := tokenForm("203.0.113.1", form)
	if resp.StatusCode != 200 || strings.Count(asString(out["access_token"]), ".") != 2 ||
		asString(out["refresh_token"]) == "" || strings.Count(asString(out["id_token"]), ".") != 2 {
		t.Fatalf("token exchange: %d %s", resp.StatusCode, raw)
	}
	if !strings.Contains(resp.Header.Get("Cache-Control"), "no-store") || resp.Header.Get("Pragma") != "no-cache" {
		t.Fatalf("token cache headers: %v", resp.Header)
	}
	access1 := asString(out["access_token"])
	refresh1 := asString(out["refresh_token"])

	// Code reuse fails with invalid_grant.
	resp, out, raw = tokenForm("203.0.113.2", form)
	if resp.StatusCode != 400 || asString(out["error"]) != "invalid_grant" {
		t.Fatalf("code reuse: %d %s", resp.StatusCode, raw)
	}
	// PKCE mismatch fails.
	badVerifier := strings.Repeat("b", 43)
	code2 := getCode(verifier, "gymlog:read")
	badForm := url.Values{
		"grant_type": {"authorization_code"}, "code": {code2}, "client_id": {"gymlog-spa"},
		"redirect_uri": {testRedirect}, "code_verifier": {badVerifier},
	}
	resp, out, raw = tokenForm("203.0.113.3", badForm)
	if resp.StatusCode != 400 || asString(out["error"]) != "invalid_grant" {
		t.Fatalf("pkce mismatch: %d %s", resp.StatusCode, raw)
	}
	// Unknown client -> 401 invalid_client.
	unknownClient := url.Values{
		"grant_type": {"authorization_code"}, "code": {"x"}, "client_id": {"nope"},
		"redirect_uri": {testRedirect}, "code_verifier": {verifier},
	}
	resp, out, raw = tokenForm("203.0.113.4", unknownClient)
	if resp.StatusCode != 401 || asString(out["error"]) != "invalid_client" {
		t.Fatalf("unknown client: %d %s", resp.StatusCode, raw)
	}
	// Unsupported grant type.
	resp, out, raw = tokenForm("203.0.113.5", url.Values{"grant_type": {"password"}, "client_id": {"gymlog-spa"}})
	if resp.StatusCode != 400 || asString(out["error"]) != "unsupported_grant_type" {
		t.Fatalf("unsupported grant: %d %s", resp.StatusCode, raw)
	}

	// Refresh rotation and replay window.
	refreshForm := url.Values{"grant_type": {"refresh_token"}, "refresh_token": {refresh1}, "client_id": {"gymlog-spa"}}
	resp, out, raw = tokenForm("203.0.113.6", refreshForm)
	if resp.StatusCode != 200 || asString(out["access_token"]) == "" || asString(out["refresh_token"]) == "" {
		t.Fatalf("refresh: %d %s", resp.StatusCode, raw)
	}
	access2 := asString(out["access_token"])
	refresh2 := asString(out["refresh_token"])
	replayAccess := access2
	resp, out, raw = tokenForm("203.0.113.7", refreshForm)
	if resp.StatusCode != 200 || asString(out["access_token"]) != replayAccess {
		t.Fatalf("refresh replay: %d %s", resp.StatusCode, raw)
	}

	// Revoke refresh2, then refresh with it must fail.
	revokeResp, _ := doRequest(t, "POST", "/api/auth/oauth2/revoke", url.Values{"token": {refresh2}}.Encode(), map[string]string{
		"content-type": "application/x-www-form-urlencoded",
	})
	if revokeResp.StatusCode != 200 {
		t.Fatalf("revoke refresh: %d", revokeResp.StatusCode)
	}
	resp, out, raw = tokenForm("203.0.113.8", url.Values{
		"grant_type": {"refresh_token"}, "refresh_token": {refresh2}, "client_id": {"gymlog-spa"},
	})
	if resp.StatusCode != 400 || asString(out["error"]) != "invalid_grant" {
		t.Fatalf("revoked refresh: %d %s", resp.StatusCode, raw)
	}

	// Revoke access1 -> API calls and userinfo reject it.
	revokeResp, _ = doRequest(t, "POST", "/api/auth/oauth2/revoke", url.Values{"token": {access1}}.Encode(), map[string]string{
		"content-type": "application/x-www-form-urlencoded",
	})
	if revokeResp.StatusCode != 200 {
		t.Fatalf("revoke access: %d", revokeResp.StatusCode)
	}
	resp, _ = apiCall(t, access1, "GET", "/api/sync", nil)
	if resp.StatusCode != 401 {
		t.Fatalf("revoked access sync: %d", resp.StatusCode)
	}
	resp, raw = doRequest(t, "GET", "/api/auth/oauth2/userinfo", "", map[string]string{"authorization": "Bearer " + access1})
	if resp.StatusCode != 401 {
		t.Fatalf("revoked userinfo: %d %s", resp.StatusCode, raw)
	}
	// Unknown token revoke is still 200.
	revokeResp, _ = doRequest(t, "POST", "/api/auth/oauth2/revoke", url.Values{"token": {"not-a-token"}}.Encode(), map[string]string{
		"content-type": "application/x-www-form-urlencoded",
	})
	if revokeResp.StatusCode != 200 {
		t.Fatalf("revoke unknown: %d", revokeResp.StatusCode)
	}
	// Userinfo requires a bearer token.
	resp, _ = doRequest(t, "GET", "/api/auth/oauth2/userinfo", "", nil)
	if resp.StatusCode != 401 || resp.Header.Get("WWW-Authenticate") != "Bearer" {
		t.Fatalf("userinfo no bearer: %d %q", resp.StatusCode, resp.Header.Get("WWW-Authenticate"))
	}
}

func TestAccountDeleteScrubsDataAndAudit(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("scrub")
	password := "password12345"
	user := createAdminUser(t, adminCookie, email, password, "Scrub User", "user")
	cookie := signIn(t, email, password)
	mcpToken := oauthToken(t, cookie, testBase+"/mcp", "")["access_token"].(string)
	logged := tool(t, mcpToken, "log_workout", map[string]any{
		"request_id": "scrub-log-" + uuid.NewString(),
		"date":       "2026-12-05",
		"exercises": []any{map[string]any{
			"exercise": "Жим штанги лёжа",
			"sets":     []any{map[string]any{"weight": 55, "reps": 5}},
		}},
	})
	if logged["ok"] != true {
		t.Fatalf("log workout for scrub: %v", logged)
	}
	wid := asString(mapAt(logged, "workout", "workout", "id"))
	// Add a custom exercise so owned exercise cleanup is exercised too.
	resp, _ := apiCall(t, oauthToken(t, cookie, testBase+"/api", "")["access_token"].(string), "POST", "/api/sync", map[string]any{
		"workouts": []any{},
		"customExercises": []any{map[string]any{
			"id": "scrub-custom-" + uuid.NewString(), "name": "Scrub Press", "nameRu": "Скраб жим",
			"category": "chest", "equipment": "barbell", "target": "pectorals",
			"muscleGroup": "chest", "secondaryMuscles": []any{}, "instructionStepsRu": []any{},
			"isActive": true, "createdAt": 1, "updatedAt": 1,
		}},
	})
	if resp.StatusCode != 200 {
		t.Fatalf("create custom for scrub: %d", resp.StatusCode)
	}

	resp, page := doRequest(t, "GET", "/account", "", map[string]string{"cookie": cookie})
	csrf := htmlValue(t, page, "csrf")
	csrfCookie := cookieHeader(resp)
	submit := func(body url.Values) (*http.Response, string) {
		return formPost(t, "/account/delete", body, cookie+"; "+csrfCookie, testBase)
	}
	wrongPw := url.Values{"csrf": {csrf}, "current_password": {"wrong"}, "confirm_email": {email}, "lang": {"en"}}
	resp, _ = submit(wrongPw)
	if resp.StatusCode != 400 {
		t.Fatalf("delete wrong password: %d", resp.StatusCode)
	}
	okForm := url.Values{"csrf": {csrf}, "current_password": {password}, "confirm_email": {email}, "lang": {"en"}}
	resp, raw := submit(okForm)
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/sign-in?deleted=1&lang=en" {
		t.Fatalf("delete account: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	if u, _ := getUser(DB, asString(user["id"])); u != nil {
		t.Fatal("user still exists")
	}
	var workoutCount, setCount, exerciseCount, sessionCount int64
	ctx := context.Background()
	uid := asString(user["id"])
	_ = DB.Store().QueryRowContext(ctx, "SELECT COUNT(*) FROM workouts WHERE user_id = $1", uid).Scan(&workoutCount)
	_ = DB.Store().QueryRowContext(ctx, "SELECT COUNT(*) FROM sets WHERE workout_id = $1", wid).Scan(&setCount)
	_ = DB.Store().QueryRowContext(ctx, "SELECT COUNT(*) FROM exercises WHERE owner_id = $1", uid).Scan(&exerciseCount)
	_ = DB.Store().QueryRowContext(ctx, "SELECT COUNT(*) FROM session WHERE \"userId\" = $1", uid).Scan(&sessionCount)
	if workoutCount != 0 || setCount != 0 || exerciseCount != 0 || sessionCount != 0 {
		t.Fatalf("leftover rows: workouts=%d sets=%d exercises=%d sessions=%d", workoutCount, setCount, exerciseCount, sessionCount)
	}
	rows, err := DB.Store().QueryContext(ctx, "SELECT action, COALESCE(detail_json, '') FROM admin_audit")
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	for rows.Next() {
		var action, detail string
		if err := rows.Scan(&action, &detail); err != nil {
			t.Fatal(err)
		}
		serialized := action + " " + detail
		if strings.Contains(serialized, email) {
			t.Fatalf("audit leaked email: %s", serialized)
		}
	}
	if deleted := signInExpectFail(t, email, password); deleted == "" {
		t.Fatal("expected failure")
	}
	_, page = doRequest(t, "GET", "/sign-in?deleted=1&lang=en", "", nil)
	if !strings.Contains(page, "Your account and its server data have been deleted") || !strings.Contains(page, "Settings → Reset") {
		t.Fatalf("deleted sign-in page: %s", page)
	}
}
