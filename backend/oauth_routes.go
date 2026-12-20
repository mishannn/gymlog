package main

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"gorm.io/gorm"
)

func handleJWKS(w http.ResponseWriter, r *http.Request) error {
	row, err := getOrCreateJWK(DB)
	if err != nil {
		return err
	}
	writeJSON(w, 200, jwksDocument(row))
	return nil
}

func handleProtectedResourceMCP(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	writeJSON(w, 200, protectedResourceMetadata(settings.MCPResource(), settings))
	return nil
}

func handleProtectedResourceAPI(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	writeJSON(w, 200, protectedResourceMetadata(settings.APIResource(), settings))
	return nil
}

func handleAuthorizationServerMetadata(w http.ResponseWriter, r *http.Request) error {
	writeJSON(w, 200, authorizationMetadata(getSettings()))
	return nil
}

func handleGetSession(w http.ResponseWriter, r *http.Request) error {
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(200)
		_, _ = w.Write([]byte("null"))
		return nil
	}
	var role any
	if user.Role != nil {
		role = *user.Role
	}
	writeJSON(w, 200, map[string]any{
		"session": map[string]any{
			"id": sess.ID, "expiresAt": formatISO(sess.ExpiresAt), "userId": user.ID,
		},
		"user": map[string]any{
			"id": user.ID, "email": user.Email, "name": user.Name, "role": role,
		},
	})
	return nil
}

func handleSignUpDisabled(w http.ResponseWriter, r *http.Request) error {
	jsonError(w, 403, "SIGN_UP_DISABLED", "Public sign-up is disabled.")
	return nil
}

func handleDynamicRegistrationDisabled(w http.ResponseWriter, r *http.Request) error {
	jsonError(w, 403, "REGISTRATION_DISABLED", "Dynamic client registration is disabled.")
	return nil
}

func payloadString(payload map[string]any, key string) string {
	v, ok := payload[key]
	if !ok || v == nil {
		return ""
	}
	if s, ok := v.(string); ok {
		return s
	}
	return asString(v)
}

func handleSignInEmail(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	var payload map[string]any
	if contentTypeIsJSON(r) {
		var err error
		payload, err = readJSONMap(r)
		if err != nil {
			jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
			return nil
		}
	} else {
		form := parseForm(r)
		payload = map[string]any{}
		for k, v := range form {
			if len(v) > 0 {
				payload[k] = v[0]
			}
		}
	}
	email := strings.ToLower(strings.TrimSpace(payloadString(payload, "email")))
	password := payloadString(payload, "password")
	keys := []string{ipRateLimitKey("login", clientIP(r))}
	if email != "" {
		keys = append(keys, emailRateLimitKey("login", hashIdentifier(settings.BetterAuthSecret, email)))
	}
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		tooManyAttempts(w, limited)
		return nil
	}
	user, account, approval, err := getLoginRecord(DB, email)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, needsRehash := verifyPassword(password, stored)
	available := false
	if user != nil && !boolPtrValue(user.Banned) && (approval == "" || approval == "approved") {
		available = true
	}
	if user == nil || !valid || !available {
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		jsonError(w, 401, "INVALID_CREDENTIALS", "Invalid email or password.")
		return nil
	}
	if needsRehash {
		now := time.Now().UTC()
		account.Password = strPtr(hashPassword(password))
		account.UpdatedAt = now
		if err := DB.Model(&AuthAccount{}).Where("id = ?", account.ID).Updates(map[string]any{
			"password": *account.Password, "updatedAt": now,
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
	var role any
	if user.Role != nil {
		role = *user.Role
	}
	w.Header().Set("Cache-Control", "no-store")
	setSessionCookie(w, token, settings, nil)
	writeJSON(w, 200, map[string]any{
		"token": token,
		"user": map[string]any{
			"id": user.ID, "email": user.Email, "name": user.Name, "role": role,
		},
	})
	return nil
}

func handleAPISignOut(w http.ResponseWriter, r *http.Request) error {
	var raw string
	if c, err := r.Cookie(SESSION_COOKIE); err == nil {
		raw = c.Value
	}
	if err := deleteSession(DB, raw); err != nil {
		return err
	}
	clearSessionCookie(w, getSettings())
	writeJSON(w, 200, map[string]any{"ok": true})
	return nil
}

func handleChangePasswordAPI(w http.ResponseWriter, r *http.Request) error {
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		jsonError(w, 401, "UNAUTHORIZED", "A session is required.")
		return nil
	}
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	current := payloadString(payload, "currentPassword")
	if current == "" {
		current = payloadString(payload, "current_password")
	}
	newPassword := payloadString(payload, "newPassword")
	if newPassword == "" {
		newPassword = payloadString(payload, "new_password")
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
		jsonError(w, 400, "INVALID_INPUT", "Could not change the password.")
		return nil
	}
	if len([]rune(newPassword)) < 8 || len([]rune(newPassword)) > 200 {
		jsonError(w, 400, "INVALID_INPUT", "The password must be between 8 and 200 characters.")
		return nil
	}
	settings := getSettings()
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
		return e
	})
	if err != nil {
		return err
	}
	setSessionCookie(w, token, settings, nil)
	writeJSON(w, 200, map[string]any{"ok": true})
	return nil
}

