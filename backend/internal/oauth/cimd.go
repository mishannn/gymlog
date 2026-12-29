package oauth

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/google/uuid"

	"gymlog/internal/database/sqlc"
)

// OAuth Client ID Metadata Documents
// (draft-ietf-oauth-client-id-metadata-document-03).
//
// A client_id that is an HTTPS URL is resolved by fetching the JSON document
// published at that URL. The resolved client is persisted in "oauthClient"
// with clientDiscoveryId = client_id so that the rest of the OAuth flow
// (consent, authorization codes, refresh tokens, admin views) can use it like
// a pre-registered public client.
const (
	cimdMaxDocumentBytes = 5 * 1024
	// cimdCacheTTL is the maximum effective cache duration for a resolved
	// metadata document. After it expires the document is fetched again on the
	// next authorization request; a transient fetch failure keeps the cached
	// client usable.
	cimdCacheTTL = time.Hour
)

var (
	cimdSupportedGrantTypes    = []string{"authorization_code", "refresh_token"}
	cimdSupportedResponseTypes = []string{"code"}
)

// cimdError marks failures while resolving a Client ID Metadata Document.
// Transient failures (network errors, timeouts, 5xx) do not invalidate
// previously cached metadata, while terminal failures (malformed documents,
// client_id mismatch, policy rejection) do.
type cimdError struct {
	transient bool
	err       error
}

func (e *cimdError) Error() string { return e.err.Error() }
func (e *cimdError) Unwrap() error { return e.err }

func cimdTerminal(format string, args ...any) error {
	return &cimdError{err: fmt.Errorf(format, args...)}
}

func cimdTransient(format string, args ...any) error {
	return &cimdError{transient: true, err: fmt.Errorf(format, args...)}
}

func isTransientCIMDError(err error) bool {
	var ce *cimdError
	return errors.As(err, &ce) && ce.transient
}

// ValidateCIMDClientID checks that clientID is a valid Client Identifier URL:
// https scheme, no userinfo, no fragment, a path other than /, no single-dot
// or double-dot path segments, and no query (rejected as a hardening measure;
// the specification marks it SHOULD NOT). IP literals and local hostnames are
// refused because a Client ID Metadata Document must come from a public host.
func ValidateCIMDClientID(clientID string) error {
	if clientID == "" || len(clientID) > 2048 {
		return errors.New("invalid client identifier URL length")
	}
	if strings.ContainsAny(clientID, " \t\r\n") {
		return errors.New("client identifier URL contains whitespace")
	}
	u, err := url.Parse(clientID)
	if err != nil {
		return errors.New("client identifier URL is malformed")
	}
	if u.Scheme != "https" || u.Opaque != "" || u.Host == "" {
		return errors.New("client identifier URL must be an absolute https URL")
	}
	if u.User != nil {
		return errors.New("client identifier URL must not contain userinfo")
	}
	if strings.Contains(clientID, "#") || u.Fragment != "" {
		return errors.New("client identifier URL must not contain a fragment")
	}
	if u.RawQuery != "" || u.ForceQuery {
		return errors.New("client identifier URL must not contain a query")
	}
	if u.Path == "" || u.Path == "/" {
		return errors.New("client identifier URL must contain a path other than /")
	}
	for _, p := range []string{u.Path, u.EscapedPath()} {
		for _, segment := range strings.Split(p, "/") {
			if segment == "." || segment == ".." {
				return errors.New("client identifier URL must not contain dot path segments")
			}
		}
	}
	host := strings.ToLower(u.Hostname())
	if host == "" || IsPrivateHostname(host) {
		return errors.New("client identifier URL must use a public hostname")
	}
	if _, err := netip.ParseAddr(host); err == nil {
		return errors.New("client identifier URL must not be an IP literal")
	}
	return nil
}

// cimdSpecialUsePrefixes lists special-use IPv4 and IPv6 ranges from RFC 6890
// and related registries that must never be contacted while fetching a Client
// ID Metadata Document. Loopback, private, link-local, multicast, unspecified
// and interface-local ranges are additionally rejected by isSpecialUseAddr.
var cimdSpecialUsePrefixes = []netip.Prefix{
	netip.MustParsePrefix("0.0.0.0/8"),
	netip.MustParsePrefix("100.64.0.0/10"),
	netip.MustParsePrefix("192.0.0.0/24"),
	netip.MustParsePrefix("192.0.2.0/24"),
	netip.MustParsePrefix("192.88.99.0/24"),
	netip.MustParsePrefix("198.18.0.0/15"),
	netip.MustParsePrefix("198.51.100.0/24"),
	netip.MustParsePrefix("203.0.113.0/24"),
	netip.MustParsePrefix("240.0.0.0/4"),
	netip.MustParsePrefix("100::/64"),
	netip.MustParsePrefix("2001::/32"),
	netip.MustParsePrefix("2001:2::/48"),
	netip.MustParsePrefix("2001:10::/28"),
	netip.MustParsePrefix("2001:20::/28"),
	netip.MustParsePrefix("2001:db8::/32"),
	netip.MustParsePrefix("2002::/16"),
	netip.MustParsePrefix("3fff::/20"),
	netip.MustParsePrefix("64:ff9b::/96"),
	netip.MustParsePrefix("64:ff9b:1::/48"),
}

