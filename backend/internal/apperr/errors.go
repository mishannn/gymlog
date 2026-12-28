package apperr

import (
	"errors"
	"net/http"
)

// ToolError is a user-facing domain error with a stable machine code.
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

type Option func(*ToolError)

func Tool(code, message string, opts ...Option) *ToolError {
	e := &ToolError{Code: code, Message: message}
	for _, opt := range opts {
		opt(e)
	}
	return e
}

func WithHint(h string) Option { return func(e *ToolError) { e.Hint = h } }

func WithCandidates(c any) Option { return func(e *ToolError) { e.Candidates = c } }

// AuthError carries HTTP auth failure details for Bearer/API handlers.
type AuthError struct {
	Status    int
	Message   string
	Challenge string
}

func (e *AuthError) Error() string { return e.Message }

func Auth(err error) (*AuthError, bool) {
	var ae *AuthError
	if errors.As(err, &ae) {
		return ae, true
	}
	return nil, false
}

func ToolErr(err error) (*ToolError, bool) {
	var te *ToolError
	if errors.As(err, &te) {
		return te, true
	}
	return nil, false
}

func ErrorResult(err error) map[string]any {
	if te, ok := ToolErr(err); ok {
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

// HTTPStatus maps a domain error to the HTTP status used by JSON routes.
func HTTPStatus(err error) (status int, code string, message string) {
	var he *HTTPError
	if errors.As(err, &he) {
		return he.Status, he.Code, he.Message
	}
	if ae, ok := Auth(err); ok {
		status = ae.Status
		code = "UNAUTHORIZED"
		if status == http.StatusForbidden {
			code = "FORBIDDEN"
		}
		return status, code, ae.Message
	}
	if te, ok := ToolErr(err); ok {
		status = http.StatusBadRequest
		if te.Code == "WORKOUT_ID_CONFLICT" || te.Code == "SET_ID_CONFLICT" ||
			te.Code == "MEAL_ID_CONFLICT" || te.Code == "MEAL_ITEM_ID_CONFLICT" ||
			te.Code == "FOOD_ITEM_ID_CONFLICT" {
			status = http.StatusConflict
		}
		return status, te.Code, te.Message
	}
	return http.StatusInternalServerError, "INTERNAL", "Internal server error."
}

// HTTPError is an explicit status-bearing API error.
type HTTPError struct {
	Status  int
	Code    string
	Message string
}

func (e *HTTPError) Error() string { return e.Message }

func NewHTTP(status int, code, message string) *HTTPError {
	return &HTTPError{Status: status, Code: code, Message: message}
}
