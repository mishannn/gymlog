package main

import (
	"net/http"

	"strings"
	"time"
	"unicode/utf8"

	"gorm.io/gorm"
)

func truncateRunesString(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	r := []rune(s)
	return string(r[:n])
}

func handleHealth(w http.ResponseWriter, r *http.Request) error {
	writeJSON(w, 200, map[string]any{"ok": true, "service": "gymlog-api"})
	return nil
}

func handleHome(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	renderPage(w, r, "home.html", map[string]any{}, 200, locale, false, false)
	return nil
}

func oauthQueryFromSignInQuery(rawQuery string) string {
	pairs := parseQueryPairs(rawQuery)
	hasClient := false
	var filtered []kvPair
	allowed := map[string]bool{
		"client_id": true, "redirect_uri": true, "response_type": true,
		"scope": true, "state": true, "code_challenge": true,
		"code_challenge_method": true, "resource": true, "prompt": true, "lang": true,
	}
	for _, p := range pairs {
		if p.k == "client_id" {
			hasClient = true
		}
		if allowed[p.k] {
			filtered = append(filtered, p)
		}
	}
	if !hasClient {
		return ""
	}
	return encodePairs(filtered)
}

func handleSignInPage(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	oauthQuery := r.URL.Query().Get("oauth_query")
	if oauthQuery == "" {
		oauthQuery = oauthQueryFromSignInQuery(r.URL.RawQuery)
	}
	oauthQuery = truncateRunesString(oauthQuery, 10000)
	nextRaw := r.URL.Query().Get("next")
	nextPath := safeNext(&nextRaw, "")
	if oauthQuery == "" && nextPath == "" {
		_, user, err := optionalUser(DB, r)
		if err != nil {
			return err
		}
		if user != nil {
			ok, err := userMaySignIn(DB, user)
			if err != nil {
				return err
			}
			if ok {
				redirect302(w, r, "/account")
				return nil
			}
		}
	}
	registerHref, signInHref := linksFor(locale, oauthQuery, nextPath)
	renderPage(w, r, "sign_in.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"deleted":       r.URL.Query().Get("deleted") == "1",
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, 200, locale, false, false)
	return nil
}

func renderSignInError(w http.ResponseWriter, r *http.Request, locale, oauthQuery, nextPath, message string, status int) {
	registerHref, signInHref := linksFor(locale, oauthQuery, nextPath)
	renderPage(w, r, "sign_in.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"error":         message,
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, status, locale, false, false)
}

func handleSignInSubmit(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	locale := requestLocale(r, form.Get("lang"))
	settings := getSettings()
	if !sameOrigin(r, settings) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	oauthQuery := truncateRunesString(form.Get("oauth_query"), 10000)
	nextRaw := form.Get("next")
	nextPath := safeNext(&nextRaw, "")
	registerHref, signInHref := linksFor(locale, oauthQuery, nextPath)
	if !csrfValid(r, form.Get("csrf")) {
		renderPage(w, r, "sign_in.html", map[string]any{
			"oauth_query":   oauthQuery,
			"next_path":     nextPath,
			"error":         t(locale, "signIn.formExpired"),
			"register_href": registerHref,
			"sign_in_href":  signInHref,
		}, 400, locale, false, false)
		return nil
	}
	email := strings.ToLower(strings.TrimSpace(form.Get("email")))
	password := form.Get("password")
	keys := []string{ipRateLimitKey("login", clientIP(r))}
	if email != "" {
		keys = append(keys, emailRateLimitKey("login", hashIdentifier(settings.BetterAuthSecret, email)))
	}
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		ratePage(w, r, locale, "signIn", limited.RetryAfter, oauthQuery, nextPath)
		return nil
	}
	user, account, _, err := getLoginRecord(DB, email)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, needsRehash := verifyPassword(password, stored)
	okSignIn := false
	if user != nil && valid {
		okSignIn, err = userMaySignIn(DB, user)
		if err != nil {
			return err
		}
	}
	if user == nil || !valid || !okSignIn {
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		blocked, err := checkRateLimit(DB, keys, 0)
		if err != nil {
			return err
		}
		if blocked.Blocked {
			ratePage(w, r, locale, "signIn", blocked.RetryAfter, oauthQuery, nextPath)
			return nil
		}
		renderSignInError(w, r, locale, oauthQuery, nextPath, t(locale, "signIn.invalidCredentials"), 401)
		return nil
	}
	if needsRehash {
		if err := DB.Model(&AuthAccount{}).Where("id = ?", account.ID).Updates(map[string]any{
			"password": hashPassword(password), "updatedAt": time.Now().UTC(),
		}).Error; err != nil {
			return err
		}
	}
	token, err := createSession(DB, user, r, settings)
	if err != nil {
		return err
	}
	if err := resetRateLimit(DB, keys); err != nil {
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
	setSessionCookie(w, token, settings, nil)
	redirect302(w, r, location)
	return nil
}

