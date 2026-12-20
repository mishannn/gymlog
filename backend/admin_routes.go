package main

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
	"github.com/google/uuid"
	"gorm.io/gorm"
)

const adminPageSize = 50
const adminMaxScan = 1000

func adminDenied(w http.ResponseWriter, r *http.Request, locale string) {
	renderMessagePage(w, r, locale, t(locale, "admin.noAccessTitle"), t(locale, "admin.noAccessMessage"), 403, true)
}

// adminPageUser returns the current admin or writes a redirect / denial.
func adminPageUser(w http.ResponseWriter, r *http.Request, locale string) (*AuthSession, *User, bool, error) {
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return nil, nil, false, err
	}
	if sess == nil || user == nil {
		nextPath := "/admin/panel"
		if r.Method == http.MethodGet {
			nextPath = currentPath(r)
		}
		redirect302(w, r, "/sign-in?next="+url.QueryEscape(nextPath)+"&lang="+locale)
		return nil, nil, false, nil
	}
	if !isAdminRole(user.Role) {
		adminDenied(w, r, locale)
		return nil, nil, false, nil
	}
	return sess, user, true, nil
}

func adminJSONUser(w http.ResponseWriter, r *http.Request) (*AuthSession, *User, error) {
	if !sameOrigin(r, getSettings()) {
		return nil, nil, &ApiAuthError{Status: 403, Message: "Cross-origin requests are not allowed."}
	}
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return nil, nil, err
	}
	if sess == nil || user == nil {
		return nil, nil, &ApiAuthError{Status: 401, Message: "A session is required."}
	}
	if !isAdminRole(user.Role) {
		return nil, nil, &ApiAuthError{Status: 403, Message: "The admin role is required."}
	}
	if r.Method != http.MethodGet && r.Method != http.MethodHead && r.Method != http.MethodOptions {
		token := r.Header.Get("X-CSRF-Token")
		if !csrfValid(r, token) {
			return nil, nil, &ApiAuthError{Status: 403, Message: "A valid CSRF token is required."}
		}
	}
	return sess, user, nil
}

func adminNoticeCtx(locale string, notice string) (string, string) {
	return adminNotice(locale, notice)
}

func adminContext(r *http.Request, locale string, admin *User, notice string) map[string]any {
	settings := getSettings()
	text, tone := adminNoticeCtx(locale, notice)
	return map[string]any{
		"email":       admin.Email,
		"nav":         consoleNav(locale, r.URL.Path, true, settings.AppHome()),
		"nav_label":   t(locale, "admin.title"),
		"footer":      "Gymlog · " + t(locale, "admin.title"),
		"page_notice": text,
		"notice_tone": tone,
	}
}

func renderAdminPage(w http.ResponseWriter, r *http.Request, admin *User, locale, template, notice string, status int, extra map[string]any) {
	ctx := adminContext(r, locale, admin, notice)
	for k, v := range extra {
		ctx[k] = v
	}
	renderPage(w, r, template, ctx, status, locale, true, true)
}

func panelGuard(w http.ResponseWriter, r *http.Request, locale string) (url.Values, bool, error) {
	if !sameOrigin(r, getSettings()) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "security.forbiddenMessage"), 403, true)
		return nil, false, nil
	}
	form := parseForm(r)
	if !csrfValid(r, form.Get("csrf")) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "consent.csrfFailed"), 400, true)
		return nil, false, nil
	}
	return form, true, nil
}

func loadApprovals(db *gorm.DB, userIDs []string) (map[string]UserApproval, error) {
	result := map[string]UserApproval{}
	if len(userIDs) == 0 {
		return result, nil
	}
	var rows []UserApproval
	if err := db.Where("user_id IN ?", userIDs).Find(&rows).Error; err != nil {
		return nil, err
	}
	for _, row := range rows {
		result[row.UserID] = row
	}
	return result, nil
}

type joinedUser struct {
	User
}

func queryUsers(db *gorm.DB, where string, args []any, limit int) ([]User, error) {
	sql := `SELECT "user".* FROM "user" LEFT JOIN user_approval ON user_approval.user_id = "user".id`
	if where != "" {
		sql += " WHERE " + where
	}
	sql += ` ORDER BY "user"."createdAt" DESC`
	if limit > 0 {
		sql += " LIMIT " + strconv.Itoa(limit)
	}
	var rows []User
	if err := db.Raw(sql, args...).Scan(&rows).Error; err != nil {
		return nil, err
	}
	return rows, nil
}

func userView(row User, approval *UserApproval) map[string]any {
	approvalStatus := ""
	if approval != nil {
		approvalStatus = approval.Status
	}
	state := userState(row.Role, row.Banned, row.BanReason, approvalStatus)
	var role any
	if row.Role != nil {
		role = *row.Role
	}
	var banReason any
	if row.BanReason != nil {
		banReason = *row.BanReason
	}
	var requestedAt any
	var reviewedAt any
	if approval != nil {
		if approval.RequestedAt != 0 {
			requestedAt = approval.RequestedAt
		}
		if approval.ReviewedAt != nil {
			reviewedAt = *approval.ReviewedAt
		}
	}
	var createdAt any
	if !row.CreatedAt.IsZero() {
		createdAt = row.CreatedAt.UnixMilli()
	}
	view := map[string]any{
		"id":              row.ID,
		"email":           row.Email,
		"name":            row.Name,
		"role":            role,
		"banned":          boolPtrValue(row.Banned),
		"ban_reason":      banReason,
		"created_at":      createdAt,
		"state":           state,
		"approval_status": nil,
		"requested_at":    requestedAt,
		"reviewed_at":     reviewedAt,
		"initials":        initials(row.Name, row.Email),
	}
	if approvalStatus != "" {
		view["approval_status"] = approvalStatus
	}
	return view
}

