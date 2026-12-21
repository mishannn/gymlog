package httpapi

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"

	"gymlog/internal/accounts"
	"gymlog/internal/admin"
	"gymlog/internal/apperr"
	"gymlog/internal/audit"
	"gymlog/internal/catalog"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/domain"
	"gymlog/internal/httpx"
	"gymlog/internal/oauth"
	"gymlog/internal/ratelimit"
	"gymlog/internal/security"
	"gymlog/internal/services"
	"gymlog/internal/web"
)

const (
	adminPageSize = 50
	adminMaxScan  = admin.MaxScan
)

func (s *Server) adminDenied(w http.ResponseWriter, r *http.Request, locale string) {
	s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "admin.noAccessTitle"), web.T(locale, "admin.noAccessMessage"), 403, true)
}

func (s *Server) adminPageUser(w http.ResponseWriter, r *http.Request, locale string) (*sqlc.Session, *sqlc.User, bool, error) {
	sess, user, err := s.optionalUser(r)
	if err != nil {
		return nil, nil, false, err
	}
	if sess == nil || user == nil {
		nextPath := "/admin/panel"
		if r.Method == http.MethodGet {
			nextPath = security.CurrentPath(r)
		}
		httpx.Redirect302(w, "/sign-in?next="+url.QueryEscape(nextPath)+"&lang="+locale)
		return nil, nil, false, nil
	}
	if !domain.IsAdminRole(user.Role) {
		s.adminDenied(w, r, locale)
		return nil, nil, false, nil
	}
	return sess, user, true, nil
}

func (s *Server) adminJSONUser(w http.ResponseWriter, r *http.Request) (*sqlc.Session, *sqlc.User, error) {
	if !security.SameOrigin(r, s.Settings) {
		return nil, nil, &apperr.AuthError{Status: 403, Message: "Cross-origin requests are not allowed."}
	}
	sess, user, err := s.optionalUser(r)
	if err != nil {
		return nil, nil, err
	}
	if sess == nil || user == nil {
		return nil, nil, &apperr.AuthError{Status: 401, Message: "A session is required."}
	}
	if !domain.IsAdminRole(user.Role) {
		return nil, nil, &apperr.AuthError{Status: 403, Message: "The admin role is required."}
	}
	if r.Method != http.MethodGet && r.Method != http.MethodHead && r.Method != http.MethodOptions {
		token := r.Header.Get("X-CSRF-Token")
		if !security.CSRFValid(r, token) {
			return nil, nil, &apperr.AuthError{Status: 403, Message: "A valid CSRF token is required."}
		}
	}
	return sess, user, nil
}

func (s *Server) adminContext(r *http.Request, locale string, adminUser *sqlc.User, notice string) map[string]any {
	text, tone := web.AdminNotice(locale, notice)
	return map[string]any{
		"email":       adminUser.Email,
		"nav":         web.ConsoleNav(locale, r.URL.Path, true, s.Settings.AppHome()),
		"nav_label":   web.T(locale, "admin.title"),
		"footer":      "Gymlog · " + web.T(locale, "admin.title"),
		"page_notice": text,
		"notice_tone": tone,
	}
}

func (s *Server) renderAdminPage(w http.ResponseWriter, r *http.Request, adminUser *sqlc.User, locale, template, notice string, status int, extra map[string]any) {
	ctx := s.adminContext(r, locale, adminUser, notice)
	for k, v := range extra {
		ctx[k] = v
	}
	s.Renderer.RenderPage(w, r, template, ctx, status, locale, true, true)
}

func (s *Server) panelGuard(w http.ResponseWriter, r *http.Request, locale string) (url.Values, bool, error) {
	if !security.SameOrigin(r, s.Settings) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "security.forbiddenMessage"), 403, true)
		return nil, false, nil
	}
	form := httpx.ParseForm(r)
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "consent.csrfFailed"), 400, true)
		return nil, false, nil
	}
	return form, true, nil
}

func pageNumber(value string) int {
	n, err := strconv.Atoi(value)
	if err != nil {
		return 1
	}
	if n < 1 {
		return 1
	}
	return n
}

