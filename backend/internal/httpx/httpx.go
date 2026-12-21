package httpx

import (
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"strings"

	"gymlog/internal/jsonutil"
)

func WriteJSON(w http.ResponseWriter, status int, v any) {
	body := jsonutil.Marshal(v)
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_, _ = w.Write([]byte(body))
}

func JSONError(w http.ResponseWriter, status int, code, message string) {
	WriteJSON(w, status, map[string]any{
		"ok": false,
		"error": map[string]any{
			"code":    code,
			"message": message,
		},
	})
}

func OAuthError(w http.ResponseWriter, errorCode, description string, status int) {
	w.Header().Set("Cache-Control", "no-store")
	WriteJSON(w, status, map[string]any{
		"error":             errorCode,
		"error_description": description,
	})
}

func ReadJSONMap(r *http.Request) (map[string]any, error) {
	body, err := io.ReadAll(io.LimitReader(r.Body, 16*1024*1024))
	if err != nil {
		return nil, err
	}
	var out map[string]any
	if err := json.Unmarshal(body, &out); err != nil {
		return nil, err
	}
	return out, nil
}

func ContentTypeIsJSON(r *http.Request) bool {
	return strings.Contains(strings.ToLower(r.Header.Get("Content-Type")), "application/json")
}

func ParseForm(r *http.Request) url.Values {
	_ = r.ParseForm()
	return r.PostForm
}

func Redirect302(w http.ResponseWriter, location string) {
	w.Header().Set("Location", location)
	w.WriteHeader(302)
}

func FormOrJSON(r *http.Request) (map[string]any, error) {
	if ContentTypeIsJSON(r) {
		return ReadJSONMap(r)
	}
	form := ParseForm(r)
	out := map[string]any{}
	for k, vals := range form {
		if len(vals) > 0 {
			out[k] = vals[0]
		}
	}
	return out, nil
}

func PayloadString(payload map[string]any, key string) string {
	v, ok := payload[key]
	if !ok || v == nil {
		return ""
	}
	if s, ok := v.(string); ok {
		return s
	}
	return jsonutil.AsString(v)
}
