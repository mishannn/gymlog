package httpapi

import (
	"errors"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"unicode/utf8"

	"gymlog/internal/accounts"
	"gymlog/internal/apperr"
	"gymlog/internal/audit"
	"gymlog/internal/httpx"
	"gymlog/internal/ratelimit"
	"gymlog/internal/security"
	"gymlog/internal/services"
	"gymlog/internal/web"
)

func oauthQueryFromSignInQuery(rawQuery string) string {
	pairs := security.ParseQueryPairs(rawQuery)
	hasClient := false
	var filtered []security.KVPair
	allowed := map[string]bool{
		"client_id": true, "redirect_uri": true, "response_type": true,
		"scope": true, "state": true, "code_challenge": true,
		"code_challenge_method": true, "resource": true, "prompt": true, "lang": true,
	}
	for _, p := range pairs {
		if p.K == "client_id" {
			hasClient = true
		}
		if allowed[p.K] {
			filtered = append(filtered, p)
		}
	}
	if !hasClient {
		return ""
	}
	return security.EncodePairs(filtered)
}

func (s *Server) handleSignInPage(w http.ResponseWriter, r *http.Request) error {
	locale := s.requestLocale(r, "")
	oauthQuery := r.URL.Query().Get("oauth_query")
	if oauthQuery == "" {
		oauthQuery = oauthQueryFromSignInQuery(r.URL.RawQuery)
	}
	oauthQuery = truncateRunesString(oauthQuery, 10000)
	nextRaw := r.URL.Query().Get("next")
	nextPath := security.SafeNext(&nextRaw, "")
	if oauthQuery == "" && nextPath == "" {
		_, user, err := s.optionalUser(r)
		if err != nil {
			return err
		}
		if user != nil {
			ok, err := s.Services.Accounts.UserMaySignIn(r.Context(), user)
			if err != nil {
				return err
			}
			if ok {
				httpx.Redirect302(w, "/account")
				return nil
			}
		}
	}
	registerHref, signInHref := s.linksFor(locale, oauthQuery, nextPath)
	s.Renderer.RenderPage(w, r, "sign_in.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"deleted":       r.URL.Query().Get("deleted") == "1",
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, 200, locale, false, false)
	return nil
}

func (s *Server) renderSignInError(w http.ResponseWriter, r *http.Request, locale, oauthQuery, nextPath, message string, status int) {
	registerHref, signInHref := s.linksFor(locale, oauthQuery, nextPath)
	s.Renderer.RenderPage(w, r, "sign_in.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"error":         message,
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, status, locale, false, false)
}

func (s *Server) handleSignInSubmit(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	form := httpx.ParseForm(r)
	locale := s.requestLocale(r, form.Get("lang"))
	settings := s.Settings
	if !security.SameOrigin(r, settings) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	oauthQuery := truncateRunesString(form.Get("oauth_query"), 10000)
	nextRaw := form.Get("next")
	nextPath := security.SafeNext(&nextRaw, "")
	registerHref, signInHref := s.linksFor(locale, oauthQuery, nextPath)
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.Renderer.RenderPage(w, r, "sign_in.html", map[string]any{
			"oauth_query":   oauthQuery,
			"next_path":     nextPath,
			"error":         web.T(locale, "signIn.formExpired"),
			"register_href": registerHref,
			"sign_in_href":  signInHref,
		}, 400, locale, false, false)
		return nil
	}
	email := accounts.NormalizeEmail(form.Get("email"))
	password := form.Get("password")
	keys := []string{ratelimit.IPKey("login", security.ClientIP(r))}
	if email != "" {
		keys = append(keys, ratelimit.EmailKey("login", security.HashIdentifier(settings.BetterAuthSecret, email)))
	}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.ratePage(w, r, locale, "signIn", limited.RetryAfter, oauthQuery, nextPath)
		return nil
	}
	user, account, _, err := s.Services.Accounts.GetLoginRecord(ctx, email)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, needsRehash := security.VerifyPassword(password, stored)
	okSignIn := false
	if user != nil && valid {
		okSignIn, err = s.Services.Accounts.UserMaySignIn(ctx, user)
		if err != nil {
			return err
		}
	}
	if user == nil || !valid || !okSignIn {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		blocked, err := s.Services.RateLimit.Check(ctx, keys, 0)
		if err != nil {
			return err
		}
		if blocked.Blocked {
			s.ratePage(w, r, locale, "signIn", blocked.RetryAfter, oauthQuery, nextPath)
			return nil
		}
		s.renderSignInError(w, r, locale, oauthQuery, nextPath, web.T(locale, "signIn.invalidCredentials"), 401)
		return nil
	}
	if needsRehash {
		if err := s.Services.Accounts.UpdatePasswordHash(ctx, account.ID, password); err != nil {
			return err
		}
	}
	token, err := s.Services.Accounts.CreateSession(ctx, user, security.ClientIP(r), r.Header.Get("User-Agent"))
	if err != nil {
		return err
	}
	if err := s.Services.RateLimit.Reset(ctx, keys); err != nil {
		return err
	}
	var location string
	if oauthQuery != "" {
		location = settings.BaseURL() + "/api/auth/oauth2/authorize?" + oauthQuery
	} else if nextPath != "" {
		location = nextPath
	} else {
		location = "/account"
	}
	security.SetSessionCookie(w, token, settings, nil)
	httpx.Redirect302(w, location)
	return nil
}

