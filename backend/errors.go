package main

import (
	"fmt"
	"net/http"
)

type ToolError struct {
	Code       string
	Message    string
	Hint       string
	Candidates any
}

func (e *ToolError) Error() string { return e.Message }

func (e *ToolError) ToJSON() map[string]any {
	errObj := map[string]any{"code": e.Code, "message": e.Message}
	if e.Hint != "" {
		errObj["hint"] = e.Hint
	}
	payload := map[string]any{"ok": false, "error": errObj}
	if e.Candidates != nil {
		if s, ok := e.Candidates.([]any); !ok || len(s) > 0 {
			payload["candidates"] = e.Candidates
		}
	}
	return payload
}

func toolErr(code, message string, opts ...func(*ToolError)) *ToolError {
	e := &ToolError{Code: code, Message: message}
	for _, opt := range opts {
		opt(e)
	}
	return e
}

func withHint(h string) func(*ToolError) {
	return func(e *ToolError) { e.Hint = h }
}

func withCandidates(c any) func(*ToolError) {
	return func(e *ToolError) { e.Candidates = c }
}

type ApiAuthError struct {
	Status    int
	Message   string
	Challenge string
}

func (e *ApiAuthError) Error() string { return e.Message }

func errorResult(err error) map[string]any {
	if te, ok := err.(*ToolError); ok {
		return te.ToJSON()
	}
	msg := "Unknown error"
	if err != nil && err.Error() != "" {
		msg = err.Error()
	}
	return map[string]any{
		"ok":    false,
		"error": map[string]any{"code": "INTERNAL", "message": msg},
	}
}

func writeToolError(w http.ResponseWriter, err error) {
	if ae, ok := err.(*ApiAuthError); ok {
		status := ae.Status
		code := "UNAUTHORIZED"
		if status == 403 {
			code = "FORBIDDEN"
		}
		if ae.Challenge != "" {
			w.Header().Set("WWW-Authenticate", ae.Challenge)
		}
		jsonError(w, status, code, ae.Message)
		return
	}
	if te, ok := err.(*ToolError); ok {
		status := 400
		if te.Code == "WORKOUT_ID_CONFLICT" || te.Code == "SET_ID_CONFLICT" {
			status = 409
		}
		jsonError(w, status, te.Code, te.Message)
		return
	}
	msg := "Unknown error"
	if err != nil && err.Error() != "" {
		msg = err.Error()
	}
	jsonError(w, 500, "INTERNAL", fmt.Sprintf("Internal server error: %s", msg))
}