func pageSlice(rows []map[string]any, page int) map[string]any {
	total := len(rows)
	pages := (total + adminPageSize - 1) / adminPageSize
	if pages < 1 {
		pages = 1
	}
	current := page
	if current > pages {
		current = pages
	}
	start := (current - 1) * adminPageSize
	end := start + adminPageSize
	if start > total {
		start = total
	}
	if end > total {
		end = total
	}
	return map[string]any{
		"items": rows[start:end],
		"total": total,
		"pages": pages,
		"page":  current,
	}
}

func (s *Server) handleAdminBootstrap(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	keys := []string{ratelimit.IPKey("bootstrap", security.ClientIP(r))}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.tooManyAttempts(w, limited)
		return nil
	}
	if settings.AdminBootstrapToken == "" {
		httpx.JSONError(w, 500, "NOT_CONFIGURED", "ADMIN_BOOTSTRAP_TOKEN is not set.")
		return nil
	}
	if !security.ConstantTimeEqual(r.Header.Get("X-Bootstrap-Token"), settings.AdminBootstrapToken) {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		httpx.JSONError(w, 403, "FORBIDDEN", "Invalid bootstrap token.")
		return nil
	}
	count, err := s.Services.Store.CountUsers(ctx)
	if err != nil {
		return err
	}
	if count > 0 {
		httpx.JSONError(w, 409, "ALREADY_BOOTSTRAPPED", "Users already exist.")
		return nil
	}
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	email := accounts.NormalizeEmail(httpx.PayloadString(payload, "email"))
	password := httpx.PayloadString(payload, "password")
	name := strings.TrimSpace(httpx.PayloadString(payload, "name"))
	if email == "" || !strings.Contains(email, "@") || utf8.RuneCountInString(password) < 8 || utf8.RuneCountInString(password) > 200 || name == "" {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Provide email, password (8-200) and name.")
		return nil
	}
	var user *sqlc.User
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		user, e = tx.Accounts.CreateUser(ctx, email, password, name, "admin", true, nil)
		if e != nil {
			return e
		}
		ip := security.ClientIP(r)
		return audit.RecordAdminAudit(ctx, tx.Store, nil, "admin.bootstrap", "system", &user.ID, map[string]any{"email": email}, &ip)
	})
	if err != nil {
		return err
	}
	if err := s.Services.RateLimit.Reset(ctx, keys); err != nil {
		return err
	}
	httpx.WriteJSON(w, 201, map[string]any{"ok": true, "user": accounts.PublicUser(user, "approved")})
	return nil
}

func (s *Server) handleAdminRoot(w http.ResponseWriter, r *http.Request) error {
	lang := r.URL.Query().Get("lang")
	suffix := ""
	if lang == "en" || lang == "ru" {
		suffix = "?lang=" + lang
	}
	httpx.Redirect302(w, "/admin/panel"+suffix)
	return nil
}

func (s *Server) handleAdminCSRF(w http.ResponseWriter, r *http.Request) error {
	_, _, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	token := security.IssueCSRF(w, s.Settings)
	httpx.WriteJSON(w, 200, map[string]any{"ok": true, "token": token})
	return nil
}

func (s *Server) handleAdminUsersJSON(w http.ResponseWriter, r *http.Request) error {
	_, _, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	rows, err := s.Services.Admin.ListUsers(r.Context())
	if err != nil {
		return err
	}
	items := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		role := "user"
		if rv, ok := row["role"]; ok && rv != nil && asString(rv) != "" {
			role = asString(rv)
		}
		approvalStatus := row["approval_status"]
		if approvalStatus == nil || asString(approvalStatus) == "" {
			approvalStatus = row["state"]
		}
		var createdAt any
		if v := row["created_at"]; v != nil {
			createdAt = v
		}
		items = append(items, map[string]any{
			"id":             row["id"],
			"email":          row["email"],
			"name":           row["name"],
			"role":           role,
			"banned":         row["banned"],
			"banReason":      row["ban_reason"],
			"approvalStatus": approvalStatus,
			"createdAt":      createdAt,
		})
	}
	httpx.WriteJSON(w, 200, map[string]any{"ok": true, "items": items})
	return nil
}

