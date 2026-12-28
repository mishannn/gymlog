package mcpserver

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strings"

	"gymlog/internal/apperr"
	"gymlog/internal/httpx"
	"gymlog/internal/jsonutil"
	"gymlog/internal/oauth"
	"gymlog/internal/services"
)

type Service struct {
	Services *services.Set
}

func New(svcs *services.Set) *Service { return &Service{Services: svcs} }

func (s *Service) Authenticate(ctx context.Context, r *http.Request) (*oauth.Identity, *apperr.AuthError) {
	settings := s.Services.Settings
	header := r.Header.Get("Authorization")
	challengeBase := `Bearer resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
	if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
		return nil, &apperr.AuthError{Status: 401, Message: "Authentication required.", Challenge: challengeBase}
	}
	token := strings.TrimSpace(header[7:])
	if token == "" {
		return nil, &apperr.AuthError{Status: 401, Message: "Empty access token.", Challenge: challengeBase}
	}
	identity, err := s.Services.OAuth.VerifyAccessToken(ctx, token, settings.MCPResource(), nil)
	if err != nil {
		if ae, ok := apperr.Auth(err); ok {
			if ae.Status == 401 {
				ae.Challenge = `Bearer error="invalid_token", resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
			}
			return nil, ae
		}
		return nil, &apperr.AuthError{Status: 401, Message: "Invalid access token.", Challenge: challengeBase}
	}
	return identity, nil
}

func WriteError(w http.ResponseWriter, err *apperr.AuthError) {
	status := err.Status
	if status == 0 {
		status = 401
	}
	if err.Challenge != "" {
		w.Header().Set("WWW-Authenticate", err.Challenge)
	}
	errorCode := "invalid_token"
	if status == 403 {
		errorCode = "insufficient_scope"
	}
	httpx.WriteJSON(w, status, map[string]any{
		"error": errorCode, "error_description": err.Message,
	})
}

func (s *Service) HandleMessage(ctx context.Context, identity *oauth.Identity, raw any) (map[string]any, bool) {
	msg, ok := raw.(map[string]any)
	if !ok {
		return map[string]any{
			"jsonrpc": "2.0", "id": nil,
			"error": map[string]any{"code": -32600, "message": "Invalid Request"},
		}, true
	}
	method := jsonutil.AsString(msg["method"])
	id, hasID := msg["id"]
	if method == "" {
		if hasID {
			return map[string]any{
				"jsonrpc": "2.0", "id": id,
				"error": map[string]any{"code": -32600, "message": "Invalid Request"},
			}, true
		}
		return nil, false
	}
	if strings.HasPrefix(method, "notifications/") {
		return nil, false
	}
	params, _ := msg["params"].(map[string]any)
	var result any
	var rpcErr map[string]any
	switch method {
	case "initialize":
		protocol := "2025-03-26"
		if params != nil {
			if p, ok := params["protocolVersion"].(string); ok && p != "" {
				protocol = p
			}
		}
		result = map[string]any{
			"protocolVersion": protocol,
			"capabilities": map[string]any{
				"tools": map[string]any{"listChanged": false},
			},
			"serverInfo": map[string]any{"name": "gymlog", "version": "0.1.0"},
			"instructions": "Gymlog workout and nutrition diary. Start with get_context, get_exercise_facets " +
				"or search_food_items, then search and write. All write tools require request_id.",
		}
	case "ping":
		result = map[string]any{}
	case "tools/list":
		tools := make([]map[string]any, 0, len(ToolSpecs))
		for _, spec := range ToolSpecs {
			tools = append(tools, map[string]any{
				"name": spec.Name, "title": spec.Title, "description": spec.Description,
				"inputSchema": spec.Schema,
			})
		}
		result = map[string]any{"tools": tools}
	case "tools/call":
		name := ""
		args := map[string]any{}
		if params != nil {
			name = jsonutil.AsString(params["name"])
			if a, ok := params["arguments"].(map[string]any); ok && a != nil {
				args = a
			}
		}
		if name == "" {
			rpcErr = map[string]any{"code": -32602, "message": "Unknown tool"}
		} else {
			payload, err := DispatchTool(ctx, s.Services, identity, name, args)
			if err != nil {
				if te, ok := apperr.ToolErr(err); ok {
					result = Result(te.ToJSON(), true)
				} else {
					result = Result(apperr.ErrorResult(err), true)
				}
			} else {
				result = Result(payload, false)
			}
		}
	case "resources/list":
		result = map[string]any{"resources": []any{}}
	case "prompts/list":
		result = map[string]any{"prompts": []any{}}
	default:
		rpcErr = map[string]any{"code": -32601, "message": "Method not found"}
	}
	if !hasID {
		return nil, false
	}
	resp := map[string]any{"jsonrpc": "2.0", "id": id}
	if rpcErr != nil {
		resp["error"] = rpcErr
	} else {
		resp["result"] = result
	}
	return resp, true
}

func (s *Service) HandleHTTP(w http.ResponseWriter, r *http.Request) error {
	if r.Method != http.MethodPost {
		w.Header().Set("Allow", "POST")
		httpx.JSONError(w, 405, "METHOD_NOT_ALLOWED", "Method not allowed.")
		return nil
	}
	identity, authErr := s.Authenticate(r.Context(), r)
	if authErr != nil {
		WriteError(w, authErr)
		return nil
	}
	settings := s.Services.Settings
	body, err := io.ReadAll(io.LimitReader(r.Body, 8*1024*1024+1))
	if err != nil {
		return err
	}
	if len(body) > 8*1024*1024 {
		httpx.JSONError(w, 413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
		return nil
	}
	if len(strings.TrimSpace(string(body))) == 0 {
		httpx.WriteJSON(w, 400, map[string]any{
			"jsonrpc": "2.0", "id": nil,
			"error": map[string]any{"code": -32700, "message": "Parse error"},
		})
		return nil
	}
	var payload any
	if err := json.Unmarshal(body, &payload); err != nil {
		httpx.WriteJSON(w, 400, map[string]any{
			"jsonrpc": "2.0", "id": nil,
			"error": map[string]any{"code": -32700, "message": "Parse error"},
		})
		return nil
	}
	required := oauth.RequiredScopeForMCPRequest(payload)
	if required != "" && !hasScope(identity, required) {
		challenge := `Bearer error="insufficient_scope", scope="` + required + `", resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
		w.Header().Set("WWW-Authenticate", challenge)
		httpx.WriteJSON(w, 403, map[string]any{
			"error":             "insufficient_scope",
			"error_description": "Missing required scope " + required,
		})
		return nil
	}
	if list, ok := payload.([]any); ok {
		if len(list) == 0 {
			httpx.WriteJSON(w, 400, map[string]any{
				"jsonrpc": "2.0", "id": nil,
				"error": map[string]any{"code": -32600, "message": "Invalid Request"},
			})
			return nil
		}
		responses := make([]any, 0, len(list))
		for _, item := range list {
			resp, send := s.HandleMessage(r.Context(), identity, item)
			if send && resp != nil {
				responses = append(responses, resp)
			}
		}
		if len(responses) == 0 {
			w.WriteHeader(202)
			return nil
		}
		httpx.WriteJSON(w, 200, responses)
		return nil
	}
	resp, send := s.HandleMessage(r.Context(), identity, payload)
	if !send || resp == nil {
		w.WriteHeader(202)
		return nil
	}
	httpx.WriteJSON(w, 200, resp)
	return nil
}
