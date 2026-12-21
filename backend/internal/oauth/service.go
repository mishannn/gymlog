package oauth

import (
	"context"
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

	"gymlog/internal/accounts"
	"gymlog/internal/apperr"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/domain"
	"gymlog/internal/jsonutil"
	"gymlog/internal/security"
)

var (
	OAuthScopes = []string{"openid", "profile", "email", "offline_access", "gymlog:read", "gymlog:write"}
	MCPScopes   = []string{"gymlog:read", "gymlog:write"}
	WriteTools  = map[string]bool{
		"log_workout": true, "append_sets": true, "update_set": true, "delete_set": true,
		"delete_workout": true, "create_custom_exercise": true, "set_profile": true, "undo_last_change": true,
	}
)

const (
	ScopeRead            = "gymlog:read"
	ScopeWrite           = "gymlog:write"
	AuthorizationCodeTTL = 5 * 60
	ConsentTTL           = 5 * 60
	JWKID                = "gymlog-rs256"
	AccessTokenTTLDef    = 3600
	RefreshTokenTTLDef   = 30 * 24 * 3600
)

type Service struct {
	Store    *database.Store
	Settings *config.Settings
	Accounts *accounts.Service
}

func New(store *database.Store, settings *config.Settings) *Service {
	return &Service{Store: store, Settings: settings, Accounts: accounts.New(store, settings)}
}

func (s *Service) Issuer() string { return s.Settings.BaseURL() + "/api/auth" }

