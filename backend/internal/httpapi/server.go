package httpapi

import (
	"bytes"
	"log"
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"gymlog/internal/apperr"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/httpx"
	"gymlog/internal/mcpserver"
	"gymlog/internal/ratelimit"
	"gymlog/internal/security"
	"gymlog/internal/services"
	"gymlog/internal/web"
)

type AppHandler func(w http.ResponseWriter, r *http.Request) error

type Server struct {
	Settings *config.Settings
	Services *services.Set
	DB       *database.DB
	Renderer *web.Renderer
	MCP      *mcpserver.Service
}

func New(svcs *services.Set) *Server {
	return &Server{
		Settings: svcs.Settings,
		Services: svcs,
		DB:       svcs.DB,
		Renderer: web.NewRenderer(svcs.Settings),
		MCP:      mcpserver.New(svcs),
	}
}

type bufferedResponse struct {
	header http.Header
	status int
	body   bytes.Buffer
}

func newBufferedResponse() *bufferedResponse {
	return &bufferedResponse{header: make(http.Header)}
}

func (b *bufferedResponse) Header() http.Header { return b.header }
func (b *bufferedResponse) WriteHeader(status int) {
	if b.status == 0 {
		b.status = status
	}
}
func (b *bufferedResponse) Write(p []byte) (int, error) {
	if b.status == 0 {
		b.status = 200
	}
	return b.body.Write(p)
}

func (s *Server) securityHeadersMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		settings := s.Settings
		origin := r.Header.Get("Origin")
		allowedOrigin := ""
		if origin != "" && strings.TrimRight(origin, "/") == strings.TrimRight(settings.AppOrigin, "/") {
			allowedOrigin = origin
		}
		corsPath := strings.HasPrefix(r.URL.Path, "/api/sync") || strings.HasPrefix(r.URL.Path, "/api/auth/spa/")
		if corsPath && r.Method == http.MethodOptions {
			w.Header().Set("Vary", "Origin")
			if allowedOrigin != "" {
				w.Header().Set("Access-Control-Allow-Origin", allowedOrigin)
				w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
				w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type")
				w.Header().Set("Access-Control-Max-Age", "86400")
			}
			w.WriteHeader(204)
			return
		}
		buf := newBufferedResponse()
		next.ServeHTTP(buf, r)
		for key, values := range buf.header {
			for _, v := range values {
				w.Header().Add(key, v)
			}
		}
		if corsPath {
			w.Header().Set("Vary", "Origin")
			if allowedOrigin != "" {
				w.Header().Set("Access-Control-Allow-Origin", allowedOrigin)
				w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
				w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type")
				w.Header().Set("Access-Control-Max-Age", "86400")
			}
		}
		w.Header().Set("Content-Security-Policy",
			"default-src 'none'; base-uri 'none'; frame-ancestors 'none'; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'")
		w.Header().Set("X-Frame-Options", "DENY")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Permissions-Policy",
			"accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()")
		w.Header().Set("Cache-Control", "no-store")
		if strings.HasPrefix(settings.BaseURL(), "https://") {
			w.Header().Set("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
		}
		status := buf.status
		if status == 0 {
			status = 200
		}
		w.WriteHeader(status)
		_, _ = w.Write(buf.body.Bytes())
	})
}

func recoverMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if rec := recover(); rec != nil {
				log.Printf("gymlog-api panic on %s %s: %v", r.Method, r.URL.Path, rec)
				httpx.JSONError(w, 500, "INTERNAL", "Internal server error.")
			}
		}()
		next.ServeHTTP(w, r)
	})
}

func (s *Server) WrapHandler(h AppHandler) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if err := h(w, r); err != nil {
			s.writeRouteError(w, err)
		}
	}
}

func (s *Server) writeRouteError(w http.ResponseWriter, err error) {
	if ae, ok := apperr.Auth(err); ok {
		if ae.Challenge != "" {
			w.Header().Set("WWW-Authenticate", ae.Challenge)
		}
		status := ae.Status
		code := "UNAUTHORIZED"
		if status == http.StatusForbidden {
			code = "FORBIDDEN"
		}
		httpx.JSONError(w, status, code, ae.Message)
		return
	}
	status, code, message := apperr.HTTPStatus(err)
	httpx.JSONError(w, status, code, message)
}