func userRows(db *gorm.DB, where string, args []any, limit int) ([]map[string]any, error) {
	rows, err := queryUsers(db, where, args, limit)
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(rows))
	for _, row := range rows {
		ids = append(ids, row.ID)
	}
	approvals, err := loadApprovals(db, ids)
	if err != nil {
		return nil, err
	}
	out := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		var ap *UserApproval
		if a, ok := approvals[row.ID]; ok {
			ac := a
			ap = &ac
		}
		out = append(out, userView(row, ap))
	}
	return out, nil
}

const pendingUserCondition = `(user_approval.status = 'pending' OR (user_approval.user_id IS NULL AND "user".banned = ? AND "user"."banReason" = ?))`

func auditRows(db *gorm.DB, where string, args []any, limit int) ([]map[string]any, error) {
	q := db.Model(&AdminAudit{}).Order("created_at DESC").Limit(limit)
	if where != "" {
		q = q.Where(where, args...)
	}
	var rows []AdminAudit
	if err := q.Find(&rows).Error; err != nil {
		return nil, err
	}
	actorIDs := make([]string, 0)
	for _, row := range rows {
		if row.ActorUserID != nil && *row.ActorUserID != "" {
			actorIDs = append(actorIDs, *row.ActorUserID)
		}
	}
	emails := map[string]string{}
	if len(actorIDs) > 0 {
		var users []User
		if err := db.Select("id", "email").Where("id IN ?", uniqueStrings(actorIDs)).Find(&users).Error; err != nil {
			return nil, err
		}
		for _, u := range users {
			emails[u.ID] = u.Email
		}
	}
	out := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		var actorEmail any
		if row.ActorUserID != nil {
			if e, ok := emails[*row.ActorUserID]; ok {
				actorEmail = e
			}
		}
		var targetID any
		if row.TargetID != nil {
			targetID = *row.TargetID
		}
		var detail any
		if d := auditDetail(row.DetailJSON); d != nil {
			detail = *d
		}
		out = append(out, map[string]any{
			"id":          row.ID,
			"actor_email": actorEmail,
			"action":      row.Action,
			"target_type": row.TargetType,
			"target_id":   targetID,
			"created_at":  row.CreatedAt,
			"detail":      detail,
		})
	}
	return out, nil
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

func handleAdminBootstrap(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	ipKey := ipRateLimitKey("bootstrap", clientIP(r))
	keys := []string{ipKey}
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		tooManyAttempts(w, limited)
		return nil
	}
	if settings.AdminBootstrapToken == "" {
		jsonError(w, 500, "NOT_CONFIGURED", "ADMIN_BOOTSTRAP_TOKEN is not set.")
		return nil
	}
	if !constantTimeEqual(r.Header.Get("X-Bootstrap-Token"), settings.AdminBootstrapToken) {
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		jsonError(w, 403, "FORBIDDEN", "Invalid bootstrap token.")
		return nil
	}
	var count int64
	if err := DB.Model(&User{}).Count(&count).Error; err != nil {
		return err
	}
	if count > 0 {
		jsonError(w, 409, "ALREADY_BOOTSTRAPPED", "Users already exist.")
		return nil
	}
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	email := strings.ToLower(strings.TrimSpace(payloadString(payload, "email")))
	password := payloadString(payload, "password")
	name := strings.TrimSpace(payloadString(payload, "name"))
	if email == "" || !strings.Contains(email, "@") || utf8.RuneCountInString(password) < 8 || utf8.RuneCountInString(password) > 200 || name == "" {
		jsonError(w, 400, "INVALID_INPUT", "Provide email, password (8-200) and name.")
		return nil
	}
	var user *User
	err = DB.Transaction(func(tx *gorm.DB) error {
		var e error
		user, e = createUser(tx, email, password, name, "admin", true, nil)
		if e != nil {
			return e
		}
		ip := clientIP(r)
		return recordAdminAudit(tx, nil, "admin.bootstrap", "system", &user.ID, map[string]any{"email": email}, &ip)
	})
	if err != nil {
		return err
	}
	if err := resetRateLimit(DB, keys); err != nil {
		return err
	}
	writeJSON(w, 201, map[string]any{"ok": true, "user": publicUser(user, "approved")})
	return nil
}

func handleAdminRoot(w http.ResponseWriter, r *http.Request) error {
	lang := r.URL.Query().Get("lang")
	suffix := ""
	if lang == "en" || lang == "ru" {
		suffix = "?lang=" + lang
	}
	redirect302(w, r, "/admin/panel"+suffix)
	return nil
}

func handleAdminCSRF(w http.ResponseWriter, r *http.Request) error {
	_, _, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	token := csrfToken()
	setCSRFCookie(w, token, getSettings())
	writeJSON(w, 200, map[string]any{"ok": true, "token": token})
	return nil
}

func handleAdminUsersJSON(w http.ResponseWriter, r *http.Request) error {
	_, _, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	rows, err := userRows(DB, "", nil, 0)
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
	writeJSON(w, 200, map[string]any{"ok": true, "items": items})
	return nil
}

