package main

import (
	"net/http"
	"strings"

	"gorm.io/gorm"
)

func authenticateAPI(r *http.Request, db *gorm.DB, audience string, requiredScopes []string) (*OAuthIdentity, error) {
	settings := getSettings()
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
		return nil, &ApiAuthError{Status: 401, Message: "Bearer access token required.", Challenge: "Bearer"}
	}
	token := strings.TrimSpace(header[7:])
	if token == "" {
		return nil, &ApiAuthError{Status: 401, Message: "Empty access token.", Challenge: "Bearer"}
	}
	return verifyAccessToken(db, token, audience, requiredScopes, settings)
}