func handleUserinfo(w http.ResponseWriter, r *http.Request) error {
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
		w.Header().Set("WWW-Authenticate", "Bearer")
		jsonError(w, 401, "UNAUTHORIZED", "Bearer access token required.")
		return nil
	}
	token := strings.TrimSpace(header[7:])
	info, err := verifyUserinfoToken(DB, token, getSettings())
	if err != nil {
		var ae *ApiAuthError
		if errors.As(err, &ae) {
			w.Header().Set("WWW-Authenticate", ae.Challenge)
			jsonError(w, 401, "UNAUTHORIZED", ae.Message)
			return nil
		}
		return err
	}
	writeJSON(w, 200, info)
	return nil
}

func decodeJWTClaimsNoVerify(token string) (map[string]any, error) {
	parts := strings.Split(token, ".")
	if len(parts) < 2 {
		return nil, errors.New("not a jwt")
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimRight(parts[1], "="))
	if err != nil {
		return nil, err
	}
	var claims map[string]any
	if err := json.Unmarshal(raw, &claims); err != nil {
		return nil, err
	}
	return claims, nil
}

func handleRevoke(w http.ResponseWriter, r *http.Request) error {
	form := parseForm(r)
	raw := form.Get("token")
	if raw != "" {
		claims, err := decodeJWTClaimsNoVerify(raw)
		if err == nil {
			jti := asString(claims["jti"])
			if jti != "" {
				now := time.Now().UTC()
				if err := DB.Model(&OauthAccessToken{}).Where("id = ?", jti).Update("revoked", now).Error; err != nil {
					return err
				}
				w.WriteHeader(200)
				return nil
			}
		}
		refresh, err := findRefreshToken(DB, raw)
		if err != nil {
			return err
		}
		if refresh != nil {
			now := time.Now().UTC()
			if err := DB.Model(&OauthRefreshToken{}).Where("id = ?", refresh.ID).Update("revoked", now).Error; err != nil {
				return err
			}
		}
	}
	w.WriteHeader(200)
	return nil
}

func scopeList(raw string) []string {
	var out []string
	for _, s := range strings.Split(raw, " ") {
		if s != "" {
			out = append(out, s)
		}
	}
	return out
}

func containedIn(list []string, value string) bool {
	for _, item := range list {
		if item == value {
			return true
		}
	}
	return false
}

