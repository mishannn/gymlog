package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/url"
	"strings"
	"testing"
	"time"
)

func TestMCPAllToolsAndProtocol(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := uniqueEmail("mcp-all")
	createAdminUser(t, adminCookie, email, "password12345", "MCP All", "user")
	cookie := signIn(t, email, "password12345")
	token := oauthToken(t, cookie, testBase+"/mcp", "")["access_token"].(string)

	// initialize / ping / list / unsupported method / notification
	status, payload := mcpCall(t, token, "initialize", map[string]any{"protocolVersion": "2025-03-26"})
	if status != 200 || mapAt(payload, "result", "serverInfo", "name") != "gymlog" {
		t.Fatalf("initialize: %d %v", status, payload)
	}
	status, payload = mcpCall(t, token, "ping", map[string]any{})
	if status != 200 || mapAt(payload, "result") == nil {
		t.Fatalf("ping: %d %v", status, payload)
	}
	status, payload = mcpCall(t, token, "resources/list", map[string]any{})
	if status != 200 || mapAt(payload, "result", "resources") == nil {
		t.Fatalf("resources/list: %d %v", status, payload)
	}
	status, payload = mcpCall(t, token, "prompts/list", map[string]any{})
	if status != 200 {
		t.Fatalf("prompts/list: %d %v", status, payload)
	}
	status, payload = mcpCall(t, token, "does/not/exist", map[string]any{})
	if status != 200 || mapAt(payload, "error", "code") != float64(-32601) {
		t.Fatalf("unknown method: %d %v", status, payload)
	}
	// Notification returns 202 with no body.
	notif := `{"jsonrpc":"2.0","method":"notifications/initialized"}`
	resp, raw := doRequest(t, "POST", "/mcp", notif, map[string]string{
		"authorization": "Bearer " + token, "content-type": "application/json",
	})
	if resp.StatusCode != 202 || raw != "" {
		t.Fatalf("notification: %d %q", resp.StatusCode, raw)
	}
	// Batch request.
	batch := `[{"jsonrpc":"2.0","id":1,"method":"ping"},{"jsonrpc":"2.0","id":2,"method":"tools/list"}]`
	resp, raw = doRequest(t, "POST", "/mcp", batch, map[string]string{
		"authorization": "Bearer " + token, "content-type": "application/json",
	})
	if resp.StatusCode != 200 || !strings.Contains(raw, `"jsonrpc":"2.0"`) {
		t.Fatalf("batch: %d %s", resp.StatusCode, raw)
	}
	// Parse error.
	resp, raw = doRequest(t, "POST", "/mcp", `{bad`, map[string]string{
		"authorization": "Bearer " + token, "content-type": "application/json",
	})
	if resp.StatusCode != 400 || !strings.Contains(raw, "-32700") {
		t.Fatalf("parse error: %d %s", resp.StatusCode, raw)
	}
	// GET not allowed.
	resp, _ = doRequest(t, "GET", "/mcp", "", map[string]string{"authorization": "Bearer " + token})
	if resp.StatusCode != 405 {
		t.Fatalf("GET /mcp: %d", resp.StatusCode)
	}

	// Catalog listing tools.
	mg := tool(t, token, "list_muscle_groups", map[string]any{"include_counts": true})
	mgItems, _ := mg["items"].([]any)
	if len(mgItems) != 11 {
		t.Fatalf("list_muscle_groups: %v", mg)
	}
	if mapAt(mgItems[0].(map[string]any), "exercise_count") == nil {
		t.Fatalf("list_muscle_groups counts missing: %v", mg)
	}
	eq := tool(t, token, "list_equipment", map[string]any{"kind": "free_weight"})
	eqItems, _ := eq["items"].([]any)
	if len(eqItems) == 0 {
		t.Fatalf("list_equipment: %v", eq)
	}
	for _, item := range eqItems {
		if mapAt(item.(map[string]any), "kind") != "free_weight" {
			t.Fatalf("equipment kind filter: %v", item)
		}
	}
	cats := tool(t, token, "list_exercise_categories", map[string]any{})
	if len(cats["items"].([]any)) != 10 {
		t.Fatalf("categories: %v", cats)
	}
	sec := tool(t, token, "search_exercises", map[string]any{
		"query": "жим", "include_secondary": true, "limit": 5,
	})
	secItems, _ := sec["items"].([]any)
	if len(secItems) == 0 {
		t.Fatalf("search include_secondary: %v", sec)
	}
	empty := tool(t, token, "search_exercises", map[string]any{})
	if empty["ok"] != false || asString(mapAt(empty, "error", "code")) != "EMPTY_QUERY" {
		t.Fatalf("empty search: %v", empty)
	}
	unknownFacet := tool(t, token, "search_exercises", map[string]any{"muscle_group": "nope"})
	if unknownFacet["ok"] != false || asString(mapAt(unknownFacet, "error", "code")) != "UNKNOWN_FACET" {
		t.Fatalf("unknown facet: %v", unknownFacet)
	}

	// Context and profile.
	ctx := tool(t, token, "get_context", map[string]any{})
	if ctx["ok"] != true || mapAt(ctx, "profile", "timezone") != "Europe/Moscow" {
		t.Fatalf("get_context: %v", ctx)
	}
	prof := tool(t, token, "set_profile", map[string]any{
		"request_id": "mcp-profile-1", "experience": "advanced", "mode": "maintain",
		"days_per_week": 5, "focus_groups": []any{"chest", "back"}, "timezone": "UTC",
	})
	if prof["ok"] != true || mapAt(prof, "profile", "experience") != "advanced" || mapAt(prof, "profile", "daysPerWeek") != float64(5) {
		t.Fatalf("set_profile: %v", prof)
	}
	ctx2 := tool(t, token, "get_context", map[string]any{})
	if mapAt(ctx2, "profile", "timezone") != "UTC" || len(mapAt(ctx2, "profile", "focus_groups").([]any)) != 2 {
		t.Fatalf("get_context after profile: %v", ctx2)
	}
	badProf := tool(t, token, "set_profile", map[string]any{
		"request_id": "mcp-profile-bad", "days_per_week": 9,
	})
	if badProf["ok"] != false {
		t.Fatalf("bad profile: %v", badProf)
	}
	undoneProf := tool(t, token, "undo_last_change", map[string]any{"request_id": "mcp-undo-prof-1"})
	if undoneProf["ok"] != true || undoneProf["undone_tool"] != "set_profile" {
		t.Fatalf("undo profile: %v", undoneProf)
	}

	// Custom exercise and undo.
	custom := tool(t, token, "create_custom_exercise", map[string]any{
		"request_id": "mcp-custom-1", "name": "MCP Press", "name_ru": "МСП жим",
		"muscle_group": "Грудь", "equipment": "Штанга", "category": "chest",
		"target": "pectorals", "instructions": []any{"step one"},
	})
	if custom["ok"] != true || asString(mapAt(custom, "exercise", "id")) == "" {
		t.Fatalf("create_custom_exercise: %v", custom)
	}
	customID := asString(mapAt(custom, "exercise", "id"))
	card := tool(t, token, "get_exercise", map[string]any{"exercise_id": customID})
	if card["ok"] != true || mapAt(card, "exercise", "name_en") != "MCP Press" {
		t.Fatalf("custom card: %v", card)
	}
	undoneCustom := tool(t, token, "undo_last_change", map[string]any{"request_id": "mcp-undo-custom-1"})
	if undoneCustom["ok"] != true || undoneCustom["undone_tool"] != "create_custom_exercise" {
		t.Fatalf("undo custom: %v", undoneCustom)
	}
	if got := tool(t, token, "get_exercise", map[string]any{"exercise_id": customID}); got["ok"] != false {
		t.Fatalf("custom still visible after undo: %v", got)
	}

	// Workout lifecycle with every write tool.
	logged := tool(t, token, "log_workout", map[string]any{
		"request_id": "mcp-log-1", "date": "2026-12-03", "note": "mcp note",
		"exercises": []any{map[string]any{
			"exercise": "Жим штанги лёжа",
			"sets":     []any{map[string]any{"weight": 60, "reps": 5}},
		}},
	})
	if logged["ok"] != true {
		t.Fatalf("log_workout: %v", logged)
	}
	wid := asString(mapAt(logged, "workout", "workout", "id"))
	appended := tool(t, token, "append_sets", map[string]any{
		"request_id": "mcp-append-1", "workout_id": wid, "exercise": "ds-0025",
		"sets": []any{map[string]any{"weight": 65, "reps": 5}, map[string]any{"weight": 70, "reps": 3}},
	})
	if appended["ok"] != true {
		t.Fatalf("append_sets: %v", appended)
	}
	gotW := tool(t, token, "get_workout", map[string]any{"date": "2026-12-03"})
	exs, _ := mapAt(gotW, "workout", "exercises").([]any)
	if len(exs) != 1 {
		t.Fatalf("workout after append: %v", gotW)
	}
	sets, _ := exs[0].(map[string]any)["sets"].([]any)
	if len(sets) != 3 {
		t.Fatalf("sets after append: %v", sets)
	}
	setID := asString(sets[1].(map[string]any)["id"])
	updated := tool(t, token, "update_set", map[string]any{
		"request_id": "mcp-update-set-1", "set_id": setID, "weight": 67.5, "reps": 6,
	})
	if updated["ok"] != true || mapAt(updated, "set", "weight") != float64(67.5) {
		t.Fatalf("update_set: %v", updated)
	}
	deleted := tool(t, token, "delete_set", map[string]any{
		"request_id": "mcp-delete-set-1", "set_id": setID,
	})
	if deleted["ok"] != true {
		t.Fatalf("delete_set: %v", deleted)
	}
	gotW = tool(t, token, "get_workout", map[string]any{"id": wid})
	exs, _ = mapAt(gotW, "workout", "exercises").([]any)
	sets, _ = exs[0].(map[string]any)["sets"].([]any)
	if len(sets) != 2 {
		t.Fatalf("sets after delete: %v", sets)
	}
	summary := tool(t, token, "get_week_summary", map[string]any{"from": "2026-12-01", "to": "2026-12-07"})
	if summary["workouts"] != float64(1) || summary["sets"] != float64(2) || summary["volume"] != float64(510) {
		t.Fatalf("week summary: %v", summary)
	}
	history := tool(t, token, "get_exercise_history", map[string]any{"exercise": "ds-0025", "limit": 5})
	if len(history["sessions"].([]any)) != 1 || mapAt(history, "stats", "pr") != float64(70) {
		t.Fatalf("history: %v", history)
	}
	list := tool(t, token, "list_workouts", map[string]any{"from": "2026-12-01", "to": "2026-12-07", "limit": 10})
	itemsList, _ := list["items"].([]any)
	if len(itemsList) != 1 {
		t.Fatalf("list workouts: %v", list)
	}
	if mapAt(itemsList[0].(map[string]any), "set_count") != float64(2) {
		t.Fatalf("list item: %v", list)
	}

	// Idempotency errors: missing request_id, mismatch.
	noReq := tool(t, token, "log_workout", map[string]any{
		"date": "2026-12-03", "exercises": []any{map[string]any{"exercise": "ds-0025", "sets": []any{map[string]any{"weight": 10, "reps": 5}}}},
	})
	if noReq["ok"] != false || asString(mapAt(noReq, "error", "code")) != "INVALID_INPUT" {
		t.Fatalf("missing request_id: %v", noReq)
	}
	mismatch := tool(t, token, "append_sets", map[string]any{
		"request_id": "mcp-log-1", "workout_id": wid, "exercise": "ds-0025",
		"sets": []any{map[string]any{"weight": 10, "reps": 5}},
	})
	if mismatch["ok"] != false || asString(mapAt(mismatch, "error", "code")) != "DUPLICATE_REQUEST_MISMATCH" {
		t.Fatalf("mismatch: %v", mismatch)
	}
	replay := tool(t, token, "append_sets", map[string]any{
		"request_id": "mcp-append-1", "workout_id": wid, "exercise": "ds-0025",
		"sets": []any{map[string]any{"weight": 65, "reps": 5}},
	})
	if replay["duplicate"] != true || replay["ok"] != true {
		t.Fatalf("append replay: %v", replay)
	}
}