func handleAdminCreateUser(w http.ResponseWriter, r *http.Request) error {
	_, guard, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	email := strings.ToLower(strings.TrimSpace(payloadString(payload, "email")))
	password := payloadString(payload, "password")
	name := strings.TrimSpace(payloadString(payload, "name"))
	role := payloadString(payload, "role")
	if role == "" {
		role = "user"
	}
	if (role != "admin" && role != "user") || email == "" || name == "" || utf8.RuneCountInString(password) < 8 || utf8.RuneCountInString(password) > 200 {
		jsonError(w, 400, "INVALID_INPUT", "Invalid user fields.")
		return nil
	}
	var user *User
	err = DB.Transaction(func(tx *gorm.DB) error {
		var e error
		user, e = createUser(tx, email, password, name, role, true, &guard.ID)
		if e != nil {
			return e
		}
		ip := clientIP(r)
		uid := guard.ID
		return recordAdminAudit(tx, &uid, "user.create", "user", &user.ID, map[string]any{"role": role}, &ip)
	})
	if err != nil {
		if err.Error() == "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL" {
			jsonError(w, 400, "INVALID_INPUT", "A user with this email already exists.")
			return nil
		}
		return err
	}
	writeJSON(w, 201, map[string]any{"ok": true, "user": publicUser(user, "approved")})
	return nil
}