func isSpecialUseAddr(addr netip.Addr) bool {
	if !addr.IsValid() {
		return true
	}
	addr = addr.Unmap()
	if !addr.IsGlobalUnicast() || addr.IsPrivate() {
		return true
	}
	for _, prefix := range cimdSpecialUsePrefixes {
		if prefix.Contains(addr) {
			return true
		}
	}
	return false
}

// cimdDialContext resolves the hostname once, verifies that every resolved
// address is public, and connects to the validated IP. Pinning the checked
// address prevents DNS rebinding between validation and the actual connection.
func cimdDialContext(dialer *net.Dialer) func(ctx context.Context, network, addr string) (net.Conn, error) {
	return func(ctx context.Context, network, addr string) (net.Conn, error) {
		host, port, err := net.SplitHostPort(addr)
		if err != nil {
			return nil, err
		}
		addrs, err := net.DefaultResolver.LookupNetIP(ctx, "ip", host)
		if err != nil {
			return nil, err
		}
		if len(addrs) == 0 {
			return nil, &net.DNSError{Err: "no addresses", Name: host, IsNotFound: true}
		}
		targets := make([]string, 0, len(addrs))
		for _, candidate := range addrs {
			if isSpecialUseAddr(candidate) {
				return nil, fmt.Errorf("client metadata host %q resolves to a special-use address", host)
			}
			targets = append(targets, net.JoinHostPort(candidate.Unmap().String(), port))
		}
		var lastErr error
		for _, target := range targets {
			conn, err := dialer.DialContext(ctx, network, target)
			if err == nil {
				return conn, nil
			}
			lastErr = err
			if ctx.Err() != nil {
				return nil, ctx.Err()
			}
		}
		return nil, lastErr
	}
}

func newCIMDHTTPClient() *http.Client {
	dialer := &net.Dialer{Timeout: 4 * time.Second, KeepAlive: -1}
	transport := &http.Transport{
		Proxy:                  nil, // never route metadata fetching through an environment proxy
		DialContext:            cimdDialContext(dialer),
		TLSHandshakeTimeout:    4 * time.Second,
		ResponseHeaderTimeout:  4 * time.Second,
		DisableKeepAlives:      true,
		MaxResponseHeaderBytes: 32 << 10,
	}
	return &http.Client{
		Transport: transport,
		Timeout:   8 * time.Second,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
}

// fetchCIMD fetches the Client ID Metadata Document at clientID using the
// hardened production transport.
func fetchCIMD(ctx context.Context, clientID string) (map[string]any, error) {
	if err := ValidateCIMDClientID(clientID); err != nil {
		return nil, &cimdError{err: err}
	}
	return fetchCIMDDocument(ctx, newCIMDHTTPClient(), clientID)
}

func isJSONContentType(value string) bool {
	if value == "" {
		return false
	}
	mediaType, _, err := mime.ParseMediaType(value)
	if err != nil {
		return false
	}
	mediaType = strings.ToLower(mediaType)
	return mediaType == "application/json" ||
		(strings.HasPrefix(mediaType, "application/") && strings.HasSuffix(mediaType, "+json"))
}

// fetchCIMDDocument performs the HTTP part of the fetch. It requires a 200
// response with a JSON content type, does not follow redirects, reads at most
// 5 KiB, and returns a decoded JSON object without validating its fields.
func fetchCIMDDocument(ctx context.Context, client *http.Client, clientID string) (map[string]any, error) {
	if client == nil {
		client = newCIMDHTTPClient()
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, clientID, nil)
	if err != nil {
		return nil, &cimdError{err: err}
	}
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", "gymlog-api (OAuth CIMD)")

	c := *client
	c.CheckRedirect = func(req *http.Request, via []*http.Request) error {
		return http.ErrUseLastResponse
	}
	resp, err := c.Do(req)
	if err != nil {
		if errors.Is(err, context.Canceled) {
			return nil, &cimdError{err: err}
		}
		return nil, cimdTransient("could not fetch client metadata: %v", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 4<<10))
		transient := resp.StatusCode >= 500 ||
			resp.StatusCode == http.StatusTooManyRequests ||
			resp.StatusCode == http.StatusRequestTimeout
		return nil, &cimdError{
			transient: transient,
			err:       fmt.Errorf("client metadata endpoint returned HTTP %d", resp.StatusCode),
		}
	}
	if !isJSONContentType(resp.Header.Get("Content-Type")) {
		return nil, cimdTerminal("client metadata document must be served as JSON")
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, cimdMaxDocumentBytes+1))
	if err != nil {
		return nil, cimdTransient("could not read client metadata: %v", err)
	}
	if len(body) > cimdMaxDocumentBytes {
		return nil, cimdTerminal("client metadata document exceeds %d bytes", cimdMaxDocumentBytes)
	}
	var metadata map[string]any
	if err := json.Unmarshal(body, &metadata); err != nil || metadata == nil {
		return nil, cimdTerminal("client metadata document is not a JSON object")
	}
	return metadata, nil
}

