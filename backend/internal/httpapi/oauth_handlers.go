package httpapi

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"gymlog/internal/accounts"
	"gymlog/internal/apperr"
	"gymlog/internal/httpx"
	"gymlog/internal/jsonutil"
	"gymlog/internal/oauth"
	"gymlog/internal/ratelimit"
	"gymlog/internal/security"
	"gymlog/internal/services"
)

var errTxRollback = errors.New("rollback")

func (s *Server) handleJWKS(w http.ResponseWriter, r *http.Request) error {
	row, err := s.Services.OAuth.GetOrCreateJWK(r.Context())
	if err != nil {
		return err
	}
	httpx.WriteJSON(w, 200, oauth.JWKSDocument(row))
	return nil
}

func (s *Server) handleProtectedResourceMCP(w http.ResponseWriter, r *http.Request) error {
	httpx.WriteJSON(w, 200, s.Services.OAuth.ProtectedResourceMetadata(s.Settings.MCPResource()))
	return nil
}

func (s *Server) handleProtectedResourceAPI(w http.ResponseWriter, r *http.Request) error {
	httpx.WriteJSON(w, 200, s.Services.OAuth.ProtectedResourceMetadata(s.Settings.APIResource()))
	return nil
}

func (s *Server) handleAuthorizationServerMetadata(w http.ResponseWriter, r *http.Request) error {
	httpx.WriteJSON(w, 200, s.Services.OAuth.AuthorizationMetadata())
	return nil
}

func (s *Server) handleGetSession(w http.ResponseWriter, r *http.Request) error {
	sess, user, err := s.optionalUser(r)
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
	httpx.WriteJSON(w, 200, map[string]any{
		"session": map[string]any{
			"id": sess.ID, "expiresAt": formatISO(sess.ExpiresAt), "userId": user.ID,
		},
		"user": map[string]any{
			"id": user.ID, "email": user.Email, "name": user.Name, "role": role,
		},
	})
	return nil
}

func (s *Server) handleSignUpDisabled(w http.ResponseWriter, r *http.Request) error {
	httpx.JSONError(w, 403, "SIGN_UP_DISABLED", "Public sign-up is disabled.")
	return nil
}

func (s *Server) handleDynamicRegistrationDisabled(w http.ResponseWriter, r *http.Request) error {
	httpx.JSONError(w, 403, "REGISTRATION_DISABLED", "Dynamic client registration is disabled.")
	return nil
}

func (s *Server) handleSignInEmail(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	var payload map[string]any
	if httpx.ContentTypeIsJSON(r) {
		var err error
		payload, err = httpx.ReadJSONMap(r)
		if err != nil {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
			return nil
		}
	} else {
		form := httpx.ParseForm(r)
		payload = map[string]any{}
		for k, v := range form {
			if len(v) > 0 {
				payload[k] = v[0]
			}
		}
	}
	email := accounts.NormalizeEmail(httpx.PayloadString(payload, "email"))
	password := httpx.PayloadString(payload, "password")
	keys := []string{ratelimit.IPKey("login", security.ClientIP(r))}
	if email != "" {
		keys = append(keys, ratelimit.EmailKey("login", security.HashIdentifier(settings.BetterAuthSecret, email)))
	}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.tooManyAttempts(w, limited)
		return nil
	}
	user, account, approval, err := s.Services.Accounts.GetLoginRecord(ctx, email)
	if err != nil {
		return err
	}
	var stored *string
	if account != nil {
		stored = account.Password
	}
	valid, needsRehash := security.VerifyPassword(password, stored)
	available := false
	if user != nil && !isBanned(user.Banned) && (approval == "" || approval == "approved") {
		available = true
	}
	if user == nil || !valid || !available {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		httpx.JSONError(w, 401, "INVALID_CREDENTIALS", "Invalid email or password.")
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
	var role any
	if user.Role != nil {
		role = *user.Role
	}
	w.Header().Set("Cache-Control", "no-store")
	security.SetSessionCookie(w, token, settings, nil)
	httpx.WriteJSON(w, 200, map[string]any{
		"token": token,
		"user": map[string]any{
			"id": user.ID, "email": user.Email, "name": user.Name, "role": role,
		},
	})
	return nil
}