func TestAdminOAuthClientsAndSeedExercises(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	csrf, csrfCookie := adminCSRF(t, adminCookie)
	clientID := fmt.Sprintf("test-client-%d", time.Now().UnixNano())
	body, _ := json.Marshal(map[string]any{
		"clientId": clientID, "name": "Test Client",
		"redirectUris": []any{"https://example.com/callback"},
		"scopes":       []any{"openid", "gymlog:read"},
	})
	resp, raw := doRequest(t, "POST", "/admin/oauth-clients", string(body), adminHeaders(adminCookie, csrf, csrfCookie))
	if resp.StatusCode != 200 || !strings.Contains(raw, clientID) {
		t.Fatalf("upsert client: %d %s", resp.StatusCode, raw)
	}
	resp, raw = doRequest(t, "GET", "/admin/oauth-clients", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, clientID) || strings.Contains(raw, "clientSecret") {
		t.Fatalf("list clients: %d %s", resp.StatusCode, raw)
	}
	// Update existing client.
	body, _ = json.Marshal(map[string]any{
		"clientId": clientID, "name": "Test Client 2",
		"redirectUris": []any{"https://example.com/cb2"},
	})
	resp, raw = doRequest(t, "POST", "/admin/oauth-clients", string(body), adminHeaders(adminCookie, csrf, csrfCookie))
	if resp.StatusCode != 200 || !strings.Contains(raw, "Test Client 2") || !strings.Contains(raw, "gymlog:write") {
		t.Fatalf("update client: %d %s", resp.StatusCode, raw)
	}
	// Validation errors.
	for _, payload := range []map[string]any{
		{"clientId": "ab", "name": "X", "redirectUris": []any{"https://example.com/cb"}},
		{"clientId": "valid-client", "name": "X", "redirectUris": []any{"http://example.com/cb"}},
		{"clientId": "valid-client", "name": "X", "redirectUris": []any{}},
		{"clientId": "valid-client", "name": "X", "redirectUris": []any{"https://example.com/cb"}, "scopes": "openid"},
	} {
		b, _ := json.Marshal(payload)
		resp, _ = doRequest(t, "POST", "/admin/oauth-clients", string(b), adminHeaders(adminCookie, csrf, csrfCookie))
		if resp.StatusCode != 400 {
			t.Fatalf("bad client payload %v -> %d", payload, resp.StatusCode)
		}
	}
	// Seed exercises via inline payload and clean up afterwards.
	seedID := fmt.Sprintf("zz%06d", time.Now().Nanosecond()%1000000)
	seedBody, _ := json.Marshal(map[string]any{"exercises": []any{map[string]any{
		"id": seedID, "name": "barbell bench press", "name_ru": "Жим штанги лёжа",
		"category": "chest", "equipment": "barbell", "target": "pectorals",
		"muscle_group": "pectorals", "secondary_muscles": []any{"triceps", "delts"},
		"steps_ru": []any{"Лечь"}, "gif": "videos/test.gif", "attribution": "test",
	}}})
	resp, raw = doRequest(t, "POST", "/admin/seed-exercises", string(seedBody), adminHeaders(adminCookie, csrf, csrfCookie))
	if resp.StatusCode != 200 || !strings.Contains(raw, `"ok":true`) || !strings.Contains(raw, `"exercises":1`) {
		t.Fatalf("seed exercises: %d %s", resp.StatusCode, raw)
	}
	exerciseID := "ds-" + seedID
	if rows, _ := loadExerciseRows(DB, []string{exerciseID}, "any-user"); len(rows) != 1 || rows[exerciseID].NameRu != "Жим штанги лёжа" {
		t.Fatalf("seeded exercise missing: %#v", rows)
	}
	// Invalid payloads.
	for _, payload := range []any{
		map[string]any{},
		map[string]any{"exercises": []any{}},
		map[string]any{"url": "http://example.com/catalog.json"},
		map[string]any{"url": "https://127.0.0.1/catalog.json"},
	} {
		b, _ := json.Marshal(payload)
		resp, _ = doRequest(t, "POST", "/admin/seed-exercises", string(b), adminHeaders(adminCookie, csrf, csrfCookie))
		if resp.StatusCode != 400 {
			t.Fatalf("bad seed payload %v -> %d", payload, resp.StatusCode)
		}
	}
	// Clean up seeded exercise rows.
	ctx := context.Background()
	_, _ = DB.Store().ExecContext(ctx, "DELETE FROM exercise_aliases WHERE exercise_id = $1", exerciseID)
	_, _ = DB.Store().ExecContext(ctx, "DELETE FROM exercise_secondary_muscle_groups WHERE exercise_id = $1", exerciseID)
	_, _ = DB.Store().ExecContext(ctx, "DELETE FROM exercises WHERE id = $1", exerciseID)
}