type cimdClientMetadata struct {
	ClientID                string
	ClientName              string
	RedirectURIs            []string
	GrantTypes              []string
	ResponseTypes           []string
	TokenEndpointAuthMethod string
}

func stringList(v any) ([]string, bool) {
	switch x := v.(type) {
	case []string:
		return append([]string(nil), x...), true
	case []any:
		out := make([]string, 0, len(x))
		for _, item := range x {
			s, ok := item.(string)
			if !ok {
				return nil, false
			}
			out = append(out, s)
		}
		return out, true
	default:
		return nil, false
	}
}

func intersectStrings(declared, supported []string) []string {
	supportedSet := make(map[string]bool, len(supported))
	for _, s := range supported {
		supportedSet[s] = true
	}
	seen := make(map[string]bool, len(declared))
	out := make([]string, 0, len(declared))
	for _, s := range declared {
		if supportedSet[s] && !seen[s] {
			out = append(out, s)
			seen[s] = true
		}
	}
	return out
}

func truncateRunes(s string, n int) string {
	if utf8.RuneCountInString(s) <= n {
		return s
	}
	return string([]rune(s)[:n])
}

// selectCIMDAuthMethod picks the token endpoint authentication method. Gymlog
// only supports public clients ("none"), so the document must advertise "none"
// (directly or via token_endpoint_auth_methods_supported). Shared-secret
// methods are forbidden in Client ID Metadata Documents regardless.
func selectCIMDAuthMethod(raw map[string]any) (string, error) {
	var singular string
	hasSingular := false
	if v, ok := raw["token_endpoint_auth_method"]; ok && v != nil {
		s, ok := v.(string)
		if !ok {
			return "", cimdTerminal("token_endpoint_auth_method must be a string")
		}
		singular, hasSingular = s, true
	}
	var plural []string
	hasPlural := false
	if v, ok := raw["token_endpoint_auth_methods_supported"]; ok && v != nil {
		list, ok := stringList(v)
		if !ok || len(list) == 0 {
			return "", cimdTerminal("token_endpoint_auth_methods_supported must be a non-empty string array")
		}
		plural, hasPlural = list, true
	}
	isSharedSecret := func(method string) bool {
		return method == "client_secret_post" ||
			method == "client_secret_basic" ||
			method == "client_secret_jwt" ||
			strings.HasPrefix(method, "client_secret")
	}
	if hasSingular && isSharedSecret(singular) {
		return "", cimdTerminal("client metadata must not use a shared-secret token endpoint auth method")
	}
	for _, method := range plural {
		if isSharedSecret(method) {
			return "", cimdTerminal("client metadata must not use a shared-secret token endpoint auth method")
		}
	}
	if hasPlural {
		if hasSingular && !containsString(plural, singular) {
			return "", cimdTerminal("token_endpoint_auth_method must be included in token_endpoint_auth_methods_supported")
		}
		if containsString(plural, "none") {
			return "none", nil
		}
		return "", cimdTerminal("client does not support a token endpoint auth method accepted by this server")
	}
	if hasSingular {
		if singular == "none" {
			return "none", nil
		}
		return "", cimdTerminal("client does not support a token endpoint auth method accepted by this server")
	}
	// Neither property is present: per the CIMD specification the method is
	// "none" (the RFC 7591 client_secret_basic default does not apply).
	return "none", nil
}