func (s *Server) handleAdminCreateUser(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	_, guard, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	email := accounts.NormalizeEmail(httpx.PayloadString(payload, "email"))
	password := httpx.PayloadString(payload, "password")
	name := strings.TrimSpace(httpx.PayloadString(payload, "name"))
	role := httpx.PayloadString(payload, "role")
	if role == "" {
		role = "user"
	}
	if (role != "admin" && role != "user") || email == "" || name == "" || utf8.RuneCountInString(password) < 8 || utf8.RuneCountInString(password) > 200 {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid user fields.")
		return nil
	}
	var user *sqlc.User
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		user, e = tx.Accounts.CreateUser(ctx, email, password, name, role, true, &guard.ID)
		if e != nil {
			return e
		}
		ip := security.ClientIP(r)
		uid := guard.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "user.create", "user", &user.ID, map[string]any{"role": role}, &ip)
	})
	if err != nil {
		if errors.Is(err, accounts.ErrUserExists) {
			httpx.JSONError(w, 400, "INVALID_INPUT", "A user with this email already exists.")
			return nil
		}
		return err
	}
	httpx.WriteJSON(w, 201, map[string]any{"ok": true, "user": accounts.PublicUser(user, "approved")})
	return nil
}

func (s *Server) handleAdminUpdateUser(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	_, guard, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	roleVal, rolePresent := payload["role"]
	bannedVal, bannedPresent := payload["banned"]
	banReasonVal := payload["banReason"]
	var roleStr string
	var roleOK bool
	if rolePresent && roleVal != nil {
		sVal, ok := roleVal.(string)
		if !ok {
			httpx.JSONError(w, 400, "INVALID_INPUT", "role must be admin or user.")
			return nil
		}
		roleStr = sVal
		roleOK = true
	}
	if roleOK && roleStr != "admin" && roleStr != "user" {
		httpx.JSONError(w, 400, "INVALID_INPUT", "role must be admin or user.")
		return nil
	}
	var bannedBool bool
	bannedIsBool := false
	if bannedPresent && bannedVal != nil {
		b, ok := bannedVal.(bool)
		if !ok {
			httpx.JSONError(w, 400, "INVALID_INPUT", "banned must be a boolean.")
			return nil
		}
		bannedBool = b
		bannedIsBool = true
	}
	target, err := s.Services.Accounts.GetUserByID(ctx, userID)
	if err != nil {
		return err
	}
	if target == nil {
		httpx.JSONError(w, 404, "NOT_FOUND", "User not found.")
		return nil
	}
	approval, err := s.Services.Accounts.ApprovalStatus(ctx, userID)
	if err != nil {
		return err
	}
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(ctx)
	if err != nil {
		return err
	}
	if roleOK && roleStr == "user" && domain.IsAdminRole(target.Role) {
		if userID == guard.ID {
			httpx.JSONError(w, 400, "FORBIDDEN", "You cannot remove your own admin role.")
			return nil
		}
		if activeAdmins <= 1 {
			httpx.JSONError(w, 400, "FORBIDDEN", "The last active administrator is protected.")
			return nil
		}
	}
	if bannedIsBool && bannedBool {
		if userID == guard.ID {
			httpx.JSONError(w, 400, "FORBIDDEN", "You cannot ban your own account.")
			return nil
		}
		if domain.IsAdminRole(target.Role) && activeAdmins <= 1 {
			httpx.JSONError(w, 400, "FORBIDDEN", "The last active administrator is protected.")
			return nil
		}
	}
	if bannedIsBool && !bannedBool && (approval == "pending" || approval == "rejected") {
		httpx.JSONError(w, 409, "INVALID_INPUT", "A pending registration must be approved through the admin panel.")
		return nil
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		now := time.Now().UTC()
		if roleOK {
			role := roleStr
			if err := tx.Store.UpdateUserRole(ctx, sqlc.UpdateUserRoleParams{ID: userID, Role: &role, UpdatedAt: now}); err != nil {
				return err
			}
		}
		if bannedIsBool && bannedBool {
			reason := "Banned by administrator."
			if banReasonVal != nil {
				if sVal := httpx.PayloadString(payload, "banReason"); sVal != "" {
					reason = truncateRunesString(sVal, 500)
				}
			}
			if err := tx.Store.BanUser(ctx, sqlc.BanUserParams{ID: userID, BanReason: &reason, UpdatedAt: now}); err != nil {
				return err
			}
			if err := tx.Accounts.RevokeUserAccess(ctx, userID); err != nil {
				return err
			}
		} else if bannedIsBool && !bannedBool {
			if err := tx.Store.UnbanUser(ctx, sqlc.UnbanUserParams{ID: userID, UpdatedAt: now}); err != nil {
				return err
			}
		}
		action := "user.update"
		if roleOK && roleStr != "" {
			action = "user.role"
		} else if bannedIsBool {
			if bannedBool {
				action = "user.ban"
			} else {
				action = "user.unban"
			}
		}
		detail := map[string]any{}
		if roleOK && roleStr != "" {
			detail["role"] = roleStr
		}
		if bannedIsBool {
			detail["banned"] = bannedBool
		}
		ip := security.ClientIP(r)
		uid := guard.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, action, "user", &userID, detail, &ip)
	})
	if err != nil {
		return err
	}
	var out map[string]any
	refreshed, err := s.Services.Admin.UserByID(ctx, userID)
	if err != nil {
		return err
	}
	if refreshed != nil {
		out = refreshed
	} else {
		out = accounts.PublicUser(target, approval)
	}
	httpx.WriteJSON(w, 200, map[string]any{"ok": true, "user": out})
	return nil
}

