package oauth

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"strings"
	"testing"
	"unicode/utf8"

	"gymlog/internal/database/sqlc"
)

func TestValidateCIMDClientID(t *testing.T) {
	valid := []string{
		"https://example.com/client.json",
		"https://client.example.com/oauth/clients/gymlog.json",
		"https://client.example.com:8443/metadata",
		"https://sub.example.com/a/b/c",
	}
	for _, value := range valid {
		if err := ValidateCIMDClientID(value); err != nil {
			t.Errorf("ValidateCIMDClientID(%q) = %v, want nil", value, err)
		}
	}

	invalid := []string{
		"",
		"gymlog-spa",
		"http://example.com/client.json",
		"https://example.com",
		"https://example.com/",
		"https://example.com/?",
		"https://example.com/client.json?tenant=1",
		"https://example.com/client.json?",
		"https://example.com/client.json#fragment",
		"https://example.com/client.json#",
		"https://user:pass@example.com/client.json",
		"https://example.com/a/../client.json",
		"https://example.com/./client.json",
		"https://example.com/%2e%2e/client.json",
		"https://example.com/client.json ",
		"https://127.0.0.1/client.json",
		"https://10.0.0.1/client.json",
		"https://192.168.1.10/client.json",
		"https://[::1]/client.json",
		"https://8.8.8.8/client.json",
		"https://localhost/client.json",
		"https://client.local/client.json",
		"https://client.localhost/client.json",
		"javascript:alert(1)",
		"https://example.com/" + strings.Repeat("a", 2048),
	}
	for _, value := range invalid {
		if err := ValidateCIMDClientID(value); err == nil {
			t.Errorf("ValidateCIMDClientID(%q) = nil, want error", value)
		}
	}
}

func TestIsSpecialUseAddr(t *testing.T) {
	public := []string{
		"8.8.8.8",
		"1.1.1.1",
		"93.184.216.34",
		"2606:4700:4700::1111",
		"2001:4860:4860::8888",
	}
	for _, raw := range public {
		if isSpecialUseAddr(netip.MustParseAddr(raw)) {
			t.Errorf("isSpecialUseAddr(%s) = true, want false", raw)
		}
	}
	special := []string{
		"0.0.0.0",
		"0.1.2.3",
		"10.0.0.1",
		"100.64.0.1",
		"127.0.0.1",
		"169.254.1.1",
		"172.16.5.1",
		"192.0.0.1",
		"192.0.2.1",
		"192.168.1.1",
		"198.18.0.1",
		"198.51.100.1",
		"203.0.113.1",
		"224.0.0.1",
		"240.0.0.1",
		"255.255.255.255",
		"::",
		"::1",
		"fc00::1",
		"fd12::1",
		"fe80::1",
		"ff02::1",
		"2001:db8::1",
		"2002:7f00:1::1",
		"64:ff9b::7f00:1",
		"::ffff:127.0.0.1",
	}
	for _, raw := range special {
		if !isSpecialUseAddr(netip.MustParseAddr(raw)) {
			t.Errorf("isSpecialUseAddr(%s) = false, want true", raw)
		}
	}
}

func TestIsAllowedRedirectURI(t *testing.T) {
	valid := []string{
		"https://example.com/callback",
		"https://mishannn.github.io/gymlog/oauth/callback",
		"https://example.com:8443/callback?x=1",
		"http://localhost:5173/oauth/callback",
		"http://127.0.0.1:33418/callback",
		"http://[::1]:33418/callback",
	}
	for _, value := range valid {
		if !IsAllowedRedirectURI(value) {
			t.Errorf("IsAllowedRedirectURI(%q) = false, want true", value)
		}
	}
	invalid := []string{
		"",
		"http://example.com/callback",
		"https://example.com/callback#fragment",
		"https://example.com/callback#",
		"https://user:pass@example.com/callback",
		"https://*.example.com/callback",
		"https://example.com/call*back",
		"javascript:alert(1)",
		"/callback",
		"ftp://example.com/callback",
		"https://",
		"https://example.com/callback ",
		"https://example.com/callback\n",
		"https://example.com/" + strings.Repeat("a", 2048),
	}
	for _, value := range invalid {
		if IsAllowedRedirectURI(value) {
			t.Errorf("IsAllowedRedirectURI(%q) = true, want false", value)
		}
	}
}

