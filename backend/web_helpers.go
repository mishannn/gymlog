package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"

	"gorm.io/gorm"
)

type AppHandler func(w http.ResponseWriter, r *http.Request) error

func wrapHandler(h AppHandler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if err := h(w, r); err != nil {
			writeRouteError(w, err)
		}
	}
}

func writeRouteError(w http.ResponseWriter, err error) {
	var ae *ApiAuthError
	if errors.As(err, &ae) {
		code := "UNAUTHORIZED"
		status := ae.Status
		if status == 403 {
			code = "FORBIDDEN"
		}
		if ae.Challenge != "" {
			w.Header().Set("WWW-Authenticate", ae.Challenge)
		}
		jsonError(w, status, code, ae.Message)
		return
	}
	var te *ToolError
	if errors.As(err, &te) {
		status := 400
		if te.Code == "WORKOUT_ID_CONFLICT" || te.Code == "SET_ID_CONFLICT" {
			status = 409
		}
		jsonError(w, status, te.Code, te.Message)
		return
	}
	jsonError(w, 500, "INTERNAL", "Internal server error.")
}

func parseForm(r *http.Request) url.Values {
	_ = r.ParseForm()
	return r.PostForm
}

func formValue(form url.Values, key string) string {
	return form.Get(key)
}

func readJSONMap(r *http.Request) (map[string]any, error) {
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

func readJSONAny(r *http.Request) (any, error) {
	body, err := io.ReadAll(io.LimitReader(r.Body, 16*1024*1024))
	if err != nil {
		return nil, err
	}
	var out any
	if err := json.Unmarshal(body, &out); err != nil {
		return nil, err
	}
	return out, nil
}

func contentTypeIsJSON(r *http.Request) bool {
	return strings.Contains(strings.ToLower(r.Header.Get("Content-Type")), "application/json")
}

func optionalUser(db *gorm.DB, r *http.Request) (*AuthSession, *User, error) {
	var raw string
	if c, err := r.Cookie(SESSION_COOKIE); err == nil {
		raw = c.Value
	}
	return getSessionUser(db, raw)
}

func formatISO(t time.Time) string {
	t = t.UTC()
	base := t.Format("2006-01-02T15:04:05")
	if micro := t.Nanosecond() / 1000; micro != 0 {
		base += fmt.Sprintf(".%06d", micro)
	}
	return base + "+00:00"
}

func queryWithoutSigPreserve(raw string, drop ...string) string {
	dropSet := map[string]bool{"sig": true}
	for _, d := range drop {
		dropSet[d] = true
	}
	var pairs []kvPair
	for _, p := range parseQueryPairs(raw) {
		if dropSet[p.k] {
			continue
		}
		pairs = append(pairs, p)
	}
	return encodePairs(pairs)
}

func queryDropKeysPreserve(raw string, drop ...string) string {
	dropSet := map[string]bool{}
	for _, d := range drop {
		dropSet[d] = true
	}
	var pairs []kvPair
	for _, p := range parseQueryPairs(raw) {
		if dropSet[p.k] {
			continue
		}
		pairs = append(pairs, p)
	}
	return encodePairs(pairs)
}

func pairingQuery(pairs ...string) string {
	var out []kvPair
	for i := 0; i+1 < len(pairs); i += 2 {
		if pairs[i+1] != "" {
			out = append(out, kvPair{pairs[i], pairs[i+1]})
		}
	}
	return encodePairs(out)
}

func linksFor(locale, oauthQuery, nextPath string) (string, string) {
	reg := []kvPair{{"lang", locale}}
	sign := []kvPair{{"lang", locale}}
	if oauthQuery != "" {
		reg = append(reg, kvPair{"oauth_query", oauthQuery})
		sign = append(sign, kvPair{"oauth_query", oauthQuery})
	}
	if nextPath != "" {
		reg = append(reg, kvPair{"next", nextPath})
		sign = append(sign, kvPair{"next", nextPath})
	}
	return "/register?" + encodePairs(reg), "/sign-in?" + encodePairs(sign)
}

func renderMessagePage(w http.ResponseWriter, r *http.Request, locale, title, message string, status int, noindex bool) {
	ctx := map[string]any{"page_title": title, "message": message}
	if noindex {
		ctx["noindex"] = true
	}
	renderPage(w, r, "message.html", ctx, status, locale, noindex, false)
}

func redirect302(w http.ResponseWriter, r *http.Request, location string) {
	w.Header().Set("Location", location)
	w.WriteHeader(302)
}

func tooManyAttempts(w http.ResponseWriter, check rateLimitCheck) {
	w.Header().Set("Retry-After", strconv.FormatInt(check.RetryAfter, 10))
	jsonError(w, 429, "RATE_LIMITED", "Too many attempts. Please try again later.")
}

func ratePage(w http.ResponseWriter, r *http.Request, locale, mode string, retryAfter int64, oauthQuery, nextPath string) {
	regHref, signHref := linksFor(locale, oauthQuery, nextPath)
	tpl := "sign_in.html"
	if mode == "register" {
		tpl = "register.html"
	}
	w.Header().Set("Retry-After", strconv.FormatInt(retryAfter, 10))
	renderPage(w, r, tpl, map[string]any{
		"error":         t(locale, "security.rateLimited", map[string]any{"seconds": retryAfter}),
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"register_href": regHref,
		"sign_in_href":  signHref,
	}, 429, locale, false, false)
}

var emailPattern = regexp.MustCompile(`^[A-Za-z0-9.!#$%&'*+/=?^_` + "`" + `{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$`)

func validEmail(email string) bool {
	if email == "" || len(email) > 254 || strings.ContainsAny(email, " \t\r\n") {
		return false
	}
	if strings.Contains(email, "..") {
		return false
	}
	return emailPattern.MatchString(email)
}

func formOrJSON(r *http.Request) (map[string]any, error) {
	if contentTypeIsJSON(r) {
		return readJSONMap(r)
	}
	form := parseForm(r)
	out := map[string]any{}
	for k, vals := range form {
		if len(vals) > 0 {
			out[k] = vals[0]
		}
	}
	return out, nil
}

func firstIntOr(v any, fallback int64) int64 {
	if n, ok := asInt64(v); ok {
		return n
	}
	return fallback
}