func (s *Server) handleAPISignOut(w http.ResponseWriter, r *http.Request) error {
	var raw string
	if c, err := r.Cookie(security.SessionCookie); err == nil {
		raw = c.Value
	}
	if err := s.Services.Accounts.DeleteSession(r.Context(), raw); err != nil {
		return err
	}
	security.ClearSessionCookie(w, s.Settings)
	httpx.WriteJSON(w, 200, map[string]any{"ok": true})
	return nil
}

func (s *Server) handleChangePasswordAPI(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	sess, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	if sess == nil || user == nil {
		httpx.JSONError(w, 401, "UNAUTHORIZED", "A session is required.")
		return nil
	}
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	current := httpx.PayloadString(payload, "currentPassword")
	if current == "" {
		current = httpx.PayloadString(payload, "current_password")
	}
	newPassword := httpx.PayloadString(payload, "newPassword")
	if newPassword == "" {
		newPassword = httpx.PayloadString(payload, "new_password")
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
		httpx.JSONError(w, 400, "INVALID_INPUT", "Could not change the password.")
		return nil
	}
	if len([]rune(newPassword)) < 8 || len([]rune(newPassword)) > 200 {
		httpx.JSONError(w, 400, "INVALID_INPUT", "The password must be between 8 and 200 characters.")
		return nil
	}
	settings := s.Settings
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
		return e
	})
	if err != nil {
		return err
	}
	security.SetSessionCookie(w, token, settings, nil)
	httpx.WriteJSON(w, 200, map[string]any{"ok": true})
	return nil
}

func (s *Server) handleUserinfo(w http.ResponseWriter, r *http.Request) error {
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
		w.Header().Set("WWW-Authenticate", "Bearer")
		httpx.JSONError(w, 401, "UNAUTHORIZED", "Bearer access token required.")
		return nil
	}
	token := strings.TrimSpace(header[7:])
	info, err := s.Services.OAuth.VerifyUserinfoToken(r.Context(), token)
	if err != nil {
		if ae, ok := apperr.Auth(err); ok {
			w.Header().Set("WWW-Authenticate", ae.Challenge)
			httpx.JSONError(w, 401, "UNAUTHORIZED", ae.Message)
			return nil
		}
		return err
	}
	httpx.WriteJSON(w, 200, info)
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