func handleRegisterPage(w http.ResponseWriter, r *http.Request) error {
	locale := requestLocale(r, "")
	oauthQuery := truncateRunesString(r.URL.Query().Get("oauth_query"), 10000)
	nextRaw := r.URL.Query().Get("next")
	nextPath := safeNext(&nextRaw, "")
	registerHref, signInHref := linksFor(locale, oauthQuery, nextPath)
	renderPage(w, r, "register.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"form_email":    "",
		"form_name":     "",
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, 200, locale, false, false)
	return nil
}

func renderRegisterError(w http.ResponseWriter, r *http.Request, locale, oauthQuery, nextPath, email, name, message string, status int) {
	registerHref, signInHref := linksFor(locale, oauthQuery, nextPath)
	renderPage(w, r, "register.html", map[string]any{
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"form_email":    email,
		"form_name":     name,
		"error":         message,
		"register_href": registerHref,
		"sign_in_href":  signInHref,
	}, status, locale, false, false)
}

func handleRegisterSubmit(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	locale := requestLocale(r, form.Get("lang"))
	settings := getSettings()
	if !sameOrigin(r, settings) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	oauthQuery := truncateRunesString(form.Get("oauth_query"), 10000)
	nextRaw := form.Get("next")
	nextPath := safeNext(&nextRaw, "")
	_, signInHref := linksFor(locale, oauthQuery, nextPath)
	if !csrfValid(r, form.Get("csrf")) {
		renderRegisterError(w, r, locale, oauthQuery, nextPath, "", "", t(locale, "register.formExpired"), 400)
		return nil
	}
	keys := []string{ipRateLimitKey("register", clientIP(r))}
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		ratePage(w, r, locale, "register", limited.RetryAfter, oauthQuery, nextPath)
		return nil
	}
	if err := recordRateLimitHit(DB, keys, 0); err != nil {
		return err
	}
	name := strings.TrimSpace(form.Get("name"))
	email := strings.ToLower(strings.TrimSpace(form.Get("email")))
	password := form.Get("password")
	confirmation := form.Get("password_confirm")
	website := form.Get("website")
	errorMsg := ""
	if website != "" {
		errorMsg = ""
	} else if name == "" || utf8.RuneCountInString(name) > 100 {
		errorMsg = t(locale, "register.nameRequired")
	} else if !validEmail(email) {
		errorMsg = t(locale, "register.invalidEmail")
	}
	if errorMsg == "" && website == "" {
		if utf8.RuneCountInString(password) < 8 {
			errorMsg = t(locale, "register.passwordTooShort")
		} else if utf8.RuneCountInString(password) > 200 {
			errorMsg = t(locale, "register.passwordTooLong")
		} else if password != confirmation {
			errorMsg = t(locale, "register.passwordMismatch")
		}
	}
	if errorMsg != "" {
		renderRegisterError(w, r, locale, oauthQuery, nextPath, email, name, errorMsg, 400)
		return nil
	}
	successCtx := map[string]any{
		"oauth_query":  oauthQuery,
		"next_path":    nextPath,
		"sign_in_href": signInHref,
	}
	if website != "" {
		renderPage(w, r, "register_success.html", successCtx, 200, locale, false, false)
		return nil
	}
	var userID string
	err = DB.Transaction(func(tx *gorm.DB) error {
		user, err := createUser(tx, email, password, name, "user", false, nil)
		if err != nil {
			if err.Error() == "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL" {
				_ = hashPassword(password)
				return nil
			}
			return err
		}
		userID = user.ID
		ip := clientIP(r)
		_ = recordAdminAudit(tx, nil, "registration.pending", "user", &user.ID, map[string]any{"email": email}, &ip)
		return nil
	})
	if err != nil {
		if err.Error() == "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL" {
			renderPage(w, r, "register_success.html", successCtx, 200, locale, false, false)
			return nil
		}
		renderRegisterError(w, r, locale, oauthQuery, nextPath, email, name, t(locale, "register.unavailable"), 500)
		return nil
	}
	_ = userID
	renderPage(w, r, "register_success.html", successCtx, 200, locale, false, false)
	return nil
}