func handleAuthorize(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	q := r.URL.Query()
	clientID := q.Get("client_id")
	redirectURI := q.Get("redirect_uri")
	state := q.Get("state")
	client, err := resolveClient(DB, clientID)
	if err != nil {
		return err
	}
	lang := q.Get("lang")
	if client == nil || boolPtrValue(client.Disabled) {
		renderMessagePage(w, r, lang, "Invalid client", "The OAuth client is unknown or disabled.", 400, false)
		return nil
	}
	if !containedIn(client.RedirectURIs, redirectURI) {
		renderMessagePage(w, r, lang, "Invalid redirect URI", "The requested redirect URI is not registered for this client.", 400, false)
		return nil
	}
	var scopes []string
	var resources []string
	if q.Get("response_type") != "code" {
		redirect302(w, r, oauthErrorRedirect(redirectURI, "invalid_request", "response_type must be code.", state))
		return nil
	}
	if q.Get("code_challenge") == "" || defaultStr(q.Get("code_challenge_method"), "S256") != "S256" {
		redirect302(w, r, oauthErrorRedirect(redirectURI, "invalid_request", "PKCE with S256 is required.", state))
		return nil
	}
	scopes = scopeList(q.Get("scope"))
	if len(scopes) == 0 {
		scopes = append([]string{}, client.Scopes...)
		if len(scopes) == 0 {
			scopes = append([]string{}, oauthScopes...)
		}
	}
	scopes, err = validateScopes(client, scopes)
	if err != nil {
		redirect302(w, r, oauthErrorRedirect(redirectURI, "invalid_request", err.Error(), state))
		return nil
	}
	resources, err = requestedResources(q.Get("resource"), settings)
	if err != nil {
		redirect302(w, r, oauthErrorRedirect(redirectURI, "invalid_request", err.Error(), state))
		return nil
	}
	if len(resources) == 0 || (resources[0] != settings.MCPResource() && resources[0] != settings.APIResource()) {
		redirect302(w, r, oauthErrorRedirect(redirectURI, "invalid_request", "Unknown resource.", state))
		return nil
	}
	sess, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	signable := false
	if sess != nil && user != nil {
		signable, err = userMaySignIn(DB, user)
		if err != nil {
			return err
		}
	}
	if sess == nil || user == nil || !signable {
		if q.Get("prompt") == "none" {
			redirect302(w, r, oauthErrorRedirect(redirectURI, "login_required", "Sign-in is required.", state))
			return nil
		}
		query := queryWithoutSigPreserve(r.URL.RawQuery, "sig")
		redirect302(w, r, "/sign-in?"+query)
		return nil
	}
	consent := true
	if !boolPtrValue(client.SkipConsent) {
		consent, err = hasConsent(DB, user.ID, client.ClientID, scopes, resources)
		if err != nil {
			return err
		}
	}
	if !consent && q.Get("prompt") == "none" {
		redirect302(w, r, oauthErrorRedirect(redirectURI, "consent_required", "Consent is required.", state))
		return nil
	}
	query := queryWithoutSigPreserve(r.URL.RawQuery, "sig")
	if !consent {
		signed := withSignedQuery(query, settings.BetterAuthSecret)
		redirect302(w, r, "/consent?"+signed)
		return nil
	}
	sid := sess.ID
	code, _, err := issueAuthorizationCode(DB, client.ClientID, user.ID, &sid, redirectURI, scopes, resources, q.Get("code_challenge"), "S256")
	if err != nil {
		return err
	}
	redirect302(w, r, oauthSuccessRedirect(redirectURI, code, state))
	return nil
}

func defaultStr(v, fallback string) string {
	if v == "" {
		return fallback
	}
	return v
}

func consentDecision(db *gorm.DB, oauthQuery string, accept bool, userID string) (map[string]any, error) {
	settings := getSettings()
	if !verifySignedOAuthQuery(oauthQuery, settings.BetterAuthSecret) {
		return nil, toolErr("INVALID_INPUT", "The consent link expired. Start sign-in again.")
	}
	params := map[string]string{}
	for _, p := range parseQueryPairs(oauthQuery) {
		params[p.k] = p.v
	}
	clientID := params["client_id"]
	redirectURI := params["redirect_uri"]
	client, err := getClient(db, clientID)
	if err != nil {
		return nil, err
	}
	if client == nil || !containedIn(client.RedirectURIs, redirectURI) {
		return nil, toolErr("INVALID_INPUT", "Invalid OAuth client.")
	}
	state := params["state"]
	if !accept {
		return map[string]any{
			"url": oauthErrorRedirect(redirectURI, "access_denied", "The user denied the request.", state),
		}, nil
	}
	scopes := scopeList(params["scope"])
	if len(scopes) == 0 {
		scopes = append([]string{}, client.Scopes...)
		if len(scopes) == 0 {
			scopes = append([]string{}, oauthScopes...)
		}
	}
	scopes, err = validateScopes(client, scopes)
	if err != nil {
		return nil, err
	}
	resources, err := requestedResources(params["resource"], settings)
	if err != nil {
		return nil, err
	}
	code, _, err := issueAuthorizationCode(db, clientID, userID, nil, redirectURI, scopes, resources, params["code_challenge"], "S256")
	if err != nil {
		return nil, err
	}
	if err := saveConsent(db, userID, clientID, scopes, resources); err != nil {
		return nil, err
	}
	return map[string]any{"url": oauthSuccessRedirect(redirectURI, code, state)}, nil
}

