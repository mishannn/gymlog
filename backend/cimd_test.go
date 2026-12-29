package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"strings"
	"testing"
	"time"

	"gymlog/internal/database/sqlc"
)

func testJWTClaims(t *testing.T, token string) map[string]any {
	t.Helper()
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		t.Fatalf("token is not a JWT: %q", token)
	}
	raw, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		t.Fatalf("decode JWT payload: %v", err)
	}
	var claims map[string]any
	if err := json.Unmarshal(raw, &claims); err != nil {
		t.Fatalf("unmarshal JWT claims: %v", err)
	}
	return claims
}

func cimdMetadata(clientID, name string, redirectURIs []string, grantTypes []string) map[string]any {
	redirects := make([]any, len(redirectURIs))
	for i, uri := range redirectURIs {
		redirects[i] = uri
	}
	grants := make([]any, len(grantTypes))
	for i, grant := range grantTypes {
		grants[i] = grant
	}
	return map[string]any{
		"client_id":                  clientID,
		"client_name":                name,
		"redirect_uris":              redirects,
		"grant_types":                grants,
		"response_types":             []any{"code"},
		"token_endpoint_auth_method": "none",
	}
}

func TestCIMDMetadataDiscoveryAdvertising(t *testing.T) {
	for _, path := range []string{
		"/.well-known/oauth-authorization-server/api/auth",
		"/.well-known/oauth-authorization-server",
		"/.well-known/openid-configuration",
		"/.well-known/openid-configuration/api/auth",
		"/api/auth/.well-known/openid-configuration",
	} {
		resp, raw := doRequest(t, "GET", path, "", nil)
		if resp.StatusCode != 200 {
			t.Fatalf("%s: %d %s", path, resp.StatusCode, raw)
		}
		var metadata map[string]any
		if err := json.Unmarshal([]byte(raw), &metadata); err != nil {
			t.Fatalf("%s: invalid JSON: %v", path, err)
		}
		if metadata["client_id_metadata_document_supported"] != true {
			t.Fatalf("%s: client_id_metadata_document_supported = %v", path, metadata["client_id_metadata_document_supported"])
		}
		if metadata["authorization_response_iss_parameter_supported"] != true {
			t.Fatalf("%s: authorization_response_iss_parameter_supported = %v", path, metadata["authorization_response_iss_parameter_supported"])
		}
	}
}