func (s *Server) handleRevoke(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	form := httpx.ParseForm(r)
	raw := form.Get("token")
	if raw != "" {
		claims, err := decodeJWTClaimsNoVerify(raw)
		if err == nil {
			jti := jsonutil.AsString(claims["jti"])
			if jti != "" {
				now := time.Now().UTC()
				if err := s.Services.Store.RevokeOAuthAccessToken(ctx, sqlcRevokeAccessTokenParams(jti, now)); err != nil {
					return err
				}
				w.WriteHeader(200)
				return nil
			}
		}
		refresh, err := s.Services.OAuth.FindRefreshToken(ctx, raw)
		if err != nil {
			return err
		}
		if refresh != nil {
			now := time.Now().UTC()
			if err := s.Services.Store.RevokeOAuthRefreshToken(ctx, sqlcRevokeRefreshParams(refresh.ID, now)); err != nil {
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

func defaultStr(v, fallback string) string {
	if v == "" {
		return fallback
	}
	return v
}

func queryWithoutSigPreserve(raw string, drop ...string) string {
	dropSet := map[string]bool{"sig": true}
	for _, d := range drop {
		dropSet[d] = true
	}
	var pairs []security.KVPair
	for _, p := range security.ParseQueryPairs(raw) {
		if dropSet[p.K] {
			continue
		}
		pairs = append(pairs, p)
	}
	return security.EncodePairs(pairs)
}

func (s *Server) handleAuthorize(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	q := r.URL.Query()
	clientID := q.Get("client_id")
	redirectURI := q.Get("redirect_uri")
	state := q.Get("state")
	client, err := s.Services.OAuth.ResolveClient(ctx, clientID)
	if err != nil {
		return err
	}
	lang := q.Get("lang")
	if client == nil || boolVal(client.Disabled) {
		s.Renderer.RenderMessagePage(w, r, lang, "Invalid client", "The OAuth client is unknown or disabled.", 400, false)
		return nil
	}
	redirectURIs := jsonStringsValue(client.RedirectUris)
	if !containedIn(redirectURIs, redirectURI) {
		s.Renderer.RenderMessagePage(w, r, lang, "Invalid redirect URI", "The requested redirect URI is not registered for this client.", 400, false)
		return nil
	}
	if q.Get("response_type") != "code" {
		httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "invalid_request", "response_type must be code.", state))
		return nil
	}
	if q.Get("code_challenge") == "" || defaultStr(q.Get("code_challenge_method"), "S256") != "S256" {
		httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "invalid_request", "PKCE with S256 is required.", state))
		return nil
	}
	scopes := scopeList(q.Get("scope"))
	if len(scopes) == 0 {
		scopes = append([]string{}, jsonStrings(client.Scopes)...)
		if len(scopes) == 0 {
			scopes = append([]string{}, oauth.OAuthScopes...)
		}
	}
	scopes, err = oauth.ValidateScopes(client, scopes)
	if err != nil {
		httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "invalid_request", err.Error(), state))
		return nil
	}
	resources, err := s.Services.OAuth.RequestedResources(q.Get("resource"))
	if err != nil {
		httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "invalid_request", err.Error(), state))
		return nil
	}
	if len(resources) == 0 || (resources[0] != settings.MCPResource() && resources[0] != settings.APIResource()) {
		httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "invalid_request", "Unknown resource.", state))
		return nil
	}
	sess, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	signable := false
	if sess != nil && user != nil {
		signable, err = s.Services.Accounts.UserMaySignIn(ctx, user)
		if err != nil {
			return err
		}
	}
	if sess == nil || user == nil || !signable {
		if q.Get("prompt") == "none" {
			httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "login_required", "Sign-in is required.", state))
			return nil
		}
		query := queryWithoutSigPreserve(r.URL.RawQuery, "sig")
		httpx.Redirect302(w, "/sign-in?"+query)
		return nil
	}
	consent := true
	if !boolVal(client.SkipConsent) {
		if q.Get("prompt") == "consent" {
			consent = false
		} else {
			consent, err = s.Services.OAuth.HasConsent(ctx, user.ID, client.ClientId, scopes, resources)
			if err != nil {
				return err
			}
		}
	}
	if !consent && q.Get("prompt") == "none" {
		httpx.Redirect302(w, s.Services.OAuth.OAuthErrorRedirect(redirectURI, "consent_required", "Consent is required.", state))
		return nil
	}
	query := queryWithoutSigPreserve(r.URL.RawQuery, "sig")
	if !consent {
		signed := security.WithSignedQuery(query, settings.BetterAuthSecret)
		httpx.Redirect302(w, "/consent?"+signed)
		return nil
	}
	sid := sess.ID
	code, _, err := s.Services.OAuth.IssueAuthorizationCode(ctx, client.ClientId, user.ID, &sid, redirectURI, scopes, resources, q.Get("code_challenge"), "S256")
	if err != nil {
		return err
	}
	httpx.Redirect302(w, s.Services.OAuth.OAuthSuccessRedirect(redirectURI, code, state))
	return nil
}