func exerciseDataFromJSON(raw map[string]any) catalog.ExerciseData {
	data := catalog.ExerciseData{
		ID:          asString(raw["id"]),
		Name:        asString(raw["name"]),
		NameRu:      asString(raw["name_ru"]),
		Category:    asString(raw["category"]),
		Equipment:   asString(raw["equipment"]),
		Target:      asString(raw["target"]),
		MuscleGroup: asString(raw["muscle_group"]),
		Image:       asString(raw["image"]),
		Gif:         asString(raw["gif"]),
		Attribution: asString(raw["attribution"]),
	}
	for _, v := range asSliceAny(raw["secondary_muscles"]) {
		data.SecondaryMuscles = append(data.SecondaryMuscles, asString(v))
	}
	for _, v := range asSliceAny(raw["steps_ru"]) {
		data.StepsRu = append(data.StepsRu, asString(v))
	}
	for _, v := range asSliceAny(raw["steps_en"]) {
		data.StepsEn = append(data.StepsEn, asString(v))
	}
	return data
}

func asSliceAny(v any) []any {
	if s, ok := v.([]any); ok {
		return s
	}
	return nil
}

func (s *Server) handleAdminSeedExercises(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	_, guard, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		payload = map[string]any{}
	}
	var datasetRaw any
	if ex, ok := payload["exercises"]; ok && ex != nil {
		datasetRaw = ex
	} else if urlVal := httpx.PayloadString(payload, "url"); urlVal != "" {
		if !oauth.IsPublicHTTPSURL(urlVal) {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Expected a public https URL without credentials or a fragment.")
			return nil
		}
		client := &http.Client{
			Timeout: 20 * time.Second,
			CheckRedirect: func(req *http.Request, via []*http.Request) error {
				return http.ErrUseLastResponse
			},
		}
		resp, err := client.Get(urlVal)
		if err != nil {
			httpx.JSONError(w, 502, "FETCH_FAILED", "Could not fetch the catalog.")
			return nil
		}
		defer resp.Body.Close()
		if resp.StatusCode >= 300 && resp.StatusCode < 400 {
			httpx.JSONError(w, 502, "FETCH_FAILED", "Redirects are not allowed during import.")
			return nil
		}
		if resp.StatusCode != 200 {
			httpx.JSONError(w, 502, "FETCH_FAILED", fmt.Sprintf("HTTP %d", resp.StatusCode))
			return nil
		}
		body, err := io.ReadAll(io.LimitReader(resp.Body, 16*1024*1024))
		if err != nil {
			httpx.JSONError(w, 502, "FETCH_FAILED", "Could not fetch the catalog.")
			return nil
		}
		var parsed any
		if err := json.Unmarshal(body, &parsed); err != nil {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid catalog.")
			return nil
		}
		datasetRaw = parsed
	}
	list, ok := datasetRaw.([]any)
	if !ok || len(list) == 0 || len(list) > 5000 {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Pass exercises or url. Use the seed script for the full catalog.")
		return nil
	}
	dataset := make([]catalog.ExerciseData, 0, len(list))
	for _, item := range list {
		obj, ok := item.(map[string]any)
		if !ok {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid catalog.")
			return nil
		}
		data := exerciseDataFromJSON(obj)
		if data.ID == "" || data.Name == "" {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid catalog.")
			return nil
		}
		dataset = append(dataset, data)
	}
	var stats map[string]int
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		stats, e = tx.Exercises.SeedDataset(ctx, dataset)
		if e != nil {
			return e
		}
		ip := security.ClientIP(r)
		uid := guard.ID
		detail := map[string]any{}
		for k, v := range stats {
			detail[k] = v
		}
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "catalog.seed", "system", nil, detail, &ip)
	})
	if err != nil {
		return err
	}
	out := map[string]any{"ok": true}
	for k, v := range stats {
		out[k] = v
	}
	httpx.WriteJSON(w, 200, out)
	return nil
}