func TestCIMDAuthorizationFlow(t *testing.T) {
	ctx := context.Background()
	const (
		clientID              = "https://client.example.com/oauth/client-metadata.json"
		registeredRedirectURI = "http://127.0.0.1/callback"
		redirectURI           = "http://127.0.0.1:43123/callback"
	)
	fetches := 0
	clientName := "Example MCP Client"
	var fetchErr error
	var fetchMeta map[string]any
	originalFetch := testSvcs.OAuth.CIMDFetch
	defer func() { testSvcs.OAuth.CIMDFetch = originalFetch }()
	testSvcs.OAuth.CIMDFetch = func(_ context.Context, id string) (map[string]any, error) {
		fetches++
		if id != clientID {
			return nil, errors.New("unknown client")
		}
		if fetchErr != nil {
			return nil, fetchErr
		}
		if fetchMeta != nil {
			return fetchMeta, nil
		}
		return cimdMetadata(id, clientName, []string{registeredRedirectURI}, []string{"authorization_code", "refresh_token"}), nil
	}

	cookie := signIn(t, "a@example.com", "password12345")

	authorize := func(state string) (*http.Response, string) {
		t.Helper()
		verifier := newVerifier()
		q := url.Values{}
		q.Set("client_id", clientID)
		q.Set("redirect_uri", redirectURI)
		q.Set("response_type", "code")
		q.Set("scope", "gymlog:read gymlog:write offline_access")
		q.Set("state", state)
		q.Set("code_challenge", pkceChallengeFor(verifier))
		q.Set("code_challenge_method", "S256")
		q.Set("resource", testBase+"/mcp")
		resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
		return resp, raw
	}

	// First authorization resolves the metadata document and asks for consent.
	resp, raw := authorize("cimd-state-1")
	if resp.StatusCode != 302 {
		t.Fatalf("authorize: %d %s", resp.StatusCode, raw)
	}
	consentURL := resp.Header.Get("Location")
	if !strings.HasPrefix(consentURL, "/consent?") {
		t.Fatalf("authorize location = %q, want /consent", consentURL)
	}
	if fetches != 1 {
		t.Fatalf("fetches after first authorize = %d, want 1", fetches)
	}

	consentResp, consentHTML := doRequest(t, "GET", consentURL, "", map[string]string{"cookie": cookie})
	if consentResp.StatusCode != 200 {
		t.Fatalf("consent page: %d %s", consentResp.StatusCode, consentHTML)
	}
	if !strings.Contains(consentHTML, "Example MCP Client") {
		t.Fatalf("consent page does not show client_name: %s", consentHTML)
	}
	if !strings.Contains(consentHTML, "127.0.0.1:43123") {
		t.Fatalf("consent page does not show redirect host: %s", consentHTML)
	}
	csrf := htmlValue(t, consentHTML, "csrf")
	oauthQuery := htmlValue(t, consentHTML, "oauth_query")
	consentCookie := cookieHeader(consentResp)
	form := url.Values{}
	form.Set("csrf", csrf)
	form.Set("oauth_query", oauthQuery)
	form.Set("decision", "allow")
	form.Set("lang", "en")
	accepted, acceptedRaw := doRequest(t, "POST", "/consent", form.Encode(), map[string]string{
		"origin": testBase, "cookie": cookie + "; " + consentCookie,
		"content-type": "application/x-www-form-urlencoded",
	})
	if accepted.StatusCode != 302 {
		t.Fatalf("consent submit: %d %s", accepted.StatusCode, acceptedRaw)
	}
	redirectLocation := accepted.Header.Get("Location")
	if !strings.HasPrefix(redirectLocation, redirectURI) {
		t.Fatalf("consent redirect = %q, want prefix %q", redirectLocation, redirectURI)
	}
	parsedRedirect, err := url.Parse(redirectLocation)
	if err != nil {
		t.Fatalf("parse redirect: %v", err)
	}
	code := parsedRedirect.Query().Get("code")
	if code == "" {
		t.Fatalf("no code in redirect %q", redirectLocation)
	}
	if parsedRedirect.Query().Get("state") != "cimd-state-1" {
		t.Fatalf("state = %q", parsedRedirect.Query().Get("state"))
	}
	if got := parsedRedirect.Query().Get("iss"); got != testBase+"/api/auth" {
		t.Fatalf("iss = %q, want %q", got, testBase+"/api/auth")
	}

	// The code is exchanged at the standard token endpoint with the URL
	// client_id. Repeat with a known PKCE verifier so the code can be exchanged.
	tokenForm := url.Values{}
	tokenForm.Set("grant_type", "authorization_code")
	tokenForm.Set("redirect_uri", redirectURI)
	tokenForm.Set("client_id", clientID)
	verifier := newVerifier()
	q := url.Values{}
	q.Set("client_id", clientID)
	q.Set("redirect_uri", redirectURI)
	q.Set("response_type", "code")
	q.Set("scope", "gymlog:read gymlog:write offline_access")
	q.Set("state", "cimd-state-exchange")
	q.Set("code_challenge", pkceChallengeFor(verifier))
	q.Set("code_challenge_method", "S256")
	q.Set("resource", testBase+"/mcp")
	resp, raw = doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 302 || !strings.HasPrefix(resp.Header.Get("Location"), redirectURI) {
		t.Fatalf("authorize (cached consent): %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	if fetches != 1 {
		t.Fatalf("fetches after cached authorize = %d, want 1", fetches)
	}
	parsedRedirect, err = url.Parse(resp.Header.Get("Location"))
	if err != nil {
		t.Fatalf("parse redirect: %v", err)
	}
	code = parsedRedirect.Query().Get("code")
	if code == "" {
		t.Fatalf("no code in cached redirect %q", resp.Header.Get("Location"))
	}
	if parsedRedirect.Query().Get("iss") != testBase+"/api/auth" {
		t.Fatalf("iss missing in cached redirect: %q", resp.Header.Get("Location"))
	}

	tokenForm.Set("code", code)
	tokenForm.Set("code_verifier", verifier)
	tokenResp, tokenRaw := doRequest(t, "POST", "/api/auth/oauth2/token", tokenForm.Encode(), map[string]string{
		"content-type": "application/x-www-form-urlencoded",
	})
	if tokenResp.StatusCode != 200 {
		t.Fatalf("token exchange: %d %s", tokenResp.StatusCode, tokenRaw)
	}
	var tokens map[string]any
	if err := json.Unmarshal([]byte(tokenRaw), &tokens); err != nil {
		t.Fatalf("token JSON: %v", err)
	}
	accessToken, _ := tokens["access_token"].(string)
	refreshToken, _ := tokens["refresh_token"].(string)
	if accessToken == "" || refreshToken == "" {
		t.Fatalf("token response missing tokens: %v", tokens)
	}
	claims := testJWTClaims(t, accessToken)
	if claims["client_id"] != clientID || claims["aud"] != testBase+"/mcp" {
		t.Fatalf("access token claims: %v", claims)
	}

	status, payload := mcpCall(t, accessToken, "tools/list", map[string]any{})
	if status != 200 {
		t.Fatalf("mcp tools/list: %d %v", status, payload)
	}
	if toolsList, _ := mapAt(payload, "result", "tools").([]any); len(toolsList) == 0 {
		t.Fatalf("mcp tools/list returned no tools: %v", payload)
	}

	// The resolved client is persisted as a CIMD-managed public client.
	row, err := testSvcs.Store.GetOAuthClientByClientID(ctx, clientID)
	if err != nil {
		t.Fatalf("get stored CIMD client: %v", err)
	}
	if row.ClientDiscoveryId == nil || *row.ClientDiscoveryId != clientID {
		t.Fatalf("clientDiscoveryId = %v", row.ClientDiscoveryId)
	}
	if row.Name == nil || *row.Name != "Example MCP Client" {
		t.Fatalf("stored name = %v", row.Name)
	}
	if row.TokenEndpointAuthMethod == nil || *row.TokenEndpointAuthMethod != "none" {
		t.Fatalf("token endpoint auth method = %v", row.TokenEndpointAuthMethod)
	}
	if !strings.Contains(row.RedirectUris, registeredRedirectURI) {
		t.Fatalf("stored redirectUris = %s", row.RedirectUris)
	}

	// Refresh token grant works for the CIMD client.
	refreshForm := url.Values{}
	refreshForm.Set("grant_type", "refresh_token")
	refreshForm.Set("refresh_token", refreshToken)
	refreshForm.Set("client_id", clientID)
	refreshResp, refreshRaw := doRequest(t, "POST", "/api/auth/oauth2/token", refreshForm.Encode(), map[string]string{
		"content-type": "application/x-www-form-urlencoded",
	})
	if refreshResp.StatusCode != 200 {
		t.Fatalf("refresh: %d %s", refreshResp.StatusCode, refreshRaw)
	}
	var refreshed map[string]any
	if err := json.Unmarshal([]byte(refreshRaw), &refreshed); err != nil {
		t.Fatalf("refresh JSON: %v", err)
	}
	if refreshed["access_token"] == accessToken || refreshed["refresh_token"] == refreshToken {
		t.Fatalf("refresh did not rotate tokens: %v", refreshed)
	}

	// After the cache TTL the document is fetched again and stored metadata is updated.
	old := time.Now().UTC().Add(-2 * time.Hour)
	oldName := "Old Name"
	if err := testSvcs.Store.UpdateOAuthClient(ctx, sqlc.UpdateOAuthClientParams{
		ClientId: clientID, Name: &oldName, RedirectUris: row.RedirectUris,
		Scopes: row.Scopes, UpdatedAt: &old,
	}); err != nil {
		t.Fatalf("age CIMD client: %v", err)
	}
	clientName = "Example MCP Client v2"
	resp, raw = authorize("cimd-state-3")
	if resp.StatusCode != 302 || !strings.HasPrefix(resp.Header.Get("Location"), redirectURI) {
		t.Fatalf("authorize after TTL: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	if fetches != 2 {
		t.Fatalf("fetches after TTL = %d, want 2", fetches)
	}
	refreshedRow, err := testSvcs.Store.GetOAuthClientByClientID(ctx, clientID)
	if err != nil {
		t.Fatalf("get refreshed CIMD client: %v", err)
	}
	if refreshedRow.Name == nil || *refreshedRow.Name != "Example MCP Client v2" {
		t.Fatalf("refreshed name = %v", refreshedRow.Name)
	}

	// A transient fetch failure while refreshing keeps the cached metadata usable.
	old = time.Now().UTC().Add(-2 * time.Hour)
	oldName = "Cached Name"
	if err := testSvcs.Store.UpdateOAuthClient(ctx, sqlc.UpdateOAuthClientParams{
		ClientId: clientID, Name: &oldName, RedirectUris: refreshedRow.RedirectUris,
		Scopes: refreshedRow.Scopes, UpdatedAt: &old,
	}); err != nil {
		t.Fatalf("age CIMD client: %v", err)
	}
	fetchErr = errors.New("temporary outage")
	resp, raw = authorize("cimd-state-4")
	if resp.StatusCode != 302 || !strings.HasPrefix(resp.Header.Get("Location"), redirectURI) {
		t.Fatalf("authorize during transient failure: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	if fetches != 3 {
		t.Fatalf("fetches during transient failure = %d, want 3", fetches)
	}
	cachedRow, err := testSvcs.Store.GetOAuthClientByClientID(ctx, clientID)
	if err != nil {
		t.Fatalf("get cached CIMD client: %v", err)
	}
	if cachedRow.Name == nil || *cachedRow.Name != "Cached Name" {
		t.Fatalf("cached client changed during transient failure: %v", cachedRow.Name)
	}

	// A terminal failure (client_id mismatch) while refreshing rejects the client.
	fetchErr = nil
	fetchMeta = cimdMetadata("https://other.example.com/oauth/client.json", "Impostor", []string{registeredRedirectURI}, []string{"authorization_code"})
	resp, raw = authorize("cimd-state-5")
	if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
		t.Fatalf("authorize with terminal metadata failure: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	if fetches != 4 {
		t.Fatalf("fetches after terminal failure = %d, want 4", fetches)
	}
}

func TestCIMDPinnedFallbackWhenMetadataFetchIsBlocked(t *testing.T) {
	ctx := context.Background()
	originalFetch := testSvcs.OAuth.CIMDFetch
	defer func() { testSvcs.OAuth.CIMDFetch = originalFetch }()
	testSvcs.OAuth.CIMDFetch = func(_ context.Context, id string) (map[string]any, error) {
		return nil, errors.New("client metadata endpoint returned HTTP 403")
	}

	email := uniqueEmail("cimd-fallback")
	if _, err := createUser(DB, email, "password12345", "Fallback", "user", true, nil); err != nil {
		t.Fatalf("create user: %v", err)
	}
	cookie := signIn(t, email, "password12345")

	cases := []struct {
		clientID, redirectURI, name string
	}{
		{"https://chatgpt.com/oauth/client.json", "https://chatgpt.com/connector_platform_oauth_redirect", "ChatGPT"},
		{"https://chatgpt.com/oauth/codex/client.json", "http://127.0.0.1:43130/callback", "Codex"},
		{"https://claude.ai/oauth/mcp-oauth-client-metadata", "https://claude.ai/api/mcp/auth_callback", "Claude"},
		{"https://claude.ai/oauth/claude-code-client-metadata", "http://localhost:43131/callback", "Claude Code"},
		{"https://grok.com/oauth/mcp-client.json", "https://grok.com/connectors-oauth-exchange-code/", "Grok"},
		{"https://antigravity.google/oauth/client-metadata.json", "https://antigravity.google/oauth-callback", "Google Antigravity"},
		{"https://cursor.com/oauth/mcp-client.json", "https://www.cursor.com/agents/mcp/oauth/callback", "Cursor"},
		{"https://vscode.dev/oauth/client-metadata.json", "https://vscode.dev/redirect", "Visual Studio Code"},
	}
	for _, tc := range cases {
		q := url.Values{}
		q.Set("client_id", tc.clientID)
		q.Set("redirect_uri", tc.redirectURI)
		q.Set("response_type", "code")
		q.Set("scope", "openid email offline_access gymlog:read gymlog:write")
		q.Set("state", "fallback-state")
		q.Set("code_challenge", pkceChallengeFor(newVerifier()))
		q.Set("code_challenge_method", "S256")
		q.Set("resource", testBase+"/mcp")
		resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
		if resp.StatusCode != 302 || !strings.HasPrefix(resp.Header.Get("Location"), "/consent?") {
			t.Fatalf("%s: authorize: %d %s loc=%s", tc.clientID, resp.StatusCode, raw, resp.Header.Get("Location"))
		}
		consentResp, consentHTML := doRequest(t, "GET", resp.Header.Get("Location"), "", map[string]string{"cookie": cookie})
		if consentResp.StatusCode != 200 || !strings.Contains(consentHTML, tc.name) {
			t.Fatalf("%s: consent page: %d %s", tc.clientID, consentResp.StatusCode, consentHTML)
		}
		row, err := testSvcs.Store.GetOAuthClientByClientID(ctx, tc.clientID)
		if err != nil || row.Name == nil || *row.Name != tc.name {
			t.Fatalf("%s: stored client = %+v err=%v", tc.clientID, row, err)
		}
		if row.ClientDiscoveryId == nil || *row.ClientDiscoveryId != tc.clientID {
			t.Fatalf("%s: clientDiscoveryId = %v", tc.clientID, row.ClientDiscoveryId)
		}
	}
}

func TestCIMDChatGPTFallbackFullFlow(t *testing.T) {
	originalFetch := testSvcs.OAuth.CIMDFetch
	defer func() { testSvcs.OAuth.CIMDFetch = originalFetch }()
	testSvcs.OAuth.CIMDFetch = func(_ context.Context, id string) (map[string]any, error) {
		return nil, errors.New("client metadata endpoint returned HTTP 403")
	}

	email := uniqueEmail("chatgpt-fallback")
	if _, err := createUser(DB, email, "password12345", "ChatGPT User", "user", true, nil); err != nil {
		t.Fatalf("create user: %v", err)
	}
	cookie := signIn(t, email, "password12345")
	const (
		clientID    = "https://chatgpt.com/oauth/client.json"
		redirectURI = "https://chatgpt.com/connector_platform_oauth_redirect"
		state       = "oauth_s_6b33b07b8a548191a8299d70d31f1e5e"
	)
	verifier := newVerifier()
	q := url.Values{}
	q.Set("client_id", clientID)
	q.Set("redirect_uri", redirectURI)
	q.Set("response_type", "code")
	q.Set("scope", "openid email offline_access gymlog:read gymlog:write")
	q.Set("state", state)
	q.Set("code_challenge", pkceChallengeFor(verifier))
	q.Set("code_challenge_method", "S256")
	q.Set("resource", testBase+"/mcp")
	q.Set("ui_locales", "ru-RU")

	resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 302 || !strings.HasPrefix(resp.Header.Get("Location"), "/consent?") {
		t.Fatalf("authorize: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	consentResp, consentHTML := doRequest(t, "GET", resp.Header.Get("Location"), "", map[string]string{"cookie": cookie})
	if consentResp.StatusCode != 200 || !strings.Contains(consentHTML, "ChatGPT") {
		t.Fatalf("consent page: %d %s", consentResp.StatusCode, consentHTML)
	}
	form := url.Values{}
	form.Set("csrf", htmlValue(t, consentHTML, "csrf"))
	form.Set("oauth_query", htmlValue(t, consentHTML, "oauth_query"))
	form.Set("decision", "allow")
	form.Set("lang", "en")
	accepted, acceptedRaw := doRequest(t, "POST", "/consent", form.Encode(), map[string]string{
		"origin": testBase, "cookie": cookie + "; " + cookieHeader(consentResp),
		"content-type": "application/x-www-form-urlencoded",
	})
	if accepted.StatusCode != 302 {
		t.Fatalf("consent submit: %d %s", accepted.StatusCode, acceptedRaw)
	}
	location := accepted.Header.Get("Location")
	if !strings.HasPrefix(location, redirectURI+"?") {
		t.Fatalf("consent redirect = %q", location)
	}
	parsed, err := url.Parse(location)
	if err != nil {
		t.Fatalf("parse redirect: %v", err)
	}
	code := parsed.Query().Get("code")
	if code == "" || parsed.Query().Get("state") != state {
		t.Fatalf("redirect query = %v", parsed.Query())
	}

	tokenForm := url.Values{}
	tokenForm.Set("grant_type", "authorization_code")
	tokenForm.Set("code", code)
	tokenForm.Set("redirect_uri", redirectURI)
	tokenForm.Set("client_id", clientID)
	tokenForm.Set("code_verifier", verifier)
	tokenResp, tokenRaw := doRequest(t, "POST", "/api/auth/oauth2/token", tokenForm.Encode(), map[string]string{
		"content-type": "application/x-www-form-urlencoded",
	})
	if tokenResp.StatusCode != 200 {
		t.Fatalf("token exchange: %d %s", tokenResp.StatusCode, tokenRaw)
	}
	var tokens map[string]any
	if err := json.Unmarshal([]byte(tokenRaw), &tokens); err != nil {
		t.Fatalf("token JSON: %v", err)
	}
	accessToken, _ := tokens["access_token"].(string)
	if accessToken == "" || tokens["refresh_token"] == nil {
		t.Fatalf("token response: %v", tokens)
	}
	claims := testJWTClaims(t, accessToken)
	if claims["client_id"] != clientID || claims["aud"] != testBase+"/mcp" {
		t.Fatalf("access token claims: %v", claims)
	}
	status, payload := mcpCall(t, accessToken, "tools/list", map[string]any{})
	if status != 200 {
		t.Fatalf("mcp tools/list: %d %v", status, payload)
	}
	if toolsList, _ := mapAt(payload, "result", "tools").([]any); len(toolsList) == 0 {
		t.Fatalf("mcp tools/list returned no tools: %v", payload)
	}
}

func TestCIMDInvalidMetadataAndSSRFGuards(t *testing.T) {
	ctx := context.Background()
	const (
		goodClientID    = "https://good.example.com/oauth/client.json"
		goodRedirectURI = "https://client.example.com/callback"
	)
	hookCalls := map[string]int{}
	metadataByID := map[string]map[string]any{
		goodClientID: cimdMetadata(goodClientID, "Good Client", []string{goodRedirectURI}, []string{"authorization_code"}),
	}
	originalFetch := testSvcs.OAuth.CIMDFetch
	defer func() { testSvcs.OAuth.CIMDFetch = originalFetch }()
	testSvcs.OAuth.CIMDFetch = func(_ context.Context, id string) (map[string]any, error) {
		hookCalls[id]++
		if id == "https://down.example.com/oauth/client.json" {
			return nil, errors.New("metadata host is unavailable")
		}
		if metadata, ok := metadataByID[id]; ok {
			return metadata, nil
		}
		return nil, errors.New("not found")
	}

	cookie := signIn(t, "b@example.com", "password12345")
	authorize := func(clientID, redirectURI string) (*http.Response, string) {
		t.Helper()
		q := url.Values{}
		q.Set("client_id", clientID)
		q.Set("redirect_uri", redirectURI)
		q.Set("response_type", "code")
		q.Set("scope", "gymlog:read gymlog:write")
		q.Set("state", "bad-state")
		q.Set("code_challenge", pkceChallengeFor(newVerifier()))
		q.Set("code_challenge_method", "S256")
		q.Set("resource", testBase+"/mcp")
		return doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
	}

	t.Run("client_id mismatch is rejected without redirecting", func(t *testing.T) {
		clientID := "https://mismatch.example.com/oauth/client.json"
		metadataByID[clientID] = cimdMetadata("https://other.example.com/oauth/client.json", "Mismatch", []string{goodRedirectURI}, []string{"authorization_code"})
		resp, raw := authorize(clientID, goodRedirectURI)
		if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
			t.Fatalf("status=%d location=%q body=%s", resp.StatusCode, resp.Header.Get("Location"), raw)
		}
		client, err := testSvcs.OAuth.GetClient(ctx, clientID)
		if err != nil || client != nil {
			t.Fatalf("mismatched client was stored: client=%+v err=%v", client, err)
		}
	})

	t.Run("missing client_name is rejected", func(t *testing.T) {
		clientID := "https://noname.example.com/oauth/client.json"
		metadata := cimdMetadata(clientID, "Name", []string{goodRedirectURI}, []string{"authorization_code"})
		delete(metadata, "client_name")
		metadataByID[clientID] = metadata
		resp, raw := authorize(clientID, goodRedirectURI)
		if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
			t.Fatalf("status=%d location=%q body=%s", resp.StatusCode, resp.Header.Get("Location"), raw)
		}
	})

	t.Run("unregistered redirect_uri is rejected", func(t *testing.T) {
		resp, raw := authorize(goodClientID, "https://attacker.example.com/callback")
		if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
			t.Fatalf("status=%d location=%q body=%s", resp.StatusCode, resp.Header.Get("Location"), raw)
		}
	})

	t.Run("CIMD loopback redirect with a different path is rejected", func(t *testing.T) {
		clientID := "https://loopback.example.com/oauth/client.json"
		metadataByID[clientID] = cimdMetadata(clientID, "Loopback Client", []string{"http://127.0.0.1/callback"}, []string{"authorization_code"})
		resp, raw := authorize(clientID, "http://127.0.0.1:43125/other")
		if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
			t.Fatalf("status=%d location=%q body=%s", resp.StatusCode, resp.Header.Get("Location"), raw)
		}
	})

	t.Run("unavailable metadata host returns a client error", func(t *testing.T) {
		resp, raw := authorize("https://down.example.com/oauth/client.json", goodRedirectURI)
		if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
			t.Fatalf("status=%d location=%q body=%s", resp.StatusCode, resp.Header.Get("Location"), raw)
		}
	})

	t.Run("non-public and invalid client identifier URLs are not fetched", func(t *testing.T) {
		for _, clientID := range []string{
			"http://good.example.com/oauth/client.json",
			"https://127.0.0.1/oauth/client.json",
			"https://localhost/oauth/client.json",
			"https://good.example.com/",
			"https://good.example.com/oauth/client.json?x=1",
		} {
			before := hookCalls[clientID]
			resp, raw := authorize(clientID, goodRedirectURI)
			if resp.StatusCode != 400 || resp.Header.Get("Location") != "" {
				t.Fatalf("%s: status=%d location=%q body=%s", clientID, resp.StatusCode, resp.Header.Get("Location"), raw)
			}
			if hookCalls[clientID] != before {
				t.Fatalf("%s: metadata fetcher was called for an invalid client identifier URL", clientID)
			}
		}
	})

	t.Run("authorization-only CIMD client does not receive a refresh token", func(t *testing.T) {
		clientID := "https://nogrant.example.com/oauth/client.json"
		redirectURI := "http://127.0.0.1:43124/callback"
		metadataByID[clientID] = cimdMetadata(clientID, "No Refresh Client", []string{redirectURI}, []string{"authorization_code"})
		verifier := newVerifier()
		q := url.Values{}
		q.Set("client_id", clientID)
		q.Set("redirect_uri", redirectURI)
		q.Set("response_type", "code")
		q.Set("scope", "gymlog:read gymlog:write offline_access")
		q.Set("state", "no-refresh-state")
		q.Set("code_challenge", pkceChallengeFor(verifier))
		q.Set("code_challenge_method", "S256")
		q.Set("resource", testBase+"/mcp")
		resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
		if resp.StatusCode != 302 || !strings.HasPrefix(resp.Header.Get("Location"), "/consent?") {
			t.Fatalf("authorize: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
		}
		consentResp, consentHTML := doRequest(t, "GET", resp.Header.Get("Location"), "", map[string]string{"cookie": cookie})
		if consentResp.StatusCode != 200 {
			t.Fatalf("consent page: %d %s", consentResp.StatusCode, consentHTML)
		}
		form := url.Values{}
		form.Set("csrf", htmlValue(t, consentHTML, "csrf"))
		form.Set("oauth_query", htmlValue(t, consentHTML, "oauth_query"))
		form.Set("decision", "allow")
		form.Set("lang", "en")
		accepted, acceptedRaw := doRequest(t, "POST", "/consent", form.Encode(), map[string]string{
			"origin": testBase, "cookie": cookie + "; " + cookieHeader(consentResp),
			"content-type": "application/x-www-form-urlencoded",
		})
		if accepted.StatusCode != 302 {
			t.Fatalf("consent: %d %s", accepted.StatusCode, acceptedRaw)
		}
		parsed, _ := url.Parse(accepted.Header.Get("Location"))
		code := parsed.Query().Get("code")
		if code == "" {
			t.Fatalf("no code in %q", accepted.Header.Get("Location"))
		}
		tokenForm := url.Values{}
		tokenForm.Set("grant_type", "authorization_code")
		tokenForm.Set("code", code)
		tokenForm.Set("redirect_uri", redirectURI)
		tokenForm.Set("client_id", clientID)
		tokenForm.Set("code_verifier", verifier)
		tokenResp, tokenRaw := doRequest(t, "POST", "/api/auth/oauth2/token", tokenForm.Encode(), map[string]string{
			"content-type": "application/x-www-form-urlencoded",
		})
		if tokenResp.StatusCode != 200 {
			t.Fatalf("token: %d %s", tokenResp.StatusCode, tokenRaw)
		}
		var tokens map[string]any
		if err := json.Unmarshal([]byte(tokenRaw), &tokens); err != nil {
			t.Fatalf("token JSON: %v", err)
		}
		if tokens["access_token"] == nil {
			t.Fatalf("missing access_token: %v", tokens)
		}
		if _, ok := tokens["refresh_token"]; ok {
			t.Fatalf("authorization-only client received refresh_token: %v", tokens)
		}
	})
}