// parseCIMDMetadata validates a fetched metadata document and returns the
// subset of fields Gymlog needs. Any error is terminal.
func parseCIMDMetadata(clientID string, raw map[string]any) (*cimdClientMetadata, error) {
	if raw == nil {
		return nil, cimdTerminal("client metadata document is empty")
	}
	for _, field := range []string{"client_secret", "client_secret_expires_at"} {
		if _, ok := raw[field]; ok {
			return nil, cimdTerminal("client metadata must not contain %s", field)
		}
	}
	_, hasJWKS := raw["jwks"]
	_, hasJWKSURI := raw["jwks_uri"]
	if hasJWKS && hasJWKSURI {
		return nil, cimdTerminal("client metadata must not contain both jwks and jwks_uri")
	}

	cid, ok := raw["client_id"].(string)
	if !ok || cid == "" {
		return nil, cimdTerminal("client metadata must contain client_id")
	}
	if cid != clientID {
		return nil, cimdTerminal("client metadata client_id does not match the client identifier URL")
	}

	name, ok := raw["client_name"].(string)
	if !ok || strings.TrimSpace(name) == "" {
		return nil, cimdTerminal("client metadata must contain client_name")
	}
	name = truncateRunes(strings.TrimSpace(name), 200)

	redirectRaw, ok := raw["redirect_uris"]
	if !ok || redirectRaw == nil {
		return nil, cimdTerminal("client metadata must contain redirect_uris")
	}
	redirectURIs, ok := stringList(redirectRaw)
	if !ok || len(redirectURIs) == 0 || len(redirectURIs) > 20 {
		return nil, cimdTerminal("client metadata redirect_uris must contain between 1 and 20 URLs")
	}
	for _, uri := range redirectURIs {
		if !IsAllowedRedirectURI(uri) {
			return nil, cimdTerminal("client metadata contains a disallowed redirect URI")
		}
	}

	authMethod, err := selectCIMDAuthMethod(raw)
	if err != nil {
		return nil, err
	}

	// RFC 7591 default for an omitted grant_types is ["authorization_code"].
	grantTypes := []string{"authorization_code"}
	if v, ok := raw["grant_types"]; ok && v != nil {
		list, ok := stringList(v)
		if !ok || len(list) == 0 {
			return nil, cimdTerminal("client metadata grant_types must be a non-empty string array")
		}
		grantTypes = list
	}
	grantTypes = intersectStrings(grantTypes, cimdSupportedGrantTypes)
	if !containsString(grantTypes, "authorization_code") {
		return nil, cimdTerminal("client metadata must include the authorization_code grant type")
	}

	// RFC 7591 default for an omitted response_types is ["code"].
	responseTypes := []string{"code"}
	if v, ok := raw["response_types"]; ok && v != nil {
		list, ok := stringList(v)
		if !ok || len(list) == 0 {
			return nil, cimdTerminal("client metadata response_types must be a non-empty string array")
		}
		responseTypes = list
	}
	responseTypes = intersectStrings(responseTypes, cimdSupportedResponseTypes)
	if !containsString(responseTypes, "code") {
		return nil, cimdTerminal("client metadata must include the code response type")
	}

	return &cimdClientMetadata{
		ClientID:                clientID,
		ClientName:              name,
		RedirectURIs:            redirectURIs,
		GrantTypes:              grantTypes,
		ResponseTypes:           responseTypes,
		TokenEndpointAuthMethod: authMethod,
	}, nil
}

func (s *Service) fetchCIMDMetadata(ctx context.Context, clientID string) (map[string]any, error) {
	metadata, err := s.fetchCIMDMetadataLive(ctx, clientID)
	if err == nil {
		return metadata, nil
	}
	// Metadata endpoints for some large MCP clients (ChatGPT, Claude, Grok)
	// block server-side fetches with a WAF challenge or a regional redirect.
	// For known client IDs, fall back to the pinned copy when the live fetch
	// fails; unknown URLs keep the original error and are rejected.
	if fallback, ok := cimdFallbackMetadata(clientID); ok {
		return fallback, nil
	}
	return nil, err
}

func (s *Service) fetchCIMDMetadataLive(ctx context.Context, clientID string) (map[string]any, error) {
	if s.CIMDFetch != nil {
		metadata, err := s.CIMDFetch(ctx, clientID)
		if err != nil {
			return nil, cimdTransient("could not fetch client metadata: %v", err)
		}
		return metadata, nil
	}
	return fetchCIMD(ctx, clientID)
}

func cimdCacheStale(client *sqlc.OauthClient) bool {
	if client.UpdatedAt == nil {
		return true
	}
	return time.Since(*client.UpdatedAt) > cimdCacheTTL
}