func handleAdminUpdateUser(w http.ResponseWriter, r *http.Request) error {
	_, guard, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	roleVal, rolePresent := payload["role"]
	bannedVal, bannedPresent := payload["banned"]
	banReasonVal := payload["banReason"]
	var roleStr string
	var roleOK bool
	if rolePresent && roleVal != nil {
		s, ok := roleVal.(string)
		if !ok {
			jsonError(w, 400, "INVALID_INPUT", "role must be admin or user.")
			return nil
		}
		roleStr = s
		roleOK = true
	}
	if roleOK && roleStr != "admin" && roleStr != "user" {
		jsonError(w, 400, "INVALID_INPUT", "role must be admin or user.")
		return nil
	}
	var bannedBool bool
	bannedIsBool := false
	if bannedPresent && bannedVal != nil {
		b, ok := bannedVal.(bool)
		if !ok {
			jsonError(w, 400, "INVALID_INPUT", "banned must be a boolean.")
			return nil
		}
		bannedBool = b
		bannedIsBool = true
	}
	target, err := getUser(DB, userID)
	if err != nil {
		return err
	}
	if target == nil {
		jsonError(w, 404, "NOT_FOUND", "User not found.")
		return nil
	}
	approval, err := approvalStatus(DB, userID)
	if err != nil {
		return err
	}
	activeAdmins := countActiveAdmins(DB)
	if roleOK && roleStr == "user" && isAdminRole(target.Role) {
		if userID == guard.ID {
			jsonError(w, 400, "FORBIDDEN", "You cannot remove your own admin role.")
			return nil
		}
		if activeAdmins <= 1 {
			jsonError(w, 400, "FORBIDDEN", "The last active administrator is protected.")
			return nil
		}
	}
	if bannedIsBool && bannedBool {
		if userID == guard.ID {
			jsonError(w, 400, "FORBIDDEN", "You cannot ban your own account.")
			return nil
		}
		if isAdminRole(target.Role) && activeAdmins <= 1 {
			jsonError(w, 400, "FORBIDDEN", "The last active administrator is protected.")
			return nil
		}
	}
	if bannedIsBool && !bannedBool && (approval == "pending" || approval == "rejected") {
		jsonError(w, 409, "INVALID_INPUT", "A pending registration must be approved through the admin panel.")
		return nil
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		now := time.Now().UTC()
		updates := map[string]any{}
		if roleOK {
			updates["role"] = roleStr
			updates["updatedAt"] = now
		}
		if bannedIsBool && bannedBool {
			reason := "Banned by administrator."
			if banReasonVal != nil {
				s := payloadString(payload, "banReason")
				if s != "" {
					reason = truncateRunesString(s, 500)
				}
			}
			updates["banned"] = true
			updates["banReason"] = reason
			updates["banExpires"] = nil
			updates["updatedAt"] = now
		} else if bannedIsBool && !bannedBool {
			updates["banned"] = false
			updates["banReason"] = nil
			updates["banExpires"] = nil
			updates["updatedAt"] = now
		}
		if len(updates) > 0 {
			if err := tx.Model(&User{}).Where("id = ?", userID).Updates(updates).Error; err != nil {
				return err
			}
		}
		if bannedIsBool && bannedBool {
			if err := revokeUserAccess(tx, userID); err != nil {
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
		ip := clientIP(r)
		uid := guard.ID
		return recordAdminAudit(tx, &uid, action, "user", &userID, detail, &ip)
	})
	if err != nil {
		return err
	}
	refreshed, err := userRows(DB, `"user".id = ?`, []any{userID}, 0)
	if err != nil {
		return err
	}
	var out map[string]any
	if len(refreshed) > 0 {
		out = refreshed[0]
	} else {
		approvalStr := approval
		out = publicUser(target, approvalStr)
	}
	writeJSON(w, 200, map[string]any{"ok": true, "user": out})
	return nil
}

func exerciseDataFromJSON(raw map[string]any) ExerciseData {
	data := ExerciseData{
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
	for _, v := range asSlice(raw["secondary_muscles"]) {
		data.SecondaryMuscles = append(data.SecondaryMuscles, asString(v))
	}
	for _, v := range asSlice(raw["steps_ru"]) {
		data.StepsRu = append(data.StepsRu, asString(v))
	}
	for _, v := range asSlice(raw["steps_en"]) {
		data.StepsEn = append(data.StepsEn, asString(v))
	}
	return data
}

func handleAdminSeedExercises(w http.ResponseWriter, r *http.Request) error {
	_, guard, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	payload, err := readJSONMap(r)
	if err != nil {
		payload = map[string]any{}
	}
	var datasetRaw any
	if ex, ok := payload["exercises"]; ok && ex != nil {
		datasetRaw = ex
	} else if urlVal := payloadString(payload, "url"); urlVal != "" {
		if !isPublicHTTPSURL(urlVal) {
			jsonError(w, 400, "INVALID_INPUT", "Expected a public https URL without credentials or a fragment.")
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
			jsonError(w, 502, "FETCH_FAILED", "Could not fetch the catalog.")
			return nil
		}
		defer resp.Body.Close()
		if resp.StatusCode >= 300 && resp.StatusCode < 400 {
			jsonError(w, 502, "FETCH_FAILED", "Redirects are not allowed during import.")
			return nil
		}
		if resp.StatusCode != 200 {
			jsonError(w, 502, "FETCH_FAILED", fmt.Sprintf("HTTP %d", resp.StatusCode))
			return nil
		}
		body, err := io.ReadAll(io.LimitReader(resp.Body, 16*1024*1024))
		if err != nil {
			jsonError(w, 502, "FETCH_FAILED", "Could not fetch the catalog.")
			return nil
		}
		var parsed any
		if err := json.Unmarshal(body, &parsed); err != nil {
			jsonError(w, 400, "INVALID_INPUT", "Invalid catalog.")
			return nil
		}
		datasetRaw = parsed
	}
	list, ok := datasetRaw.([]any)
	if !ok || len(list) == 0 || len(list) > 5000 {
		jsonError(w, 400, "INVALID_INPUT", "Pass exercises or url. Use the seed script for the full catalog.")
		return nil
	}
	dataset := make([]ExerciseData, 0, len(list))
	for _, item := range list {
		obj, ok := item.(map[string]any)
		if !ok {
			jsonError(w, 400, "INVALID_INPUT", "Invalid catalog.")
			return nil
		}
		data := exerciseDataFromJSON(obj)
		if data.ID == "" || data.Name == "" {
			jsonError(w, 400, "INVALID_INPUT", "Invalid catalog.")
			return nil
		}
		dataset = append(dataset, data)
	}
	var stats map[string]int
	err = DB.Transaction(func(tx *gorm.DB) error {
		var e error
		stats, e = seedDataset(tx, dataset)
		if e != nil {
			return e
		}
		ip := clientIP(r)
		uid := guard.ID
		detail := map[string]any{}
		for k, v := range stats {
			detail[k] = v
		}
		return recordAdminAudit(tx, &uid, "catalog.seed", "system", nil, detail, &ip)
	})
	if err != nil {
		return err
	}
	out := map[string]any{"ok": true}
	for k, v := range stats {
		out[k] = v
	}
	writeJSON(w, 200, out)
	return nil
}

func handleAdminOAuthClientsJSON(w http.ResponseWriter, r *http.Request) error {
	_, _, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	var rows []OauthClient
	if err := DB.Order("\"createdAt\" ASC").Find(&rows).Error; err != nil {
		return err
	}
	items := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		var createdAt any
		if row.CreatedAt != nil {
			createdAt = row.CreatedAt.UnixMilli()
		}
		var name any
		if row.Name != nil {
			name = *row.Name
		}
		items = append(items, map[string]any{
			"clientId":     row.ClientID,
			"name":         name,
			"redirectUris": row.RedirectURIs,
			"scopes":       row.Scopes,
			"disabled":     boolPtrValue(row.Disabled),
			"createdAt":    createdAt,
		})
	}
	writeJSON(w, 200, map[string]any{"ok": true, "items": items})
	return nil
}

func handleAdminUpsertOAuthClient(w http.ResponseWriter, r *http.Request) error {
	_, guard, err := adminJSONUser(w, r)
	if err != nil {
		return err
	}
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	clientID := strings.TrimSpace(payloadString(payload, "clientId"))
	name := strings.TrimSpace(payloadString(payload, "name"))
	redirectRaw, redirectIsList := payload["redirectUris"].([]any)
	if clientID == "" || utf8.RuneCountInString(clientID) < 3 || name == "" || !redirectIsList {
		jsonError(w, 400, "INVALID_INPUT", "clientId, name and redirectUris are required.")
		return nil
	}
	if len(redirectRaw) == 0 || len(redirectRaw) > 20 {
		jsonError(w, 400, "INVALID_INPUT", "Expected https:// or loopback http:// without credentials or a fragment")
		return nil
	}
	redirectURIs := make([]string, 0, len(redirectRaw))
	for _, item := range redirectRaw {
		s, ok := item.(string)
		if !ok || !isAllowedRedirectURI(s) {
			jsonError(w, 400, "INVALID_INPUT", "Expected https:// or loopback http:// without credentials or a fragment")
			return nil
		}
		redirectURIs = append(redirectURIs, s)
	}
	scopesRaw, scopesPresent := payload["scopes"]
	var scopes []string
	if scopesPresent && scopesRaw != nil {
		list, ok := scopesRaw.([]any)
		if !ok {
			jsonError(w, 400, "INVALID_INPUT", "scopes must be a string array.")
			return nil
		}
		for _, item := range list {
			s, ok := item.(string)
			if !ok {
				jsonError(w, 400, "INVALID_INPUT", "scopes must be a string array.")
				return nil
			}
			scopes = append(scopes, s)
		}
	}
	allScopes := scopes
	if len(allScopes) == 0 {
		allScopes = append([]string{}, oauthScopes...)
	}
	settings := getSettings()
	var updated *OauthClient
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := ensureResources(tx, settings); err != nil {
			return err
		}
		client, err := getClient(tx, clientID)
		if err != nil {
			return err
		}
		now := time.Now().UTC()
		if client == nil {
			disabled, skip, pkce := false, false, true
			authMethod, appType := "none", "web"
			client = &OauthClient{
				ID: uuid.NewString(), ClientID: clientID, ClientSecret: nil,
				Name: &name, RedirectURIs: redirectURIs, Scopes: allScopes,
				TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
				GrantTypes:    []string{"authorization_code", "refresh_token"},
				ResponseTypes: []string{"code"}, RequirePKCE: &pkce,
				Disabled: &disabled, SkipConsent: &skip, CreatedAt: &now, UpdatedAt: &now,
			}
			if err := tx.Create(client).Error; err != nil {
				return err
			}
		} else {
			client.Name = &name
			client.RedirectURIs = redirectURIs
			client.Scopes = allScopes
			client.UpdatedAt = &now
			if err := tx.Save(client).Error; err != nil {
				return err
			}
		}
		updated = client
		for _, item := range []struct{ identifier, resourceName string }{
			{settings.MCPResource(), "Gymlog MCP"},
			{settings.APIResource(), "Gymlog sync API"},
		} {
			var resource OauthResource
			rerr := tx.Where("identifier = ?", item.identifier).Take(&resource).Error
			if errors.Is(rerr, gorm.ErrRecordNotFound) {
				ttlA, ttlR, policy, disabled := 3600, 30*24*3600, 1, false
				resource = OauthResource{
					ID: uuid.NewString(), Identifier: item.identifier, Name: item.resourceName,
					AccessTokenTTL: &ttlA, RefreshTokenTTL: &ttlR,
					AllowedScopes: append([]string{}, mcpScopes...), Disabled: &disabled,
					PolicyVersion: &policy, CreatedAt: &now, UpdatedAt: &now,
				}
				if err := tx.Create(&resource).Error; err != nil {
					return err
				}
			} else if rerr != nil {
				return rerr
			}
			var link OauthClientResource
			lerr := tx.Where("\"clientId\" = ? AND \"resourceId\" = ?", clientID, item.identifier).Take(&link).Error
			if errors.Is(lerr, gorm.ErrRecordNotFound) {
				link = OauthClientResource{
					ID: uuid.NewString(), ClientID: clientID, ResourceID: item.identifier, CreatedAt: &now,
				}
				if err := tx.Create(&link).Error; err != nil {
					return err
				}
			} else if lerr != nil {
				return lerr
			}
		}
		ip := clientIP(r)
		uid := guard.ID
		return recordAdminAudit(tx, &uid, "oauth-client.upsert", "oauth-client", &clientID,
			map[string]any{"redirectUris": redirectURIs, "scopes": allScopes}, &ip)
	})
	if err != nil {
		return err
	}
	_ = updated
	writeJSON(w, 200, map[string]any{
		"ok": true,
		"client": map[string]any{
			"clientId": clientID, "name": name, "redirectUris": redirectURIs, "scopes": allScopes,
		},
	})
	return nil
}

