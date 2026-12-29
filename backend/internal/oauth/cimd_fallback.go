package oauth

import (
	"embed"
	"encoding/json"
	"fmt"
)

// Pinned copies of public Client ID Metadata Documents for MCP clients whose
// metadata endpoints block server-side fetches (for example with a WAF
// challenge or a regional redirect). A pinned document is only used as a
// fallback when the live fetch for the exact same client_id fails.
//
//go:embed cimd_fallbacks/*.json
var cimdFallbackFS embed.FS

var cimdFallbackDocuments = mustLoadCIMDFallbackDocuments()

func mustLoadCIMDFallbackDocuments() map[string]map[string]any {
	entries, err := cimdFallbackFS.ReadDir("cimd_fallbacks")
	if err != nil {
		panic(fmt.Sprintf("load CIMD fallback directory: %v", err))
	}
	docs := make(map[string]map[string]any, len(entries))
	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}
		raw, err := cimdFallbackFS.ReadFile("cimd_fallbacks/" + entry.Name())
		if err != nil {
			panic(fmt.Sprintf("read CIMD fallback %s: %v", entry.Name(), err))
		}
		var doc map[string]any
		if err := json.Unmarshal(raw, &doc); err != nil {
			panic(fmt.Sprintf("parse CIMD fallback %s: %v", entry.Name(), err))
		}
		clientID, _ := doc["client_id"].(string)
		if clientID == "" {
			panic(fmt.Sprintf("CIMD fallback %s has no client_id", entry.Name()))
		}
		if _, exists := docs[clientID]; exists {
			panic(fmt.Sprintf("duplicate CIMD fallback client_id %q", clientID))
		}
		docs[clientID] = doc
	}
	return docs
}

// cimdFallbackMetadata returns a fresh copy of the pinned metadata document
// for clientID, if one exists.
func cimdFallbackMetadata(clientID string) (map[string]any, bool) {
	doc, ok := cimdFallbackDocuments[clientID]
	if !ok {
		return nil, false
	}
	raw, err := json.Marshal(doc)
	if err != nil {
		return nil, false
	}
	var copyDoc map[string]any
	if err := json.Unmarshal(raw, &copyDoc); err != nil {
		return nil, false
	}
	return copyDoc, true
}