func TestRedirectURIAllowed(t *testing.T) {
	registered := []string{
		"http://127.0.0.1/callback",
		"http://localhost/callback",
		"http://[::1]/callback",
		"https://client.example.com/callback",
	}
	valid := []string{
		"http://127.0.0.1/callback",
		"http://127.0.0.1:39305/callback",
		"http://localhost/callback",
		"http://localhost:5173/callback",
		"http://[::1]:39305/callback",
		"https://client.example.com/callback",
	}
	for _, value := range valid {
		if !RedirectURIAllowed(registered, value) {
			t.Errorf("RedirectURIAllowed(%q) = false, want true", value)
		}
	}
	invalid := []string{
		"http://127.0.0.1:39305/other",
		"http://127.0.0.1:39305/callback?x=1",
		"https://127.0.0.1:39305/callback",
		"http://localhost:39305/other",
		"http://127.0.0.1.evil.example/callback",
		"https://client.example.com:8443/callback",
		"http://client.example.com/callback",
		"http://127.0.0.1:39305/callback#fragment",
		"http://user@127.0.0.1:39305/callback",
	}
	for _, value := range invalid {
		if RedirectURIAllowed(registered, value) {
			t.Errorf("RedirectURIAllowed(%q) = true, want false", value)
		}
	}

	discovery := "https://client.example.com/oauth/client.json"
	cimdClient := &sqlc.OauthClient{
		ClientId: discovery, ClientDiscoveryId: &discovery,
		RedirectUris: `["http://127.0.0.1/callback"]`,
	}
	if !RedirectURIAllowedForClient(cimdClient, "http://127.0.0.1:39305/callback") {
		t.Error("CIMD client should accept a loopback redirect with an ephemeral port")
	}
	if RedirectURIAllowedForClient(cimdClient, "http://127.0.0.1:39305/other") {
		t.Error("CIMD client should reject a loopback redirect with a different path")
	}

	spa := &sqlc.OauthClient{
		ClientId:     "gymlog-spa",
		RedirectUris: `["http://localhost:5173/oauth/callback"]`,
	}
	if !RedirectURIAllowedForClient(spa, "http://localhost:5173/oauth/callback") {
		t.Error("pre-registered client should accept its exact redirect URI")
	}
	if RedirectURIAllowedForClient(spa, "http://localhost:9999/oauth/callback") {
		t.Error("pre-registered client should keep exact redirect URI matching")
	}
}

func validCIMDMetadata(clientID string) map[string]any {
	return map[string]any{
		"client_id":                  clientID,
		"client_name":                "Example MCP Client",
		"redirect_uris":              []any{"http://127.0.0.1:33418/callback"},
		"grant_types":                []any{"authorization_code", "refresh_token"},
		"response_types":             []any{"code"},
		"token_endpoint_auth_method": "none",
	}
}