func (s *Server) handleAdminOAuthClientsJSON(w http.ResponseWriter, r *http.Request) error {
	_, _, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	items, err := s.Services.Admin.OAuthClientViews(r.Context())
	if err != nil {
		return err
	}
	httpx.WriteJSON(w, 200, map[string]any{"ok": true, "items": items})
	return nil
}

func (s *Server) handleAdminUpsertOAuthClient(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	_, guard, err := s.adminJSONUser(w, r)
	if err != nil {
		return err
	}
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	clientID := strings.TrimSpace(httpx.PayloadString(payload, "clientId"))
	name := strings.TrimSpace(httpx.PayloadString(payload, "name"))
	redirectRaw, redirectIsList := payload["redirectUris"].([]any)
	if clientID == "" || utf8.RuneCountInString(clientID) < 3 || name == "" || !redirectIsList {
		httpx.JSONError(w, 400, "INVALID_INPUT", "clientId, name and redirectUris are required.")
		return nil
	}
	if len(redirectRaw) == 0 || len(redirectRaw) > 20 {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Expected https:// or loopback http:// without credentials or a fragment")
		return nil
	}
	redirectURIs := make([]string, 0, len(redirectRaw))
	for _, item := range redirectRaw {
		sVal, ok := item.(string)
		if !ok || !oauth.IsAllowedRedirectURI(sVal) {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Expected https:// or loopback http:// without credentials or a fragment")
			return nil
		}
		redirectURIs = append(redirectURIs, sVal)
	}
	scopesRaw, scopesPresent := payload["scopes"]
	var scopes []string
	if scopesPresent && scopesRaw != nil {
		list, ok := scopesRaw.([]any)
		if !ok {
			httpx.JSONError(w, 400, "INVALID_INPUT", "scopes must be a string array.")
			return nil
		}
		for _, item := range list {
			sVal, ok := item.(string)
			if !ok {
				httpx.JSONError(w, 400, "INVALID_INPUT", "scopes must be a string array.")
				return nil
			}
			scopes = append(scopes, sVal)
		}
	}
	var client map[string]any
	ip := security.ClientIP(r)
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		client, e = tx.Admin.UpsertOAuthClient(ctx, guard.ID, admin.OAuthClientInput{
			ClientID: clientID, Name: name, RedirectURIs: redirectURIs, Scopes: scopes,
		}, &ip)
		return e
	})
	if err != nil {
		return err
	}
	httpx.WriteJSON(w, 200, map[string]any{"ok": true, "client": client})
	return nil
}