func (s *Server) Router() http.Handler {
	r := chi.NewRouter()
	h := func(fn AppHandler) http.HandlerFunc { return s.WrapHandler(fn) }

	r.Get("/health", h(s.handleHealth))
	r.Get("/", h(s.handleHome))

	r.Get("/sign-in", h(s.handleSignInPage))
	r.Post("/sign-in", h(s.handleSignInSubmit))
	r.Get("/register", h(s.handleRegisterPage))
	r.Post("/register", h(s.handleRegisterSubmit))
	r.Post("/sign-out", h(s.handleSignOutSubmit))
	r.Get("/consent", h(s.handleConsentPage))
	r.Post("/consent", h(s.handleConsentSubmit))

	r.Get("/account", h(s.handleAccountPage))
	r.Post("/account/password", h(s.handleAccountPassword))
	r.Post("/account/delete", h(s.handleAccountDelete))

	r.Get("/api/auth/jwks", h(s.handleJWKS))
	r.Get("/api/auth/get-session", h(s.handleGetSession))
	r.Post("/api/auth/sign-up/email", h(s.handleSignUpDisabled))
	r.Post("/api/auth/oauth2/register", h(s.handleDynamicRegistrationDisabled))
	r.Post("/api/auth/sign-in/email", h(s.handleSignInEmail))
	r.Post("/api/auth/sign-out", h(s.handleAPISignOut))
	r.Post("/api/auth/change-password", h(s.handleChangePasswordAPI))
	r.Get("/api/auth/oauth2/userinfo", h(s.handleUserinfo))
	r.Post("/api/auth/oauth2/revoke", h(s.handleRevoke))
	r.Get("/api/auth/oauth2/authorize", h(s.handleAuthorize))
	r.Post("/api/auth/oauth2/consent", h(s.handleOAuthConsentJSON))
	r.Post("/api/auth/oauth2/token", h(s.handleTokenEndpoint))

	r.Post("/api/auth/spa/exchange", h(s.handleSPAExchange))
	r.Post("/api/auth/spa/refresh", h(s.handleSPARefresh))

	r.Get("/.well-known/oauth-protected-resource/mcp", h(s.handleProtectedResourceMCP))
	r.Get("/.well-known/oauth-protected-resource/api", h(s.handleProtectedResourceAPI))
	r.Get("/.well-known/oauth-authorization-server/api/auth", h(s.handleAuthorizationServerMetadata))
	r.Get("/.well-known/oauth-authorization-server", h(s.handleAuthorizationServerMetadata))
	r.Get("/.well-known/openid-configuration", h(s.handleAuthorizationServerMetadata))
	r.Get("/.well-known/openid-configuration/api/auth", h(s.handleAuthorizationServerMetadata))
	r.Get("/api/auth/.well-known/openid-configuration", h(s.handleAuthorizationServerMetadata))

	r.Get("/api/sync", h(s.handleSyncGet))
	r.Post("/api/sync", h(s.handleSyncPost))

	r.Post("/admin/bootstrap", h(s.handleAdminBootstrap))
	r.Get("/admin", h(s.handleAdminRoot))
	r.Get("/admin/csrf", h(s.handleAdminCSRF))
	r.Get("/admin/users", h(s.handleAdminUsersJSON))
	r.Post("/admin/users", h(s.handleAdminCreateUser))
	r.Patch("/admin/users/{user_id}", h(s.handleAdminUpdateUser))
	r.Post("/admin/seed-exercises", h(s.handleAdminSeedExercises))
	r.Get("/admin/oauth-clients", h(s.handleAdminOAuthClientsJSON))
	r.Post("/admin/oauth-clients", h(s.handleAdminUpsertOAuthClient))

	r.Get("/admin/panel", h(s.handleAdminDashboard))
	r.Get("/admin/panel/users", h(s.handleAdminUsersPanel))
	r.Post("/admin/panel/users/{user_id}/approve", h(s.handlePanelApprove))
	r.Post("/admin/panel/users/{user_id}/reject", h(s.handlePanelReject))
	r.Post("/admin/panel/users/{user_id}/ban", h(s.handlePanelBan))
	r.Post("/admin/panel/users/{user_id}/unban", h(s.handlePanelUnban))
	r.Post("/admin/panel/users/{user_id}/role", h(s.handlePanelRole))
	r.Post("/admin/panel/users/{user_id}/delete", h(s.handlePanelDeleteUser))
	r.Get("/admin/panel/workouts", h(s.handleAdminWorkoutsPanel))
	r.Get("/admin/panel/workouts/{workout_id}", h(s.handleAdminWorkoutPanel))
	r.Post("/admin/panel/workouts/{workout_id}/delete", h(s.handlePanelWorkoutDelete))
	r.Post("/admin/panel/workouts/{workout_id}/restore", h(s.handlePanelWorkoutRestore))
	r.Get("/admin/panel/audit", h(s.handleAdminAuditPanel))

	r.HandleFunc("/mcp", h(s.MCP.HandleHTTP))
	r.HandleFunc("/mcp/", h(s.MCP.HandleHTTP))

	r.NotFound(func(w http.ResponseWriter, r *http.Request) {
		httpx.JSONError(w, 404, "NOT_FOUND", "Route not found.")
	})
	r.MethodNotAllowed(func(w http.ResponseWriter, r *http.Request) {
		httpx.JSONError(w, 405, "NOT_FOUND", "Method Not Allowed")
	})
	return s.securityHeadersMiddleware(recoverMiddleware(r))
}