func TestParseCIMDMetadata(t *testing.T) {
	const clientID = "https://client.example.com/oauth/metadata.json"

	t.Run("valid", func(t *testing.T) {
		parsed, err := parseCIMDMetadata(clientID, validCIMDMetadata(clientID))
		if err != nil {
			t.Fatalf("parse: %v", err)
		}
		if parsed.ClientID != clientID || parsed.ClientName != "Example MCP Client" || parsed.TokenEndpointAuthMethod != "none" {
			t.Fatalf("unexpected parsed metadata: %+v", parsed)
		}
		if len(parsed.RedirectURIs) != 1 || parsed.RedirectURIs[0] != "http://127.0.0.1:33418/callback" {
			t.Fatalf("redirects: %v", parsed.RedirectURIs)
		}
		if strings.Join(parsed.GrantTypes, ",") != "authorization_code,refresh_token" || strings.Join(parsed.ResponseTypes, ",") != "code" {
			t.Fatalf("grants/responses: %v %v", parsed.GrantTypes, parsed.ResponseTypes)
		}
	})

	t.Run("defaults assume none and authorization_code", func(t *testing.T) {
		raw := validCIMDMetadata(clientID)
		delete(raw, "grant_types")
		delete(raw, "response_types")
		delete(raw, "token_endpoint_auth_method")
		parsed, err := parseCIMDMetadata(clientID, raw)
		if err != nil {
			t.Fatalf("parse: %v", err)
		}
		if parsed.TokenEndpointAuthMethod != "none" {
			t.Fatalf("auth method = %q", parsed.TokenEndpointAuthMethod)
		}
		if strings.Join(parsed.GrantTypes, ",") != "authorization_code" {
			t.Fatalf("grants = %v", parsed.GrantTypes)
		}
		if strings.Join(parsed.ResponseTypes, ",") != "code" {
			t.Fatalf("responses = %v", parsed.ResponseTypes)
		}
	})

	t.Run("plural auth methods can include private_key_jwt alongside none", func(t *testing.T) {
		raw := validCIMDMetadata(clientID)
		delete(raw, "token_endpoint_auth_method")
		raw["token_endpoint_auth_methods_supported"] = []any{"none", "private_key_jwt"}
		parsed, err := parseCIMDMetadata(clientID, raw)
		if err != nil || parsed.TokenEndpointAuthMethod != "none" {
			t.Fatalf("parsed=%+v err=%v", parsed, err)
		}
	})

	t.Run("grant and response types are intersected with supported values", func(t *testing.T) {
		raw := validCIMDMetadata(clientID)
		raw["grant_types"] = []any{"client_credentials", "authorization_code", "refresh_token"}
		raw["response_types"] = []any{"token", "code"}
		parsed, err := parseCIMDMetadata(clientID, raw)
		if err != nil {
			t.Fatalf("parse: %v", err)
		}
		if strings.Join(parsed.GrantTypes, ",") != "authorization_code,refresh_token" {
			t.Fatalf("grants = %v", parsed.GrantTypes)
		}
		if strings.Join(parsed.ResponseTypes, ",") != "code" {
			t.Fatalf("responses = %v", parsed.ResponseTypes)
		}
	})

	t.Run("client name is truncated by runes", func(t *testing.T) {
		raw := validCIMDMetadata(clientID)
		raw["client_name"] = strings.Repeat("я", 250)
		parsed, err := parseCIMDMetadata(clientID, raw)
		if err != nil {
			t.Fatalf("parse: %v", err)
		}
		if utf8.RuneCountInString(parsed.ClientName) != 200 || !utf8.ValidString(parsed.ClientName) {
			t.Fatalf("name length = %d, valid utf8 = %v", utf8.RuneCountInString(parsed.ClientName), utf8.ValidString(parsed.ClientName))
		}
	})

	cases := []struct {
		name   string
		mutate func(map[string]any)
	}{
		{"missing client_id", func(m map[string]any) { delete(m, "client_id") }},
		{"mismatched client_id", func(m map[string]any) { m["client_id"] = "https://other.example.com/metadata.json" }},
		{"empty client_id", func(m map[string]any) { m["client_id"] = "" }},
		{"missing client_name", func(m map[string]any) { delete(m, "client_name") }},
		{"blank client_name", func(m map[string]any) { m["client_name"] = "   " }},
		{"missing redirect_uris", func(m map[string]any) { delete(m, "redirect_uris") }},
		{"empty redirect_uris", func(m map[string]any) { m["redirect_uris"] = []any{} }},
		{"too many redirect_uris", func(m map[string]any) {
			list := make([]any, 21)
			for i := range list {
				list[i] = "https://example.com/cb"
			}
			m["redirect_uris"] = list
		}},
		{"non-string redirect uri", func(m map[string]any) { m["redirect_uris"] = []any{42} }},
		{"wildcard redirect uri", func(m map[string]any) { m["redirect_uris"] = []any{"https://*.example.com/cb"} }},
		{"disallowed redirect scheme", func(m map[string]any) { m["redirect_uris"] = []any{"myapp://callback"} }},
		{"client_secret present", func(m map[string]any) { m["client_secret"] = "secret" }},
		{"client_secret_expires_at present", func(m map[string]any) { m["client_secret_expires_at"] = 0 }},
		{"singular shared secret auth", func(m map[string]any) { m["token_endpoint_auth_method"] = "client_secret_basic" }},
		{"plural shared secret auth", func(m map[string]any) {
			delete(m, "token_endpoint_auth_method")
			m["token_endpoint_auth_methods_supported"] = []any{"none", "client_secret_post"}
		}},
		{"plural only private_key_jwt", func(m map[string]any) {
			delete(m, "token_endpoint_auth_method")
			m["token_endpoint_auth_methods_supported"] = []any{"private_key_jwt"}
		}},
		{"singular absent from plural", func(m map[string]any) {
			m["token_endpoint_auth_method"] = "none"
			m["token_endpoint_auth_methods_supported"] = []any{"private_key_jwt"}
		}},
		{"plural empty", func(m map[string]any) {
			delete(m, "token_endpoint_auth_method")
			m["token_endpoint_auth_methods_supported"] = []any{}
		}},
		{"grant_types not an array", func(m map[string]any) { m["grant_types"] = "authorization_code" }},
		{"grant_types without authorization_code", func(m map[string]any) { m["grant_types"] = []any{"client_credentials"} }},
		{"grant_types empty", func(m map[string]any) { m["grant_types"] = []any{} }},
		{"response_types without code", func(m map[string]any) { m["response_types"] = []any{"token"} }},
		{"response_types empty", func(m map[string]any) { m["response_types"] = []any{} }},
		{"both jwks and jwks_uri", func(m map[string]any) {
			m["jwks"] = map[string]any{"keys": []any{}}
			m["jwks_uri"] = "https://client.example.com/jwks.json"
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			raw := validCIMDMetadata(clientID)
			tc.mutate(raw)
			if parsed, err := parseCIMDMetadata(clientID, raw); err == nil {
				t.Fatalf("parseCIMDMetadata() = %+v, want error", parsed)
			}
		})
	}
}

