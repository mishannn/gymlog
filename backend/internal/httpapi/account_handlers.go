package httpapi

import (
	"net/http"
	"strconv"
	"strings"
	"unicode/utf8"

	"gymlog/internal/audit"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/domain"
	"gymlog/internal/httpx"
	"gymlog/internal/security"
	"gymlog/internal/services"
	"gymlog/internal/web"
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

func (s *Server) buildProfile(r *http.Request, user *sqlc.User) (map[string]any, error) {
	approval, err := s.Services.Accounts.ApprovalStatus(r.Context(), user.ID)
	if err != nil {
		return nil, err
	}
	state := domain.UserState(user.Role, user.Banned, user.BanReason, approval)
	return map[string]any{
		"id": user.ID, "email": user.Email, "name": user.Name, "role": user.Role,
		"banned": domain.BoolPtrValue(user.Banned), "created_at": user.CreatedAt, "state": state,
	}, nil
}

func (s *Server) accountContext(r *http.Request, locale string, profile map[string]any, activeAdmins int64, extra map[string]any) map[string]any {
	state := asString(profile["state"])
	role, _ := profile["role"].(*string)
	lastAdmin := domain.IsAdminRole(role) && !profile["banned"].(bool) && activeAdmins <= 1
	settings := s.Settings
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
		"nav":            web.ConsoleNav(locale, r.URL.Path, domain.IsAdminRole(role), settings.AppHome()),
		"nav_label":      web.T(locale, "account.title"),
		"footer":         "Gymlog · " + web.T(locale, "account.title"),
		"profile":        profile,
		"last_admin":     lastAdmin,
		"status_label":   web.T(locale, sk),
		"status_tone":    statusTone(state),
		"approval_label": web.T(locale, ak),
		"approval_tone":  statusTone(state),
	}
	for k, v := range extra {
		ctx[k] = v
	}
	return ctx
}

func userEmail(profile map[string]any) string { return asString(profile["email"]) }

func (s *Server) renderAccountPage(w http.ResponseWriter, r *http.Request, user *sqlc.User, locale, errMsg, pageNotice string, status int) error {
	profile, err := s.buildProfile(r, user)
	if err != nil {
		return err
	}
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(r.Context())
	if err != nil {
		return err
	}
	ctx := s.accountContext(r, locale, profile, activeAdmins, map[string]any{
		"error": errMsg, "page_notice": pageNotice,
	})
	s.Renderer.RenderPage(w, r, "account.html", ctx, status, locale, true, true)
	return nil
}

func (s *Server) handleAccountPage(w http.ResponseWriter, r *http.Request) error {
	locale := s.requestLocale(r, "")
	_, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	if user == nil {
		httpx.Redirect302(w, "/sign-in?next=%2Faccount&lang="+locale)
		return nil
	}
	notice := r.URL.Query().Get("notice")
	pageNotice := ""
	if notice == "passwordChanged" {
		pageNotice = web.T(locale, "account.passwordChanged")
	}
	return s.renderAccountPage(w, r, user, locale, "", pageNotice, 200)
}

func int64String(v int64) string { return strconv.FormatInt(v, 10) }

