package config

import (
	"bufio"
	"os"
	"strconv"
	"strings"
)

// Settings holds runtime configuration loaded from the environment.
type Settings struct {
	DatabaseURL             string
	BetterAuthURL           string
	AppOrigin               string
	AppHomeURL              string
	BetterAuthSecret        string
	AdminBootstrapToken     string
	SessionTTLSeconds       int
	SessionUpdateAgeSeconds int
	AccessTokenTTLSeconds   int
	RefreshTokenTTLSeconds  int
	MaxSyncPayloadBytes     int
}

// Load reads configuration from environment variables (with .env defaults).
// It intentionally does not cache: application wiring owns the single instance.
func Load() *Settings {
	loadDotEnv()
	return &Settings{
		DatabaseURL:             envGet("DATABASE_URL", "sqlite+aiosqlite:///./gymlog.db"),
		BetterAuthURL:           strings.TrimSpace(os.Getenv("BETTER_AUTH_URL")),
		AppOrigin:               envGet("APP_ORIGIN", "http://localhost:5173"),
		AppHomeURL:              os.Getenv("APP_HOME_URL"),
		BetterAuthSecret:        envGet("BETTER_AUTH_SECRET", "dev-only-change-me-at-least-32-characters"),
		AdminBootstrapToken:     envGet("ADMIN_BOOTSTRAP_TOKEN", ""),
		SessionTTLSeconds:       envInt("SESSION_TTL_SECONDS", 60*60*24*7),
		SessionUpdateAgeSeconds: envInt("SESSION_UPDATE_AGE_SECONDS", 60*60*24),
		AccessTokenTTLSeconds:   envInt("ACCESS_TOKEN_TTL_SECONDS", 60*60),
		RefreshTokenTTLSeconds:  envInt("REFRESH_TOKEN_TTL_SECONDS", 30*24*60*60),
		MaxSyncPayloadBytes:     envInt("MAX_SYNC_PAYLOAD_BYTES", 8*1024*1024),
	}
}

func envGet(key, def string) string {
	if v, ok := os.LookupEnv(key); ok {
		return v
	}
	return def
}

func envInt(key string, def int) int {
	if v, ok := os.LookupEnv(key); ok && strings.TrimSpace(v) != "" {
		if n, err := strconv.Atoi(strings.TrimSpace(v)); err == nil {
			return n
		}
	}
	return def
}

func loadDotEnv() {
	f, err := os.Open(".env")
	if err != nil {
		return
	}
	defer f.Close()
	s := bufio.NewScanner(f)
	for s.Scan() {
		line := strings.TrimSpace(s.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		line = strings.TrimPrefix(line, "export ")
		k, v, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		k = strings.TrimSpace(k)
		v = strings.TrimSpace(v)
		if len(v) >= 2 && ((v[0] == '\'' && v[len(v)-1] == '\'') || (v[0] == '"' && v[len(v)-1] == '"')) {
			v = v[1 : len(v)-1]
		}
		if _, exists := os.LookupEnv(k); !exists {
			_ = os.Setenv(k, v)
		}
	}
}

func (s *Settings) BaseURL() string {
	v := s.BetterAuthURL
	if v == "" {
		v = "http://localhost:8000"
	}
	return strings.TrimRight(v, "/")
}

func (s *Settings) MCPResource() string { return s.BaseURL() + "/mcp" }
func (s *Settings) APIResource() string { return s.BaseURL() + "/api" }
func (s *Settings) SecureCookies() bool { return strings.HasPrefix(s.BaseURL(), "https://") }

func (s *Settings) AppHome() string {
	if v := strings.TrimSpace(s.AppHomeURL); v != "" {
		return v
	}
	return strings.TrimSpace(s.AppOrigin)
}

// NormalizeDatabaseURL maps legacy Python-style database URLs to Go driver URLs.
func NormalizeDatabaseURL(url string) string {
	if strings.HasPrefix(url, "postgres://") {
		url = "postgresql://" + strings.TrimPrefix(url, "postgres://")
	}
	if strings.HasPrefix(url, "postgresql+psycopg://") {
		return "postgresql://" + strings.TrimPrefix(url, "postgresql+psycopg://")
	}
	if strings.HasPrefix(url, "postgresql+asyncpg://") {
		return "postgresql://" + strings.TrimPrefix(url, "postgresql+asyncpg://")
	}
	if strings.HasPrefix(url, "sqlite+aiosqlite://") {
		return "sqlite://" + strings.TrimPrefix(url, "sqlite+aiosqlite://")
	}
	return url
}