func consentDecision(ctx context.Context, svcs *services.Set, oauthQuery string, accept bool, userID string) (map[string]any, error) {
	settings := svcs.Settings
	if !security.VerifySignedOAuthQuery(oauthQuery, settings.BetterAuthSecret) {
		return nil, apperr.Tool("INVALID_INPUT", "The consent link expired. Start sign-in again.")
	}
	params := map[string]string{}
	for _, p := range security.ParseQueryPairs(oauthQuery) {
		params[p.K] = p.V
	}
	clientID := params["client_id"]
	redirectURI := params["redirect_uri"]
	client, err := svcs.OAuth.GetClient(ctx, clientID)
	if err != nil {
		return nil, err
	}
	if client == nil || boolVal(client.Disabled) || !containedIn(jsonStringsValue(client.RedirectUris), redirectURI) {
		return nil, apperr.Tool("INVALID_INPUT", "Invalid OAuth client.")
	}
	state := params["state"]
	if !accept {
		return map[string]any{
			"url": svcs.OAuth.OAuthErrorRedirect(redirectURI, "access_denied", "The user denied the request.", state),
		}, nil
	}
	scopes := scopeList(params["scope"])
	if len(scopes) == 0 {
		scopes = append([]string{}, jsonStrings(client.Scopes)...)
		if len(scopes) == 0 {
			scopes = append([]string{}, oauth.OAuthScopes...)
		}
	}
	scopes, err = oauth.ValidateScopes(client, scopes)
	if err != nil {
		return nil, err
	}
	resources, err := svcs.OAuth.RequestedResources(params["resource"])
	if err != nil {
		return nil, err
	}
	code, _, err := svcs.OAuth.IssueAuthorizationCode(ctx, clientID, userID, nil, redirectURI, scopes, resources, params["code_challenge"], "S256")
	if err != nil {
		return nil, err
	}
	if err := svcs.OAuth.SaveConsent(ctx, userID, clientID, scopes, resources); err != nil {
		return nil, err
	}
	return map[string]any{"url": svcs.OAuth.OAuthSuccessRedirect(redirectURI, code, state)}, nil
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

func (s *Server) handleOAuthConsentJSON(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	_, user, err := s.optionalUser(r)
	if err != nil {
		return err
	}
	if user == nil {
		httpx.JSONError(w, 401, "UNAUTHORIZED", "A session is required.")
		return nil
	}
	var payload map[string]any
	if httpx.ContentTypeIsJSON(r) {
		payload, err = httpx.ReadJSONMap(r)
		if err != nil {
			httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
			return nil
		}
	} else {
		form := httpx.ParseForm(r)
		payload = map[string]any{}
		for k, v := range form {
			if len(v) > 0 {
				payload[k] = v[0]
			}
		}
	}
	oauthQuery := httpx.PayloadString(payload, "oauth_query")
	if oauthQuery == "" {
		oauthQuery = httpx.PayloadString(payload, "oauthQuery")
	}
	accept := truthyAccept(payload["accept"])
	var result map[string]any
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		result, e = consentDecision(ctx, tx, oauthQuery, accept, user.ID)
		return e
	})
	if err != nil {
		if te, ok := apperr.ToolErr(err); ok {
			httpx.JSONError(w, 400, "INVALID_INPUT", te.Message)
			return nil
		}
		return err
	}
	httpx.WriteJSON(w, 200, result)
	return nil
}

func (s *Server) handleTokenEndpoint(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	form := httpx.ParseForm(r)
	grantType := form.Get("grant_type")
	clientID := form.Get("client_id")
	keys := []string{ratelimit.IPKey("token", security.ClientIP(r))}
	tokenInput := form.Get("refresh_token")
	if tokenInput == "" {
		tokenInput = form.Get("code")
	}
	if tokenInput != "" {
		keys = append(keys, ratelimit.TokenKey("token", security.HashIdentifier(settings.BetterAuthSecret, tokenInput)))
	}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.tooManyAttempts(w, limited)
		return nil
	}
	fail := func(errorCode, description string, status int) error {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		httpx.OAuthError(w, errorCode, description, status)
		return nil
	}
	var result map[string]any
	var toolFailure *apperr.ToolError
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		switch grantType {
		case "authorization_code":
			code := form.Get("code")
			redirectURI := form.Get("redirect_uri")
			verifier := form.Get("code_verifier")
			if code == "" || clientID == "" || redirectURI == "" || verifier == "" {
				toolFailure = apperr.Tool("invalid_request", "code, client_id, redirect_uri and code_verifier are required.")
				return errTxRollback
			}
			var err error
			result, err = tx.OAuth.GrantAuthorizationCode(ctx, code, clientID, redirectURI, verifier)
			if err != nil {
				if te, ok := apperr.ToolErr(err); ok {
					toolFailure = te
					return errTxRollback
				}
				return err
			}
		case "refresh_token":
			raw := form.Get("refresh_token")
			if raw == "" || clientID == "" {
				toolFailure = apperr.Tool("invalid_request", "refresh_token and client_id are required.")
				return errTxRollback
			}
			var err error
			result, err = tx.OAuth.GrantRefreshToken(ctx, raw, clientID)
			if err != nil {
				if te, ok := apperr.ToolErr(err); ok {
					toolFailure = te
					return errTxRollback
				}
				return err
			}
		default:
			toolFailure = apperr.Tool("unsupported_grant_type", "Unsupported grant_type.")
			return errTxRollback
		}
		return tx.RateLimit.Reset(ctx, keys)
	})
	if err != nil && !errors.Is(err, errTxRollback) {
		return err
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
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Pragma", "no-cache")
	httpx.WriteJSON(w, 200, result)
	return nil
}