// ------------------------------------------------------------- admin panel pages

func handleAdminDashboard(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	var usersCount, pendingCount, activeCount, bannedCount, adminsCount, workoutsCount, deletedCount int64
	if err := DB.Model(&User{}).Count(&usersCount).Error; err != nil {
		return err
	}
	if err := DB.Raw(`SELECT COUNT(*) FROM "user" LEFT JOIN user_approval ON user_approval.user_id = "user".id WHERE `+pendingUserCondition, true, PENDING_APPROVAL_REASON).Scan(&pendingCount).Error; err != nil {
		return err
	}
	if err := DB.Model(&User{}).Where("banned = ?", false).Count(&activeCount).Error; err != nil {
		return err
	}
	if err := DB.Raw(`SELECT COUNT(*) FROM "user" LEFT JOIN user_approval ON user_approval.user_id = "user".id WHERE "user".banned = ? AND (user_approval.status IS NULL OR user_approval.status = 'approved') AND "user"."banReason" != ?`, true, PENDING_APPROVAL_REASON).Scan(&bannedCount).Error; err != nil {
		return err
	}
	if err := DB.Model(&User{}).Where("role LIKE ? AND banned = ?", "%admin%", false).Count(&adminsCount).Error; err != nil {
		return err
	}
	if err := DB.Model(&Workout{}).Count(&workoutsCount).Error; err != nil {
		return err
	}
	if err := DB.Model(&Workout{}).Where("deleted_at IS NOT NULL").Count(&deletedCount).Error; err != nil {
		return err
	}
	pending, err := userRows(DB, pendingUserCondition, []any{true, PENDING_APPROVAL_REASON}, 10)
	if err != nil {
		return err
	}
	audit, err := auditRows(DB, "", nil, 10)
	if err != nil {
		return err
	}
	stats := []map[string]any{
		{"label": t(locale, "admin.dashboard.users"), "value": usersCount},
		{"label": t(locale, "admin.dashboard.pending"), "value": pendingCount, "tone": "warn"},
		{"label": t(locale, "admin.dashboard.active"), "value": activeCount, "tone": "brand"},
		{"label": t(locale, "admin.dashboard.admins"), "value": adminsCount},
		{"label": t(locale, "admin.dashboard.banned"), "value": bannedCount, "tone": "danger"},
		{"label": t(locale, "admin.dashboard.workouts"), "value": workoutsCount},
		{"label": t(locale, "admin.dashboard.deletedWorkouts"), "value": deletedCount, "tone": "danger"},
	}
	renderAdminPage(w, r, admin, locale, "admin_dashboard.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"stats": stats, "pending": pending, "audit": audit,
	})
	return nil
}

