package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"html"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"

	"gymlog/internal/accounts"
	"gymlog/internal/catalog"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/exercises"
	"gymlog/internal/httpapi"
	"gymlog/internal/jsonutil"
	"gymlog/internal/oauth"
	"gymlog/internal/services"
)

const (
	testBase     = "https://example.com"
	testAppHome  = "https://mishannn.github.io/gymlog/"
	testRedirect = "https://mishannn.github.io/gymlog/oauth/callback"
)

var (
	testServer *httptest.Server
	testSvcs   *services.Set
	testDBPath = filepath.Join(os.TempDir(), fmt.Sprintf("gymlog-go-test-%d.db", os.Getpid()))
	testClient = &http.Client{
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
)

var fixtureDataset = []catalog.ExerciseData{
	{
		ID: "0001", Name: "3/4 sit-up", NameRu: "Скручивания 3/4", Category: "waist",
		Equipment: "body weight", Target: "abs", MuscleGroup: "hip flexors",
		SecondaryMuscles: []string{"hip flexors", "lower back"}, StepsRu: []string{"Лечь", "Подняться"},
		Image: "images/0001.jpg", Gif: "videos/0001.gif", Attribution: "test",
	},
	{
		ID: "0025", Name: "barbell bench press", NameRu: "Жим штанги лёжа", Category: "chest",
		Equipment: "barbell", Target: "pectorals", MuscleGroup: "pectorals",
		SecondaryMuscles: []string{"triceps", "delts"}, StepsRu: []string{"Лечь", "Жать"},
		Image: "images/0025.jpg", Gif: "videos/0025.gif", Attribution: "test",
	},
	{
		ID: "0043", Name: "barbell full squat", NameRu: "Приседания со штангой", Category: "upper legs",
		Equipment: "barbell", Target: "glutes", MuscleGroup: "glutes",
		SecondaryMuscles: []string{"quads", "hamstrings"}, StepsRu: []string{"Встать", "Присесть"},
		Image: "images/0043.jpg", Gif: "videos/0043.gif", Attribution: "test",
	},
	{
		ID: "0100", Name: "dumbbell bench press", NameRu: "Жим гантелей лёжа", Category: "chest",
		Equipment: "dumbbell", Target: "pectorals", MuscleGroup: "pectorals",
		SecondaryMuscles: []string{"triceps", "delts"}, StepsRu: []string{"Лечь", "Жать"},
		Image: "images/0100.jpg", Gif: "videos/0100.gif", Attribution: "test",
	},
	{
		ID: "0200", Name: "barbell romanian deadlift", NameRu: "Румынская тяга", Category: "upper legs",
		Equipment: "barbell", Target: "hamstrings", MuscleGroup: "hamstrings",
		SecondaryMuscles: []string{"glutes"}, StepsRu: []string{"Взять", "Тянуть"},
		Image: "images/0200.jpg", Gif: "videos/0200.gif", Attribution: "test",
	},
}

func TestMain(m *testing.M) {
	os.Setenv("DATABASE_URL", "sqlite+aiosqlite:///"+testDBPath)
	os.Setenv("BETTER_AUTH_URL", testBase)
	os.Setenv("APP_ORIGIN", "https://mishannn.github.io")
	os.Setenv("APP_HOME_URL", testAppHome)
	os.Setenv("BETTER_AUTH_SECRET", "test-secret-at-least-32-characters-long")
	os.Setenv("ADMIN_BOOTSTRAP_TOKEN", "test-bootstrap-token")
	_ = os.Remove(testDBPath)
	settings := config.Load()
	db, err := database.Open(settings)
	if err != nil {
		fmt.Println("open db error:", err)
		os.Exit(1)
	}
	DB = db
	ctx := context.Background()
	if err := database.Migrate(ctx, db); err != nil {
		fmt.Println("schema error:", err)
		os.Exit(1)
	}
	err = db.InTx(ctx, func(store *database.Store) error {
		ex := exercises.New(store)
		if err := ex.SeedReference(ctx, nil); err != nil {
			return err
		}
		_, err := ex.SeedDataset(ctx, fixtureDataset)
		return err
	})
	if err != nil {
		fmt.Println("seed error:", err)
		os.Exit(1)
	}
	testSvcs = services.New(db, settings)
	svcs := testSvcs
	if err := svcs.OAuth.EnsureResources(ctx); err != nil {
		fmt.Println("create resource error:", err)
		os.Exit(1)
	}
	now := time.Now().UTC()
	disabled, skip, pkce := false, false, true
	authMethod, appType := "none", "web"
	name := "Gymlog SPA"
	redirectJSON := jsonutil.Marshal([]string{testRedirect})
	scopesJSON := jsonutil.Marshal(oauth.OAuthScopes)
	grantJSON := jsonutil.Marshal([]string{"authorization_code", "refresh_token"})
	responseJSON := jsonutil.Marshal([]string{"code"})
	spa := sqlc.InsertOAuthClientParams{
		ID: "client_gymlog_spa", ClientId: "gymlog-spa", Name: &name,
		RedirectUris: redirectJSON, Scopes: &scopesJSON,
		TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
		GrantTypes: &grantJSON, ResponseTypes: &responseJSON, RequirePKCE: &pkce,
		Disabled: &disabled, SkipConsent: &skip, CreatedAt: &now, UpdatedAt: &now,
	}
	if err := db.Store().InsertOAuthClient(ctx, spa); err != nil {
		fmt.Println("create client error:", err)
		os.Exit(1)
	}
	for _, u := range []struct{ email, name, role string }{
		{"admin@example.com", "Admin", "admin"},
		{"a@example.com", "A", "user"},
		{"b@example.com", "B", "user"},
	} {
		if _, err := createUser(DB, u.email, "password12345", u.name, u.role, true, nil); err != nil {
			fmt.Println("create user error:", err, u.email)
			os.Exit(1)
		}
	}
	_ = accounts.New
	testServer = httptest.NewServer(httpapi.New(svcs).Router())
	code := m.Run()
	testServer.Close()
	_ = os.Remove(testDBPath)
	os.Exit(code)
}

func doRequest(t *testing.T, method, path string, body string, headers map[string]string) (*http.Response, string) {
	t.Helper()
	var reader io.Reader
	if body != "" {
		reader = strings.NewReader(body)
	}
	req, err := http.NewRequest(method, testServer.URL+path, reader)
	if err != nil {
		t.Fatal(err)
	}
	for k, v := range headers {
		req.Header.Set(k, v)
	}
	resp, err := testClient.Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)
	return resp, string(raw)
}

func cookieHeader(resp *http.Response) string {
	values := resp.Header.Values("Set-Cookie")
	parts := make([]string, 0, len(values))
	for _, v := range values {
		parts = append(parts, strings.SplitN(v, ";", 2)[0])
	}
	return strings.Join(parts, "; ")
}