func requireCIMDError(t *testing.T, err error, transient bool) {
	t.Helper()
	if err == nil {
		t.Fatal("expected error, got nil")
	}
	var ce *cimdError
	if !errors.As(err, &ce) {
		t.Fatalf("error %v is not *cimdError", err)
	}
	if ce.transient != transient {
		t.Fatalf("transient = %v, want %v (err: %v)", ce.transient, transient, err)
	}
}

func TestCIMDPinnedFallbackDocuments(t *testing.T) {
	cases := []struct {
		clientID, name, redirect string
	}{
		{"https://chatgpt.com/oauth/client.json", "ChatGPT", "https://chatgpt.com/connector_platform_oauth_redirect"},
		{"https://chatgpt.com/oauth/codex/client.json", "Codex", "http://127.0.0.1/callback"},
		{"https://claude.ai/oauth/mcp-oauth-client-metadata", "Claude", "https://claude.ai/api/mcp/auth_callback"},
		{"https://claude.ai/oauth/claude-code-client-metadata", "Claude Code", "http://localhost/callback"},
		{"https://grok.com/oauth/mcp-client.json", "Grok", "https://grok.com/connectors-oauth-exchange-code/"},
		{"https://antigravity.google/oauth/client-metadata.json", "Google Antigravity", "https://antigravity.google/oauth-callback"},
		{"https://cursor.com/oauth/mcp-client.json", "Cursor", "https://www.cursor.com/agents/mcp/oauth/callback"},
		{"https://vscode.dev/oauth/client-metadata.json", "Visual Studio Code", "http://127.0.0.1:33418/"},
	}
	if len(cimdFallbackDocuments) != len(cases) {
		t.Fatalf("fallback documents = %d, want %d", len(cimdFallbackDocuments), len(cases))
	}
	for _, tc := range cases {
		raw, ok := cimdFallbackMetadata(tc.clientID)
		if !ok {
			t.Fatalf("no fallback for %s", tc.clientID)
		}
		parsed, err := parseCIMDMetadata(tc.clientID, raw)
		if err != nil {
			t.Fatalf("parse fallback %s: %v", tc.clientID, err)
		}
		if parsed.ClientName != tc.name {
			t.Fatalf("%s client_name = %q, want %q", tc.clientID, parsed.ClientName, tc.name)
		}
		if parsed.TokenEndpointAuthMethod != "none" {
			t.Fatalf("%s auth method = %q, want none", tc.clientID, parsed.TokenEndpointAuthMethod)
		}
		if !containsString(parsed.RedirectURIs, tc.redirect) {
			t.Fatalf("%s redirects = %v, missing %q", tc.clientID, parsed.RedirectURIs, tc.redirect)
		}
		if !containsString(parsed.GrantTypes, "authorization_code") || !containsString(parsed.GrantTypes, "refresh_token") {
			t.Fatalf("%s grants = %v", tc.clientID, parsed.GrantTypes)
		}
	}

	// Callers receive a copy and cannot mutate the pinned document.
	first, _ := cimdFallbackMetadata(cases[0].clientID)
	first["client_name"] = "Mutated"
	second, _ := cimdFallbackMetadata(cases[0].clientID)
	if second["client_name"] != cases[0].name {
		t.Fatalf("pinned fallback was mutated: %v", second["client_name"])
	}
}

