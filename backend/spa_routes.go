package main

import (
	"errors"
	"net/http"
	"unicode/utf8"
)

func handleSPAExchange(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	code := payloadString(payload, "code")
	verifier := payloadString(payload, "code_verifier")
	clientID := payloadString(payload, "client_id")
	redirectURI := payloadString(payload, "redirect_uri")
	if code == "" || utf8.RuneCountInString(verifier) < 43 || utf8.RuneCountInString(verifier) > 128 || clientID == "" || redirectURI == "" {
		jsonError(w, 400, "INVALID_INPUT", "Invalid token request.")
		return nil
	}
	keys := []string{
		ipRateLimitKey("token", clientIP(r)),
		tokenRateLimitKey("token", hashIdentifier(settings.BetterAuthSecret, code)),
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
	result, err := grantAuthorizationCode(tx, code, clientID, redirectURI, verifier, settings)
	if err != nil {
		tx.Rollback()
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		var te *ToolError
		if errors.As(err, &te) {
			oauthError(w, "invalid_grant", te.Message, 400)
			return nil
		}
		return err
	}
	if err := resetRateLimit(tx, keys); err != nil {
		tx.Rollback()
		return err
	}
	if err := tx.Commit().Error; err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, 200, result)
	return nil
}

func handleSPARefresh(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	payload, err := readJSONMap(r)
	if err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	raw := payloadString(payload, "refresh_token")
	clientID := payloadString(payload, "client_id")
	if raw == "" || clientID == "" {
		jsonError(w, 400, "INVALID_INPUT", "refresh_token and client_id are required.")
		return nil
	}
	keys := []string{
		ipRateLimitKey("token", clientIP(r)),
		tokenRateLimitKey("token", hashIdentifier(settings.BetterAuthSecret, raw)),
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
	result, err := grantRefreshToken(tx, raw, clientID, settings)
	if err != nil {
		tx.Rollback()
		if err := recordRateLimitHit(DB, keys, 0); err != nil {
			return err
		}
		var te *ToolError
		if errors.As(err, &te) {
			oauthError(w, "invalid_grant", te.Message, 400)
			return nil
		}
		return err
	}
	if err := resetRateLimit(tx, keys); err != nil {
		tx.Rollback()
		return err
	}
	if err := tx.Commit().Error; err != nil {
		return err
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, 200, result)
	return nil
}
