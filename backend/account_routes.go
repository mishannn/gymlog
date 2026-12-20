package main

import (
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"gorm.io/gorm"
)

var approvalKeys = map[string]string{
	"pending": "account.approval.pending", "approved": "account.approval.approved",
	"rejected": "account.approval.rejected", "banned": "account.approval.banned",
	"admin": "account.approval.approved",
}

var statusKeys = map[string]string{
	"pending": "admin.users.status.pending", "approved": "admin.users.status.approved",
	"rejected": "admin.users.status.rejected", "banned": "admin.users.status.banned",
	"admin": "admin.users.status.admin",
}

func statusTone(state string) string {
	if state == "admin" {
		return "approved"
	}
	return state
}

func buildProfile(db *gorm.DB, user *User) (map[string]any, error) {
	approval, err := approvalStatus(db, user.ID)
	if err != nil {
		return nil, err
	}
	state := userState(user.Role, user.Banned, user.BanReason, approval)
	return map[string]any{
		"id": user.ID, "email": user.Email, "name": user.Name, "role": user.Role,
		"banned": boolPtrValue(user.Banned), "created_at": user.CreatedAt, "state": state,
	}, nil
}

func accountContext(r *http.Request, locale string, profile map[string]any, activeAdmins int64, extra map[string]any) map[string]any {
	state := asString(profile["state"])
	role, _ := profile["role"].(*string)
	lastAdmin := isAdminRole(role) && !profile["banned"].(bool) && activeAdmins <= 1
	settings := getSettings()
	sk := statusKeys[state]
	if sk == "" {
		sk = "admin.users.status.approved"
	}
	ak := approvalKeys[state]
	if ak == "" {
		ak = "account.approval.approved"
	}
	ctx := map[string]any{
		"email":          userEmail(profile),
		"nav":            consoleNav(locale, r.URL.Path, isAdminRole(role), settings.AppHome()),
		"nav_label":      t(locale, "account.title"),
		"footer":         "Gymlog · " + t(locale, "account.title"),
		"profile":        profile,
		"last_admin":     lastAdmin,
		"status_label":   t(locale, sk),
		"status_tone":    statusTone(state),
		"approval_label": t(locale, ak),
		"approval_tone":  statusTone(state),
	}
	for k, v := range extra {
		ctx[k] = v
	}
	return ctx
}

func userEmail(profile map[string]any) string {
	return asString(profile["email"])
}

func renderAccountPage(w http.ResponseWriter, r *http.Request, user *User, locale, errMsg, pageNotice string, status int) error {
	profile, err := buildProfile(DB, user)
	if err != nil {
		return err
	}
	activeAdmins := countActiveAdmins(DB)
	ctx := accountContext(r, locale, profile, activeAdmins, map[string]any{
		"error": errMsg, "page_notice": pageNotice,
	})
	renderPage(w, r, "account.html", ctx, status, locale, true, true)
	return nil
}

func guardFailure(w http.ResponseWriter, r *http.Request, locale, message string, status int) {
	renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), message, status, true)
}

func actionRateKeys(r *http.Request, userID, scope string) []string {
	settings := getSettings()
	return []string{
		ipRateLimitKey(scope, clientIP(r)),
		userRateLimitKey(scope, hashIdentifier(settings.BetterAuthSecret, userID)),
	}
}

func handleAccountPage(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	_, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if user == nil {
		redirect302(w, r, "/sign-in?next=%2Faccount&lang="+locale)
		return nil
	}
	notice := r.URL.Query().Get("notice")
	pageNotice := ""
	if notice == "passwordChanged" {
		pageNotice = t(locale, "account.passwordChanged")
	}
	return renderAccountPage(w, r, user, locale, "", pageNotice, 200)
}

