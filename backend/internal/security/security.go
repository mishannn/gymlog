package security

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

	"gymlog/internal/config"
)

const (
	CSRFCookie    = "gymlog_csrf"
	CSRFMaxAge    = 60 * 10
	SessionCookie = "session_token"
	LocaleCookie  = "gymlog_locale"
	LocaleMaxAge  = 60 * 60 * 24 * 365
)

func NewToken(byteLength int) string {
	b := make([]byte, byteLength)
	_, _ = rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}

func SHA256Hex(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func ConstantTimeEqual(left, right string) bool {
	if len(left) != len(right) {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(left), []byte(right)) == 1
}

func HashIdentifier(secret, value string) string {
	normalized := strings.ToLower(strings.TrimSpace(value))
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(normalized))
	return hex.EncodeToString(mac.Sum(nil))
}

func SafeNext(value *string, fallback string) string {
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
	u, err := url.Parse(trimmed)
	if err != nil || u.Scheme != "" || u.Host != "" {
		return fallback
	}
	if strings.Contains(trimmed, "\n") || strings.Contains(trimmed, "\r") {
		return fallback
	}
	return trimmed
}

func ClientIP(r *http.Request) string {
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

func SameOrigin(r *http.Request, settings *config.Settings) bool {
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

func CurrentPath(r *http.Request) string {
	path := r.URL.Path
	if r.URL.RawQuery != "" {
		return path + "?" + r.URL.RawQuery
	}
	return path
}

func SetLocaleCookie(w http.ResponseWriter, locale string, settings *config.Settings) {
	http.SetCookie(w, &http.Cookie{
		Name: LocaleCookie, Value: locale, Path: "/", MaxAge: LocaleMaxAge,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

func CSRFToken() string { return NewToken(32) }

func SetCSRFCookie(w http.ResponseWriter, token string, settings *config.Settings) {
	http.SetCookie(w, &http.Cookie{
		Name: CSRFCookie, Value: token, Path: "/", MaxAge: CSRFMaxAge,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

func IssueCSRF(w http.ResponseWriter, settings *config.Settings) string {
	token := CSRFToken()
	SetCSRFCookie(w, token, settings)
	return token
}

func CSRFValid(r *http.Request, formToken string) bool {
	cookie, err := r.Cookie(CSRFCookie)
	if err != nil || cookie.Value == "" || formToken == "" {
		return false
	}
	return ConstantTimeEqual(cookie.Value, formToken)
}

func SetSessionCookie(w http.ResponseWriter, token string, settings *config.Settings, maxAge *int) {
	age := settings.SessionTTLSeconds
	if maxAge != nil {
		age = *maxAge
	}
	http.SetCookie(w, &http.Cookie{
		Name: SessionCookie, Value: token, Path: "/", MaxAge: age,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

func ClearSessionCookie(w http.ResponseWriter, settings *config.Settings) {
	http.SetCookie(w, &http.Cookie{
		Name: SessionCookie, Value: "", Path: "/", MaxAge: -1,
		HttpOnly: true, SameSite: http.SameSiteLaxMode, Secure: settings.SecureCookies(),
	})
}

type KVPair struct{ K, V string }

func ParseQueryPairs(raw string) []KVPair {
	var pairs []KVPair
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
		pairs = append(pairs, KVPair{dk, dv})
	}
	return pairs
}

func EncodePairs(pairs []KVPair) string {
	var b strings.Builder
	for i, p := range pairs {
		if i > 0 {
			b.WriteByte('&')
		}
		b.WriteString(url.QueryEscape(p.K))
		b.WriteByte('=')
		b.WriteString(url.QueryEscape(p.V))
	}
	return b.String()
}

func canonicalOAuthPairs(query string) ([]KVPair, string) {
	raw := ParseQueryPairs(query)
	pairs := make([]KVPair, 0, len(raw))
	sig := ""
	for _, p := range raw {
		if p.K == "sig" {
			sig = p.V
			continue
		}
		if p.K == "lang_override" {
			continue
		}
		pairs = append(pairs, p)
	}
	sort.SliceStable(pairs, func(i, j int) bool {
		if pairs[i].K == pairs[j].K {
			return pairs[i].V < pairs[j].V
		}
		return pairs[i].K < pairs[j].K
	})
	return pairs, sig
}

func SignOAuthQuery(query, secret string) string {
	pairs, _ := canonicalOAuthPairs(query)
	canonical := EncodePairs(pairs)
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(canonical))
	return base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
}

func VerifySignedOAuthQuery(query, secret string) bool {
	pairs, rawSig := canonicalOAuthPairs(query)
	if rawSig == "" {
		return false
	}
	canonical := EncodePairs(pairs)
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(canonical))
	expected := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return ConstantTimeEqual(rawSig, expected)
}

func WithSignedQuery(query, secret string) string {
	sig := SignOAuthQuery(query, secret)
	if query != "" {
		return query + "&sig=" + sig
	}
	return "sig=" + sig
}

func UTCNow() time.Time { return time.Now().UTC() }
