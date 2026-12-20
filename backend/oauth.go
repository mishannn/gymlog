package main

import (
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"io"
	"math/big"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"github.com/google/uuid"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

var (
	oauthScopes = []string{"openid", "profile", "email", "offline_access", "gymlog:read", "gymlog:write"}
	mcpScopes   = []string{"gymlog:read", "gymlog:write"}
	writeTools  = map[string]bool{
		"log_workout": true, "append_sets": true, "update_set": true, "delete_set": true,
		"delete_workout": true, "create_custom_exercise": true, "set_profile": true, "undo_last_change": true,
	}
)

const (
	scopeRead               = "gymlog:read"
	scopeWrite              = "gymlog:write"
	authorizationCodeTTL    = 5 * 60
	consentTTL              = 5 * 60
	jwkID                   = "gymlog-rs256"
	oauthAccessTokenTTLDef  = 3600
	oauthRefreshTokenTTLDef = 30 * 24 * 3600
)

func oauthIssuer(settings *Settings) string {
	if settings == nil {
		settings = getSettings()
	}
	return settings.BaseURL() + "/api/auth"
}

func isAllowedRedirectURI(value string) bool {
	if value == "" || strings.ContainsAny(value, "\r\n") {
		return false
	}
	u, err := url.Parse(value)
	if err != nil {
		return false
	}
	if u.User != nil || u.Fragment != "" {
		return false
	}
	switch u.Scheme {
	case "https":
		return u.Host != ""
	case "http":
		host := strings.ToLower(u.Hostname())
		return host == "localhost" || host == "127.0.0.1" || host == "::1"
	default:
		return false
	}
}

func isPrivateHostname(hostname string) bool {
	host := strings.ToLower(strings.TrimSpace(hostname))
	if host == "" {
		return false
	}
	host = strings.TrimPrefix(strings.TrimSuffix(host, "]"), "[")
	if host == "localhost" || strings.HasSuffix(host, ".localhost") || strings.HasSuffix(host, ".local") {
		return true
	}
	if strings.Contains(host, ":") {
		return true
	}
	parts := strings.Split(host, ".")
	if len(parts) == 4 {
		allDigits := true
		nums := make([]int, 4)
		for i, p := range parts {
			if p == "" {
				allDigits = false
				break
			}
			for _, r := range p {
				if r < '0' || r > '9' {
					allDigits = false
					break
				}
			}
			if !allDigits {
				break
			}
			n, err := strconv.Atoi(p)
			if err != nil {
				allDigits = false
				break
			}
			nums[i] = n
		}
		if allDigits {
			a, b := nums[0], nums[1]
			return a == 0 || a == 10 || a == 127 ||
				(a == 100 && b >= 64 && b <= 127) ||
				(a == 169 && b == 254) ||
				(a == 172 && b >= 16 && b <= 31) ||
				(a == 192 && b == 168) ||
				a >= 224
		}
	}
	return false
}

func isPublicHTTPSURL(value string) bool {
	u, err := url.Parse(value)
	if err != nil {
		return false
	}
	if u.User != nil || u.Fragment != "" {
		return false
	}
	return u.Scheme == "https" && u.Host != "" && !isPrivateHostname(u.Hostname())
}

func parseRSAPrivateKey(pemText string) (*rsa.PrivateKey, error) {
	block, _ := pem.Decode([]byte(pemText))
	if block == nil {
		return nil, errors.New("invalid private key pem")
	}
	if key, err := x509.ParsePKCS8PrivateKey(block.Bytes); err == nil {
		if rsaKey, ok := key.(*rsa.PrivateKey); ok {
			return rsaKey, nil
		}
		return nil, errors.New("not an RSA key")
	}
	if rsaKey, err := x509.ParsePKCS1PrivateKey(block.Bytes); err == nil {
		return rsaKey, nil
	}
	return nil, errors.New("unsupported private key")
}

func parseRSAPublicKey(pemText string) (*rsa.PublicKey, error) {
	block, _ := pem.Decode([]byte(pemText))
	if block == nil {
		return nil, errors.New("invalid public key pem")
	}
	if key, err := x509.ParsePKIXPublicKey(block.Bytes); err == nil {
		if rsaKey, ok := key.(*rsa.PublicKey); ok {
			return rsaKey, nil
		}
		return nil, errors.New("not an RSA key")
	}
	if rsaKey, err := x509.ParsePKCS1PublicKey(block.Bytes); err == nil {
		return rsaKey, nil
	}
	return nil, errors.New("unsupported public key")
}

func getOrCreateJWK(db *gorm.DB) (*Jwk, error) {
	var row Jwk
	err := db.Where("id = ?", jwkID).Take(&row).Error
	if err == nil {
		return &row, nil
	}
	if !errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, err
	}
	priv, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		return nil, err
	}
	privDER, err := x509.MarshalPKCS8PrivateKey(priv)
	if err != nil {
		return nil, err
	}
	pubDER, err := x509.MarshalPKIXPublicKey(&priv.PublicKey)
	if err != nil {
		return nil, err
	}
	privPEM := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: privDER}))
	pubPEM := string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: pubDER}))
	alg, crv := "RS256", "RSA"
	row = Jwk{
		ID: jwkID, PublicKey: pubPEM, PrivateKey: privPEM, CreatedAt: nowUTC(),
		Alg: &alg, Crv: &crv,
	}
	if err := db.Clauses(clause.OnConflict{DoNothing: true}).Create(&row).Error; err != nil {
		return nil, err
	}
	var stored Jwk
	if err := db.Where("id = ?", jwkID).Take(&stored).Error; err != nil {
		return nil, err
	}
	return &stored, nil
}