func (s *Server) handleRegisterPage(w http.ResponseWriter, r *http.Request) error {
	locale := s.requestLocale(r, "")
	oauthQuery := truncateRunesString(r.URL.Query().Get("oauth_query"), 10000)
	nextRaw := r.URL.Query().Get("next")
	nextPath := security.SafeNext(&nextRaw, "")
	registerHref, signInHref := s.linksFor(locale, oauthQuery, nextPath)
	s.Renderer.RenderPage(w, r, "register.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"form_email":    "",
		"form_name":     "",
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, 200, locale, false, false)
	return nil
}

func (s *Server) renderRegisterError(w http.ResponseWriter, r *http.Request, locale, oauthQuery, nextPath, email, name, message string, status int) {
	registerHref, signInHref := s.linksFor(locale, oauthQuery, nextPath)
	s.Renderer.RenderPage(w, r, "register.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"form_email":    email,
		"form_name":     name,
		"error":         message,
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, status, locale, false, false)
}

var emailPattern = regexp.MustCompile(`^[A-Za-z0-9.!#$%&'*+/=?^_` + "`" + `{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$`)

func validEmail(email string) bool {
	if email == "" || len(email) > 254 || strings.ContainsAny(email, " \t\r\n") {
		return false
	}
	if strings.Contains(email, "..") {
		return false
	}
	return emailPattern.MatchString(email)
}

func (s *Server) handleRegisterSubmit(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	form := httpx.ParseForm(r)
	locale := s.requestLocale(r, form.Get("lang"))
	settings := s.Settings
	if !security.SameOrigin(r, settings) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	oauthQuery := truncateRunesString(form.Get("oauth_query"), 10000)
	nextRaw := form.Get("next")
	nextPath := security.SafeNext(&nextRaw, "")
	_, signInHref := s.linksFor(locale, oauthQuery, nextPath)
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.renderRegisterError(w, r, locale, oauthQuery, nextPath, "", "", web.T(locale, "register.formExpired"), 400)
		return nil
	}
	keys := []string{ratelimit.IPKey("register", security.ClientIP(r))}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.ratePage(w, r, locale, "register", limited.RetryAfter, oauthQuery, nextPath)
		return nil
	}
	if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
		return err
	}
	name := strings.TrimSpace(form.Get("name"))
	email := accounts.NormalizeEmail(form.Get("email"))
	password := form.Get("password")
	confirmation := form.Get("password_confirm")
	website := form.Get("website")
	errorMsg := ""
	if website != "" {
		errorMsg = ""
	} else if name == "" || utf8.RuneCountInString(name) > 100 {
		errorMsg = web.T(locale, "register.nameRequired")
	} else if !validEmail(email) {
		errorMsg = web.T(locale, "register.invalidEmail")
	}
	if errorMsg == "" && website == "" {
		if utf8.RuneCountInString(password) < 8 {
			errorMsg = web.T(locale, "register.passwordTooShort")
		} else if utf8.RuneCountInString(password) > 200 {
			errorMsg = web.T(locale, "register.passwordTooLong")
		} else if password != confirmation {
			errorMsg = web.T(locale, "register.passwordMismatch")
		}
	}
	if errorMsg != "" {
		s.renderRegisterError(w, r, locale, oauthQuery, nextPath, email, name, errorMsg, 400)
		return nil
	}
	successCtx := map[string]any{
		"oauth_query":  oauthQuery,
		"next_path":    nextPath,
		"sign_in_href": signInHref,
	}
	if website != "" {
		s.Renderer.RenderPage(w, r, "register_success.html", successCtx, 200, locale, false, false)
		return nil
	}
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		user, err := tx.Accounts.CreateUser(ctx, email, password, name, "user", false, nil)
		if errors.Is(err, accounts.ErrUserExists) {
			return nil
		}
		if err != nil {
			return err
		}
		ip := security.ClientIP(r)
		_ = audit.RecordAdminAudit(ctx, tx.Store, nil, "registration.pending", "user", &user.ID, map[string]any{"email": email}, &ip)
		return nil
	})
	if err != nil {
		if errors.Is(err, accounts.ErrUserExists) {
			s.Renderer.RenderPage(w, r, "register_success.html", successCtx, 200, locale, false, false)
			return nil
		}
		s.renderRegisterError(w, r, locale, oauthQuery, nextPath, email, name, web.T(locale, "register.unavailable"), 500)
		return nil
	}
	s.Renderer.RenderPage(w, r, "register_success.html", successCtx, 200, locale, false, false)
	return nil
}