func (s *Server) handleAdminDashboard(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	counts, err := s.Services.Admin.DashboardCounts(ctx)
	if err != nil {
		return err
	}
	pending, err := s.Services.Admin.PendingUsers(ctx, 10)
	if err != nil {
		return err
	}
	auditRows, err := s.Services.Audit.AdminAuditRows(ctx, 10)
	if err != nil {
		return err
	}
	stats := []map[string]any{
		{"label": web.T(locale, "admin.dashboard.users"), "value": counts.Users},
		{"label": web.T(locale, "admin.dashboard.pending"), "value": counts.Pending, "tone": "warn"},
		{"label": web.T(locale, "admin.dashboard.active"), "value": counts.Active, "tone": "brand"},
		{"label": web.T(locale, "admin.dashboard.admins"), "value": counts.Admins},
		{"label": web.T(locale, "admin.dashboard.banned"), "value": counts.Banned, "tone": "danger"},
		{"label": web.T(locale, "admin.dashboard.workouts"), "value": counts.Workouts},
		{"label": web.T(locale, "admin.dashboard.deletedWorkouts"), "value": counts.DeletedWorkouts, "tone": "danger"},
	}
	s.renderAdminPage(w, r, adminUser, locale, "admin_dashboard.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"stats": stats, "pending": pending, "audit": auditRows,
	})
	return nil
}

func (s *Server) handleAdminUsersPanel(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	q := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("q")), 120)
	status := r.URL.Query().Get("status")
	rows, err := s.Services.Admin.AdminUserRows(ctx, q, 0)
	if err != nil {
		return err
	}
	if status != "" {
		filtered := make([]map[string]any, 0, len(rows))
		for _, row := range rows {
			if asString(row["state"]) == status {
				filtered = append(filtered, row)
			}
		}
		rows = filtered
	}
	paged := pageSlice(rows, pageNumber(r.URL.Query().Get("page")))
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(ctx)
	if err != nil {
		return err
	}
	items := paged["items"].([]map[string]any)
	for _, row := range items {
		isSelf := asString(row["id"]) == adminUser.ID
		state := asString(row["state"])
		lastAdmin := state == "admin" && activeAdmins <= 1
		row["is_self"] = isSelf
		row["last_admin"] = lastAdmin
		row["can_approve"] = state == "pending" || state == "rejected"
		row["can_reject"] = state == "pending"
		row["can_unban"] = state == "banned"
		row["can_manage"] = (state == "approved" || state == "admin") && !isSelf && !lastAdmin
		row["show_delete"] = !isSelf && !lastAdmin
	}
	s.renderAdminPage(w, r, adminUser, locale, "admin_users.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"users":          items,
		"q":              q,
		"status":         status,
		"page":           paged["page"],
		"pages":          paged["pages"],
		"total":          paged["total"],
		"page_params":    map[string]string{"q": q, "status": status, "lang": locale},
		"status_options": []string{"pending", "approved", "rejected", "banned", "admin"},
	})
	return nil
}

func (s *Server) actionTarget(w http.ResponseWriter, r *http.Request, locale, userID string) (url.Values, *sqlc.User, bool, error) {
	form, ok, err := s.panelGuard(w, r, locale)
	if err != nil || !ok {
		return nil, nil, false, err
	}
	target, err := s.Services.Accounts.GetUserByID(r.Context(), userID)
	if err != nil {
		return nil, nil, false, err
	}
	if target == nil {
		httpx.Redirect302(w, "/admin/panel/users?notice=actionFailed&lang="+locale)
		return nil, nil, false, nil
	}
	return form, target, true, nil
}

func adminUsersRedirect(w http.ResponseWriter, locale, notice string) {
	httpx.Redirect302(w, "/admin/panel/users?notice="+notice+"&lang="+locale)
}