// ResolveClient returns a pre-registered client or resolves a Client Identifier
// URL to a stored CIMD client. An unknown or invalid client returns (nil, nil)
// so the caller can show a client error without redirecting to the client or
// returning a server error.
func (s *Service) ResolveClient(ctx context.Context, clientID string) (*sqlc.OauthClient, error) {
	client, err := s.GetClient(ctx, clientID)
	if err != nil {
		return nil, err
	}
	if client != nil {
		// Only clients discovered via CIMD are refreshed from the URL. A
		// pre-registered client has clientDiscoveryId unset, even if an admin
		// chose a URL-looking client_id.
		if client.ClientDiscoveryId == nil || *client.ClientDiscoveryId == "" {
			return client, nil
		}
		if boolVal(client.Disabled) {
			return client, nil
		}
		if !cimdCacheStale(client) {
			return client, nil
		}
		refreshed, err := s.refreshCIMDClient(ctx, client)
		if err == nil {
			return refreshed, nil
		}
		if isTransientCIMDError(err) {
			// Keep previously cached valid metadata on transient failures.
			return client, nil
		}
		var ce *cimdError
		if errors.As(err, &ce) {
			return nil, nil
		}
		return nil, err
	}
	if err := ValidateCIMDClientID(clientID); err != nil {
		return nil, nil
	}
	metadata, err := s.fetchCIMDMetadata(ctx, clientID)
	if err != nil {
		var ce *cimdError
		if errors.As(err, &ce) {
			return nil, nil
		}
		return nil, err
	}
	parsed, err := parseCIMDMetadata(clientID, metadata)
	if err != nil {
		var ce *cimdError
		if errors.As(err, &ce) {
			return nil, nil
		}
		return nil, err
	}
	return s.insertCIMDClient(ctx, clientID, parsed)
}

func (s *Service) insertCIMDClient(ctx context.Context, clientID string, metadata *cimdClientMetadata) (*sqlc.OauthClient, error) {
	now := time.Now().UTC()
	name := metadata.ClientName
	disabled, skipConsent, requirePKCE := false, false, true
	authMethod, applicationType := "none", "web"
	discovery := clientID
	scopesJSON := jsonString(OAuthScopes)
	redirectJSON := jsonString(metadata.RedirectURIs)
	grantJSON := jsonString(metadata.GrantTypes)
	responseJSON := jsonString(metadata.ResponseTypes)
	params := sqlc.InsertOAuthClientIgnoreConflictParams{
		ID: uuid.NewString(), ClientId: clientID, ClientDiscoveryId: &discovery,
		Disabled: &disabled, SkipConsent: &skipConsent, Scopes: &scopesJSON,
		CreatedAt: &now, UpdatedAt: &now, Name: &name, RedirectUris: redirectJSON,
		TokenEndpointAuthMethod: &authMethod, ApplicationType: &applicationType,
		GrantTypes: &grantJSON, ResponseTypes: &responseJSON, RequirePKCE: &requirePKCE,
	}
	if err := s.Store.InsertOAuthClientIgnoreConflict(ctx, params); err != nil {
		return nil, err
	}
	stored, err := s.GetClient(ctx, clientID)
	if err != nil {
		return nil, err
	}
	if stored == nil {
		return nil, errors.New("oauth client was not stored")
	}
	return stored, nil
}

func (s *Service) refreshCIMDClient(ctx context.Context, client *sqlc.OauthClient) (*sqlc.OauthClient, error) {
	clientID := client.ClientId
	metadata, err := s.fetchCIMDMetadata(ctx, clientID)
	if err != nil {
		return nil, err
	}
	parsed, err := parseCIMDMetadata(clientID, metadata)
	if err != nil {
		return nil, err
	}
	now := time.Now().UTC()
	name := parsed.ClientName
	scopesJSON := jsonString(OAuthScopes)
	redirectJSON := jsonString(parsed.RedirectURIs)
	grantJSON := jsonString(parsed.GrantTypes)
	responseJSON := jsonString(parsed.ResponseTypes)
	if err := s.Store.UpdateOAuthClientCIMD(ctx, sqlc.UpdateOAuthClientCIMDParams{
		ClientId: clientID, Name: &name, RedirectUris: redirectJSON, Scopes: &scopesJSON,
		GrantTypes: &grantJSON, ResponseTypes: &responseJSON, UpdatedAt: &now,
	}); err != nil {
		return nil, err
	}
	updated, err := s.GetClient(ctx, clientID)
	if err != nil {
		return nil, err
	}
	if updated == nil {
		return nil, errors.New("oauth client disappeared during refresh")
	}
	return updated, nil
}