func handleAccountPassword(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	locale := requestLocale(r, form.Get("lang"))
	settings := getSettings()
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		redirect302(w, r, "/sign-in?next=%2Faccount&lang="+locale)
		return nil
	}
	if !sameOrigin(r, settings) {
		guardFailure(w, r, locale, t(locale, "security.forbiddenMessage"), 403)
		return nil
	}
	if !csrfValid(r, form.Get("csrf")) {
		guardFailure(w, r, locale, t(locale, "consent.csrfFailed"), 400)
		return nil
	}
	current := form.Get("current_password")
	if current == "" {
		current = form.Get("password")
	}
	newPassword := form.Get("new_password")
	confirmation := form.Get("new_password_confirm")
	if confirmation == "" {
		confirmation = form.Get("confirm_password")
	}
	if current == "" || newPassword == "" {
		return renderAccountPage(w, r, user, locale, t(locale, "account.passwordError"), "", 400)
	}
	if utf8.RuneCountInString(newPassword) < 8 {
		return renderAccountPage(w, r, user, locale, t(locale, "register.passwordTooShort"), "", 400)
	}
	if utf8.RuneCountInString(newPassword) > 200 {
		return renderAccountPage(w, r, user, locale, t(locale, "register.passwordTooLong"), "", 400)
	}
	if newPassword != confirmation {
		return renderAccountPage(w, r, user, locale, t(locale, "register.passwordMismatch"), "", 400)
	}
	keys := actionRateKeys(r, user.ID, "password")
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		w.Header().Set("Retry-After", int64String(limited.RetryAfter))
		return renderAccountPage(w, r, user, locale, t(locale, "security.rateLimited", map[string]any{"seconds": limited.RetryAfter}), "", 429)
	}
	account, err := getAuthAccount(DB, user.ID)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, _ := verifyPassword(current, stored)
	if !valid {
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		blocked, err := checkRateLimit(DB, keys, 0)
		if err != nil {
			return err
		}
		if blocked.Blocked {
			w.Header().Set("Retry-After", int64String(blocked.RetryAfter))
			return renderAccountPage(w, r, user, locale, t(locale, "security.rateLimited", map[string]any{"seconds": blocked.RetryAfter}), "", 429)
		}
		return renderAccountPage(w, r, user, locale, t(locale, "account.passwordError"), "", 400)
	}
	var token string
	err = DB.Transaction(func(tx *gorm.DB) error {
		now := time.Now().UTC()
		if err := tx.Model(&AuthAccount{}).Where("id = ?", account.ID).Updates(map[string]any{
			"password": hashPassword(newPassword), "updatedAt": now,
		}).Error; err != nil {
			return err
		}
		if err := tx.Where("\"userId\" = ? AND id <> ?", user.ID, sess.ID).Delete(&AuthSession{}).Error; err != nil {
			return err
		}
		if err := tx.Where("\"userId\" = ?", user.ID).Delete(&OauthAccessToken{}).Error; err != nil {
			return err
		}
		if err := tx.Where("\"userId\" = ?", user.ID).Delete(&OauthRefreshToken{}).Error; err != nil {
			return err
		}
		if err := tx.Where("\"userId\" = ?", user.ID).Delete(&OauthConsent{}).Error; err != nil {
			return err
		}
		if err := tx.Where("id = ?", sess.ID).Delete(&AuthSession{}).Error; err != nil {
			return err
		}
		var e error
		token, e = createSession(tx, user, r, settings)
		if e != nil {
			return e
		}
		ip := clientIP(r)
		uid := user.ID
		if err := recordAdminAudit(tx, &uid, "account.password_change", "user", &uid, nil, &ip); err != nil {
			return err
		}
		return resetRateLimit(tx, keys)
	})
	if err != nil {
		return err
	}
	setSessionCookie(w, token, settings, nil)
	redirect302(w, r, "/account?lang="+locale+"&notice=passwordChanged")
	return nil
}

func int64String(v int64) string {
	return asString(v)
}

func handleAccountDelete(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	locale := requestLocale(r, form.Get("lang"))
	settings := getSettings()
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		redirect302(w, r, "/sign-in?next=%2Faccount&lang="+locale)
		return nil
	}
	if !sameOrigin(r, settings) {
		guardFailure(w, r, locale, t(locale, "security.forbiddenMessage"), 403)
		return nil
	}
	if !csrfValid(r, form.Get("csrf")) {
		guardFailure(w, r, locale, t(locale, "consent.csrfFailed"), 400)
		return nil
	}
	keys := actionRateKeys(r, user.ID, "account-delete")
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		w.Header().Set("Retry-After", int64String(limited.RetryAfter))
		return renderAccountPage(w, r, user, locale, t(locale, "security.rateLimited", map[string]any{"seconds": limited.RetryAfter}), "", 429)
	}
	password := form.Get("current_password")
	if password == "" {
		password = form.Get("password")
	}
	email := strings.ToLower(strings.TrimSpace(form.Get("confirm_email")))
	if email == "" {
		email = strings.ToLower(strings.TrimSpace(form.Get("email")))
	}
	account, err := getAuthAccount(DB, user.ID)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, _ := verifyPassword(password, stored)
	emailValid := email != "" && constantTimeEqual(strings.ToLower(strings.TrimSpace(user.Email)), email)
	if !valid || !emailValid {
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		blocked, err := checkRateLimit(DB, keys, 0)
		if err != nil {
			return err
		}
		if blocked.Blocked {
			w.Header().Set("Retry-After", int64String(blocked.RetryAfter))
			return renderAccountPage(w, r, user, locale, t(locale, "security.rateLimited", map[string]any{"seconds": blocked.RetryAfter}), "", 429)
		}
		return renderAccountPage(w, r, user, locale, t(locale, "account.delete.error"), "", 400)
	}
	activeAdmins := countActiveAdmins(DB)
	lastAdmin := isAdminRole(user.Role) && !boolPtrValue(user.Banned) && activeAdmins <= 1
	if lastAdmin && form.Get("confirm_last_admin") == "" {
		return renderAccountPage(w, r, user, locale, t(locale, "account.delete.lastAdminRequired"), "", 400)
	}
	err = DB.Transaction(func(tx *gorm.DB) error {
		ip := clientIP(r)
		if err := deleteUserData(tx, user.ID, user.ID, "account.delete", &ip); err != nil {
			return err
		}
		return resetRateLimit(tx, keys)
	})
	if err != nil {
		return renderAccountPage(w, r, user, locale, t(locale, "account.delete.error"), "", 500)
	}
	clearSessionCookie(w, settings)
	redirect302(w, r, "/sign-in?deleted=1&lang="+locale)
	return nil
}