func IsAllowedRedirectURI(value string) bool {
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

func IsPrivateHostname(hostname string) bool {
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

func IsPublicHTTPSURL(value string) bool {
	u, err := url.Parse(value)
	if err != nil {
		return false
	}
	if u.User != nil || u.Fragment != "" {
		return false
	}
	return u.Scheme == "https" && u.Host != "" && !IsPrivateHostname(u.Hostname())
}

func ParseRSAPrivateKey(pemText string) (*rsa.PrivateKey, error) {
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

func ParseRSAPublicKey(pemText string) (*rsa.PublicKey, error) {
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

func (s *Service) GetOrCreateJWK(ctx context.Context) (*sqlc.Jwk, error) {
	row, err := s.Store.GetJWKByID(ctx, JWKID)
	if err == nil {
		return &row, nil
	}
	if !database.IsNotFound(err) {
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
	now := time.Now().UTC()
	if err := s.Store.InsertJWKIgnoreConflict(ctx, sqlc.InsertJWKIgnoreConflictParams{
		ID: JWKID, PublicKey: pubPEM, PrivateKey: privPEM, CreatedAt: now,
		Alg: &alg, Crv: &crv,
	}); err != nil {
		return nil, err
	}
	stored, err := s.Store.GetJWKByID(ctx, JWKID)
	if err != nil {
		return nil, err
	}
	return &stored, nil
}

func JWKSDocument(row *sqlc.Jwk) map[string]any {
	key, err := ParseRSAPublicKey(row.PublicKey)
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
		return nil, &apperr.AuthError{Status: 401, Message: "Invalid access token.", Challenge: `Bearer error="invalid_token"`}
	}
	return map[string]any(claims), nil
}

func signJWT(claims jwt.MapClaims, row *sqlc.Jwk) (string, error) {
	key, err := ParseRSAPrivateKey(row.PrivateKey)
	if err != nil {
		return "", err
	}
	tok := jwt.NewWithClaims(jwt.SigningMethodRS256, claims)
	tok.Header["kid"] = row.ID
	return tok.SignedString(key)
}

func (s *Service) CreateAccessToken(ctx context.Context, user *sqlc.User, clientID string, scopes []string, resource string, sessionID, authCodeID, refreshID *string) (string, error) {
	row, err := s.GetOrCreateJWK(ctx)
	if err != nil {
		return "", err
	}
	now := time.Now().Unix()
	jti := uuid.NewString()
	if scopes == nil {
		scopes = []string{}
	}
	claims := jwt.MapClaims{
		"iss":       s.Issuer(),
		"aud":       resource,
		"sub":       user.ID,
		"email":     user.Email,
		"name":      user.Name,
		"scope":     strings.Join(scopes, " "),
		"client_id": clientID,
		"iat":       now,
		"exp":       now + int64(s.Settings.AccessTokenTTLSeconds),
		"jti":       jti,
	}
	token, err := signJWT(claims, row)
	if err != nil {
		return "", err
	}
	nowT := time.Now().UTC()
	exp := time.Unix(now+int64(s.Settings.AccessTokenTTLSeconds), 0).UTC()
	uid := user.ID
	resources := jsonString([]string{resource})
	scopesJSON := jsonString(scopes)
	if err := s.Store.InsertOAuthAccessToken(ctx, sqlc.InsertOAuthAccessTokenParams{
		ID: jti, Token: &token, ClientId: clientID, SessionId: sessionID,
		UserId: &uid, AuthorizationCodeId: authCodeID, Resources: &resources,
		RefreshId: refreshID, ExpiresAt: &exp, CreatedAt: &nowT, Scopes: scopesJSON,
	}); err != nil {
		return "", err
	}
	return token, nil
}

func (s *Service) CreateIDToken(ctx context.Context, user *sqlc.User, clientID string) (string, error) {
	row, err := s.GetOrCreateJWK(ctx)
	if err != nil {
		return "", err
	}
	now := time.Now().Unix()
	claims := jwt.MapClaims{
		"iss":            s.Issuer(),
		"sub":            user.ID,
		"aud":            clientID,
		"iat":            now,
		"exp":            now + int64(s.Settings.AccessTokenTTLSeconds),
		"email":          user.Email,
		"email_verified": user.EmailVerified,
		"name":           user.Name,
	}
	return signJWT(claims, row)
}

func (s *Service) verifyIssuerClaim(claims map[string]any) bool {
	iss, _ := claims["iss"].(string)
	return iss == s.Issuer() || iss == s.Settings.BaseURL()
}

func verifyJWTWithRow(tokenStr string, row *sqlc.Jwk, audience string) (jwt.MapClaims, error) {
	key, err := ParseRSAPublicKey(row.PublicKey)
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

func (s *Service) VerifyUserinfoToken(ctx context.Context, token string) (map[string]any, error) {
	row, err := s.GetOrCreateJWK(ctx)
	if err != nil {
		return nil, err
	}
	claims, err := verifyJWTWithRow(token, row, "")
	if err != nil {
		return nil, &apperr.AuthError{Status: 401, Message: "Invalid access token.", Challenge: `Bearer error="invalid_token"`}
	}
	sub, _ := claims["sub"].(string)
	jti, _ := claims["jti"].(string)
	if sub == "" || jti == "" || !s.verifyIssuerClaim(map[string]any(claims)) {
		return nil, &apperr.AuthError{Status: 401, Message: "Invalid access token.", Challenge: `Bearer error="invalid_token"`}
	}
	access, err := s.Store.GetOAuthAccessTokenByID(ctx, jti)
	if database.IsNotFound(err) || (err == nil && access.Revoked != nil) {
		return nil, &apperr.AuthError{Status: 401, Message: "Access token has been revoked.", Challenge: `Bearer error="invalid_token"`}
	}
	if err != nil {
		return nil, err
	}
	if access.ExpiresAt != nil && access.ExpiresAt.Before(time.Now().UTC()) {
		return nil, &apperr.AuthError{Status: 401, Message: "Access token has expired.", Challenge: `Bearer error="invalid_token"`}
	}
	user, err := s.Accounts.GetUserByID(ctx, sub)
	if err != nil {
		return nil, err
	}
	if user == nil || domain.BoolPtrValue(user.Banned) {
		return nil, &apperr.AuthError{Status: 401, Message: "Access token owner is not available.", Challenge: `Bearer error="invalid_token"`}
	}
	approval, err := s.Accounts.ApprovalStatus(ctx, user.ID)
	if err != nil {
		return nil, err
	}
	if approval != "" && approval != "approved" {
		return nil, &apperr.AuthError{Status: 401, Message: "Account is not approved.", Challenge: `Bearer error="invalid_token"`}
	}
	return map[string]any{
		"sub": user.ID, "email": user.Email, "email_verified": user.EmailVerified, "name": user.Name,
	}, nil
}

func (s *Service) CreateRefreshToken(ctx context.Context, user *sqlc.User, clientID string, scopes []string, resource string, sessionID, authCodeID *string) (string, *sqlc.OauthRefreshToken, error) {
	raw := security.NewToken(40)
	now := time.Now().UTC()
	exp := now.Add(time.Duration(s.Settings.RefreshTokenTTLSeconds) * time.Second)
	if scopes == nil {
		scopes = []string{}
	}
	resources := jsonString([]string{resource})
	scopesJSON := jsonString(scopes)
	row := sqlc.OauthRefreshToken{
		ID: uuid.NewString(), Token: security.SHA256Hex(raw), ClientId: clientID, SessionId: sessionID,
		UserId: user.ID, AuthorizationCodeId: authCodeID, Resources: &resources,
		ExpiresAt: &exp, CreatedAt: &now, Scopes: scopesJSON,
	}
	if err := s.Store.InsertOAuthRefreshToken(ctx, sqlc.InsertOAuthRefreshTokenParams{
		ID: row.ID, Token: row.Token, ClientId: row.ClientId, SessionId: row.SessionId,
		UserId: row.UserId, AuthorizationCodeId: row.AuthorizationCodeId, Resources: row.Resources,
		ExpiresAt: row.ExpiresAt, CreatedAt: row.CreatedAt, Scopes: row.Scopes,
	}); err != nil {
		return "", nil, err
	}
	return raw, &row, nil
}

func (s *Service) FindRefreshToken(ctx context.Context, raw string) (*sqlc.OauthRefreshToken, error) {
	row, err := s.Store.GetOAuthRefreshTokenByToken(ctx, security.SHA256Hex(raw))
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

func (s *Service) IssueAuthorizationCode(ctx context.Context, clientID, userID string, sessionID *string, redirectURI string, scopes, resources []string, codeChallenge, method string) (string, *sqlc.OauthAuthorizationCode, error) {
	raw := security.NewToken(32)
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
	scopesJSON := jsonString(scopes)
	resourcesJSON := jsonString(resources)
	row := sqlc.OauthAuthorizationCode{
		ID: security.SHA256Hex(raw), ClientId: clientID, UserId: userID, SessionId: sessionID,
		RedirectUri: redirectURI, Scopes: scopesJSON, Resources: &resourcesJSON,
		CodeChallenge: codeChallenge, CodeChallengeMethod: method,
		ExpiresAt: now.Add(AuthorizationCodeTTL * time.Second), CreatedAt: now,
	}
	if err := s.Store.InsertAuthorizationCode(ctx, sqlc.InsertAuthorizationCodeParams{
		ID: row.ID, ClientId: row.ClientId, UserId: row.UserId, SessionId: row.SessionId,
		RedirectUri: row.RedirectUri, Scopes: row.Scopes, Resources: row.Resources,
		CodeChallenge: row.CodeChallenge, CodeChallengeMethod: row.CodeChallengeMethod,
		ExpiresAt: row.ExpiresAt, CreatedAt: row.CreatedAt,
	}); err != nil {
		return "", nil, err
	}
	return raw, &row, nil
}

func PKCEChallenge(verifier string) string {
	sum := sha256.Sum256([]byte(verifier))
	return base64.RawURLEncoding.EncodeToString(sum[:])
}

func (s *Service) ConsumeAuthorizationCode(ctx context.Context, code, clientID, redirectURI string, codeVerifier *string) (*sqlc.OauthAuthorizationCode, error) {
	row, err := s.Store.GetAuthorizationCode(ctx, security.SHA256Hex(code))
	if database.IsNotFound(err) {
		return nil, apperr.Tool("INVALID_INPUT", "Authorization code is invalid or already used.")
	}
	if err != nil {
		return nil, err
	}
	if row.ConsumedAt != nil {
		return nil, apperr.Tool("INVALID_INPUT", "Authorization code is invalid or already used.")
	}
	if row.ExpiresAt.Before(time.Now().UTC()) {
		return nil, apperr.Tool("INVALID_INPUT", "Authorization code has expired.")
	}
	if row.ClientId != clientID || row.RedirectUri != redirectURI {
		return nil, apperr.Tool("INVALID_INPUT", "Authorization code does not match the request.")
	}
	if codeVerifier == nil || !security.ConstantTimeEqual(PKCEChallenge(*codeVerifier), row.CodeChallenge) {
		return nil, apperr.Tool("INVALID_INPUT", "PKCE verification failed.")
	}
	now := time.Now().UTC()
	row.ConsumedAt = &now
	if err := s.Store.ConsumeAuthorizationCode(ctx, sqlc.ConsumeAuthorizationCodeParams{ID: row.ID, ConsumedAt: &now}); err != nil {
		return nil, err
	}
	return &row, nil
}

func (s *Service) GetClient(ctx context.Context, clientID string) (*sqlc.OauthClient, error) {
	row, err := s.Store.GetOAuthClientByClientID(ctx, clientID)
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

func fetchCIMD(clientID string) (map[string]any, error) {
	if !IsPublicHTTPSURL(clientID) {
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
		if !ok || !IsAllowedRedirectURI(s) {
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
	if list, ok := v.([]string); ok {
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

func (s *Service) ResolveClient(ctx context.Context, clientID string) (*sqlc.OauthClient, error) {
	client, err := s.GetClient(ctx, clientID)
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
	name := jsonutil.AsString(metadata["client_name"])
	if len(name) > 200 {
		name = name[:200]
	}
	disabled, skip, pkce := false, false, true
	authMethod := "none"
	appType := "web"
	discovery := clientID
	redirects := strSliceFromAny(metadata["redirect_uris"])
	scopes := append([]string{}, OAuthScopes...)
	grantTypes := strSliceFromAny(metadata["grant_types"])
	responseTypes := strSliceFromAny(metadata["response_types"])
	scopesJSON := jsonString(scopes)
	redirectJSON := jsonString(redirects)
	grantJSON := jsonString(grantTypes)
	responseJSON := jsonString(responseTypes)
	params := sqlc.InsertOAuthClientParams{
		ID: uuid.NewString(), ClientId: clientID, ClientDiscoveryId: &discovery,
		Disabled: &disabled, SkipConsent: &skip, Scopes: &scopesJSON,
		CreatedAt: &now, UpdatedAt: &now, Name: &name, RedirectUris: redirectJSON,
		TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
		GrantTypes: &grantJSON, ResponseTypes: &responseJSON, RequirePKCE: &pkce,
	}
	if err := s.Store.InsertOAuthClient(ctx, params); err != nil {
		return nil, err
	}
	return s.GetClient(ctx, clientID)
}

func (s *Service) RequestedResources(resource string) ([]string, error) {
	if resource == "" {
		return []string{s.Settings.MCPResource()}, nil
	}
	var values []string
	for _, part := range strings.Split(resource, " ") {
		if p := strings.TrimSpace(part); p != "" {
			values = append(values, p)
		}
	}
	if len(values) > 1 {
		return nil, apperr.Tool("INVALID_INPUT", "Only one resource is supported.")
	}
	if len(values) == 0 {
		return []string{s.Settings.MCPResource()}, nil
	}
	return values, nil
}

func ValidateScopes(client *sqlc.OauthClient, scopes []string) ([]string, error) {
	allowed := map[string]bool{}
	clientScopes := jsonStrings(client.Scopes)
	if len(clientScopes) == 0 {
		for _, scope := range OAuthScopes {
			allowed[scope] = true
		}
	} else {
		for _, scope := range clientScopes {
			allowed[scope] = true
		}
	}
	known := map[string]bool{}
	for _, scope := range OAuthScopes {
		known[scope] = true
	}
	for _, scope := range scopes {
		if !known[scope] || !allowed[scope] {
			return nil, apperr.Tool("INVALID_INPUT", "Unknown or disallowed scope: "+scope)
		}
	}
	return scopes, nil
}

func (s *Service) HasConsent(ctx context.Context, userID, clientID string, scopes, resources []string) (bool, error) {
	uid := userID
	rows, err := s.Store.ListOAuthConsents(ctx, sqlc.ListOAuthConsentsParams{UserId: &uid, ClientId: clientID})
	if err != nil {
		return false, err
	}
	for _, row := range rows {
		if isStringSubset(scopes, jsonStrings(&row.Scopes)) && isStringSubset(resources, jsonStrings(row.Resources)) {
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
	for _, needle := range needles {
		if !set[needle] {
			return false
		}
	}
	return true
}

func (s *Service) SaveConsent(ctx context.Context, userID, clientID string, scopes, resources []string) error {
	uid := userID
	rows, err := s.Store.ListOAuthConsents(ctx, sqlc.ListOAuthConsentsParams{UserId: &uid, ClientId: clientID})
	if err != nil {
		return err
	}
	now := time.Now().UTC()
	if scopes == nil {
		scopes = []string{}
	}
	if resources == nil {
		resources = []string{}
	}
	scopesJSON := jsonString(scopes)
	resourcesJSON := jsonString(resources)
	if len(rows) > 0 {
		row := rows[0]
		return s.Store.UpdateOAuthConsent(ctx, sqlc.UpdateOAuthConsentParams{
			ID: row.ID, Scopes: scopesJSON, Resources: &resourcesJSON, UpdatedAt: &now,
		})
	}
	return s.Store.InsertOAuthConsent(ctx, sqlc.InsertOAuthConsentParams{
		ID: uuid.NewString(), ClientId: clientID, UserId: &uid,
		Scopes: scopesJSON, Resources: &resourcesJSON, CreatedAt: &now, UpdatedAt: &now,
	})
}

func (s *Service) EnsureResources(ctx context.Context) error {
	now := time.Now().UTC()
	items := []struct{ identifier, name string }{
		{s.Settings.MCPResource(), "Gymlog MCP"},
		{s.Settings.APIResource(), "Gymlog sync API"},
	}
	for _, item := range items {
		_, err := s.Store.GetOAuthResourceByIdentifier(ctx, item.identifier)
		if err == nil {
			continue
		}
		if !database.IsNotFound(err) {
			return err
		}
		ttlA := s.Settings.AccessTokenTTLSeconds
		ttlR := s.Settings.RefreshTokenTTLSeconds
		disabled := false
		policy := 1
		allowed := jsonString(MCPScopes)
		if err := s.Store.InsertOAuthResource(ctx, sqlc.InsertOAuthResourceParams{
			ID: uuid.NewString(), Identifier: item.identifier, Name: item.name,
			AccessTokenTtl: &ttlA, RefreshTokenTtl: &ttlR, AllowedScopes: &allowed,
			Disabled: &disabled, PolicyVersion: &policy, CreatedAt: &now, UpdatedAt: &now,
		}); err != nil {
			return err
		}
	}
	return nil
}

type Identity struct {
	UserID   string
	Scopes   []string
	Claims   map[string]any
	ClientID string
}

func (s *Service) VerifyAccessToken(ctx context.Context, token, audience string, requiredScopes []string) (*Identity, error) {
	if _, err := decodeUnverified(token); err != nil {
		return nil, err
	}
	metadataChallenge := `Bearer error="invalid_token", resource_metadata="` + s.Settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
	rowKey, err := s.GetOrCreateJWK(ctx)
	if err != nil {
		return nil, err
	}
	claims, err := verifyJWTWithRow(token, rowKey, audience)
	if err != nil {
		return nil, &apperr.AuthError{Status: 401, Message: "Invalid access token.", Challenge: metadataChallenge}
	}
	claimMap := map[string]any(claims)
	sub, _ := claimMap["sub"].(string)
	jti, _ := claimMap["jti"].(string)
	if sub == "" || jti == "" || !s.verifyIssuerClaim(claimMap) {
		return nil, &apperr.AuthError{Status: 401, Message: "Invalid access token.", Challenge: metadataChallenge}
	}
	access, err := s.Store.GetOAuthAccessTokenByID(ctx, jti)
	if database.IsNotFound(err) || (err == nil && access.Revoked != nil) {
		return nil, &apperr.AuthError{Status: 401, Message: "Access token has been revoked.", Challenge: `Bearer error="invalid_token"`}
	}
	if err != nil {
		return nil, err
	}
	if access.ExpiresAt != nil && access.ExpiresAt.Before(time.Now().UTC()) {
		return nil, &apperr.AuthError{Status: 401, Message: "Access token has expired.", Challenge: `Bearer error="invalid_token"`}
	}
	user, err := s.Accounts.GetUserByID(ctx, sub)
	if err != nil {
		return nil, err
	}
	if user == nil || domain.BoolPtrValue(user.Banned) {
		return nil, &apperr.AuthError{Status: 401, Message: "Access token owner is not available.", Challenge: `Bearer error="invalid_token"`}
	}
	approval, err := s.Accounts.ApprovalStatus(ctx, user.ID)
	if err != nil {
		return nil, err
	}
	if approval != "" && approval != "approved" {
		return nil, &apperr.AuthError{Status: 401, Message: "Account is not approved.", Challenge: `Bearer error="invalid_token"`}
	}
	scopeStr, _ := claimMap["scope"].(string)
	scopes := strings.Fields(scopeStr)
	for _, required := range requiredScopes {
		found := false
		for _, scope := range scopes {
			if scope == required {
				found = true
				break
			}
		}
		if !found {
			return nil, &apperr.AuthError{
				Status: 403, Message: "Missing required scope " + required,
				Challenge: `Bearer error="insufficient_scope", scope="` + required + `"`,
			}
		}
	}
	return &Identity{UserID: user.ID, Scopes: scopes, Claims: claimMap, ClientID: access.ClientId}, nil
}

func (s *Service) RevokeAccessToken(ctx context.Context, token string) error {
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
	jti := jsonutil.AsString(claims["jti"])
	if jti == "" {
		return nil
	}
	now := time.Now().UTC()
	return s.Store.RevokeOAuthAccessToken(ctx, sqlc.RevokeOAuthAccessTokenParams{ID: jti, Revoked: &now})
}

func (s *Service) AuthorizationMetadata() map[string]any {
	base := s.Settings.BaseURL()
	return map[string]any{
		"issuer":                                s.Issuer(),
		"authorization_endpoint":                base + "/api/auth/oauth2/authorize",
		"token_endpoint":                        base + "/api/auth/oauth2/token",
		"jwks_uri":                              base + "/api/auth/jwks",
		"userinfo_endpoint":                     base + "/api/auth/oauth2/userinfo",
		"revocation_endpoint":                   base + "/api/auth/oauth2/revoke",
		"response_types_supported":              []string{"code"},
		"grant_types_supported":                 []string{"authorization_code", "refresh_token"},
		"code_challenge_methods_supported":      []string{"S256"},
		"token_endpoint_auth_methods_supported": []string{"none"},
		"scopes_supported":                      append([]string{}, OAuthScopes...),
		"resource_indicators_supported":         true,
		"response_modes_supported":              []string{"query"},
		"subject_types_supported":               []string{"public"},
		"id_token_signing_alg_values_supported": []string{"RS256"},
	}
}

func (s *Service) ProtectedResourceMetadata(resource string) map[string]any {
	return map[string]any{
		"resource":                 resource,
		"authorization_servers":    []string{s.Issuer()},
		"bearer_methods_supported": []string{"header"},
		"scopes_supported":         append([]string{}, MCPScopes...),
	}
}

func OAuthErrorRedirect(redirectURI, errorCode, description, state string) string {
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

func OAuthSuccessRedirect(redirectURI, code, state string) string {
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

func RequiredScopeForMCPRequest(body any) string {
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
		method := jsonutil.AsString(msg["method"])
		if method == "tools/list" {
			needsRead = true
		}
		if method == "tools/call" {
			params, _ := msg["params"].(map[string]any)
			name := jsonutil.AsString(params["name"])
			if WriteTools[name] {
				return ScopeWrite
			}
			needsRead = true
		}
	}
	if needsRead {
		return ScopeRead
	}
	return ""
}

// JSON column helpers.

func jsonString(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}

func jsonStrings(v *string) []string {
	if v == nil || *v == "" {
		return nil
	}
	var out []string
	if err := json.Unmarshal([]byte(*v), &out); err != nil {
		return nil
	}
	return out
}

func jsonStringsValue(v string) []string {
	if v == "" {
		return nil
	}
	var out []string
	if err := json.Unmarshal([]byte(v), &out); err != nil {
		return nil
	}
	return out
}