func (s *Server) handleSPAExchange(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	code := httpx.PayloadString(payload, "code")
	verifier := httpx.PayloadString(payload, "code_verifier")
	clientID := httpx.PayloadString(payload, "client_id")
	redirectURI := httpx.PayloadString(payload, "redirect_uri")
	if code == "" || utf8.RuneCountInString(verifier) < 43 || utf8.RuneCountInString(verifier) > 128 || clientID == "" || redirectURI == "" {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid token request.")
		return nil
	}
	keys := []string{
		ratelimit.IPKey("token", security.ClientIP(r)),
		ratelimit.TokenKey("token", security.HashIdentifier(settings.BetterAuthSecret, code)),
	}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.tooManyAttempts(w, limited)
		return nil
	}
	var result map[string]any
	var failure *apperr.ToolError
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		result, e = tx.OAuth.GrantAuthorizationCode(ctx, code, clientID, redirectURI, verifier)
		if e != nil {
			if te, ok := apperr.ToolErr(e); ok {
				failure = te
				return errTxRollback
			}
			return e
		}
		return tx.RateLimit.Reset(ctx, keys)
	})
	if err != nil && !errors.Is(err, errTxRollback) {
		return err
	}
	if failure != nil {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		httpx.OAuthError(w, "invalid_grant", failure.Message, 400)
		return nil
	}
	w.Header().Set("Cache-Control", "no-store")
	httpx.WriteJSON(w, 200, result)
	return nil
}

func (s *Server) handleSPARefresh(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	payload, err := httpx.ReadJSONMap(r)
	if err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	raw := httpx.PayloadString(payload, "refresh_token")
	clientID := httpx.PayloadString(payload, "client_id")
	if raw == "" || clientID == "" {
		httpx.JSONError(w, 400, "INVALID_INPUT", "refresh_token and client_id are required.")
		return nil
	}
	keys := []string{
		ratelimit.IPKey("token", security.ClientIP(r)),
		ratelimit.TokenKey("token", security.HashIdentifier(settings.BetterAuthSecret, raw)),
	}
	limited, err := s.Services.RateLimit.Check(ctx, keys, 0)
	if err != nil {
		return err
	}
	if limited.Blocked {
		s.tooManyAttempts(w, limited)
		return nil
	}
	var result map[string]any
	var failure *apperr.ToolError
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		result, e = tx.OAuth.GrantRefreshToken(ctx, raw, clientID)
		if e != nil {
			if te, ok := apperr.ToolErr(e); ok {
				failure = te
				return errTxRollback
			}
			return e
		}
		return tx.RateLimit.Reset(ctx, keys)
	})
	if err != nil && !errors.Is(err, errTxRollback) {
		return err
	}
	if failure != nil {
		if err := s.Services.RateLimit.RecordHit(ctx, keys, 0); err != nil {
			return err
		}
		httpx.OAuthError(w, "invalid_grant", failure.Message, 400)
		return nil
	}
	w.Header().Set("Cache-Control", "no-store")
	httpx.WriteJSON(w, 200, result)
	return nil
}

func formatISO(t time.Time) string {
	t = t.UTC()
	base := t.Format("2006-01-02T15:04:05")
	if micro := t.Nanosecond() / 1000; micro != 0 {
		base += "." + fmt.Sprintf("%06d", micro)
	}
	return base + "+00:00"
}
