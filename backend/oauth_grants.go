package main

import (
	"encoding/json"

	"time"

	"gorm.io/gorm"
)

func grantAuthorizationCode(db *gorm.DB, code, clientID, redirectURI, codeVerifier string, settings *Settings) (map[string]any, error) {
	client, err := getClient(db, clientID)
	if err != nil {
		return nil, err
	}
	if client == nil || boolPtrValue(client.Disabled) {
		return nil, toolErr("INVALID_CLIENT", "Unknown client.")
	}
	verifier := codeVerifier
	row, err := consumeAuthorizationCode(db, code, clientID, redirectURI, &verifier)
	if err != nil {
		return nil, err
	}
	user, err := getUser(db, row.UserID)
	if err != nil {
		return nil, err
	}
	if user == nil {
		return nil, toolErr("INVALID_GRANT", "The account is not available.")
	}
	ok, err := userMaySignIn(db, user)
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, toolErr("INVALID_GRANT", "The account is not available.")
	}
	resource := ""
	if len(row.Resources) > 0 {
		resource = row.Resources[0]
	} else {
		resource = settings.MCPResource()
	}
	scopes := append([]string{}, row.Scopes...)
	access, err := createAccessToken(db, user, clientID, scopes, resource, row.SessionID, &row.ID, nil, settings)
	if err != nil {
		return nil, err
	}
	payload := map[string]any{
		"access_token": access,
		"token_type":   "Bearer",
		"expires_in":   settings.AccessTokenTTLSeconds,
		"scope":        joinScopes(scopes),
	}
	if containsString(scopes, "openid") {
		idToken, err := createIDToken(db, user, clientID, settings)
		if err != nil {
			return nil, err
		}
		payload["id_token"] = idToken
	}
	if containsString(scopes, "offline_access") {
		refresh, _, err := createRefreshToken(db, user, clientID, scopes, resource, row.SessionID, &row.ID, settings)
		if err != nil {
			return nil, err
		}
		payload["refresh_token"] = refresh
	}
	return payload, nil
}

func joinScopes(scopes []string) string {
	out := ""
	for i, s := range scopes {
		if i > 0 {
			out += " "
		}
		out += s
	}
	return out
}

func grantRefreshToken(db *gorm.DB, refreshToken, clientID string, settings *Settings) (map[string]any, error) {
	client, err := getClient(db, clientID)
	if err != nil {
		return nil, err
	}
	if client == nil || boolPtrValue(client.Disabled) {
		return nil, toolErr("INVALID_CLIENT", "Unknown client.")
	}
	row, err := findRefreshToken(db, refreshToken)
	if err != nil {
		return nil, err
	}
	if row == nil || row.ClientID != clientID {
		return nil, toolErr("INVALID_GRANT", "The refresh token is invalid.")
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
		return nil, toolErr("INVALID_GRANT", "The refresh token is invalid.")
	}
	if row.ExpiresAt != nil && !row.ExpiresAt.After(now) {
		return nil, toolErr("INVALID_GRANT", "The refresh token has expired.")
	}
	user, err := getUser(db, row.UserID)
	if err != nil {
		return nil, err
	}
	if user == nil {
		return nil, toolErr("INVALID_GRANT", "The account is not available.")
	}
	ok, err := userMaySignIn(db, user)
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, toolErr("INVALID_GRANT", "The account is not available.")
	}
	resource := ""
	if len(row.Resources) > 0 {
		resource = row.Resources[0]
	} else {
		resource = settings.MCPResource()
	}
	scopes := append([]string{}, row.Scopes...)
	access, err := createAccessToken(db, user, clientID, scopes, resource, row.SessionID, nil, &row.ID, settings)
	if err != nil {
		return nil, err
	}
	refresh, _, err := createRefreshToken(db, user, clientID, scopes, resource, row.SessionID, nil, settings)
	if err != nil {
		return nil, err
	}
	payload := map[string]any{
		"access_token":  access,
		"token_type":    "Bearer",
		"expires_in":    settings.AccessTokenTTLSeconds,
		"scope":         joinScopes(scopes),
		"refresh_token": refresh,
	}
	replay := marshalJSON(payload)
	replayExpires := now.Add(60 * time.Second)
	row.Revoked = &now
	row.RotatedAt = &now
	row.RotationReplayResponse = &replay
	row.RotationReplayExpiresAt = &replayExpires
	if err := db.Model(&OauthRefreshToken{}).Where("id = ?", row.ID).Updates(map[string]any{
		"revoked": row.Revoked, "rotatedAt": now, "rotationReplayResponse": replay,
		"rotationReplayExpiresAt": replayExpires,
	}).Error; err != nil {
		return nil, err
	}
	return payload, nil
}