func signIn(t *testing.T, email, password string) string {
	t.Helper()
	body, _ := json.Marshal(map[string]any{"email": email, "password": password})
	resp, raw := doRequest(t, "POST", "/api/auth/sign-in/email", string(body), map[string]string{
		"content-type": "application/json", "origin": testBase,
	})
	if resp.StatusCode != 200 {
		t.Fatalf("sign in %s: %d %s", email, resp.StatusCode, raw)
	}
	return cookieHeader(resp)
}

func htmlValue(t *testing.T, text, name string) string {
	t.Helper()
	re := regexp.MustCompile(`name="` + regexp.QuoteMeta(name) + `" value="([^"]*)"`)
	m := re.FindStringSubmatch(text)
	if len(m) < 2 {
		t.Fatalf("no %s in page", name)
	}
	return html.UnescapeString(m[1])
}

func b64url(data []byte) string {
	return base64.RawURLEncoding.EncodeToString(data)
}

func newVerifier() string {
	return b64url([]byte("0123456789abcdef0123456789abcdef0123456789ab"))
}

func pkceChallengeFor(verifier string) string {
	sum := sha256.Sum256([]byte(verifier))
	return b64url(sum[:])
}

func oauthToken(t *testing.T, cookie, resource, scope string) map[string]any {
	t.Helper()
	if resource == "" {
		resource = testBase + "/api"
	}
	if scope == "" {
		scope = "gymlog:read gymlog:write offline_access"
	}
	verifier := newVerifier()
	q := url.Values{}
	q.Set("client_id", "gymlog-spa")
	q.Set("redirect_uri", testRedirect)
	q.Set("response_type", "code")
	q.Set("scope", scope)
	q.Set("state", "test-state")
	q.Set("code_challenge", pkceChallengeFor(verifier))
	q.Set("code_challenge_method", "S256")
	q.Set("resource", resource)
	resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 302 {
		t.Fatalf("authorize: %d %s", resp.StatusCode, raw)
	}
	location := resp.Header.Get("Location")
	var code string
	if strings.HasPrefix(location, testRedirect) {
		u, _ := url.Parse(location)
		code = u.Query().Get("code")
	} else {
		consentResp, consentHTML := doRequest(t, "GET", location, "", map[string]string{"cookie": cookie})
		if consentResp.StatusCode != 200 {
			t.Fatalf("consent page: %d %s (loc %s)", consentResp.StatusCode, consentHTML, location)
		}
		csrf := htmlValue(t, consentHTML, "csrf")
		oauthQuery := htmlValue(t, consentHTML, "oauth_query")
		cc := cookieHeader(consentResp)
		form := url.Values{}
		form.Set("csrf", csrf)
		form.Set("oauth_query", oauthQuery)
		form.Set("decision", "allow")
		form.Set("lang", "en")
		accepted, acceptedRaw := doRequest(t, "POST", "/consent", form.Encode(), map[string]string{
			"origin": testBase, "cookie": cookie + "; " + cc,
			"content-type": "application/x-www-form-urlencoded",
		})
		if accepted.StatusCode != 302 {
			t.Fatalf("consent submit: %d %s", accepted.StatusCode, acceptedRaw)
		}
		u, _ := url.Parse(accepted.Header.Get("Location"))
		code = u.Query().Get("code")
	}
	if code == "" {
		t.Fatalf("no code in location %s", location)
	}
	exBody, _ := json.Marshal(map[string]any{
		"code": code, "code_verifier": verifier, "client_id": "gymlog-spa", "redirect_uri": testRedirect,
	})
	exResp, exRaw := doRequest(t, "POST", "/api/auth/spa/exchange", string(exBody), map[string]string{
		"content-type": "application/json",
	})
	if exResp.StatusCode != 200 {
		t.Fatalf("exchange: %d %s", exResp.StatusCode, exRaw)
	}
	var out map[string]any
	_ = json.Unmarshal([]byte(exRaw), &out)
	return out
}

func mcpCall(t *testing.T, token, method string, params any) (int, map[string]any) {
	t.Helper()
	payload := map[string]any{"jsonrpc": "2.0", "id": 1, "method": method}
	if params != nil {
		payload["params"] = params
	}
	rawBody, _ := json.Marshal(payload)
	resp, raw := doRequest(t, "POST", "/mcp", string(rawBody), map[string]string{
		"authorization": "Bearer " + token,
		"content-type":  "application/json",
		"accept":        "application/json, text/event-stream",
	})
	var out map[string]any
	_ = json.Unmarshal([]byte(raw), &out)
	return resp.StatusCode, out
}

func tool(t *testing.T, token, name string, args map[string]any) map[string]any {
	t.Helper()
	status, payload := mcpCall(t, token, "tools/call", map[string]any{"name": name, "arguments": args})
	if status != 200 {
		t.Fatalf("tool %s status %d: %v", name, status, payload)
	}
	result, _ := payload["result"].(map[string]any)
	if sc, ok := result["structuredContent"].(map[string]any); ok && sc != nil {
		return sc
	}
	content, _ := result["content"].([]any)
	if len(content) > 0 {
		item, _ := content[0].(map[string]any)
		if txt, ok := item["text"].(string); ok {
			var out map[string]any
			_ = json.Unmarshal([]byte(txt), &out)
			return out
		}
	}
	t.Fatalf("tool %s bad result: %v", name, payload)
	return nil
}

func apiCall(t *testing.T, token, method, path string, body any) (*http.Response, map[string]any) {
	t.Helper()
	var rawBody string
	if body != nil {
		b, _ := json.Marshal(body)
		rawBody = string(b)
	}
	resp, raw := doRequest(t, method, path, rawBody, map[string]string{
		"authorization": "Bearer " + token,
		"content-type":  "application/json",
	})
	var out map[string]any
	_ = json.Unmarshal([]byte(raw), &out)
	return resp, out
}