func truthyAccept(v any) bool {
	switch x := v.(type) {
	case bool:
		return x
	case string:
		return x == "true" || x == "allow" || x == "1"
	case float64:
		return x == 1
	case int:
		return x == 1
	}
	return false
}

func handleOAuthConsentJSON(w http.ResponseWriter, r *http.Request) error {
	_, user, err := optionalUser(DB, r)
	if err != nil {
		return err
	}
	if user == nil {
		jsonError(w, 401, "UNAUTHORIZED", "A session is required.")
		return nil
	}
	var payload map[string]any
	if contentTypeIsJSON(r) {
		payload, err = readJSONMap(r)
		if err != nil {
			jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
			return nil
		}
	} else {
		form := parseForm(r)
		payload = map[string]any{}
		for k, v := range form {
			if len(v) > 0 {
				payload[k] = v[0]
			}
		}
	}
	oauthQuery := payloadString(payload, "oauth_query")
	if oauthQuery == "" {
		oauthQuery = payloadString(payload, "oauthQuery")
	}
	accept := truthyAccept(payload["accept"])
	var result map[string]any
	err = DB.Transaction(func(tx *gorm.DB) error {
		var e error
		result, e = consentDecision(tx, oauthQuery, accept, user.ID)
		return e
	})
	if err != nil {
		if te, ok := err.(*ToolError); ok {
			jsonError(w, 400, "INVALID_INPUT", te.Message)
			return nil
		}
		return err
	}
	writeJSON(w, 200, result)
	return nil
}

func handleTokenEndpoint(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	form := parseForm(r)
	grantType := form.Get("grant_type")
	clientID := form.Get("client_id")
	ipKey := ipRateLimitKey("token", clientIP(r))
	keys := []string{ipKey}
	tokenInput := form.Get("refresh_token")
	if tokenInput == "" {
		tokenInput = form.Get("code")
	}
	if tokenInput != "" {
		keys = append(keys, tokenRateLimitKey("token", hashIdentifier(settings.BetterAuthSecret, tokenInput)))
	}
	limited, err := checkRateLimit(DB, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		tooManyAttempts(w, limited)
		return nil
	}
	tx := DB.Begin()
	if tx.Error != nil {
		return tx.Error
	}
	fail := func(errorCode, description string, status int) error {
		tx.Rollback()
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		oauthError(w, errorCode, description, status)
		return nil
	}
	var result map[string]any
	var toolFailure *ToolError
	switch grantType {
	case "authorization_code":
		code := form.Get("code")
		redirectURI := form.Get("redirect_uri")
		verifier := form.Get("code_verifier")
		if code == "" || clientID == "" || redirectURI == "" || verifier == "" {
			toolFailure = toolErr("invalid_request", "code, client_id, redirect_uri and code_verifier are required.")
		} else {
			result, err = grantAuthorizationCode(tx, code, clientID, redirectURI, verifier, settings)
			if err != nil {
				var te *ToolError
				if errors.As(err, &te) {
					toolFailure = te
				} else {
					tx.Rollback()
					return err
				}
			}
		}
	case "refresh_token":
		raw := form.Get("refresh_token")
		if raw == "" || clientID == "" {
			toolFailure = toolErr("invalid_request", "refresh_token and client_id are required.")
		} else {
			result, err = grantRefreshToken(tx, raw, clientID, settings)
			if err != nil {
				var te *ToolError
				if errors.As(err, &te) {
					toolFailure = te
				} else {
					tx.Rollback()
					return err
				}
			}
		}
	default:
		toolFailure = toolErr("unsupported_grant_type", "Unsupported grant_type.")
	}
	if toolFailure != nil {
		if toolFailure.Code == "INVALID_CLIENT" {
			return fail("invalid_client", toolFailure.Message, 401)
		}
		if toolFailure.Code == "invalid_request" || toolFailure.Code == "unsupported_grant_type" {
			return fail(toolFailure.Code, toolFailure.Message, 400)
		}
		return fail("invalid_grant", toolFailure.Message, 400)
	}
	if err := resetRateLimit(tx, keys); err != nil {
		tx.Rollback()
		return err
	}
	if err := tx.Commit().Error; err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Pragma", "no-cache")
	writeJSON(w, 200, result)
	return nil
}
