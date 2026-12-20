package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"

	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"
	"gorm.io/gorm"
)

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

func securityHeadersMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		settings := getSettings()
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
				jsonError(w, 500, "INTERNAL", "Internal server error.")
			}
		}()
		next.ServeHTTP(w, r)
	})
}

func buildRouter() http.Handler {
	r := chi.NewRouter()
	h := func(fn AppHandler) http.HandlerFunc { return wrapHandler(fn) }

	r.Get("/health", h(handleHealth))
	r.Get("/", h(handleHome))

	r.Get("/sign-in", h(handleSignInPage))
	r.Post("/sign-in", h(handleSignInSubmit))
	r.Get("/register", h(handleRegisterPage))
	r.Post("/register", h(handleRegisterSubmit))
	r.Post("/sign-out", h(handleSignOutSubmit))
	r.Get("/consent", h(handleConsentPage))
	r.Post("/consent", h(handleConsentSubmit))

	r.Get("/account", h(handleAccountPage))
	r.Post("/account/password", h(handleAccountPassword))
	r.Post("/account/delete", h(handleAccountDelete))

	r.Get("/api/auth/jwks", h(handleJWKS))
	r.Get("/api/auth/get-session", h(handleGetSession))
	r.Post("/api/auth/sign-up/email", h(handleSignUpDisabled))
	r.Post("/api/auth/oauth2/register", h(handleDynamicRegistrationDisabled))
	r.Post("/api/auth/sign-in/email", h(handleSignInEmail))
	r.Post("/api/auth/sign-out", h(handleAPISignOut))
	r.Post("/api/auth/change-password", h(handleChangePasswordAPI))
	r.Get("/api/auth/oauth2/userinfo", h(handleUserinfo))
	r.Post("/api/auth/oauth2/revoke", h(handleRevoke))
	r.Get("/api/auth/oauth2/authorize", h(handleAuthorize))
	r.Post("/api/auth/oauth2/consent", h(handleOAuthConsentJSON))
	r.Post("/api/auth/oauth2/token", h(handleTokenEndpoint))

	r.Post("/api/auth/spa/exchange", h(handleSPAExchange))
	r.Post("/api/auth/spa/refresh", h(handleSPARefresh))

	r.Get("/.well-known/oauth-protected-resource/mcp", h(handleProtectedResourceMCP))
	r.Get("/.well-known/oauth-protected-resource/api", h(handleProtectedResourceAPI))
	r.Get("/.well-known/oauth-authorization-server/api/auth", h(handleAuthorizationServerMetadata))
	r.Get("/.well-known/oauth-authorization-server", h(handleAuthorizationServerMetadata))
	r.Get("/.well-known/openid-configuration", h(handleAuthorizationServerMetadata))
	r.Get("/api/auth/.well-known/openid-configuration", h(handleAuthorizationServerMetadata))

	r.Get("/api/sync", h(handleSyncGet))
	r.Post("/api/sync", h(handleSyncPost))

	r.Post("/admin/bootstrap", h(handleAdminBootstrap))
	r.Get("/admin", h(handleAdminRoot))
	r.Get("/admin/csrf", h(handleAdminCSRF))
	r.Get("/admin/users", h(handleAdminUsersJSON))
	r.Post("/admin/users", h(handleAdminCreateUser))
	r.Patch("/admin/users/{user_id}", h(handleAdminUpdateUser))
	r.Post("/admin/seed-exercises", h(handleAdminSeedExercises))
	r.Get("/admin/oauth-clients", h(handleAdminOAuthClientsJSON))
	r.Post("/admin/oauth-clients", h(handleAdminUpsertOAuthClient))

	r.Get("/admin/panel", h(handleAdminDashboard))
	r.Get("/admin/panel/users", h(handleAdminUsersPanel))
	r.Post("/admin/panel/users/{user_id}/approve", h(handlePanelApprove))
	r.Post("/admin/panel/users/{user_id}/reject", h(handlePanelReject))
	r.Post("/admin/panel/users/{user_id}/ban", h(handlePanelBan))
	r.Post("/admin/panel/users/{user_id}/unban", h(handlePanelUnban))
	r.Post("/admin/panel/users/{user_id}/role", h(handlePanelRole))
	r.Post("/admin/panel/users/{user_id}/delete", h(handlePanelDeleteUser))
	r.Get("/admin/panel/workouts", h(handleAdminWorkoutsPanel))
	r.Get("/admin/panel/workouts/{workout_id}", h(handleAdminWorkoutPanel))
	r.Post("/admin/panel/workouts/{workout_id}/delete", h(handlePanelWorkoutDelete))
	r.Post("/admin/panel/workouts/{workout_id}/restore", h(handlePanelWorkoutRestore))
	r.Get("/admin/panel/audit", h(handleAdminAuditPanel))

	r.HandleFunc("/mcp", h(handleMCP))
	r.HandleFunc("/mcp/", h(handleMCP))

	r.NotFound(func(w http.ResponseWriter, r *http.Request) {
		jsonError(w, 404, "NOT_FOUND", "Route not found.")
	})
	r.MethodNotAllowed(func(w http.ResponseWriter, r *http.Request) {
		jsonError(w, 405, "NOT_FOUND", "Method Not Allowed")
	})
	return securityHeadersMiddleware(recoverMiddleware(r))
}