func adminCSRF(t *testing.T, adminCookie string) (string, string) {
	t.Helper()
	resp, raw := doRequest(t, "GET", "/admin/csrf", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 {
		t.Fatalf("admin csrf: %d %s", resp.StatusCode, raw)
	}
	var out map[string]any
	_ = json.Unmarshal([]byte(raw), &out)
	return out["token"].(string), cookieHeader(resp)
}

func adminHeaders(adminCookie, csrf, csrfCookie string) map[string]string {
	return map[string]string{
		"content-type": "application/json",
		"cookie":       adminCookie + "; " + csrfCookie,
		"origin":       testBase,
		"x-csrf-token": csrf,
	}
}

func createAdminUser(t *testing.T, adminCookie, email, password, name, role string) map[string]any {
	t.Helper()
	csrf, csrfCookie := adminCSRF(t, adminCookie)
	body, _ := json.Marshal(map[string]any{"email": email, "password": password, "name": name, "role": role})
	resp, raw := doRequest(t, "POST", "/admin/users", string(body), adminHeaders(adminCookie, csrf, csrfCookie))
	if resp.StatusCode != 201 {
		t.Fatalf("create user: %d %s", resp.StatusCode, raw)
	}
	var out map[string]any
	_ = json.Unmarshal([]byte(raw), &out)
	return out["user"].(map[string]any)
}

func mapAt(m map[string]any, keys ...string) any {
	var cur any = m
	for _, k := range keys {
		mm, ok := cur.(map[string]any)
		if !ok {
			return nil
		}
		cur = mm[k]
	}
	return cur
}

func TestHealthDiscoveryAndHardening(t *testing.T) {
	resp, raw := doRequest(t, "GET", "/health", "", nil)
	if resp.StatusCode != 200 || !strings.Contains(raw, `"service":"gymlog-api"`) {
		t.Fatalf("health: %d %s", resp.StatusCode, raw)
	}
	resp, raw = doRequest(t, "GET", "/.well-known/oauth-protected-resource/mcp", "", nil)
	if resp.StatusCode != 200 || !strings.Contains(raw, `"resource":"https://example.com/mcp"`) {
		t.Fatalf("prm: %d %s", resp.StatusCode, raw)
	}
	resp, raw = doRequest(t, "GET", "/.well-known/oauth-authorization-server/api/auth", "", nil)
	if resp.StatusCode != 200 || !strings.Contains(raw, `"issuer":"https://example.com/api/auth"`) {
		t.Fatalf("as metadata: %d %s", resp.StatusCode, raw)
	}
	resp, _ = doRequest(t, "OPTIONS", "/api/sync", "", map[string]string{
		"origin": "https://mishannn.github.io", "access-control-request-method": "POST",
	})
	if resp.StatusCode != 204 || resp.Header.Get("Access-Control-Allow-Origin") != "https://mishannn.github.io" {
		t.Fatalf("cors preflight: %d %v", resp.StatusCode, resp.Header)
	}
	resp, _ = doRequest(t, "GET", "/api/sync", "", nil)
	if resp.StatusCode != 401 {
		t.Fatalf("sync unauth: %d", resp.StatusCode)
	}
	resp, raw = doRequest(t, "POST", "/mcp", `{"jsonrpc":"2.0","id":1,"method":"tools/list"}`, map[string]string{"content-type": "application/json"})
	if resp.StatusCode != 401 || !strings.Contains(resp.Header.Get("WWW-Authenticate"), "resource_metadata=") {
		t.Fatalf("mcp unauth: %d %s hdr=%s", resp.StatusCode, raw, resp.Header.Get("WWW-Authenticate"))
	}
	resp, raw = doRequest(t, "GET", "/", "", nil)
	if resp.StatusCode != 200 || !strings.Contains(raw, "Gymlog API") || !strings.Contains(raw, `href="https://mishannn.github.io/gymlog/"`) {
		t.Fatalf("home: %d %s", resp.StatusCode, raw)
	}
	if !strings.Contains(resp.Header.Get("Content-Security-Policy"), "frame-ancestors 'none'") || resp.Header.Get("X-Frame-Options") != "DENY" {
		t.Fatalf("headers: %v", resp.Header)
	}
	if resp.Header.Get("Cache-Control") != "no-store" || !strings.Contains(resp.Header.Get("Strict-Transport-Security"), "max-age=") {
		t.Fatalf("headers2: %v", resp.Header)
	}
}

func TestBootstrapAndAdminJSON(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	body, _ := json.Marshal(map[string]any{"email": "x@example.com", "password": "password12345", "name": "X"})
	resp, raw := doRequest(t, "POST", "/admin/bootstrap", string(body), map[string]string{
		"content-type": "application/json", "X-Bootstrap-Token": "test-bootstrap-token",
	})
	if resp.StatusCode != 409 {
		t.Fatalf("bootstrap second: %d %s", resp.StatusCode, raw)
	}
	csrf, csrfCookie := adminCSRF(t, adminCookie)
	resp, raw = doRequest(t, "GET", "/admin/users", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, "a@example.com") || strings.Contains(raw, "clientSecret") {
		t.Fatalf("admin users: %d %s", resp.StatusCode, raw)
	}
	body, _ = json.Marshal(map[string]any{"email": "csrf@example.com", "password": "password12345", "name": "No CSRF"})
	resp, _ = doRequest(t, "POST", "/admin/users", string(body), map[string]string{
		"content-type": "application/json", "cookie": adminCookie, "origin": testBase,
	})
	if resp.StatusCode != 403 {
		t.Fatalf("no csrf: %d", resp.StatusCode)
	}
	body, _ = json.Marshal(map[string]any{"email": "csrf@example.com", "password": "password12345", "name": "CSRF"})
	resp, raw = doRequest(t, "POST", "/admin/users", string(body), adminHeaders(adminCookie, csrf, csrfCookie))
	if resp.StatusCode != 201 {
		t.Fatalf("create user: %d %s", resp.StatusCode, raw)
	}
	resp, raw = doRequest(t, "GET", "/admin/panel/users?q=a%40example.com", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(raw, "a@example.com") || !strings.Contains(raw, `name="robots"`) || !strings.HasPrefix(resp.Header.Get("X-Robots-Tag"), "noindex") {
		t.Fatalf("users page: %d %s", resp.StatusCode, raw)
	}
}

func TestRegistrationApprovalAndSignIn(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	resp, page := doRequest(t, "GET", "/register?lang=ru", "", map[string]string{"accept-language": "en-US,en;q=0.9"})
	if resp.StatusCode != 200 || !strings.Contains(page, `lang="ru"`) || !strings.Contains(page, "Создайте аккаунт") {
		t.Fatalf("register page: %d %s", resp.StatusCode, page)
	}
	csrf := htmlValue(t, page, "csrf")
	csrfCookie := cookieHeader(resp)
	form := url.Values{}
	form.Set("csrf", csrf)
	form.Set("name", "Pending User")
	form.Set("email", "pending@example.com")
	form.Set("password", "password12345")
	form.Set("password_confirm", "password12345")
	form.Set("lang", "ru")
	resp, raw := doRequest(t, "POST", "/register", form.Encode(), map[string]string{
		"origin": testBase, "cookie": csrfCookie, "cf-connecting-ip": "198.51.100.11",
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 200 || !strings.Contains(raw, "Заявка отправлена") {
		t.Fatalf("register submit: %d %s", resp.StatusCode, raw)
	}
	user, _ := getUserByEmail(DB, "pending@example.com")
	if user == nil || !boolPtrValue(user.Banned) {
		t.Fatalf("pending user not banned: %#v", user)
	}
	ap, _ := approvalStatus(DB, user.ID)
	if ap != "pending" {
		t.Fatalf("approval status %q", ap)
	}
	body, _ := json.Marshal(map[string]any{"email": "pending@example.com", "password": "password12345"})
	blockedResp, _ := doRequest(t, "POST", "/api/auth/sign-in/email", string(body), map[string]string{
		"origin": testBase, "cf-connecting-ip": "198.51.100.11", "content-type": "application/json",
	})
	if blockedResp.StatusCode != 401 && blockedResp.StatusCode != 403 {
		t.Fatalf("pending signin: %d", blockedResp.StatusCode)
	}
	resp, usersPage := doRequest(t, "GET", "/admin/panel/users?q=pending@example.com", "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 {
		t.Fatalf("users page: %d %s", resp.StatusCode, usersPage)
	}
	csrfToken := htmlValue(t, usersPage, "csrf")
	pageCookie := cookieHeader(resp)
	approveForm := url.Values{}
	approveForm.Set("csrf", csrfToken)
	approveForm.Set("lang", "en")
	resp, raw = doRequest(t, "POST", "/admin/panel/users/"+user.ID+"/approve", approveForm.Encode(), map[string]string{
		"origin": testBase, "cookie": adminCookie + "; " + pageCookie,
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=approved") {
		t.Fatalf("approve: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	loginResp, raw := doRequest(t, "POST", "/api/auth/sign-in/email", string(body), map[string]string{
		"origin": testBase, "cf-connecting-ip": "198.51.100.11", "content-type": "application/json",
	})
	if loginResp.StatusCode != 200 || !strings.Contains(loginResp.Header.Get("Set-Cookie"), "session_token=") {
		t.Fatalf("approved signin: %d %s", loginResp.StatusCode, raw)
	}
}

func TestSignInPageAndNext(t *testing.T) {
	cookie := signIn(t, "a@example.com", "password12345")
	resp, _ := doRequest(t, "GET", "/sign-in", "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/account" {
		t.Fatalf("existing signin redirect: %d %s", resp.StatusCode, resp.Header.Get("Location"))
	}
	resp, page := doRequest(t, "GET", "/sign-in?next=%2Fadmin%2Fpanel", "", nil)
	csrf := htmlValue(t, page, "csrf")
	csrfCookie := cookieHeader(resp)
	form := url.Values{}
	form.Set("csrf", csrf)
	form.Set("oauth_query", "")
	form.Set("next", "/admin/panel")
	form.Set("email", "a@example.com")
	form.Set("password", "password12345")
	form.Set("lang", "en")
	resp, raw := doRequest(t, "POST", "/sign-in", form.Encode(), map[string]string{
		"origin": testBase, "cookie": csrfCookie, "cf-connecting-ip": "198.51.100.42",
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/admin/panel" || !strings.Contains(resp.Header.Get("Set-Cookie"), "session_token=") {
		t.Fatalf("signin next: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	resp, _ = doRequest(t, "POST", "/sign-in", form.Encode(), map[string]string{
		"origin": "https://evil.example", "cookie": csrfCookie,
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 403 {
		t.Fatalf("foreign signin: %d", resp.StatusCode)
	}
}

func TestOAuthAuthorizationAndAudience(t *testing.T) {
	cookie := signIn(t, "a@example.com", "password12345")
	token := oauthToken(t, cookie, testBase+"/api", "openid profile email gymlog:read gymlog:write offline_access")
	if strings.Count(token["access_token"].(string), ".") != 2 || token["refresh_token"] == nil || strings.Count(token["id_token"].(string), ".") != 2 {
		t.Fatalf("token shape: %v", token)
	}
	resp, state := apiCall(t, token["access_token"].(string), "GET", "/api/sync", nil)
	if resp.StatusCode != 200 {
		t.Fatalf("sync state: %d %v", resp.StatusCode, state)
	}
	if st, ok := state["syncedAt"]; !ok || st == nil {
		t.Fatalf("sync state shape: %v", state)
	}
	mcpToken := oauthToken(t, cookie, testBase+"/mcp", "")
	resp, _ = apiCall(t, mcpToken["access_token"].(string), "GET", "/api/sync", nil)
	if resp.StatusCode != 401 {
		t.Fatalf("wrong audience: %d", resp.StatusCode)
	}
	resp, raw := doRequest(t, "GET", "/api/auth/oauth2/userinfo", "", map[string]string{
		"authorization": "Bearer " + token["access_token"].(string),
	})
	if resp.StatusCode != 200 || !strings.Contains(raw, `"email":"a@example.com"`) {
		t.Fatalf("userinfo: %d %s", resp.StatusCode, raw)
	}
	refreshBody, _ := json.Marshal(map[string]any{"refresh_token": token["refresh_token"], "client_id": "gymlog-spa"})
	resp, raw = doRequest(t, "POST", "/api/auth/spa/refresh", string(refreshBody), map[string]string{"content-type": "application/json"})
	if resp.StatusCode != 200 || strings.Count(mustMapString(t, raw, "access_token"), ".") != 2 {
		t.Fatalf("refresh: %d %s", resp.StatusCode, raw)
	}
}

func mustMapString(t *testing.T, raw, key string) string {
	t.Helper()
	var m map[string]any
	if err := json.Unmarshal([]byte(raw), &m); err != nil {
		t.Fatal(err)
	}
	s, _ := m[key].(string)
	return s
}

func TestConsentPageAndOAuthLang(t *testing.T) {
	verifier := strings.Repeat("v", 43)
	q := url.Values{}
	q.Set("client_id", "gymlog-spa")
	q.Set("redirect_uri", testRedirect)
	q.Set("response_type", "code")
	q.Set("scope", "gymlog:read gymlog:write offline_access")
	q.Set("state", "locale-state")
	q.Set("code_challenge", pkceChallengeFor(verifier))
	q.Set("code_challenge_method", "S256")
	q.Set("resource", testBase+"/mcp")
	q.Set("lang", "ru")
	q.Set("prompt", "consent")
	resp, raw := doRequest(t, "GET", "/api/auth/oauth2/authorize?"+q.Encode(), "", nil)
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "/sign-in?") || !strings.Contains(resp.Header.Get("Location"), "lang=ru") {
		t.Fatalf("authorize redirect: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	resp, page := doRequest(t, "GET", resp.Header.Get("Location"), "", nil)
	if resp.StatusCode != 200 || !strings.Contains(page, `lang="ru"`) || !strings.Contains(page, "Дневник тренировок") || strings.Contains(page, "Train.") || strings.Contains(resp.Header.Get("Content-Security-Policy"), "form-action") {
		t.Fatalf("signin page lang: %d %s", resp.StatusCode, page)
	}
}

func TestMCPToolsAndWorkouts(t *testing.T) {
	cookie := signIn(t, "a@example.com", "password12345")
	token := oauthToken(t, cookie, testBase+"/mcp", "")["access_token"].(string)
	status, payload := mcpCall(t, token, "tools/list", map[string]any{})
	if status != 200 {
		t.Fatalf("tools/list: %d %v", status, payload)
	}
	toolsList, _ := mapAt(payload, "result", "tools").([]any)
	names := map[string]bool{}
	for _, item := range toolsList {
		if m, ok := item.(map[string]any); ok {
			names[asString(m["name"])] = true
		}
	}
	for _, n := range []string{"get_exercise_facets", "search_exercises", "log_workout", "get_week_summary", "delete_workout", "undo_last_change"} {
		if !names[n] {
			t.Fatalf("missing tool %s in %v", n, names)
		}
	}
	facets := tool(t, token, "get_exercise_facets", map[string]any{})
	for _, key := range []string{"muscle_groups", "equipment", "categories", "targets"} {
		list, _ := facets[key].([]any)
		want := map[string]int{"muscle_groups": 11, "equipment": 28, "categories": 10, "targets": 19}[key]
		if len(list) != want {
			t.Fatalf("facets %s len %d want %d", key, len(list), want)
		}
	}
	byID := tool(t, token, "search_exercises", map[string]any{"muscle_group": "quads", "equipment": "barbell"})
	byLabel := tool(t, token, "search_exercises", map[string]any{"muscle_group": "Квадрицепсы", "equipment": "Штанга"})
	ids := func(res map[string]any) []string {
		items, _ := res["items"].([]any)
		out := []string{}
		for _, it := range items {
			out = append(out, asString(mapAt(it.(map[string]any), "id")))
		}
		return out
	}
	if fmt.Sprint(ids(byID)) != fmt.Sprint(ids(byLabel)) || !containsString(ids(byID), "ds-0043") {
		t.Fatalf("search mismatch: %v vs %v", ids(byID), ids(byLabel))
	}
	card := tool(t, token, "get_exercise", map[string]any{"name": "Жим штанги лёжа"})
	if card["ok"] != true || asString(mapAt(card, "exercise", "media_url")) == "" || !strings.HasSuffix(asString(mapAt(card, "exercise", "media_url")), "videos/0025.gif") {
		t.Fatalf("card: %v", card)
	}
	typo := tool(t, token, "get_exercise", map[string]any{"name": "Жим штанг лежа"})
	if asString(mapAt(typo, "exercise", "id")) != "ds-0025" {
		t.Fatalf("typo card: %v", typo)
	}
	first := tool(t, token, "log_workout", map[string]any{
		"request_id": "test-log-1",
		"date":       "2026-11-30",
		"note":       "first",
		"exercises": []any{
			map[string]any{"exercise": "Жим штанги лёжа", "sets": []any{
				map[string]any{"weight": 80, "reps": 5}, map[string]any{"weight": 80, "reps": 5},
			}},
		},
	})
	if first["ok"] != true || first["duplicate"] != false {
		t.Fatalf("log first: %v", first)
	}
	workoutID := asString(mapAt(first, "workout", "workout", "id"))
	second := tool(t, token, "log_workout", map[string]any{
		"request_id": "test-log-1",
		"date":       "2026-11-30",
		"exercises": []any{
			map[string]any{"exercise": "Жим штанги лёжа", "sets": []any{map[string]any{"weight": 80, "reps": 5}}},
		},
	})
	if second["duplicate"] != true || asString(mapAt(second, "workout", "workout", "id")) != workoutID {
		t.Fatalf("log replay: %v", second)
	}
	summary := tool(t, token, "get_week_summary", map[string]any{"from": "2026-11-30", "to": "2026-12-01"})
	if summary["workouts"] != float64(1) || summary["sets"] != float64(2) || summary["volume"] != float64(800) {
		t.Fatalf("summary: %v", summary)
	}
	bmg, _ := summary["by_muscle_group"].([]any)
	if len(bmg) == 0 || asString(mapAt(bmg[0].(map[string]any), "id")) != "chest" || asString(mapAt(bmg[0].(map[string]any), "label_ru")) != "Грудь" {
		t.Fatalf("summary group: %v", summary)
	}
	history := tool(t, token, "get_exercise_history", map[string]any{"exercise": "Жим штанги лёжа"})
	if len(history["sessions"].([]any)) != 1 || mapAt(history, "stats", "pr") != float64(80) {
		t.Fatalf("history: %v", history)
	}
	workout := tool(t, token, "get_workout", map[string]any{"id": workoutID})
	exercisesAny, _ := mapAt(workout, "workout", "exercises").([]any)
	if asString(mapAt(workout, "workout", "workout", "id")) != workoutID || len(exercisesAny) == 0 || mapAt(exercisesAny[0].(map[string]any), "volume") != float64(800) {
		t.Fatalf("get workout: %v", workout)
	}
	listing := tool(t, token, "list_workouts", map[string]any{"from": "2026-11-30", "to": "2026-11-30"})
	items, _ := listing["items"].([]any)
	if len(items) != 1 {
		t.Fatalf("listing: %v", listing)
	}
	listExercises, _ := mapAt(items[0].(map[string]any), "exercises").([]any)
	if len(listExercises) == 0 || asString(mapAt(listExercises[0].(map[string]any), "id")) != "ds-0025" {
		t.Fatalf("listing exercises: %v", listing)
	}
	card2 := tool(t, token, "get_exercise", map[string]any{"name": "Жим штанги лёжа"})
	if mapAt(card2, "exercise", "pr") != float64(80) {
		t.Fatalf("card pr: %v", card2)
	}
	if e1rm, ok := mapAt(card2, "exercise", "e1rm").(float64); !ok || e1rm <= 90 {
		t.Fatalf("card stats: %v", card2)
	}
}

func TestMCPNegativeAndDeleteUndo(t *testing.T) {
	cookieA := signIn(t, "a@example.com", "password12345")
	cookieB := signIn(t, "b@example.com", "password12345")
	tokenA := oauthToken(t, cookieA, testBase+"/mcp", "")["access_token"].(string)
	tokenB := oauthToken(t, cookieB, testBase+"/mcp", "")["access_token"].(string)
	ambiguous := tool(t, tokenA, "log_workout", map[string]any{
		"request_id": "ambiguous-1",
		"exercises":  []any{map[string]any{"exercise": "Жим", "sets": []any{map[string]any{"weight": 50, "reps": 5}}}},
	})
	if ambiguous["ok"] != false || asString(mapAt(ambiguous, "error", "code")) != "AMBIGUOUS_EXERCISE" {
		t.Fatalf("ambiguous: %v", ambiguous)
	}
	cands, _ := ambiguous["candidates"].([]any)
	if len(cands) <= 1 {
		t.Fatalf("ambiguous candidates: %v", ambiguous)
	}
	created := tool(t, tokenA, "log_workout", map[string]any{
		"request_id": "foreign-owner-1",
		"date":       "2026-11-19",
		"exercises":  []any{map[string]any{"exercise": "ds-0025", "sets": []any{map[string]any{"weight": 50, "reps": 5}}}},
	})
	workoutID := asString(mapAt(created, "workout", "workout", "id"))
	foreign := tool(t, tokenB, "get_workout", map[string]any{"id": workoutID})
	if foreign["ok"] != false || asString(mapAt(foreign, "error", "code")) != "WORKOUT_NOT_FOUND" {
		t.Fatalf("foreign: %v", foreign)
	}
	readOnly := oauthToken(t, cookieA, testBase+"/mcp", "gymlog:read")["access_token"].(string)
	status, payload := mcpCall(t, readOnly, "tools/call", map[string]any{
		"name": "log_workout",
		"arguments": map[string]any{
			"request_id": "read-only-1",
			"exercises":  []any{map[string]any{"exercise": "Жим штанги лёжа", "sets": []any{map[string]any{"weight": 50, "reps": 5}}}},
		},
	})
	if status != 403 || !strings.Contains(asString(mapAt(payload, "error")), "insufficient_scope") {
		t.Fatalf("read-only write: %d %v", status, payload)
	}
	created2 := tool(t, tokenA, "log_workout", map[string]any{
		"request_id": "delete-create-1",
		"date":       "2026-11-18",
		"exercises":  []any{map[string]any{"exercise": "ds-0025", "sets": []any{map[string]any{"weight": 70, "reps": 5}}}},
	})
	wid2 := asString(mapAt(created2, "workout", "workout", "id"))
	preview := tool(t, tokenA, "delete_workout", map[string]any{"request_id": "delete-preview-1", "workout_id": wid2})
	if preview["requires_confirmation"] != true || asString(preview["confirm_token"]) == "" {
		t.Fatalf("preview: %v", preview)
	}
	// expire pending action directly
	tokenStr := asString(preview["confirm_token"])
	_, _ = DB.Store().ExecContext(context.Background(), "UPDATE pending_actions SET expires_at = $1 WHERE id = $2", int64(1), tokenStr)
	expired := tool(t, tokenA, "delete_workout", map[string]any{
		"request_id": "delete-expired-1", "workout_id": wid2, "confirm_token": tokenStr,
	})
	if expired["ok"] != false || asString(mapAt(expired, "error", "code")) != "CONFIRM_EXPIRED" {
		t.Fatalf("expired: %v", expired)
	}
	preview2 := tool(t, tokenA, "delete_workout", map[string]any{"request_id": "delete-preview-2", "workout_id": wid2})
	deleted := tool(t, tokenA, "delete_workout", map[string]any{
		"request_id": "delete-exec-1", "workout_id": wid2, "confirm_token": preview2["confirm_token"],
	})
	if deleted["ok"] != true {
		t.Fatalf("deleted: %v", deleted)
	}
	if got := tool(t, tokenA, "get_workout", map[string]any{"id": wid2}); got["ok"] != false {
		t.Fatalf("deleted still visible: %v", got)
	}
	undone := tool(t, tokenA, "undo_last_change", map[string]any{"request_id": "undo-1"})
	if undone["ok"] != true || undone["undone_tool"] != "delete_workout" {
		t.Fatalf("undo: %v", undone)
	}
	if got := tool(t, tokenA, "get_workout", map[string]any{"id": wid2}); got["ok"] != true {
		t.Fatalf("undo failed: %v", got)
	}
}

func TestSyncFlows(t *testing.T) {
	cookieB := signIn(t, "b@example.com", "password12345")
	token := oauthToken(t, cookieB, testBase+"/api", "")["access_token"].(string)
	workoutID := "11111111-1111-4111-8111-111111111111"
	push := func(body map[string]any) (int, map[string]any) {
		resp, out := apiCall(t, token, "POST", "/api/sync", body)
		return resp.StatusCode, out
	}
	status, state := push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": workoutID, "date": "2026-11-29", "note": "first", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{map[string]any{
				"id": "entry-1", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{map[string]any{"id": "set-1", "position": 1, "weight": 80, "reps": 5, "createdAt": 1, "updatedAt": 1}},
			}},
		}},
	})
	if status != 200 {
		t.Fatalf("sync first: %d %v", status, state)
	}
	findWorkout := func(state map[string]any, wid string) map[string]any {
		list, _ := state["workouts"].([]any)
		for _, item := range list {
			m := item.(map[string]any)
			if asString(mapAt(m, "workout", "id")) == wid {
				return m
			}
		}
		t.Fatalf("workout %s not found in %v", wid, state)
		return nil
	}
	w := findWorkout(state, workoutID)
	wEx, _ := w["exercises"].([]any)
	if len(wEx) != 1 || len(wEx[0].(map[string]any)["sets"].([]any)) != 1 {
		t.Fatalf("first sets: %v", w)
	}
	status, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": workoutID, "date": "2026-11-29", "note": "second", "createdAt": 1, "updatedAt": 2},
			"exercises": []any{map[string]any{
				"id": "entry-1", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{
					map[string]any{"id": "set-2", "position": 2, "weight": 85, "reps": 5, "createdAt": 2, "updatedAt": 2},
					map[string]any{"id": "set-1", "position": 1, "weight": 82.5, "reps": 5, "createdAt": 2, "updatedAt": 2},
				},
			}},
		}},
	})
	if status != 200 {
		t.Fatalf("sync second: %d %v", status, state)
	}
	w = findWorkout(state, workoutID)
	wEx, _ = w["exercises"].([]any)
	sets := wEx[0].(map[string]any)["sets"].([]any)
	if len(sets) != 2 || mapAt(sets[0].(map[string]any), "weight") != float64(82.5) {
		t.Fatalf("second sets: %v", sets)
	}
	if !strings.Contains(asString(mapAt(w, "workout", "note")), "---") {
		t.Fatalf("note merge: %v", w)
	}
	// tombstones
	deletedSet := map[string]any{"workouts": []any{}, "deletedSetIds": []any{"set-1"}}
	status, state = push(deletedSet)
	if status != 200 {
		t.Fatalf("delete set: %d %v", status, state)
	}
	w = findWorkout(state, workoutID)
	wEx, _ = w["exercises"].([]any)
	sets = wEx[0].(map[string]any)["sets"].([]any)
	for _, s := range sets {
		sm := s.(map[string]any)
		if asString(sm["id"]) == "set-1" && sm["deletedAt"] == nil {
			t.Fatalf("set tombstone missing: %v", sets)
		}
	}
	status, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout":   map[string]any{"id": workoutID, "date": "2026-11-24", "createdAt": 10, "updatedAt": 99},
			"exercises": []any{},
		}},
	})
	if status != 200 {
		t.Fatalf("stale workout: %d %v", status, state)
	}
	w = findWorkout(state, workoutID)
	if asString(mapAt(w, "workout", "date")) != "2026-11-29" {
		t.Fatalf("stale date overwritten: %v", w)
	}
	status, state = push(map[string]any{"workouts": []any{}, "deletedWorkoutIds": []any{workoutID}})
	if status != 200 {
		t.Fatalf("delete workout: %d %v", status, state)
	}
	w = findWorkout(state, workoutID)
	if mapAt(w, "workout", "deletedAt") == nil {
		t.Fatalf("workout tombstone missing: %v", w)
	}
	// foreign id conflict
	cookieA := signIn(t, "a@example.com", "password12345")
	tokenA := oauthToken(t, cookieA, testBase+"/api", "")["access_token"].(string)
	foreignID := "22222222-2222-4222-8222-222222222222"
	respA, outA := apiCall(t, tokenA, "POST", "/api/sync", map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": foreignID, "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{map[string]any{
				"id": "a-entry", "exerciseId": "ds-0025",
				"sets": []any{map[string]any{"id": "a-set", "weight": 60, "reps": 5, "position": 1}},
			}},
		}},
	})
	if respA.StatusCode != 200 {
		t.Fatalf("foreign setup: %d %v", respA.StatusCode, outA)
	}
	status, state = push(map[string]any{
		"workouts": []any{map[string]any{
			"workout":   map[string]any{"id": foreignID, "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{},
		}},
	})
	if status != 409 {
		t.Fatalf("foreign conflict: %d %v", status, state)
	}
	// custom exercise
	status, state = push(map[string]any{
		"workouts": []any{},
		"customExercises": []any{map[string]any{
			"id": "custom-1", "name": "My Press", "nameRu": "Мой жим", "category": "chest",
			"equipment": "barbell", "target": "pectorals", "muscleGroup": "chest",
			"secondaryMuscles": []any{}, "instructionStepsRu": []any{"step"},
			"isActive": true, "createdAt": 1, "updatedAt": 1,
		}},
	})
	if status != 200 {
		t.Fatalf("custom exercise: %d %v", status, state)
	}
	foundCustom := false
	customs, _ := state["customExercises"].([]any)
	for _, item := range customs {
		if asString(mapAt(item.(map[string]any), "name")) == "My Press" {
			foundCustom = true
		}
	}
	if !foundCustom {
		t.Fatalf("custom exercise missing: %v", state["customExercises"])
	}
	// duplicate records
	status, state = push(map[string]any{
		"workouts": []any{
			map[string]any{
				"workout":   map[string]any{"id": "dupe-workout", "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
				"exercises": []any{map[string]any{"exerciseId": "ds-0025", "sets": []any{map[string]any{"id": "dupe-set", "weight": 10, "reps": 5}}}},
			},
			map[string]any{
				"workout":   map[string]any{"id": "dupe-workout", "date": "2026-11-20", "createdAt": 1, "updatedAt": 1},
				"exercises": []any{map[string]any{"exerciseId": "ds-0025", "sets": []any{map[string]any{"id": "dupe-set", "weight": 10, "reps": 5}}}},
			},
		},
	})
	if status != 400 || !strings.Contains(asString(mapAt(state, "error", "message")), "appears twice") {
		t.Fatalf("dupe: %d %v", status, state)
	}
}

func TestAccountPasswordDeleteAndAdmin(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := fmt.Sprintf("account-%d@example.com", time.Now().UnixNano())
	oldPassword := "old-password-123"
	newPassword := "new-password-456"
	user := createAdminUser(t, adminCookie, email, oldPassword, "Account User", "user")
	cookie := signIn(t, email, oldPassword)
	grant := oauthToken(t, cookie, testBase+"/mcp", "")
	resp, page := doRequest(t, "GET", "/account?lang=ru", "", map[string]string{"cookie": cookie})
	if resp.StatusCode != 200 || !strings.Contains(page, "Аккаунт и безопасность") || !strings.Contains(page, "Настройки → Сброс") {
		t.Fatalf("account page: %d %s", resp.StatusCode, page)
	}
	csrf := htmlValue(t, page, "csrf")
	csrfCookie := cookieHeader(resp)
	submit := func(path string, body url.Values) (*http.Response, string) {
		return doRequest(t, "POST", path, body.Encode(), map[string]string{
			"origin": testBase, "cookie": cookie + "; " + csrfCookie,
			"content-type": "application/x-www-form-urlencoded",
		})
	}
	missing := url.Values{}
	missing.Set("current_password", oldPassword)
	missing.Set("new_password", newPassword)
	missing.Set("new_password_confirm", newPassword)
	missing.Set("lang", "en")
	resp, _ = submit("/account/password", missing)
	if resp.StatusCode != 400 {
		t.Fatalf("missing csrf: %d", resp.StatusCode)
	}
	wrong := url.Values{}
	wrong.Set("csrf", csrf)
	wrong.Set("current_password", "wrong-password")
	wrong.Set("new_password", newPassword)
	wrong.Set("new_password_confirm", newPassword)
	wrong.Set("lang", "en")
	resp, raw := submit("/account/password", wrong)
	if resp.StatusCode != 400 || !strings.Contains(raw, "Could not change the password") {
		t.Fatalf("wrong password: %d %s", resp.StatusCode, raw)
	}
	changedBody := url.Values{}
	changedBody.Set("csrf", csrf)
	changedBody.Set("current_password", oldPassword)
	changedBody.Set("new_password", newPassword)
	changedBody.Set("new_password_confirm", newPassword)
	changedBody.Set("lang", "en")
	resp, raw = submit("/account/password", changedBody)
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/account?lang=en&notice=passwordChanged" {
		t.Fatalf("change password: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	newCookie := cookieHeader(resp)
	refreshBody, _ := json.Marshal(map[string]any{"refresh_token": grant["refresh_token"], "client_id": "gymlog-spa"})
	resp, _ = doRequest(t, "POST", "/api/auth/spa/refresh", string(refreshBody), map[string]string{"content-type": "application/json"})
	if resp.StatusCode < 400 || resp.StatusCode >= 500 {
		t.Fatalf("revoked refresh: %d", resp.StatusCode)
	}
	// account deletion
	email2 := fmt.Sprintf("delete-%d@example.com", time.Now().UnixNano())
	password := "delete-password-123"
	user2 := createAdminUser(t, adminCookie, email2, password, "Delete User", "user")
	cookie2 := signIn(t, email2, password)
	mcpToken := oauthToken(t, cookie2, testBase+"/mcp", "")["access_token"].(string)
	logged := tool(t, mcpToken, "log_workout", map[string]any{
		"request_id": "delete-owned-1", "date": "2026-12-01",
		"exercises": []any{map[string]any{"exercise": "Жим штанги лёжа", "sets": []any{map[string]any{"weight": 40, "reps": 5}}}},
	})
	_ = logged
	resp, page = doRequest(t, "GET", "/account", "", map[string]string{"cookie": cookie2})
	csrf2 := htmlValue(t, page, "csrf")
	csrfCookie2 := cookieHeader(resp)
	delForm := url.Values{}
	delForm.Set("csrf", csrf2)
	delForm.Set("current_password", password)
	delForm.Set("confirm_email", "other@example.com")
	delForm.Set("lang", "en")
	resp, _ = doRequest(t, "POST", "/account/delete", delForm.Encode(), map[string]string{
		"origin": testBase, "cookie": cookie2 + "; " + csrfCookie2,
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 400 {
		t.Fatalf("wrong delete email: %d", resp.StatusCode)
	}
	delForm.Set("confirm_email", email2)
	resp, raw = doRequest(t, "POST", "/account/delete", delForm.Encode(), map[string]string{
		"origin": testBase, "cookie": cookie2 + "; " + csrfCookie2,
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 302 || resp.Header.Get("Location") != "/sign-in?deleted=1&lang=en" {
		t.Fatalf("delete account: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	if u, _ := getUser(DB, asString(user2["id"])); u != nil {
		t.Fatalf("user not deleted")
	}
	_ = user
	_ = newCookie
	// admin ban/unban/delete
	email3 := fmt.Sprintf("ban-%d@example.com", time.Now().UnixNano())
	user3 := createAdminUser(t, adminCookie, email3, "password12345", "Ban User", "user")
	resp, page = doRequest(t, "GET", "/admin/panel/users", "", map[string]string{"cookie": adminCookie})
	csrf3 := htmlValue(t, page, "csrf")
	pageCookie := cookieHeader(resp)
	panelForm := func(path string, data url.Values) (*http.Response, string) {
		return doRequest(t, "POST", path, data.Encode(), map[string]string{
			"origin": testBase, "cookie": adminCookie + "; " + pageCookie,
			"content-type": "application/x-www-form-urlencoded",
		})
	}
	ban := url.Values{"csrf": {csrf3}, "ban_reason": {"integration test"}, "lang": {"en"}}
	resp, raw = panelForm("/admin/panel/users/"+asString(user3["id"])+"/ban", ban)
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=banned") {
		t.Fatalf("ban: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	unban := url.Values{"csrf": {csrf3}, "lang": {"en"}}
	resp, _ = panelForm("/admin/panel/users/"+asString(user3["id"])+"/unban", unban)
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=unbanned") {
		t.Fatalf("unban: %d", resp.StatusCode)
	}
	del := url.Values{"csrf": {csrf3}, "confirm_email": {email3}, "lang": {"en"}}
	resp, _ = panelForm("/admin/panel/users/"+asString(user3["id"])+"/delete", del)
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=userDeleted") {
		t.Fatalf("admin delete: %d loc=%s", resp.StatusCode, resp.Header.Get("Location"))
	}
	if u, _ := getUser(DB, asString(user3["id"])); u != nil {
		t.Fatalf("admin delete user still exists")
	}
}

func TestAdminWorkoutSoftDeleteAndAudit(t *testing.T) {
	adminCookie := signIn(t, "admin@example.com", "password12345")
	email := fmt.Sprintf("panel-%d@example.com", time.Now().UnixNano())
	createAdminUser(t, adminCookie, email, "password12345", "Panel User", "user")
	cookie := signIn(t, email, "password12345")
	token := oauthToken(t, cookie, testBase+"/api", "")["access_token"].(string)
	workoutID := "33333333-3333-4333-8333-333333333333"
	body := map[string]any{
		"workouts": []any{map[string]any{
			"workout": map[string]any{"id": workoutID, "date": "2026-12-02", "createdAt": 1, "updatedAt": 1},
			"exercises": []any{map[string]any{
				"id": workoutID + "-entry", "exerciseId": "ds-0025", "position": 1,
				"sets": []any{map[string]any{"id": workoutID + "-set", "position": 1, "weight": 70, "reps": 5, "createdAt": 1, "updatedAt": 1}},
			}},
		}},
	}
	resp, out := apiCall(t, token, "POST", "/api/sync", body)
	if resp.StatusCode != 200 {
		t.Fatalf("sync panel: %d %v", resp.StatusCode, out)
	}
	resp, detail := doRequest(t, "GET", "/admin/panel/workouts/"+workoutID, "", map[string]string{"cookie": adminCookie})
	if resp.StatusCode != 200 || !strings.Contains(detail, "ds-0025") {
		t.Fatalf("detail: %d %s", resp.StatusCode, detail)
	}
	csrf := htmlValue(t, detail, "csrf")
	pageCookie := cookieHeader(resp)
	form := url.Values{"csrf": {csrf}, "lang": {"en"}}
	resp, raw := doRequest(t, "POST", "/admin/panel/workouts/"+workoutID+"/delete", form.Encode(), map[string]string{
		"origin": testBase, "cookie": adminCookie + "; " + pageCookie,
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=workoutDeleted") {
		t.Fatalf("workout delete: %d %s loc=%s", resp.StatusCode, raw, resp.Header.Get("Location"))
	}
	resp, detail = doRequest(t, "GET", "/admin/panel/workouts/"+workoutID, "", map[string]string{"cookie": adminCookie})
	csrf = htmlValue(t, detail, "csrf")
	pageCookie = cookieHeader(resp)
	form = url.Values{"csrf": {csrf}, "lang": {"en"}}
	resp, _ = doRequest(t, "POST", "/admin/panel/workouts/"+workoutID+"/restore", form.Encode(), map[string]string{
		"origin": testBase, "cookie": adminCookie + "; " + pageCookie,
		"content-type": "application/x-www-form-urlencoded",
	})
	if resp.StatusCode != 302 || !strings.Contains(resp.Header.Get("Location"), "notice=workoutRestored") {
		t.Fatalf("workout restore: %d loc=%s", resp.StatusCode, resp.Header.Get("Location"))
	}
}

func TestRateLimitsAndHeaders(t *testing.T) {
	ip := "198.51.100.77"
	body, _ := json.Marshal(map[string]any{"email": "rate-limit@example.com", "password": "not-the-password"})
	for i := 0; i < 5; i++ {
		resp, _ := doRequest(t, "POST", "/api/auth/sign-in/email", string(body), map[string]string{
			"origin": testBase, "cf-connecting-ip": ip, "content-type": "application/json",
		})
		if resp.StatusCode != 401 {
			t.Fatalf("attempt %d status %d", i, resp.StatusCode)
		}
	}
	resp, _ := doRequest(t, "POST", "/api/auth/sign-in/email", string(body), map[string]string{
		"origin": testBase, "cf-connecting-ip": ip, "content-type": "application/json",
	})
	if resp.StatusCode != 429 || resp.Header.Get("Retry-After") == "" {
		t.Fatalf("rate limit: %d %s", resp.StatusCode, resp.Header.Get("Retry-After"))
	}
	resp, raw := doRequest(t, "GET", "/sign-in", "", nil)
	if resp.StatusCode != 200 || !strings.Contains(raw, "Welcome back") || !strings.Contains(resp.Header.Get("Content-Security-Policy"), "default-src 'none'") {
		t.Fatalf("signin page: %d %s", resp.StatusCode, raw)
	}
	for k, want := range map[string]string{
		"X-Frame-Options":        "DENY",
		"X-Content-Type-Options": "nosniff",
		"Referrer-Policy":        "no-referrer",
		"Cache-Control":          "no-store",
	} {
		if resp.Header.Get(k) != want {
			t.Fatalf("header %s = %q want %q", k, resp.Header.Get(k), want)
		}
	}
	if !strings.Contains(resp.Header.Get("Permissions-Policy"), "camera=()") || !strings.Contains(resp.Header.Get("Strict-Transport-Security"), "max-age=") {
		t.Fatalf("headers: %v", resp.Header)
	}
	_ = bytes.MinRead
}