func jwksDocument(row *Jwk) map[string]any {
	key, err := parseRSAPublicKey(row.PublicKey)
	if err != nil {
		return map[string]any{"keys": []any{}}
	}
	eBytes := big.NewInt(int64(key.E)).Bytes()
	jwk := map[string]any{
		"kty": "RSA",
		"n":   base64.RawURLEncoding.EncodeToString(key.N.Bytes()),
		"e":   base64.RawURLEncoding.EncodeToString(eBytes),
		"kid": row.ID,
		"alg": "RS256",
		"use": "sig",
	}
	return map[string]any{"keys": []any{jwk}}
}

func decodeUnverified(token string) (map[string]any, error) {
	parser := jwt.NewParser()
	claims := jwt.MapClaims{}
	if _, _, err := parser.ParseUnverified(token, claims); err != nil {
		return nil, &ApiAuthError{Status: 401, Message: "Invalid access token.", Challenge: `Bearer error="invalid_token"`}
	}
	return map[string]any(claims), nil
}

func signJWT(claims jwt.MapClaims, row *Jwk) (string, error) {
	key, err := parseRSAPrivateKey(row.PrivateKey)
	if err != nil {
		return "", err
	}
	tok := jwt.NewWithClaims(jwt.SigningMethodRS256, claims)
	tok.Header["kid"] = row.ID
	return tok.SignedString(key)
}

func createAccessToken(db *gorm.DB, user *User, clientID string, scopes []string, resource string, sessionID, authCodeID, refreshID *string, settings *Settings) (string, error) {
	if settings == nil {
		settings = getSettings()
	}
	row, err := getOrCreateJWK(db)
	if err != nil {
		return "", err
	}
	now := time.Now().Unix()
	jti := uuid.NewString()
	if scopes == nil {
		scopes = []string{}
	}
	claims := jwt.MapClaims{
		"iss":       oauthIssuer(settings),
		"aud":       resource,
		"sub":       user.ID,
		"email":     user.Email,
		"name":      user.Name,
		"scope":     strings.Join(scopes, " "),
		"client_id": clientID,
		"iat":       now,
		"exp":       now + int64(settings.AccessTokenTTLSeconds),
		"jti":       jti,
	}
	token, err := signJWT(claims, row)
	if err != nil {
		return "", err
	}
	nowT := time.Now().UTC()
	exp := time.Unix(now+int64(settings.AccessTokenTTLSeconds), 0).UTC()
	uid := user.ID
	access := OauthAccessToken{
		ID: jti, Token: &token, ClientID: clientID, SessionID: sessionID,
		UserID: &uid, AuthorizationCodeID: authCodeID, RefreshID: refreshID,
		Resources: []string{resource}, ExpiresAt: &exp, CreatedAt: &nowT, Scopes: scopes,
	}
	if err := db.Create(&access).Error; err != nil {
		return "", err
	}
	return token, nil
}