func (s *Server) handleAccountPassword(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	form := httpx.ParseForm(r)
	locale := s.requestLocale(r, form.Get("lang"))
	settings := s.Settings
	sess, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		httpx.Redirect302(w, "/sign-in?next=%2Faccount&lang="+locale)
		return nil
	}
	if !security.SameOrigin(r, settings) {
		s.guardFailure(w, r, locale, web.T(locale, "security.forbiddenMessage"), 403)
		return nil
	}
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.guardFailure(w, r, locale, web.T(locale, "consent.csrfFailed"), 400)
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
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "account.passwordError"), "", 400)
	}
	if utf8.RuneCountInString(newPassword) < 8 {
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "register.passwordTooShort"), "", 400)
	}
	if utf8.RuneCountInString(newPassword) > 200 {
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "register.passwordTooLong"), "", 400)
	}
	if newPassword != confirmation {
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "register.passwordMismatch"), "", 400)
	}
	keys := s.actionRateKeys(r, user.ID, "password")
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		w.Header().Set("Retry-After", int64String(limited.RetryAfter))
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "security.rateLimited", map[string]any{"seconds": limited.RetryAfter}), "", 429)
	}
	account, err := s.Services.Accounts.GetAuthAccount(ctx, user.ID)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, _ := security.VerifyPassword(current, stored)
	if !valid {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		blocked, err := s.Services.RateLimit.Check(ctx, keys, 0)
		if err != nil {
			return err
		}
		if blocked.Blocked {
			w.Header().Set("Retry-After", int64String(blocked.RetryAfter))
			return s.renderAccountPage(w, r, user, locale, web.T(locale, "security.rateLimited", map[string]any{"seconds": blocked.RetryAfter}), "", 429)
		}
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "account.passwordError"), "", 400)
	}
	var token string
	ip, ua := security.ClientIP(r), r.Header.Get("User-Agent")
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		if err := tx.Accounts.UpdatePasswordHash(ctx, account.ID, newPassword); err != nil {
			return err
		}
		if err := tx.Store.DeleteUserSessionsExcept(ctx, sqlcDeleteUserSessionsExcept(user.ID, sess.ID)); err != nil {
			return err
		}
		uid := user.ID
		if err := tx.Store.DeleteOAuthAccessTokensForUser(ctx, &uid); err != nil {
			return err
		}
		if err := tx.Store.DeleteOAuthRefreshTokensForUser(ctx, user.ID); err != nil {
			return err
		}
		if err := tx.Store.DeleteOAuthConsentsForUser(ctx, &uid); err != nil {
			return err
		}
		if err := tx.Store.DeleteSessionByID(ctx, sess.ID); err != nil {
			return err
		}
		var e error
		token, e = tx.Accounts.CreateSession(ctx, user, ip, ua)
		if e != nil {
			return e
		}
		if err := audit.RecordAdminAudit(ctx, tx.Store, &uid, "account.password_change", "user", &uid, nil, &ip); err != nil {
			return err
		}
		return tx.RateLimit.Reset(ctx, keys)
	})
	if err != nil {
		return err
	}
	security.SetSessionCookie(w, token, settings, nil)
	httpx.Redirect302(w, "/account?lang="+locale+"&notice=passwordChanged")
	return nil
}

func (s *Server) handleAccountDelete(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	form := httpx.ParseForm(r)
	locale := s.requestLocale(r, form.Get("lang"))
	settings := s.Settings
	sess, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		httpx.Redirect302(w, "/sign-in?next=%2Faccount&lang="+locale)
		return nil
	}
	if !security.SameOrigin(r, settings) {
		s.guardFailure(w, r, locale, web.T(locale, "security.forbiddenMessage"), 403)
		return nil
	}
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.guardFailure(w, r, locale, web.T(locale, "consent.csrfFailed"), 400)
		return nil
	}
	keys := s.actionRateKeys(r, user.ID, "account-delete")
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		w.Header().Set("Retry-After", int64String(limited.RetryAfter))
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "security.rateLimited", map[string]any{"seconds": limited.RetryAfter}), "", 429)
	}
	password := form.Get("current_password")
	if password == "" {
		password = form.Get("password")
	}
	email := strings.ToLower(strings.TrimSpace(form.Get("confirm_email")))
	if email == "" {
		email = strings.ToLower(strings.TrimSpace(form.Get("email")))
	}
	account, err := s.Services.Accounts.GetAuthAccount(ctx, user.ID)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, _ := security.VerifyPassword(password, stored)
	emailValid := email != "" && security.ConstantTimeEqual(strings.ToLower(strings.TrimSpace(user.Email)), email)
	if !valid || !emailValid {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		blocked, err := s.Services.RateLimit.Check(ctx, keys, 0)
		if err != nil {
			return err
		}
		if blocked.Blocked {
			w.Header().Set("Retry-After", int64String(blocked.RetryAfter))
			return s.renderAccountPage(w, r, user, locale, web.T(locale, "security.rateLimited", map[string]any{"seconds": blocked.RetryAfter}), "", 429)
		}
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "account.delete.error"), "", 400)
	}
	activeAdmins, err := s.Services.Accounts.CountActiveAdmins(ctx)
	if err != nil {
		return err
	}
	lastAdmin := domain.IsAdminRole(user.Role) && !domain.BoolPtrValue(user.Banned) && activeAdmins <= 1
	if lastAdmin && form.Get("confirm_last_admin") == "" {
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "account.delete.lastAdminRequired"), "", 400)
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		ip := security.ClientIP(r)
		if err := tx.Accounts.DeleteUserData(ctx, user.ID, user.ID, "account.delete", &ip); err != nil {
			return err
		}
		return tx.RateLimit.Reset(ctx, keys)
	})
	if err != nil {
		return s.renderAccountPage(w, r, user, locale, web.T(locale, "account.delete.error"), "", 500)
	}
	security.ClearSessionCookie(w, settings)
	httpx.Redirect302(w, "/sign-in?deleted=1&lang="+locale)
	return nil
}