func (s *Server) handlePanelApprove(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	_, target, ok, err := s.actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	_ = target
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		if err := tx.Accounts.ApproveUser(ctx, userID, adminUser.ID); err != nil {
			return err
		}
		ip := security.ClientIP(r)
		uid := adminUser.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "user.approve", "user", &userID, nil, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, locale, "approved")
	return nil
}

func (s *Server) handlePanelReject(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	if userID == adminUser.ID {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	_, _, ok, err = s.actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		if err := tx.Accounts.RejectUser(ctx, userID, adminUser.ID, nil); err != nil {
			return err
		}
		ip := security.ClientIP(r)
		uid := adminUser.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "user.reject", "user", &userID, nil, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, locale, "rejected")
	return nil
}

func (s *Server) handlePanelBan(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	if userID == adminUser.ID {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	form, target, ok, err := s.actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(ctx)
	if err != nil {
		return err
	}
	if domain.IsAdminRole(target.Role) && activeAdmins <= 1 {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	reason := truncateRunesString(strings.TrimSpace(form.Get("ban_reason")), 200)
	newReason := reason
	if newReason == "" {
		newReason = "Banned by administrator."
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		now := time.Now().UTC()
		if err := tx.Store.BanUser(ctx, sqlc.BanUserParams{ID: userID, BanReason: &newReason, UpdatedAt: now}); err != nil {
			return err
		}
		if err := tx.Accounts.RevokeUserAccess(ctx, userID); err != nil {
			return err
		}
		var detail map[string]any
		if reason != "" {
			detail = map[string]any{"reason": reason}
		}
		ip := security.ClientIP(r)
		uid := adminUser.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "user.ban", "user", &userID, detail, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, locale, "banned")
	return nil
}

func (s *Server) handlePanelUnban(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	_, _, ok, err = s.actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	approval, err := s.Services.Accounts.ApprovalStatus(ctx, userID)
	if err != nil {
		return err
	}
	if approval == "pending" || approval == "rejected" {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		if err := tx.Store.UnbanUser(ctx, sqlc.UnbanUserParams{ID: userID, UpdatedAt: time.Now().UTC()}); err != nil {
			return err
		}
		ip := security.ClientIP(r)
		uid := adminUser.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "user.unban", "user", &userID, nil, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, locale, "unbanned")
	return nil
}

func (s *Server) handlePanelRole(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	form, target, ok, err := s.actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	role := form.Get("role")
	if role != "admin" && role != "user" {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	if userID == adminUser.ID && role == "user" {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(ctx)
	if err != nil {
		return err
	}
	if role == "user" && domain.IsAdminRole(target.Role) && activeAdmins <= 1 {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		if err := tx.Store.UpdateUserRole(ctx, sqlc.UpdateUserRoleParams{ID: userID, Role: &role, UpdatedAt: time.Now().UTC()}); err != nil {
			return err
		}
		ip := security.ClientIP(r)
		uid := adminUser.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, "user.role", "user", &userID, map[string]any{"role": role}, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, locale, "roleUpdated")
	return nil
}

func (s *Server) handlePanelDeleteUser(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	if userID == adminUser.ID {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	form, target, ok, err := s.actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(ctx)
	if err != nil {
		return err
	}
	if domain.IsAdminRole(target.Role) && !domain.BoolPtrValue(target.Banned) && activeAdmins <= 1 {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	confirmEmail := strings.ToLower(strings.TrimSpace(form.Get("confirm_email")))
	if confirmEmail == "" {
		confirmEmail = strings.ToLower(strings.TrimSpace(form.Get("email")))
	}
	if confirmEmail == "" || confirmEmail != strings.ToLower(strings.TrimSpace(target.Email)) {
		adminUsersRedirect(w, locale, "deleteConfirm")
		return nil
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		ip := security.ClientIP(r)
		return tx.Accounts.DeleteUserData(ctx, userID, adminUser.ID, "user.delete", &ip)
	})
	if err != nil {
		adminUsersRedirect(w, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, locale, "userDeleted")
	return nil
}

func (s *Server) handleAdminWorkoutsPanel(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	email := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("email")), 200)
	date := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("date")), 20)
	workoutID := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("id")), 100)
	status := r.URL.Query().Get("status")
	views, err := s.Services.Admin.AdminWorkouts(ctx, admin.WorkoutFilters{
		Email: email, Date: date, ID: workoutID, Status: status,
	})
	if err != nil {
		return err
	}
	paged := pageSlice(views, pageNumber(r.URL.Query().Get("page")))
	filters := map[string]string{"email": email, "date": date, "id": workoutID, "status": status}
	pageParams := map[string]string{"email": email, "date": date, "id": workoutID, "status": status, "lang": locale}
	s.renderAdminPage(w, r, adminUser, locale, "admin_workouts.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"workouts":    paged["items"],
		"filters":     filters,
		"page":        paged["page"],
		"pages":       paged["pages"],
		"total":       paged["total"],
		"page_params": pageParams,
	})
	return nil
}

