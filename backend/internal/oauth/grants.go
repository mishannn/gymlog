package oauth

import (
	"context"
	"encoding/json"
	"strings"
	"time"

	"github.com/google/uuid"

	"gymlog/internal/apperr"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
)

func (s *Service) GrantAuthorizationCode(ctx context.Context, code, clientID, redirectURI, codeVerifier string) (map[string]any, error) {
	client, err := s.GetClient(ctx, clientID)
	if err != nil {
		return nil, err
	}
	if client == nil || boolVal(client.Disabled) || !clientSupportsGrant(client, "authorization_code") {
		return nil, apperr.Tool("INVALID_CLIENT", "Unknown client.")
	}
	verifier := codeVerifier
	row, err := s.ConsumeAuthorizationCode(ctx, code, clientID, redirectURI, &verifier)
	if err != nil {
		return nil, err
	}
	user, err := s.Accounts.GetUserByID(ctx, row.UserId)
	if err != nil {
		return nil, err
	}
	if user == nil {
		return nil, apperr.Tool("INVALID_GRANT", "The account is not available.")
	}
	ok, err := s.Accounts.UserMaySignIn(ctx, user)
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, apperr.Tool("INVALID_GRANT", "The account is not available.")
	}
	resource := ""
	resources := jsonStrings(row.Resources)
	if len(resources) > 0 {
		resource = resources[0]
	} else {
		resource = s.Settings.MCPResource()
	}
	scopes := append([]string{}, jsonStringsValue(row.Scopes)...)
	access, err := s.CreateAccessToken(ctx, user, clientID, scopes, resource, row.SessionId, &row.ID, nil)
	if err != nil {
		return nil, err
	}
	payload := map[string]any{
		"access_token": access,
		"token_type":   "Bearer",
		"expires_in":   s.Settings.AccessTokenTTLSeconds,
		"scope":        joinScopes(scopes),
	}
	if containsString(scopes, "openid") {
		idToken, err := s.CreateIDToken(ctx, user, clientID)
		if err != nil {
			return nil, err
		}
		payload["id_token"] = idToken
	}
	if containsString(scopes, "offline_access") && clientSupportsGrant(client, "refresh_token") {
		refresh, _, err := s.CreateRefreshToken(ctx, user, clientID, scopes, resource, row.SessionId, &row.ID)
		if err != nil {
			return nil, err
		}
		payload["refresh_token"] = refresh
	}
	return payload, nil
}

func joinScopes(scopes []string) string { return strings.Join(scopes, " ") }

func newUUID() string { return uuid.NewString() }

func containsString(list []string, v string) bool {
	for _, s := range list {
		if s == v {
			return true
		}
	}
	return false
}

func boolVal(v *bool) bool { return v != nil && *v }

// clientSupportsGrant reports whether the client registered the given grant
// type. Clients without a stored grantTypes list (legacy rows) are treated as
// supporting the grants Gymlog issues.
func clientSupportsGrant(client *sqlc.OauthClient, grant string) bool {
	if client == nil {
		return false
	}
	grants := jsonStrings(client.GrantTypes)
	if len(grants) == 0 {
		return true
	}
	return containsString(grants, grant)
}

func (s *Service) GrantRefreshToken(ctx context.Context, refreshToken, clientID string) (map[string]any, error) {
	client, err := s.GetClient(ctx, clientID)
	if err != nil {
		return nil, err
	}
	if client == nil || boolVal(client.Disabled) {
		return nil, apperr.Tool("INVALID_CLIENT", "Unknown client.")
	}
	if !clientSupportsGrant(client, "refresh_token") {
		return nil, apperr.Tool("INVALID_CLIENT", "The client is not allowed to use refresh tokens.")
	}
	row, err := s.FindRefreshToken(ctx, refreshToken)
	if err != nil {
		return nil, err
	}
	if row == nil || row.ClientId != clientID {
		return nil, apperr.Tool("INVALID_GRANT", "The refresh token is invalid.")
	}
	now := time.Now().UTC()
	if row.RotationReplayResponse != nil && *row.RotationReplayResponse != "" && row.RotationReplayExpiresAt != nil {
		if row.RotationReplayExpiresAt.After(now) {
			var replayed map[string]any
			if err := json.Unmarshal([]byte(*row.RotationReplayResponse), &replayed); err == nil {
				return replayed, nil
			}
		}
	}
	if row.Revoked != nil {
		return nil, apperr.Tool("INVALID_GRANT", "The refresh token is invalid.")
	}
	if row.ExpiresAt != nil && !row.ExpiresAt.After(now) {
		return nil, apperr.Tool("INVALID_GRANT", "The refresh token has expired.")
	}
	user, err := s.Accounts.GetUserByID(ctx, row.UserId)
	if err != nil {
		return nil, err
	}
	if user == nil {
		return nil, apperr.Tool("INVALID_GRANT", "The account is not available.")
	}
	ok, err := s.Accounts.UserMaySignIn(ctx, user)
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, apperr.Tool("INVALID_GRANT", "The account is not available.")
	}
	resource := ""
	resources := jsonStrings(row.Resources)
	if len(resources) > 0 {
		resource = resources[0]
	} else {
		resource = s.Settings.MCPResource()
	}
	scopes := append([]string{}, jsonStringsValue(row.Scopes)...)
	access, err := s.CreateAccessToken(ctx, user, clientID, scopes, resource, row.SessionId, nil, &row.ID)
	if err != nil {
		return nil, err
	}
	refresh, _, err := s.CreateRefreshToken(ctx, user, clientID, scopes, resource, row.SessionId, nil)
	if err != nil {
		return nil, err
	}
	payload := map[string]any{
		"access_token":  access,
		"token_type":    "Bearer",
		"expires_in":    s.Settings.AccessTokenTTLSeconds,
		"scope":         joinScopes(scopes),
		"refresh_token": refresh,
	}
	replay := jsonutil.Marshal(payload)
	replayExpires := now.Add(60 * time.Second)
	if err := s.Store.RotateOAuthRefreshToken(ctx, sqlc.RotateOAuthRefreshTokenParams{
		ID: row.ID, Revoked: &now, RotatedAt: &now,
		RotationReplayResponse: &replay, RotationReplayExpiresAt: &replayExpires,
	}); err != nil {
		return nil, err
	}
	return payload, nil
}