func provisionClients(db *gorm.DB, base string) error {
	base = strings.TrimRight(base, "/")
	now := time.Now().UTC()
	scopes := append([]string{}, oauthScopes...)
	resources := []struct{ identifier, name string }{
		{base + "/mcp", "Gymlog MCP"},
		{base + "/api", "Gymlog sync API"},
	}
	for _, item := range resources {
		var row OauthResource
		err := db.Where("identifier = ?", item.identifier).Take(&row).Error
		ttlA, ttlR, policy := 3600, 30*24*3600, 1
		if err == gorm.ErrRecordNotFound {
			disabled := false
			row = OauthResource{
				ID: uuid.NewString(), Identifier: item.identifier, Name: item.name,
				AccessTokenTTL: &ttlA, RefreshTokenTTL: &ttlR,
				AllowedScopes: append([]string{}, mcpScopes...), Disabled: &disabled,
				PolicyVersion: &policy, CreatedAt: &now, UpdatedAt: &now,
			}
			if err := db.Create(&row).Error; err != nil {
				return err
			}
		} else if err != nil {
			return err
		} else {
			row.Name = item.name
			row.AccessTokenTTL = &ttlA
			row.RefreshTokenTTL = &ttlR
			row.AllowedScopes = append([]string{}, mcpScopes...)
			row.PolicyVersion = &policy
			row.UpdatedAt = &now
			if err := db.Save(&row).Error; err != nil {
				return err
			}
		}
	}
	clients := []struct {
		id, clientID, name string
		redirects          []string
	}{
		{
			"client_gymlog_spa", "gymlog-spa", "Gymlog SPA",
			[]string{
				"https://mishannn.github.io/gymlog/oauth/callback",
				"http://localhost:5173/oauth/callback",
			},
		},
		{
			"client_gymlog_agent", "gymlog-agent", "Gymlog Agent",
			[]string{"https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"},
		},
	}
	for _, item := range clients {
		var row OauthClient
		err := db.Where("\"clientId\" = ?", item.clientID).Take(&row).Error
		if err == gorm.ErrRecordNotFound {
			disabled, skip, pkce := false, false, true
			authMethod, appType := "none", "web"
			name := item.name
			row = OauthClient{
				ID: item.id, ClientID: item.clientID, ClientSecret: nil, Name: &name,
				RedirectURIs: append([]string{}, item.redirects...), Scopes: scopes,
				TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
				GrantTypes:    []string{"authorization_code", "refresh_token"},
				ResponseTypes: []string{"code"}, RequirePKCE: &pkce,
				Disabled: &disabled, SkipConsent: &skip, CreatedAt: &now, UpdatedAt: &now,
			}
			if err := db.Create(&row).Error; err != nil {
				return err
			}
		} else if err != nil {
			return err
		} else {
			name := item.name
			row.Name = &name
			row.RedirectURIs = append([]string{}, item.redirects...)
			row.Scopes = scopes
			row.UpdatedAt = &now
			if err := db.Save(&row).Error; err != nil {
				return err
			}
		}
	}
	for _, client := range clients {
		for _, res := range resources {
			var link OauthClientResource
			err := db.Where("\"clientId\" = ? AND \"resourceId\" = ?", client.clientID, res.identifier).Take(&link).Error
			if err == gorm.ErrRecordNotFound {
				link = OauthClientResource{
					ID: uuid.NewString(), ClientID: client.clientID, ResourceID: res.identifier, CreatedAt: &now,
				}
				if err := db.Create(&link).Error; err != nil {
					return err
				}
			} else if err != nil {
				return err
			}
		}
	}
	fmt.Printf("Provisioned %d resources, %d clients and %d links for %s.\n",
		len(resources), len(clients), len(resources)*len(clients), base)
	return nil
}

func runSeed(args []string) error {
	if err := ensureSchema(DB); err != nil {
		return err
	}
	var dataset []ExerciseData
	if len(args) > 0 && args[0] != "" {
		raw, err := os.ReadFile(args[0])
		if err != nil {
			return err
		}
		if err := json.Unmarshal(raw, &dataset); err != nil {
			return err
		}
	} else {
		var err error
		dataset, err = loadDatasetCatalog()
		if err != nil {
			return err
		}
	}
	if len(dataset) < 1000 {
		return fmt.Errorf("unexpected catalog: %d exercises", len(dataset))
	}
	stats, err := seedDataset(DB, dataset)
	if err != nil {
		return err
	}
	fmt.Printf("Seeded %d exercises, %d aliases, %d secondary groups in %d batches.\n",
		stats["exercises"], stats["aliases"], stats["secondary"], stats["chunks"])
	return nil
}

func main() {
	loadDotEnv()
	args := os.Args[1:]
	command := "serve"
	if len(args) > 0 {
		command = args[0]
	}
	if DB == nil {
		DB = initDB()
	}
	switch command {
	case "serve":
		if err := ensureSchema(DB); err != nil {
			log.Fatalf("schema: %v", err)
		}
		port := os.Getenv("PORT")
		if port == "" {
			port = "8000"
		}
		host := os.Getenv("HOST")
		if host == "" {
			host = "0.0.0.0"
		}
		addr := host + ":" + port
		server := &http.Server{
			Addr:              addr,
			Handler:           buildRouter(),
			ReadHeaderTimeout: 15 * time.Second,
		}
		log.Printf("gymlog-api listening on %s", addr)
		if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatal(err)
		}
	case "migrate", "schema":
		if err := ensureSchema(DB); err != nil {
			log.Fatalf("schema: %v", err)
		}
		fmt.Println("Database schema is up to date.")
	case "seed", "seed-catalog":
		if err := runSeed(args[1:]); err != nil {
			log.Fatal(err)
		}
	case "provision-clients", "provision":
		if err := ensureSchema(DB); err != nil {
			log.Fatal(err)
		}
		base := getSettings().BaseURL()
		if len(args) > 1 && args[1] != "" {
			base = args[1]
		}
		if err := provisionClients(DB, base); err != nil {
			log.Fatal(err)
		}
	case "version":
		fmt.Println("gymlog-api 0.1.0")
	default:
		log.Fatalf("unknown command %q", command)
	}
}