func TestFetchCIMDDocument(t *testing.T) {
	var gotAccept string
	var redirectedHits int
	mux := http.NewServeMux()
	mux.HandleFunc("/client.json", func(w http.ResponseWriter, r *http.Request) {
		gotAccept = r.Header.Get("Accept")
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = w.Write([]byte(`{"client_id":"https://client.example.com/client.json","client_name":"Example"}`))
	})
	mux.HandleFunc("/client+json", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/oauth-client-metadata+json")
		_, _ = w.Write([]byte(`{"ok":true}`))
	})
	mux.HandleFunc("/html", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html")
		_, _ = w.Write([]byte(`{"client_id":"x"}`))
	})
	mux.HandleFunc("/no-content-type", func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(`{"client_id":"x"}`))
	})
	mux.HandleFunc("/redirect", func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, "/client.json", http.StatusFound)
	})
	mux.HandleFunc("/target", func(w http.ResponseWriter, r *http.Request) {
		redirectedHits++
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"client_id":"x"}`))
	})
	mux.HandleFunc("/missing", func(w http.ResponseWriter, r *http.Request) {
		http.NotFound(w, r)
	})
	mux.HandleFunc("/unavailable", func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "try later", http.StatusServiceUnavailable)
	})
	mux.HandleFunc("/too-large", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"client_id":"x","pad":"` + strings.Repeat("a", cimdMaxDocumentBytes) + `"}`))
	})
	mux.HandleFunc("/invalid-json", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`not json`))
	})
	mux.HandleFunc("/json-array", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`[]`))
	})
	server := httptest.NewTLSServer(mux)
	defer server.Close()
	client := server.Client()
	ctx := context.Background()

	metadata, err := fetchCIMDDocument(ctx, client, server.URL+"/client.json")
	if err != nil {
		t.Fatalf("valid fetch: %v", err)
	}
	if metadata["client_name"] != "Example" || gotAccept != "application/json" {
		t.Fatalf("metadata=%v accept=%q", metadata, gotAccept)
	}

	if metadata, err := fetchCIMDDocument(ctx, client, server.URL+"/client+json"); err != nil || metadata["ok"] != true {
		t.Fatalf("+json fetch: metadata=%v err=%v", metadata, err)
	}

	terminalCases := []string{"/html", "/no-content-type", "/redirect", "/missing", "/too-large", "/invalid-json", "/json-array"}
	for _, path := range terminalCases {
		_, err := fetchCIMDDocument(ctx, client, server.URL+path)
		requireCIMDError(t, err, false)
	}
	if redirectedHits != 0 {
		t.Fatalf("redirected target was hit %d times, want 0", redirectedHits)
	}

	_, err = fetchCIMDDocument(ctx, client, server.URL+"/unavailable")
	requireCIMDError(t, err, true)
}