// ProvisionClients idempotently creates known resources, public clients and links.
func (s *Service) ProvisionClients(ctx context.Context, base string) (int, int, int, error) {
	base = strings.TrimRight(base, "/")
	now := time.Now().UTC()
	resources := []struct{ identifier, name string }{
		{base + "/mcp", "Gymlog MCP"},
		{base + "/api", "Gymlog sync API"},
	}
	for _, item := range resources {
		_, err := s.Store.GetOAuthResourceByIdentifier(ctx, item.identifier)
		ttlA, ttlR, policy := AccessTokenTTLDef, RefreshTokenTTLDef, 1
		allowed := jsonString(MCPScopes)
		if database.IsNotFound(err) {
			disabled := false
			if err := s.Store.InsertOAuthResource(ctx, sqlc.InsertOAuthResourceParams{
				ID: newUUID(), Identifier: item.identifier, Name: item.name,
				AccessTokenTtl: &ttlA, RefreshTokenTtl: &ttlR, AllowedScopes: &allowed,
				Disabled: &disabled, PolicyVersion: &policy, CreatedAt: &now, UpdatedAt: &now,
			}); err != nil {
				return 0, 0, 0, err
			}
		} else if err != nil {
			return 0, 0, 0, err
		} else {
			if err := s.Store.UpdateOAuthResourceProvision(ctx, sqlc.UpdateOAuthResourceProvisionParams{
				Identifier: item.identifier, Name: item.name, AccessTokenTtl: &ttlA,
				RefreshTokenTtl: &ttlR, AllowedScopes: &allowed, PolicyVersion: &policy,
				UpdatedAt: &now,
			}); err != nil {
				return 0, 0, 0, err
			}
		}
	}
	clients := []struct {
		id, clientID, name string
		redirects          []string
	}{
		{
			"client_gymlog_spa", "gymlog-spa", "Gymlog SPA",
			[]string{
				"https://mishannn.github.io/gymlog/oauth/callback",
				"http://localhost:5173/oauth/callback",
			},
		},
		{
			"client_gymlog_agent", "gymlog-agent", "Gymlog Agent",
			[]string{"https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"},
		},
	}
	scopes := append([]string{}, OAuthScopes...)
	scopesJSON := jsonString(scopes)
	for _, item := range clients {
		_, err := s.Store.GetOAuthClientByClientID(ctx, item.clientID)
		name := item.name
		if database.IsNotFound(err) {
			disabled, skip, pkce := false, false, true
			authMethod, appType := "none", "web"
			redirectJSON := jsonString(item.redirects)
			grantJSON := jsonString([]string{"authorization_code", "refresh_token"})
			responseJSON := jsonString([]string{"code"})
			if err := s.Store.InsertOAuthClient(ctx, sqlc.InsertOAuthClientParams{
				ID: item.id, ClientId: item.clientID, Name: &name, RedirectUris: redirectJSON,
				Scopes: &scopesJSON, TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
				GrantTypes: &grantJSON, ResponseTypes: &responseJSON, RequirePKCE: &pkce,
				Disabled: &disabled, SkipConsent: &skip, CreatedAt: &now, UpdatedAt: &now,
			}); err != nil {
				return 0, 0, 0, err
			}
		} else if err != nil {
			return 0, 0, 0, err
		} else {
			redirectJSON := jsonString(item.redirects)
			if err := s.Store.UpdateOAuthClient(ctx, sqlc.UpdateOAuthClientParams{
				ClientId: item.clientID, Name: &name, RedirectUris: redirectJSON,
				Scopes: &scopesJSON, UpdatedAt: &now,
			}); err != nil {
				return 0, 0, 0, err
			}
		}
	}
	links := 0
	for _, client := range clients {
		for _, res := range resources {
			_, err := s.Store.GetOAuthClientResource(ctx, sqlc.GetOAuthClientResourceParams{
				ClientId: client.clientID, ResourceId: res.identifier,
			})
			if database.IsNotFound(err) {
				if err := s.Store.InsertOAuthClientResource(ctx, sqlc.InsertOAuthClientResourceParams{
					ID: newUUID(), ClientId: client.clientID, ResourceId: res.identifier, CreatedAt: &now,
				}); err != nil {
					return 0, 0, 0, err
				}
				links++
			} else if err != nil {
				return 0, 0, 0, err
			}
		}
	}
	return len(resources), len(clients), links, nil
}