func handleAdminUsersPanel(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	q := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("q")), 120)
	status := r.URL.Query().Get("status")
	where := ""
	var args []any
	if q != "" {
		where = `(LOWER("user".email) LIKE ? OR LOWER("user".name) LIKE ?)`
		like := "%" + strings.ToLower(q) + "%"
		args = []any{like, like}
	}
	rows, err := userRows(DB, where, args, adminMaxScan)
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
	activeAdmins := countActiveAdmins(DB)
	items := paged["items"].([]map[string]any)
	for _, row := range items {
		isSelf := asString(row["id"]) == admin.ID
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
	renderAdminPage(w, r, admin, locale, "admin_users.html", r.URL.Query().Get("notice"), 200, map[string]any{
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

func actionTarget(w http.ResponseWriter, r *http.Request, locale, userID string) (url.Values, *User, bool, error) {
	form, ok, err := panelGuard(w, r, locale)
	if err != nil || !ok {
		return nil, nil, false, err
	}
	target, err := getUser(DB, userID)
	if err != nil {
		return nil, nil, false, err
	}
	if target == nil {
		redirect302(w, r, "/admin/panel/users?notice=actionFailed&lang="+locale)
		return nil, nil, false, nil
	}
	return form, target, true, nil
}

func adminUsersRedirect(w http.ResponseWriter, r *http.Request, locale, notice string) {
	redirect302(w, r, "/admin/panel/users?notice="+notice+"&lang="+locale)
}

func handlePanelApprove(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	_, target, ok, err := actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	_ = target
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := approveUser(tx, userID, admin.ID); err != nil {
			return err
		}
		ip := clientIP(r)
		uid := admin.ID
		return recordAdminAudit(tx, &uid, "user.approve", "user", &userID, nil, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, r, locale, "approved")
	return nil
}

func handlePanelReject(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	if userID == admin.ID {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	_, _, ok, err = actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := rejectUser(tx, userID, admin.ID, nil); err != nil {
			return err
		}
		ip := clientIP(r)
		uid := admin.ID
		return recordAdminAudit(tx, &uid, "user.reject", "user", &userID, nil, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, r, locale, "rejected")
	return nil
}

func handlePanelBan(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	if userID == admin.ID {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	form, target, ok, err := actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	activeAdmins := countActiveAdmins(DB)
	if isAdminRole(target.Role) && activeAdmins <= 1 {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	reason := truncateRunesString(strings.TrimSpace(form.Get("ban_reason")), 200)
	newReason := reason
	if newReason == "" {
		newReason = "Banned by administrator."
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := tx.Model(&User{}).Where("id = ?", userID).Updates(map[string]any{
			"banned": true, "banReason": newReason, "banExpires": nil, "updatedAt": time.Now().UTC(),
		}).Error; err != nil {
			return err
		}
		if err := revokeUserAccess(tx, userID); err != nil {
			return err
		}
		var detail map[string]any
		if reason != "" {
			detail = map[string]any{"reason": reason}
		}
		ip := clientIP(r)
		uid := admin.ID
		return recordAdminAudit(tx, &uid, "user.ban", "user", &userID, detail, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, r, locale, "banned")
	return nil
}

func handlePanelUnban(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	_, _, ok, err = actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	approval, err := approvalStatus(DB, userID)
	if err != nil {
		return err
	}
	if approval == "pending" || approval == "rejected" {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := tx.Model(&User{}).Where("id = ?", userID).Updates(map[string]any{
			"banned": false, "banReason": nil, "banExpires": nil, "updatedAt": time.Now().UTC(),
		}).Error; err != nil {
			return err
		}
		ip := clientIP(r)
		uid := admin.ID
		return recordAdminAudit(tx, &uid, "user.unban", "user", &userID, nil, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, r, locale, "unbanned")
	return nil
}

func handlePanelRole(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	form, target, ok, err := actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	role := form.Get("role")
	if role != "admin" && role != "user" {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	if userID == admin.ID && role == "user" {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	activeAdmins := countActiveAdmins(DB)
	if role == "user" && isAdminRole(target.Role) && activeAdmins <= 1 {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := tx.Model(&User{}).Where("id = ?", userID).Updates(map[string]any{
			"role": role, "updatedAt": time.Now().UTC(),
		}).Error; err != nil {
			return err
		}
		ip := clientIP(r)
		uid := admin.ID
		return recordAdminAudit(tx, &uid, "user.role", "user", &userID, map[string]any{"role": role}, &ip)
	})
	if err != nil {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, r, locale, "roleUpdated")
	return nil
}

func handlePanelDeleteUser(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	userID := chi.URLParam(r, "user_id")
	if userID == admin.ID {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	form, target, ok, err := actionTarget(w, r, locale, userID)
	if err != nil || !ok {
		return err
	}
	activeAdmins := countActiveAdmins(DB)
	if isAdminRole(target.Role) && !boolPtrValue(target.Banned) && activeAdmins <= 1 {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	confirmEmail := strings.ToLower(strings.TrimSpace(form.Get("confirm_email")))
	if confirmEmail == "" {
		confirmEmail = strings.ToLower(strings.TrimSpace(form.Get("email")))
	}
	if confirmEmail == "" || confirmEmail != strings.ToLower(strings.TrimSpace(target.Email)) {
		adminUsersRedirect(w, r, locale, "deleteConfirm")
		return nil
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		ip := clientIP(r)
		return deleteUserData(tx, userID, admin.ID, "user.delete", &ip)
	})
	if err != nil {
		adminUsersRedirect(w, r, locale, "actionFailed")
		return nil
	}
	adminUsersRedirect(w, r, locale, "userDeleted")
	return nil
}

type adminWorkoutRow struct {
	ID        string  `gorm:"column:id"`
	UserID    string  `gorm:"column:user_id"`
	Date      string  `gorm:"column:date"`
	Note      *string `gorm:"column:note"`
	Source    string  `gorm:"column:source"`
	CreatedAt int64   `gorm:"column:created_at"`
	UpdatedAt int64   `gorm:"column:updated_at"`
	DeletedAt *int64  `gorm:"column:deleted_at"`
	UserEmail *string `gorm:"column:user_email"`
	UserName  *string `gorm:"column:user_name"`
}

func handleAdminWorkoutsPanel(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	email := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("email")), 200)
	date := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("date")), 20)
	workoutID := truncateRunesString(strings.TrimSpace(r.URL.Query().Get("id")), 100)
	status := r.URL.Query().Get("status")
	var conditions []string
	var args []any
	if email != "" {
		conditions = append(conditions, `LOWER(u.email) LIKE ?`)
		args = append(args, "%"+strings.ToLower(email)+"%")
	}
	if date != "" {
		conditions = append(conditions, `w.date = ?`)
		args = append(args, date)
	}
	if workoutID != "" {
		conditions = append(conditions, `w.id = ?`)
		args = append(args, workoutID)
	}
	if status == "deleted" {
		conditions = append(conditions, `w.deleted_at IS NOT NULL`)
	}
	if status == "active" {
		conditions = append(conditions, `w.deleted_at IS NULL`)
	}
	sqlStr := `SELECT w.id, w.user_id, w.date, w.note, w.source, w.created_at, w.updated_at, w.deleted_at,
		u.email AS user_email, u.name AS user_name
		FROM workouts w LEFT JOIN "user" u ON w.user_id = u.id`
	if len(conditions) > 0 {
		sqlStr += " WHERE " + strings.Join(conditions, " AND ")
	}
	sqlStr += ` ORDER BY w.date DESC, w.created_at DESC LIMIT ` + strconv.Itoa(adminMaxScan)
	var rows []adminWorkoutRow
	if err := DB.Raw(sqlStr, args...).Scan(&rows).Error; err != nil {
		return err
	}
	views := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		userEmail := "—"
		if row.UserEmail != nil && *row.UserEmail != "" {
			userEmail = *row.UserEmail
		}
		userName := "—"
		if row.UserName != nil && *row.UserName != "" {
			userName = *row.UserName
		}
		var note any
		if row.Note != nil {
			note = *row.Note
		}
		var deletedAt any
		if row.DeletedAt != nil {
			deletedAt = *row.DeletedAt
		}
		rawName := ""
		if row.UserName != nil {
			rawName = *row.UserName
		}
		rawEmail := ""
		if row.UserEmail != nil {
			rawEmail = *row.UserEmail
		}
		views = append(views, map[string]any{
			"id": row.ID, "date": row.Date, "note": note, "source": row.Source,
			"created_at": row.CreatedAt, "updated_at": row.UpdatedAt, "deleted_at": deletedAt,
			"user_email": userEmail, "user_name": userName, "initials": initials(rawName, rawEmail),
		})
	}
	paged := pageSlice(views, pageNumber(r.URL.Query().Get("page")))
	filters := map[string]string{"email": email, "date": date, "id": workoutID, "status": status}
	pageParams := map[string]string{"email": email, "date": date, "id": workoutID, "status": status, "lang": locale}
	renderAdminPage(w, r, admin, locale, "admin_workouts.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"workouts":    paged["items"],
		"filters":     filters,
		"page":        paged["page"],
		"pages":       paged["pages"],
		"total":       paged["total"],
		"page_params": pageParams,
	})
	return nil
}

type adminWorkoutDetailRow struct {
	adminWorkoutRow
}

func handleAdminWorkoutPanel(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	workoutID := chi.URLParam(r, "workout_id")
	var rows []adminWorkoutRow
	err = DB.Raw(`SELECT w.id, w.user_id, w.date, w.note, w.source, w.created_at, w.updated_at, w.deleted_at,
		u.email AS user_email, u.name AS user_name
		FROM workouts w LEFT JOIN "user" u ON w.user_id = u.id WHERE w.id = ? LIMIT 1`, workoutID).Scan(&rows).Error
	if err != nil {
		return err
	}
	if len(rows) == 0 {
		renderMessagePage(w, r, locale, t(locale, "admin.workout.heading"), t(locale, "admin.workouts.empty"), 404, true)
		return nil
	}
	row := rows[0]
	type entryRow struct {
		ID         string `gorm:"column:id"`
		ExerciseID string `gorm:"column:exercise_id"`
		NameEn     string `gorm:"column:name_en"`
		NameRu     string `gorm:"column:name_ru"`
		Position   int    `gorm:"column:position"`
	}
	var entries []entryRow
	err = DB.Raw(`SELECT we.id, we.exercise_id, e.name_en, e.name_ru, we.position
		FROM workout_exercises we JOIN exercises e ON we.exercise_id = e.id
		WHERE we.workout_id = ? ORDER BY we.position`, workoutID).Scan(&entries).Error
	if err != nil {
		return err
	}
	var allSets []SetEntry
	if err := DB.Where("workout_id = ?", workoutID).Order("exercise_id, position").Find(&allSets).Error; err != nil {
		return err
	}
	setsByExercise := map[string][]SetEntry{}
	for _, s := range allSets {
		setsByExercise[s.ExerciseID] = append(setsByExercise[s.ExerciseID], s)
	}
	exercises := make([]map[string]any, 0, len(entries))
	for _, e := range entries {
		sets := make([]map[string]any, 0, len(setsByExercise[e.ExerciseID]))
		for _, s := range setsByExercise[e.ExerciseID] {
			var deletedAt any
			if s.DeletedAt != nil {
				deletedAt = *s.DeletedAt
			}
			sets = append(sets, map[string]any{
				"id": s.ID, "position": s.Position, "weight": s.WeightKg,
				"reps": s.Reps, "deleted_at": deletedAt,
			})
		}
		exercises = append(exercises, map[string]any{
			"entry_id": e.ID, "exercise_id": e.ExerciseID, "name": e.NameEn,
			"name_ru": e.NameRu, "position": e.Position, "sets": sets,
		})
	}
	audit, err := auditRows(DB, `target_type = ? AND target_id = ?`, []any{"workout", workoutID}, 200)
	if err != nil {
		return err
	}
	userEmail := "—"
	if row.UserEmail != nil && *row.UserEmail != "" {
		userEmail = *row.UserEmail
	}
	userName := "—"
	if row.UserName != nil && *row.UserName != "" {
		userName = *row.UserName
	}
	var note any
	if row.Note != nil {
		note = *row.Note
	}
	var deletedAt any
	if row.DeletedAt != nil {
		deletedAt = *row.DeletedAt
	}
	workout := map[string]any{
		"id": row.ID, "date": row.Date, "note": note, "source": row.Source,
		"created_at": row.CreatedAt, "updated_at": row.UpdatedAt, "deleted_at": deletedAt,
		"user_email": userEmail, "user_name": userName,
	}
	renderAdminPage(w, r, admin, locale, "admin_workout.html", r.URL.Query().Get("notice"), 200, map[string]any{
		"workout": workout, "exercises": exercises, "audit": audit,
	})
	return nil
}

func changeWorkoutDeleted(w http.ResponseWriter, r *http.Request, locale, workoutID string, restore bool) error {
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	if _, ok, err := panelGuard(w, r, locale); err != nil || !ok {
		return err
	}
	var workout Workout
	err = DB.Where("id = ?", workoutID).Take(&workout).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		redirect302(w, r, "/admin/panel/workouts?notice=actionFailed&lang="+locale)
		return nil
	}
	if err != nil {
		return err
	}
	now := time.Now().UnixMilli()
	action := "workout.delete"
	notice := "workoutDeleted"
	var deletedAt any = now
	if restore {
		action = "workout.restore"
		notice = "workoutRestored"
		deletedAt = nil
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		if err := tx.Model(&Workout{}).Where("id = ?", workoutID).Updates(map[string]any{
			"deleted_at": deletedAt, "updated_at": now,
		}).Error; err != nil {
			return err
		}
		ip := clientIP(r)
		uid := admin.ID
		return recordAdminAudit(tx, &uid, action, "workout", &workoutID,
			map[string]any{"date": workout.Date, "userId": workout.UserID}, &ip)
	})
	if err != nil {
		return err
	}
	redirect302(w, r, fmt.Sprintf("/admin/panel/workouts/%s?notice=%s&lang=%s", workoutID, notice, locale))
	return nil
}

func handlePanelWorkoutDelete(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	return changeWorkoutDeleted(w, r, locale, chi.URLParam(r, "workout_id"), false)
}

func handlePanelWorkoutRestore(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	return changeWorkoutDeleted(w, r, locale, chi.URLParam(r, "workout_id"), true)
}

func handleAdminAuditPanel(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, admin, ok, err := adminPageUser(w, r, locale)
	if err != nil || !ok {
		return err
	}
	rows, err := auditRows(DB, "", nil, 200)
	if err != nil {
		return err
	}
	renderAdminPage(w, r, admin, locale, "admin_audit.html", "", 200, map[string]any{"rows": rows})
	return nil
}
