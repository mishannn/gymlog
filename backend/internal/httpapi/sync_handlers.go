package httpapi

import (
	"encoding/json"
	"io"
	"net/http"
	"strconv"
	"strings"

	"gymlog/internal/apperr"
	"gymlog/internal/httpx"
	"gymlog/internal/oauth"
	"gymlog/internal/services"
	"gymlog/internal/syncsvc"
)

func (s *Server) authenticateAPI(r *http.Request, audience string, requiredScopes []string) (*oauth.Identity, error) {
	header := r.Header.Get("Authorization")
	if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
		return nil, &apperr.AuthError{Status: 401, Message: "Bearer access token required.", Challenge: "Bearer"}
	}
	token := strings.TrimSpace(header[7:])
	if token == "" {
		return nil, &apperr.AuthError{Status: 401, Message: "Empty access token.", Challenge: "Bearer"}
	}
	return s.Services.OAuth.VerifyAccessToken(r.Context(), token, audience, requiredScopes)
}

func (s *Server) handleSyncGet(w http.ResponseWriter, r *http.Request) error {
	identity, err := s.authenticateAPI(r, s.Settings.APIResource(), []string{oauth.ScopeRead})
	if err != nil {
		return err
	}
	state, err := s.Services.Sync.GetFullSyncState(r.Context(), identity.UserID)
	if err != nil {
		return err
	}
	httpx.WriteJSON(w, 200, state)
	return nil
}

func (s *Server) handleSyncPost(w http.ResponseWriter, r *http.Request) error {
	ctx := r.Context()
	settings := s.Settings
	if lengthHeader := r.Header.Get("Content-Length"); lengthHeader != "" {
		if n, err := strconv.Atoi(lengthHeader); err == nil && n > settings.MaxSyncPayloadBytes {
			httpx.JSONError(w, 413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
			return nil
		}
	}
	identity, err := s.authenticateAPI(r, settings.APIResource(), []string{oauth.ScopeWrite})
	if err != nil {
		return err
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, int64(settings.MaxSyncPayloadBytes)+1))
	if err != nil {
		return err
	}
	if len(raw) > settings.MaxSyncPayloadBytes {
		httpx.JSONError(w, 413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
		return nil
	}
	var anyPayload any
	if err := json.Unmarshal(raw, &anyPayload); err != nil {
		httpx.JSONError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	payload, ok := anyPayload.(map[string]any)
	if !ok {
		return apperr.Tool("INVALID_INPUT", "Invalid JSON body.")
	}
	if err := syncsvc.ValidateShape(payload); err != nil {
		return err
	}
	var state map[string]any
	err = s.Services.InTx(ctx, func(tx *services.Set) error {
		var e error
		state, e = tx.Sync.SyncAll(ctx, identity.UserID, payload)
		return e
	})
	if err != nil {
		return err
	}
	httpx.WriteJSON(w, 200, state)
	return nil
}