func createIDToken(db *gorm.DB, user *User, clientID string, settings *Settings) (string, error) {
	if settings == nil {
		settings = getSettings()
	}
	row, err := getOrCreateJWK(db)
	if err != nil {
		return "", err
	}
	now := time.Now().Unix()
	claims := jwt.MapClaims{
		"iss":            oauthIssuer(settings),
		"sub":            user.ID,
		"aud":            clientID,
		"iat":            now,
		"exp":            now + int64(settings.AccessTokenTTLSeconds),
		"email":          user.Email,
		"email_verified": user.EmailVerified,
		"name":           user.Name,
	}
	return signJWT(claims, row)
}

func verifyIssuerClaim(claims map[string]any, settings *Settings) bool {
	iss, _ := claims["iss"].(string)
	return iss == oauthIssuer(settings) || iss == settings.BaseURL()
}

func verifyJWTWithRow(tokenStr string, row *Jwk, settings *Settings, audience string) (jwt.MapClaims, error) {
	key, err := parseRSAPublicKey(row.PublicKey)
	if err != nil {
		return nil, err
	}
	opts := []jwt.ParserOption{
		jwt.WithValidMethods([]string{"RS256"}),
		jwt.WithExpirationRequired(),
	}
	if audience != "" {
		opts = append(opts, jwt.WithAudience(audience))
	}
	claims := jwt.MapClaims{}
	_, err = jwt.ParseWithClaims(tokenStr, claims, func(t *jwt.Token) (any, error) {
		return key, nil
	}, opts...)
	if err != nil {
		return nil, err
	}
	return claims, nil
}

func verifyUserinfoToken(db *gorm.DB, token string, settings *Settings) (map[string]any, error) {
	if settings == nil {
		settings = getSettings()
	}
	row, err := getOrCreateJWK(db)
	if err != nil {
		return nil, err
	}
	claims, err := verifyJWTWithRow(token, row, settings, "")
	if err != nil {
		return nil, &ApiAuthError{Status: 401, Message: "Invalid access token.", Challenge: `Bearer error="invalid_token"`}
	}
	sub, _ := claims["sub"].(string)
	jti, _ := claims["jti"].(string)
	if sub == "" || jti == "" || !verifyIssuerClaim(map[string]any(claims), settings) {
		return nil, &ApiAuthError{Status: 401, Message: "Invalid access token.", Challenge: `Bearer error="invalid_token"`}
	}
	var access OauthAccessToken
	err = db.Where("id = ?", jti).Take(&access).Error
	if errors.Is(err, gorm.ErrRecordNotFound) || (err == nil && access.Revoked != nil) {
		return nil, &ApiAuthError{Status: 401, Message: "Access token has been revoked.", Challenge: `Bearer error="invalid_token"`}
	}
	if err != nil {
		return nil, err
	}
	if access.ExpiresAt != nil && access.ExpiresAt.Before(time.Now().UTC()) {
		return nil, &ApiAuthError{Status: 401, Message: "Access token has expired.", Challenge: `Bearer error="invalid_token"`}
	}
	user, err := getUser(db, sub)
	if err != nil {
		return nil, err
	}
	if user == nil || boolPtrValue(user.Banned) {
		return nil, &ApiAuthError{Status: 401, Message: "Access token owner is not available.", Challenge: `Bearer error="invalid_token"`}
	}
	approval, err := approvalStatus(db, user.ID)
	if err != nil {
		return nil, err
	}
	if approval != "" && approval != "approved" {
		return nil, &ApiAuthError{Status: 401, Message: "Account is not approved.", Challenge: `Bearer error="invalid_token"`}
	}
	return map[string]any{
		"sub": user.ID, "email": user.Email, "email_verified": user.EmailVerified, "name": user.Name,
	}, nil
}