func handleSignOutSubmit(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	locale := requestLocale(r, form.Get("lang"))
	settings := getSettings()
	if !sameOrigin(r, settings) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	if !csrfValid(r, form.Get("csrf")) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "consent.csrfFailed"), 400, false)
		return nil
	}
	var rawToken string
	if c, err := r.Cookie(SESSION_COOKIE); err == nil {
		rawToken = c.Value
	}
	if err := deleteSession(DB, rawToken); err != nil {
		return err
	}
	clearSessionCookie(w, settings)
	redirect302(w, r, "/sign-in?lang="+locale)
	return nil
}

func handleConsentPage(w http.ResponseWriter, r *http.Request) error {
	override := r.URL.Query().Get("lang_override")
	if override != "en" && override != "ru" {
		override = ""
	}
	locale := requestLocale(r, override)
	var pairs []kvPair
	for _, p := range parseQueryPairs(r.URL.RawQuery) {
		if p.k != "lang_override" {
			pairs = append(pairs, p)
		}
	}
	query := encodePairs(pairs)
	settings := getSettings()
	if !verifySignedOAuthQuery(query, settings.BetterAuthSecret) {
		renderMessagePage(w, r, locale, t(locale, "consent.invalidLinkTitle"), t(locale, "consent.invalidLinkMessage"), 400, false)
		return nil
	}
	_, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	var withoutSig []kvPair
	for _, p := range pairs {
		if p.k != "sig" {
			withoutSig = append(withoutSig, p)
		}
	}
	if user == nil {
		redirect302(w, r, "/sign-in?"+encodePairs(withoutSig))
		return nil
	}
	ok, err := userMaySignIn(DB, user)
	if err != nil {
		return err
	}
	if !ok {
		redirect302(w, r, "/sign-in?"+encodePairs(withoutSig))
		return nil
	}
	params := map[string]string{}
	for _, p := range pairs {
		params[p.k] = p.v
	}
	clientID := params["client_id"]
	client, err := getClient(DB, clientID)
	if err != nil {
		return err
	}
	var scopes []string
	for _, s := range strings.Split(params["scope"], " ") {
		if s != "" {
			scopes = append(scopes, s)
		}
	}
	localeHrefs := map[string]string{}
	for _, target := range []string{"en", "ru"} {
		var switched []kvPair
		for _, p := range pairs {
			if p.k != "lang_override" {
				switched = append(switched, p)
			}
		}
		switched = append(switched, kvPair{"lang_override", target})
		localeHrefs[target] = "/consent?" + encodePairs(switched)
	}
	clientName := clientID
	if client != nil && client.Name != nil && *client.Name != "" {
		clientName = *client.Name
	}
	renderPage(w, r, "consent.html", map[string]any{
		"client_name":  clientName,
		"client_id":    clientID,
		"email":        user.Email,
		"scopes":       scopes,
		"oauth_query":  query,
		"locale_hrefs": localeHrefs,
	}, 200, locale, false, false)
	return nil
}

func handleConsentSubmit(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	locale := requestLocale(r, form.Get("lang"))
	settings := getSettings()
	if !sameOrigin(r, settings) {
		renderMessagePage(w, r, locale, t(locale, "security.forbiddenTitle"), t(locale, "security.forbiddenMessage"), 403, false)
		return nil
	}
	if !csrfValid(r, form.Get("csrf")) {
		renderMessagePage(w, r, locale, t(locale, "consent.expiredTitle"), t(locale, "consent.csrfFailed"), 400, false)
		return nil
	}
	_, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if user == nil {
		renderMessagePage(w, r, locale, t(locale, "consent.expiredTitle"), t(locale, "consent.csrfFailed"), 400, false)
		return nil
	}
	var result map[string]any
	err = DB.Transaction(func(tx *gorm.DB) error {
		var e error
		result, e = consentDecision(tx, form.Get("oauth_query"), form.Get("decision") == "allow", user.ID)
		return e
	})
	if err != nil {
		message := t(locale, "consent.failedMessage")
		if te, ok := err.(*ToolError); ok && te.Message != "" {
			message = te.Message
		}
		renderMessagePage(w, r, locale, t(locale, "consent.failedTitle"), message, 400, false)
		return nil
	}
	loc := asString(result["url"])
	if loc == "" {
		loc = "/"
	}
	redirect302(w, r, loc)
	return nil
}

func trimSpace(s string) string { return strings.TrimSpace(s) }