func (s *Server) handleAdminWorkoutPanel(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	workoutID := chi.URLParam(r, "workout_id")
	workout, exercises, auditRows, err := s.Services.Admin.AdminWorkoutDetail(ctx, workoutID)
	if err != nil {
		return err
	}
	if workout == nil {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "admin.workout.heading"), web.T(locale, "admin.workouts.empty"), 404, true)
		return nil
	}
	s.renderAdminPage(w, r, adminUser, locale, "admin_workout.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"workout": workout, "exercises": exercises, "audit": auditRows,
	})
	return nil
}

func (s *Server) changeWorkoutDeleted(w http.ResponseWriter, r *http.Request, locale, workoutID string, restore bool) error {
	ctx := r.Context()
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	if _, ok, err := s.panelGuard(w, r, locale); err != nil || !ok {
		return err
	}
	workout, err := s.Services.Store.GetWorkoutByID(ctx, workoutID)
	if database.IsNotFound(err) {
		httpx.Redirect302(w, "/admin/panel/workouts?notice=actionFailed&lang="+locale)
		return nil
	}
	if err != nil {
		return err
	}
	now := time.Now().UnixMilli()
	action := "workout.delete"
	notice := "workoutDeleted"
	var deletedAt *int64 = &now
	if restore {
		action = "workout.restore"
		notice = "workoutRestored"
		deletedAt = nil
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		if err := tx.Store.UpdateWorkoutDeletedAt(ctx, sqlc.UpdateWorkoutDeletedAtParams{
			ID: workoutID, DeletedAt: deletedAt, UpdatedAt: now,
		}); err != nil {
			return err
		}
		ip := security.ClientIP(r)
		uid := adminUser.ID
		return audit.RecordAdminAudit(ctx, tx.Store, &uid, action, "workout", &workoutID,
			map[string]any{"date": workout.Date, "userId": workout.UserID}, &ip)
	})
	if err != nil {
		return err
	}
	httpx.Redirect302(w, fmt.Sprintf("/admin/panel/workouts/%s?notice=%s&lang=%s", workoutID, notice, locale))
	return nil
}

func (s *Server) handlePanelWorkoutDelete(w http.ResponseWriter, r *http.Request) error {
	locale := s.requestLocale(r, "")
	return s.changeWorkoutDeleted(w, r, locale, chi.URLParam(r, "workout_id"), false)
}

func (s *Server) handlePanelWorkoutRestore(w http.ResponseWriter, r *http.Request) error {
	locale := s.requestLocale(r, "")
	return s.changeWorkoutDeleted(w, r, locale, chi.URLParam(r, "workout_id"), true)
}

func (s *Server) handleAdminAuditPanel(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	locale := s.requestLocale(r, "")
	_, adminUser, ok, err := s.adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	rows, err := s.Services.Audit.AdminAuditRows(ctx, 200)
	if err != nil {
		return err
	}
	s.renderAdminPage(w, r, adminUser, locale, "admin_audit.html", "", 200, map[string]any{"rows": rows})
	return nil
}