func createRefreshToken(db *gorm.DB, user *User, clientID string, scopes []string, resource string, sessionID, authCodeID *string, settings *Settings) (string, *OauthRefreshToken, error) {
	if settings == nil {
		settings = getSettings()
	}
	raw := newToken(40)
	now := time.Now().UTC()
	exp := now.Add(time.Duration(settings.RefreshTokenTTLSeconds) * time.Second)
	if scopes == nil {
		scopes = []string{}
	}
	row := OauthRefreshToken{
		ID: uuid.NewString(), Token: sha256Hex(raw), ClientID: clientID, SessionID: sessionID,
		UserID: user.ID, AuthorizationCodeID: authCodeID, Resources: []string{resource},
		ExpiresAt: &exp, CreatedAt: &now, Scopes: scopes,
	}
	if err := db.Create(&row).Error; err != nil {
		return "", nil, err
	}
	return raw, &row, nil
}

func findRefreshToken(db *gorm.DB, raw string) (*OauthRefreshToken, error) {
	var row OauthRefreshToken
	err := db.Where("token = ?", sha256Hex(raw)).Take(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

func issueAuthorizationCode(db *gorm.DB, clientID, userID string, sessionID *string, redirectURI string, scopes, resources []string, codeChallenge, method string) (string, *OauthAuthorizationCode, error) {
	raw := newToken(32)
	now := time.Now().UTC()
	if scopes == nil {
		scopes = []string{}
	}
	if resources == nil {
		resources = []string{}
	}
	if method == "" {
		method = "S256"
	}
	row := OauthAuthorizationCode{
		ID: sha256Hex(raw), ClientID: clientID, UserID: userID, SessionID: sessionID,
		RedirectURI: redirectURI, Scopes: scopes, Resources: resources,
		CodeChallenge: codeChallenge, CodeChallengeMethod: method,
		ExpiresAt: now.Add(authorizationCodeTTL * time.Second), CreatedAt: now,
	}
	if err := db.Create(&row).Error; err != nil {
		return "", nil, err
	}
	return raw, &row, nil
}

func pkceChallenge(verifier string) string {
	sum := sha256.Sum256([]byte(verifier))
	return base64.RawURLEncoding.EncodeToString(sum[:])
}

func consumeAuthorizationCode(db *gorm.DB, code, clientID, redirectURI string, codeVerifier *string) (*OauthAuthorizationCode, error) {
	var row OauthAuthorizationCode
	err := db.Where("id = ?", sha256Hex(code)).Take(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, toolErr("INVALID_INPUT", "Authorization code is invalid or already used.")
	}
	if err != nil {
		return nil, err
	}
	if row.ConsumedAt != nil {
		return nil, toolErr("INVALID_INPUT", "Authorization code is invalid or already used.")
	}
	if row.ExpiresAt.Before(time.Now().UTC()) {
		return nil, toolErr("INVALID_INPUT", "Authorization code has expired.")
	}
	if row.ClientID != clientID || row.RedirectURI != redirectURI {
		return nil, toolErr("INVALID_INPUT", "Authorization code does not match the request.")
	}
	if codeVerifier == nil || !constantTimeEqual(pkceChallenge(*codeVerifier), row.CodeChallenge) {
		return nil, toolErr("INVALID_INPUT", "PKCE verification failed.")
	}
	now := time.Now().UTC()
	row.ConsumedAt = &now
	if err := db.Model(&OauthAuthorizationCode{}).Where("id = ?", row.ID).
		Update("consumedAt", now).Error; err != nil {
		return nil, err
	}
	return &row, nil
}

func getClient(db *gorm.DB, clientID string) (*OauthClient, error) {
	var row OauthClient
	err := db.Where("\"clientId\" = ?", clientID).Take(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

func httpGetNoRedirect(rawurl string, timeout time.Duration) (*http.Response, error) {
	client := &http.Client{
		Timeout: timeout,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	return client.Get(rawurl)
}

func fetchCIMD(clientID string) (map[string]any, error) {
	if !isPublicHTTPSURL(clientID) {
		return nil, nil
	}
	req, err := http.NewRequest(http.MethodGet, clientID, nil)
	if err != nil {
		return nil, nil
	}
	req.Header.Set("Accept", "application/json")
	client := &http.Client{
		Timeout: 10 * time.Second,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, nil
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return nil, nil
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 2*1024*1024))
	if err != nil {
		return nil, nil
	}
	var metadata map[string]any
	if err := json.Unmarshal(body, &metadata); err != nil || metadata == nil {
		return nil, nil
	}
	if cid, ok := metadata["client_id"]; ok && cid != nil {
		if s, ok := cid.(string); !ok || s != clientID {
			return nil, nil
		}
	}
	redirectsRaw, ok := metadata["redirect_uris"].([]any)
	if !ok || len(redirectsRaw) == 0 || len(redirectsRaw) > 20 {
		return nil, nil
	}
	redirects := make([]string, 0, len(redirectsRaw))
	for _, item := range redirectsRaw {
		s, ok := item.(string)
		if !ok || !isAllowedRedirectURI(s) {
			return nil, nil
		}
		redirects = append(redirects, s)
	}
	clientName := clientID
	if v, ok := metadata["client_name"].(string); ok && v != "" {
		clientName = v
	} else if v, ok := metadata["name"].(string); ok && v != "" {
		clientName = v
	}
	grantTypes := []string{"authorization_code", "refresh_token"}
	if v, ok := metadata["grant_types"].([]any); ok && len(v) > 0 {
		grantTypes = nil
		for _, item := range v {
			if s, ok := item.(string); ok {
				grantTypes = append(grantTypes, s)
			}
		}
		if len(grantTypes) == 0 {
			grantTypes = []string{"authorization_code", "refresh_token"}
		}
	}
	responseTypes := []string{"code"}
	if v, ok := metadata["response_types"].([]any); ok && len(v) > 0 {
		responseTypes = nil
		for _, item := range v {
			if s, ok := item.(string); ok {
				responseTypes = append(responseTypes, s)
			}
		}
		if len(responseTypes) == 0 {
			responseTypes = []string{"code"}
		}
	}
	return map[string]any{
		"client_id":                  clientID,
		"client_name":                clientName,
		"redirect_uris":              redirects,
		"token_endpoint_auth_method": "none",
		"grant_types":                grantTypes,
		"response_types":             responseTypes,
	}, nil
}

func strSliceFromAny(v any) []string {
	list, ok := v.([]string)
	if ok {
		return list
	}
	raw, ok := v.([]any)
	if !ok {
		return nil
	}
	out := make([]string, 0, len(raw))
	for _, item := range raw {
		if s, ok := item.(string); ok {
			out = append(out, s)
		}
	}
	return out
}

func resolveClient(db *gorm.DB, clientID string) (*OauthClient, error) {
	client, err := getClient(db, clientID)
	if err != nil {
		return nil, err
	}
	if client != nil {
		return client, nil
	}
	metadata, err := fetchCIMD(clientID)
	if err != nil {
		return nil, err
	}
	if metadata == nil {
		return nil, nil
	}
	now := time.Now().UTC()
	name := asString(metadata["client_name"])
	if len(name) > 200 {
		name = name[:200]
	}
	disabled, skip, pkce := false, false, true
	authMethod := "none"
	appType := "web"
	discovery := clientID
	client = &OauthClient{
		ID: uuid.NewString(), ClientID: clientID, ClientDiscoveryID: &discovery,
		Disabled: &disabled, SkipConsent: &skip, Scopes: append([]string{}, oauthScopes...),
		Name: &name, RedirectURIs: strSliceFromAny(metadata["redirect_uris"]),
		TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
		GrantTypes:    strSliceFromAny(metadata["grant_types"]),
		ResponseTypes: strSliceFromAny(metadata["response_types"]),
		RequirePKCE:   &pkce, CreatedAt: &now, UpdatedAt: &now,
	}
	if err := db.Create(client).Error; err != nil {
		return nil, err
	}
	return client, nil
}

func requestedResources(resource string, settings *Settings) ([]string, error) {
	if resource == "" {
		return []string{settings.MCPResource()}, nil
	}
	var values []string
	for _, part := range strings.Split(resource, " ") {
		if p := strings.TrimSpace(part); p != "" {
			values = append(values, p)
		}
	}
	if len(values) > 1 {
		return nil, toolErr("INVALID_INPUT", "Only one resource is supported.")
	}
	if len(values) == 0 {
		return []string{settings.MCPResource()}, nil
	}
	return values, nil
}

func validateScopes(client *OauthClient, scopes []string) ([]string, error) {
	allowed := map[string]bool{}
	if len(client.Scopes) == 0 {
		for _, s := range oauthScopes {
			allowed[s] = true
		}
	} else {
		for _, s := range client.Scopes {
			allowed[s] = true
		}
	}
	known := map[string]bool{}
	for _, s := range oauthScopes {
		known[s] = true
	}
	for _, s := range scopes {
		if !known[s] || !allowed[s] {
			return nil, toolErr("INVALID_INPUT", "Unknown or disallowed scope: "+s)
		}
	}
	return scopes, nil
}

func hasConsent(db *gorm.DB, userID, clientID string, scopes, resources []string) (bool, error) {
	var rows []OauthConsent
	if err := db.Where("\"userId\" = ? AND \"clientId\" = ?", userID, clientID).Find(&rows).Error; err != nil {
		return false, err
	}
	for _, row := range rows {
		if isStringSubset(scopes, row.Scopes) && isStringSubset(resources, row.Resources) {
			return true, nil
		}
	}
	return false, nil
}

func isStringSubset(needles, haystack []string) bool {
	set := map[string]bool{}
	for _, s := range haystack {
		set[s] = true
	}
	for _, s := range needles {
		if !set[s] {
			return false
		}
	}
	return true
}

func saveConsent(db *gorm.DB, userID, clientID string, scopes, resources []string) error {
	var rows []OauthConsent
	if err := db.Where("\"userId\" = ? AND \"clientId\" = ?", userID, clientID).Find(&rows).Error; err != nil {
		return err
	}
	now := time.Now().UTC()
	if scopes == nil {
		scopes = []string{}
	}
	if resources == nil {
		resources = []string{}
	}
	if len(rows) > 0 {
		row := rows[0]
		row.Scopes = scopes
		row.Resources = resources
		row.UpdatedAt = &now
		return db.Save(&row).Error
	}
	uid := userID
	row := OauthConsent{
		ID: uuid.NewString(), ClientID: clientID, UserID: &uid,
		Scopes: scopes, Resources: resources, CreatedAt: &now, UpdatedAt: &now,
	}
	return db.Create(&row).Error
}

func ensureResources(db *gorm.DB, settings *Settings) error {
	now := time.Now().UTC()
	items := []struct{ identifier, name string }{
		{settings.MCPResource(), "Gymlog MCP"},
		{settings.APIResource(), "Gymlog sync API"},
	}
	for _, item := range items {
		var existing OauthResource
		err := db.Where("identifier = ?", item.identifier).Take(&existing).Error
		if err == nil {
			continue
		}
		if !errors.Is(err, gorm.ErrRecordNotFound) {
			return err
		}
		ttlA := settings.AccessTokenTTLSeconds
		ttlR := settings.RefreshTokenTTLSeconds
		disabled := false
		policy := 1
		res := OauthResource{
			ID: uuid.NewString(), Identifier: item.identifier, Name: item.name,
			AccessTokenTTL: &ttlA, RefreshTokenTTL: &ttlR,
			AllowedScopes: append([]string{}, mcpScopes...), Disabled: &disabled,
			PolicyVersion: &policy, CreatedAt: &now, UpdatedAt: &now,
		}
		if err := db.Create(&res).Error; err != nil {
			return err
		}
	}
	return nil
}

type OAuthIdentity struct {
	UserID   string
	Scopes   []string
	Claims   map[string]any
	ClientID string
}

func verifyAccessToken(db *gorm.DB, token, audience string, requiredScopes []string, settings *Settings) (*OAuthIdentity, error) {
	if settings == nil {
		settings = getSettings()
	}
	if _, err := decodeUnverified(token); err != nil {
		return nil, err
	}
	metadataChallenge := `Bearer error="invalid_token", resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
	rowKey, err := getOrCreateJWK(db)
	if err != nil {
		return nil, err
	}
	claims, err := verifyJWTWithRow(token, rowKey, settings, audience)
	if err != nil {
		return nil, &ApiAuthError{Status: 401, Message: "Invalid access token.", Challenge: metadataChallenge}
	}
	claimMap := map[string]any(claims)
	sub, _ := claimMap["sub"].(string)
	jti, _ := claimMap["jti"].(string)
	if sub == "" || jti == "" || !verifyIssuerClaim(claimMap, settings) {
		return nil, &ApiAuthError{Status: 401, Message: "Invalid access token.", Challenge: metadataChallenge}
	}
	var access OauthAccessToken
	err = db.Where("id = ?", jti).Take(&access).Error
	if errors.Is(err, gorm.ErrRecordNotFound) || (err == nil && access.Revoked != nil) {
		return nil, &ApiAuthError{Status: 401, Message: "Access token has been revoked.", Challenge: `Bearer error="invalid_token"`}
	}
	if err != nil {
		return nil, err
	}
	if access.ExpiresAt != nil && access.ExpiresAt.Before(time.Now().UTC()) {
		return nil, &ApiAuthError{Status: 401, Message: "Access token has expired.", Challenge: `Bearer error="invalid_token"`}
	}
	user, err := getUser(db, sub)
	if err != nil {
		return nil, err
	}
	if user == nil || boolPtrValue(user.Banned) {
		return nil, &ApiAuthError{Status: 401, Message: "Access token owner is not available.", Challenge: `Bearer error="invalid_token"`}
	}
	approval, err := approvalStatus(db, user.ID)
	if err != nil {
		return nil, err
	}
	if approval != "" && approval != "approved" {
		return nil, &ApiAuthError{Status: 401, Message: "Account is not approved.", Challenge: `Bearer error="invalid_token"`}
	}
	scopeStr, _ := claimMap["scope"].(string)
	scopes := strings.Fields(scopeStr)
	for _, required := range requiredScopes {
		found := false
		for _, s := range scopes {
			if s == required {
				found = true
				break
			}
		}
		if !found {
			return nil, &ApiAuthError{
				Status: 403, Message: "Missing required scope " + required,
				Challenge: `Bearer error="insufficient_scope", scope="` + required + `"`,
			}
		}
	}
	return &OAuthIdentity{UserID: user.ID, Scopes: scopes, Claims: claimMap, ClientID: access.ClientID}, nil
}

func revokeAccessToken(db *gorm.DB, token string) error {
	parts := strings.Split(token, ".")
	if len(parts) < 2 {
		return nil
	}
	raw, err := base64.RawURLEncoding.DecodeString(strings.TrimRight(parts[1], "="))
	if err != nil {
		raw, err = base64.URLEncoding.DecodeString(parts[1])
		if err != nil {
			return nil
		}
	}
	var claims map[string]any
	if err := json.Unmarshal(raw, &claims); err != nil {
		return nil
	}
	jti := asString(claims["jti"])
	if jti == "" {
		return nil
	}
	now := time.Now().UTC()
	return db.Model(&OauthAccessToken{}).Where("id = ?", jti).Update("revoked", now).Error
}

func authorizationMetadata(settings *Settings) map[string]any {
	base := settings.BaseURL()
	return map[string]any{
		"issuer":                                oauthIssuer(settings),
		"authorization_endpoint":                base + "/api/auth/oauth2/authorize",
		"token_endpoint":                        base + "/api/auth/oauth2/token",
		"jwks_uri":                              base + "/api/auth/jwks",
		"userinfo_endpoint":                     base + "/api/auth/oauth2/userinfo",
		"revocation_endpoint":                   base + "/api/auth/oauth2/revoke",
		"response_types_supported":              []string{"code"},
		"grant_types_supported":                 []string{"authorization_code", "refresh_token"},
		"code_challenge_methods_supported":      []string{"S256"},
		"token_endpoint_auth_methods_supported": []string{"none"},
		"scopes_supported":                      append([]string{}, oauthScopes...),
		"resource_indicators_supported":         true,
		"response_modes_supported":              []string{"query"},
		"subject_types_supported":               []string{"public"},
		"id_token_signing_alg_values_supported": []string{"RS256"},
	}
}

func protectedResourceMetadata(resource string, settings *Settings) map[string]any {
	return map[string]any{
		"resource":                 resource,
		"authorization_servers":    []string{oauthIssuer(settings)},
		"bearer_methods_supported": []string{"header"},
		"scopes_supported":         append([]string{}, mcpScopes...),
	}
}

func oauthErrorRedirect(redirectURI, errorCode, description, state string) string {
	sep := "?"
	if strings.Contains(redirectURI, "?") {
		sep = "&"
	}
	var b strings.Builder
	b.WriteString(redirectURI)
	b.WriteString(sep)
	b.WriteString("error=")
	b.WriteString(url.QueryEscape(errorCode))
	b.WriteString("&error_description=")
	b.WriteString(url.QueryEscape(description))
	if state != "" {
		b.WriteString("&state=")
		b.WriteString(url.QueryEscape(state))
	}
	return b.String()
}

func oauthSuccessRedirect(redirectURI, code, state string) string {
	sep := "?"
	if strings.Contains(redirectURI, "?") {
		sep = "&"
	}
	var b strings.Builder
	b.WriteString(redirectURI)
	b.WriteString(sep)
	b.WriteString("code=")
	b.WriteString(url.QueryEscape(code))
	if state != "" {
		b.WriteString("&state=")
		b.WriteString(url.QueryEscape(state))
	}
	return b.String()
}

func requiredScopeForMCPRequest(body any) string {
	var messages []any
	if list, ok := body.([]any); ok {
		messages = list
	} else {
		messages = []any{body}
	}
	needsRead := false
	for _, raw := range messages {
		msg, ok := raw.(map[string]any)
		if !ok {
			continue
		}
		method := asString(msg["method"])
		if method == "tools/list" {
			needsRead = true
		}
		if method == "tools/call" {
			params, _ := msg["params"].(map[string]any)
			name := asString(params["name"])
			if writeTools[name] {
				return scopeWrite
			}
			needsRead = true
		}
	}
	if needsRead {
		return scopeRead
	}
	return ""
}

func parseFormValue(v any) string {
	if v == nil {
		return ""
	}
	if s, ok := v.(string); ok {
		return s
	}
	return asString(v)
}