func TestSessionAPIAndRegisterEdgeCases(t *testing.T) {
	email := uniqueEmail("session")
	adminCookie := signIn(t, "admin@example.com", "password12345")
	createAdminUser(t, adminCookie, email, "password12345", "Session User", "user")
	cookie := signIn(t, email, "password12345")
	resp, raw := doRequest(t, "GET", "/api/auth/get-session", "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, email) || !strings.Contains(raw, `"session"`) {
		t.Fatalf("get-session: %d %s", resp.StatusCode, raw)
	}
	// Change-password API keeps current user signed in with a fresh cookie.
	body, _ := json.Marshal(map[string]any{"currentPassword": "password12345", "newPassword": "new-password-999"})
	resp, raw = doRequest(t, "POST", "/api/auth/change-password", string(body), map[string]string{
		"cookie": cookie, "content-type": "application/json", "origin": testBase,
	})
	if resp.StatusCode != 200 || !strings.Contains(raw, `"ok":true`) {
		t.Fatalf("change password api: %d %s", resp.StatusCode, raw)
	}
	newCookie := cookieHeader(resp)
	if !strings.Contains(newCookie, "session_token=") {
		t.Fatalf("no new session cookie: %q", newCookie)
	}
	resp, raw = doRequest(t, "GET", "/api/auth/get-session", "", map[string]string{"cookie": newCookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, email) {
		t.Fatalf("get-session after change: %d %s", resp.StatusCode, raw)
	}
	// Old cookie no longer works.
	resp, raw = doRequest(t, "GET", "/api/auth/get-session", "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 200 || strings.TrimSpace(raw) != "null" {
		t.Fatalf("old session still active: %d %q", resp.StatusCode, raw)
	}
	// API sign-out clears the session.
	resp, raw = doRequest(t, "POST", "/api/auth/sign-out", "", map[string]string{"cookie": newCookie, "origin": testBase})
	if resp.StatusCode != 200 || !strings.Contains(raw, `"ok":true`) {
		t.Fatalf("sign-out: %d %s", resp.StatusCode, raw)
	}
	resp, raw = doRequest(t, "GET", "/api/auth/get-session", "", map[string]string{"cookie": newCookie})
	if resp.StatusCode != 200 || strings.TrimSpace(raw) != "null" {
		t.Fatalf("session survived sign-out: %d %q", resp.StatusCode, raw)
	}

	// Registration honeypot returns success without creating the account.
	pageResp, page := doRequest(t, "GET", "/register", "", nil)
	csrf := htmlValue(t, page, "csrf")
	csrfCookie := cookieHeader(pageResp)
	form := url.Values{
		"csrf": {csrf}, "name": {"Bot"}, "email": {uniqueEmail("bot")},
		"password": {"password12345"}, "password_confirm": {"password12345"},
		"website": {"http://spam.example"}, "lang": {"en"},
	}
	resp, raw = formPost(t, "/register", form, csrfCookie, testBase)
	if resp.StatusCode != 200 || !strings.Contains(raw, "Registration submitted") {
		t.Fatalf("honeypot: %d %s", resp.StatusCode, raw)
	}
	// Invalid registration renders an error.
	resp, page = doRequest(t, "GET", "/register", "", nil)
	csrf = htmlValue(t, page, "csrf")
	csrfCookie = cookieHeader(resp)
	form.Set("csrf", csrf)
	form.Set("website", "")
	form.Set("password", "short")
	form.Set("password_confirm", "short")
	resp, raw = formPost(t, "/register", form, csrfCookie, testBase)
	if resp.StatusCode != 400 || !strings.Contains(raw, "at least 8 characters") {
		t.Fatalf("short password register: %d %s", resp.StatusCode, raw)
	}
	// Account page redirects anonymous users.
	resp, _ = doRequest(t, "GET", "/account", "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "/sign-in?next=") {
		t.Fatalf("account anon redirect: %d %s", resp.StatusCode, resp.Header.Get("Location"))
	}
	// Admin root redirects to panel.
	resp, _ = doRequest(t, "GET", "/admin?lang=ru", "", nil)
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/admin/panel?lang=ru" {
		t.Fatalf("admin root: %d %s", resp.StatusCode, resp.Header.Get("Location"))
	}
	// Public SSR sign-out requires CSRF and clears the session.
	resp, page = doRequest(t, "GET", "/sign-in?lang=en", "", nil)
	csrf = htmlValue(t, page, "csrf")
	csrfCookie = cookieHeader(resp)
	resp, _ = formPost(t, "/sign-out", url.Values{"lang": {"en"}}, cookie, testBase)
	if resp.StatusCode != 400 {
		t.Fatalf("sign-out without csrf: %d", resp.StatusCode)
	}
	// Sign in another fresh user then sign out via form.
	email2 := uniqueEmail("ssr-signout")
	createAdminUser(t, adminCookie, email2, "password12345", "SSR Signout", "user")
	cookie2 := signIn(t, email2, "password12345")
	resp, page = doRequest(t, "GET", "/sign-in?lang=en", "", nil)
	csrf = htmlValue(t, page, "csrf")
	csrfCookie = cookieHeader(resp)
	resp, raw = formPost(t, "/sign-out", url.Values{"csrf": {csrf}, "lang": {"en"}}, cookie2+"; "+csrfCookie, testBase)
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/sign-in?lang=en" {
		t.Fatalf("sign-out form: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
}