func (s *Server) handleHealth(w http.ResponseWriter, r *http.Request) error {
	httpx.WriteJSON(w, 200, map[string]any{"ok": true, "service": "gymlog-api"})
	return nil
}

func (s *Server) handleHome(w http.ResponseWriter, r *http.Request) error {
	locale := web.RequestLocale(r, "")
	s.Renderer.RenderPage(w, r, "home.html", map[string]any{}, 200, locale, false, false)
	return nil
}

func (s *Server) optionalUser(r *http.Request) (*sqlc.Session, *sqlc.User, error) {
	var raw string
	if c, err := r.Cookie(security.SessionCookie); err == nil {
		raw = c.Value
	}
	return s.Services.Accounts.GetSessionUser(r.Context(), raw)
}

func (s *Server) requestLocale(r *http.Request, explicit string) string {
	return web.RequestLocale(r, explicit)
}

func truncateRunesString(s string, n int) string {
	rs := []rune(s)
	if len(rs) <= n {
		return s
	}
	return string(rs[:n])
}

func (s *Server) linksFor(locale, oauthQuery, nextPath string) (string, string) {
	reg := []security.KVPair{{K: "lang", V: locale}}
	sign := []security.KVPair{{K: "lang", V: locale}}
	if oauthQuery != "" {
		reg = append(reg, security.KVPair{K: "oauth_query", V: oauthQuery})
		sign = append(sign, security.KVPair{K: "oauth_query", V: oauthQuery})
	}
	if nextPath != "" {
		reg = append(reg, security.KVPair{K: "next", V: nextPath})
		sign = append(sign, security.KVPair{K: "next", V: nextPath})
	}
	return "/register?" + security.EncodePairs(reg), "/sign-in?" + security.EncodePairs(sign)
}

func (s *Server) tooManyAttempts(w http.ResponseWriter, check ratelimit.Check) {
	w.Header().Set("Retry-After", strconv.FormatInt(check.RetryAfter, 10))
	httpx.JSONError(w, 429, "RATE_LIMITED", "Too many attempts. Please try again later.")
}

func (s *Server) ratePage(w http.ResponseWriter, r *http.Request, locale, mode string, retryAfter int64, oauthQuery, nextPath string) {
	regHref, signHref := s.linksFor(locale, oauthQuery, nextPath)
	tpl := "sign_in.html"
	if mode == "register" {
		tpl = "register.html"
	}
	w.Header().Set("Retry-After", strconv.FormatInt(retryAfter, 10))
	s.Renderer.RenderPage(w, r, tpl, map[string]any{
		"error":         web.T(locale, "security.rateLimited", map[string]any{"seconds": retryAfter}),
		"oauth_query":   oauthQuery,
		"next_path":     nextPath,
		"register_href": regHref,
		"sign_in_href":  signHref,
	}, 429, locale, false, false)
}

func (s *Server) rateKeysIP(r *http.Request, scope string) []string {
	return []string{ratelimit.IPKey(scope, security.ClientIP(r))}
}

func (s *Server) actionRateKeys(r *http.Request, userID, scope string) []string {
	return []string{
		ratelimit.IPKey(scope, security.ClientIP(r)),
		ratelimit.UserKey(scope, security.HashIdentifier(s.Settings.BetterAuthSecret, userID)),
	}
}

func (s *Server) guardFailure(w http.ResponseWriter, r *http.Request, locale, message string, status int) {
	s.Renderer.RenderMessagePage(w, r, locale, web.T(locale, "security.forbiddenTitle"), message, status, true)
}

func (s *Server) formValue(form url.Values, key string) string { return form.Get(key) }
