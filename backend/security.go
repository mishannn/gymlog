package main

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"net/http"
	"net/url"
	"sort"
	"strings"
	"time"
	"unicode"
)

const (
	CSRF_COOKIE    = "gymlog_csrf"
	CSRF_MAX_AGE   = 60 * 10
	SESSION_COOKIE = "session_token"
	LOCALE_COOKIE  = "gymlog_locale"
	LOCALE_MAX_AGE = 60 * 60 * 24 * 365
)

func newToken(byteLength int) string {
	b := make([]byte, byteLength)
	_, _ = rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}

func sha256Hex(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func constantTimeEqual(left, right string) bool {
	if len(left) != len(right) {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(left), []byte(right)) == 1
}

func hashIdentifier(secret, value string) string {
	normalized := strings.ToLower(strings.TrimSpace(value))
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(normalized))
	return hex.EncodeToString(mac.Sum(nil))
}

func safeNext(value *string, fallback string) string {
	if value == nil {
		return fallback
	}
	trimmed := strings.TrimSpace(*value)
	if trimmed == "" || len(trimmed) > 500 {
		return fallback
	}
	if !strings.HasPrefix(trimmed, "/") || strings.HasPrefix(trimmed, "//") {
		return fallback
	}
	if strings.Contains(trimmed, "\\") {
		return fallback
	}
	for _, r := range trimmed {
		if r <= 0x1f || r == 0x7f || r == unicode.ReplacementChar {
			return fallback
		}
	}
	// Parse as local URL relative to a synthetic origin and make sure it stays local.
	u, err := url.Parse(trimmed)
	if err != nil || u.Scheme != "" || u.Host != "" {
		return fallback
	}
	if strings.Contains(trimmed, "\n") || strings.Contains(trimmed, "\r") {
		return fallback
	}
	// Keep original path/query/fragment reconstruction similar to urllib.
	return trimmed
}

func clientIP(r *http.Request) string {
	value := strings.TrimSpace(r.Header.Get("CF-Connecting-IP"))
	if value == "" {
		if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
			value = strings.TrimSpace(strings.Split(xff, ",")[0])
		}
	}
	if value == "" {
		value = strings.TrimSpace(r.Header.Get("X-Real-IP"))
	}
	if value == "" {
		value = "unknown"
	}
	if len(value) > 100 {
		value = value[:100]
	}
	return value
}

func sameOrigin(r *http.Request, settings *Settings) bool {
	if settings == nil {
		settings = getSettings()
	}
	fetchSite := r.Header.Get("Sec-Fetch-Site")
	if fetchSite != "" && fetchSite != "same-origin" && fetchSite != "none" {
		return false
	}
	origin := r.Header.Get("Origin")
	if origin == "" || origin == "null" {
		return true
	}
	return strings.TrimRight(origin, "/") == settings.BaseURL()
}

func currentPath(r *http.Request) string {
	path := r.URL.Path
	if r.URL.RawQuery != "" {
		return path + "?" + r.URL.RawQuery
	}
	return path
}

func requestLocale(r *http.Request, explicit string) string {
	if explicit == "" {
		explicit = r.URL.Query().Get("lang")
	}
	cookie, _ := r.Cookie(LOCALE_COOKIE)
	cookieVal := ""
	if cookie != nil {
		cookieVal = cookie.Value
	}
	return resolveLocale(explicit, cookieVal, r.Header.Get("Accept-Language"))
}

func setLocaleCookie(w http.ResponseWriter, locale string, settings *Settings) {
	if settings == nil {
		settings = getSettings()
	}
	http.SetCookie(w, &http.Cookie{
		Name: LOCALE_COOKIE, Value: locale, Path: "/", MaxAge: LOCALE_MAX_AGE,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

func csrfToken() string { return newToken(32) }

func setCSRFCookie(w http.ResponseWriter, token string, settings *Settings) {
	if settings == nil {
		settings = getSettings()
	}
	http.SetCookie(w, &http.Cookie{
		Name: CSRF_COOKIE, Value: token, Path: "/", MaxAge: CSRF_MAX_AGE,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

func issueCSRF(r *http.Request, w http.ResponseWriter, settings *Settings) string {
	token := csrfToken()
	setCSRFCookie(w, token, settings)
	return token
}

func csrfValid(r *http.Request, formToken string) bool {
	cookie, err := r.Cookie(CSRF_COOKIE)
	if err != nil || cookie.Value == "" || formToken == "" {
		return false
	}
	return constantTimeEqual(cookie.Value, formToken)
}

func setSessionCookie(w http.ResponseWriter, token string, settings *Settings, maxAge *int) {
	if settings == nil {
		settings = getSettings()
	}
	age := settings.SessionTTLSeconds
	if maxAge != nil {
		age = *maxAge
	}
	http.SetCookie(w, &http.Cookie{
		Name: SESSION_COOKIE, Value: token, Path: "/", MaxAge: age,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

func clearSessionCookie(w http.ResponseWriter, settings *Settings) {
	if settings == nil {
		settings = getSettings()
	}
	http.SetCookie(w, &http.Cookie{
		Name: SESSION_COOKIE, Value: "", Path: "/", MaxAge: -1,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

type kvPair struct{ k, v string }

func parseQueryPairs(raw string) []kvPair {
	var pairs []kvPair
	for _, part := range strings.Split(raw, "&") {
		if part == "" {
			continue
		}
		k, v, _ := strings.Cut(part, "=")
		dk, err1 := url.QueryUnescape(k)
		if err1 != nil {
			dk = k
		}
		dv, err2 := url.QueryUnescape(v)
		if err2 != nil {
			dv = v
		}
		pairs = append(pairs, kvPair{dk, dv})
	}
	return pairs
}

func encodePairs(pairs []kvPair) string {
	var b strings.Builder
	for i, p := range pairs {
		if i > 0 {
			b.WriteByte('&')
		}
		b.WriteString(url.QueryEscape(p.k))
		b.WriteByte('=')
		b.WriteString(url.QueryEscape(p.v))
	}
	return b.String()
}

func canonicalOAuthPairs(query string) ([]kvPair, string) {
	raw := parseQueryPairs(query)
	pairs := make([]kvPair, 0, len(raw))
	sig := ""
	for _, p := range raw {
		if p.k == "sig" {
			sig = p.v
			continue
		}
		if p.k == "lang_override" {
			continue
		}
		pairs = append(pairs, p)
	}
	sort.SliceStable(pairs, func(i, j int) bool {
		if pairs[i].k == pairs[j].k {
			return pairs[i].v < pairs[j].v
		}
		return pairs[i].k < pairs[j].k
	})
	return pairs, sig
}

func signOAuthQuery(query, secret string) string {
	if secret == "" {
		secret = getSettings().BetterAuthSecret
	}
	pairs, _ := canonicalOAuthPairs(query)
	canonical := encodePairs(pairs)
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(canonical))
	return base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
}

func verifySignedOAuthQuery(query, secret string) bool {
	if secret == "" {
		secret = getSettings().BetterAuthSecret
	}
	pairs, rawSig := canonicalOAuthPairs(query)
	if rawSig == "" {
		return false
	}
	canonical := encodePairs(pairs)
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(canonical))
	expected := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return constantTimeEqual(rawSig, expected)
}

func withSignedQuery(query, secret string) string {
	sig := signOAuthQuery(query, secret)
	if query != "" {
		return query + "&sig=" + sig
	}
	return "sig=" + sig
}

func utcNow() time.Time { return time.Now().UTC() }