func (s *Server) handleSignOutSubmit(w http.ResponseWriter, r *http.Request) error {
	form := httpx.ParseForm(r)
	locale := s.requestLocale(r, form.Get("lang"))
	settings := s.Settings
	if !security.SameOrigin(r, settings) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "consent.csrfFailed"), 400, false)
		return nil
	}
	var rawToken string
	if c, err := r.Cookie(security.SessionCookie); err == nil {
		rawToken = c.Value
	}
	if err := s.Services.Accounts.DeleteSession(r.Context(), rawToken); err != nil {
		return err
	}
	security.ClearSessionCookie(w, settings)
	httpx.Redirect302(w, "/sign-in?lang="+locale)
	return nil
}

func (s *Server) handleConsentPage(w http.ResponseWriter, r *http.Request) error {
	override := r.URL.Query().Get("lang_override")
	if override != "en" && override != "ru" {
		override = ""
	}
	locale := s.requestLocale(r, override)
	var pairs []security.KVPair
	for _, p := range security.ParseQueryPairs(r.URL.RawQuery) {
		if p.K != "lang_override" {
			pairs = append(pairs, p)
		}
	}
	query := security.EncodePairs(pairs)
	settings := s.Settings
	if !security.VerifySignedOAuthQuery(query, settings.BetterAuthSecret) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "consent.invalidLinkTitle"), web.T(locale, "consent.invalidLinkMessage"), 400, false)
		return nil
	}
	_, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	var withoutSig []security.KVPair
	for _, p := range pairs {
		if p.K != "sig" {
			withoutSig = append(withoutSig, p)
		}
	}
	if user == nil {
		httpx.Redirect302(w, "/sign-in?"+security.EncodePairs(withoutSig))
		return nil
	}
	ok, err := s.Services.Accounts.UserMaySignIn(r.Context(), user)
	if err != nil {
		return err
	}
	if !ok {
		httpx.Redirect302(w, "/sign-in?"+security.EncodePairs(withoutSig))
		return nil
	}
	params := map[string]string{}
	for _, p := range pairs {
		params[p.K] = p.V
	}
	clientID := params["client_id"]
	client, err := s.Services.OAuth.GetClient(r.Context(), clientID)
	if err != nil {
		return err
	}
	var scopes []string
	for _, sc := range strings.Split(params["scope"], " ") {
		if sc != "" {
			scopes = append(scopes, sc)
		}
	}
	localeHrefs := map[string]string{}
	for _, target := range []string{"en", "ru"} {
		var switched []security.KVPair
		for _, p := range pairs {
			if p.K != "lang_override" {
				switched = append(switched, p)
			}
		}
		switched = append(switched, security.KVPair{K: "lang_override", V: target})
		localeHrefs[target] = "/consent?" + security.EncodePairs(switched)
	}
	clientName := clientID
	if client != nil && client.Name != nil && *client.Name != "" {
		clientName = *client.Name
	}
	redirectHost := ""
	if redirectURI := params["redirect_uri"]; redirectURI != "" {
		if u, err := url.Parse(redirectURI); err == nil && u.Host != "" {
			redirectHost = u.Host
		}
	}
	s.Renderer.RenderPage(w, r, "consent.html", map[string]any{
		"client_name":   clientName,
		"client_id":     clientID,
		"redirect_host": redirectHost,
		"email":         user.Email,
		"scopes":        scopes,
		"oauth_query":   query,
		"locale_hrefs":  localeHrefs,
	}, 200, locale, false, false)
	return nil
}

func (s *Server) handleConsentSubmit(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	form := httpx.ParseForm(r)
	locale := s.requestLocale(r, form.Get("lang"))
	settings := s.Settings
	if !security.SameOrigin(r, settings) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), web.T(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	if !security.CSRFValid(r, form.Get("csrf")) {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "consent.expiredTitle"), web.T(locale, "consent.csrfFailed"), 400, false)
		return nil
	}
	_, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	if user == nil {
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "consent.expiredTitle"), web.T(locale, "consent.csrfFailed"), 400, false)
		return nil
	}
	var result map[string]any
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		result, e = consentDecision(ctx, tx, form.Get("oauth_query"), form.Get("decision") == "allow", user.ID)
		return e
	})
	if err != nil {
		message := web.T(locale, "consent.failedMessage")
		if te, ok := apperr.ToolErr(err); ok && te.Message != "" {
			message = te.Message
		}
		s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "consent.failedTitle"), message, 400, false)
		return nil
	}
	loc := asString(result["url"])
	if loc == "" {
		loc = "/"
	}
	httpx.Redirect302(w, loc)
	return nil
}
