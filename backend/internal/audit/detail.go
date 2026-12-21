package audit

import (
	"encoding/json"
	"fmt"
	"sort"
	"strconv"
	"strings"
)

type orderedPair struct {
	Key string
	Val string
}

// Detail formats an audit JSON blob for compact human-readable display.
func Detail(value *string) *string {
	if value == nil || *value == "" {
		return nil
	}
	raw := *value
	var parsed any
	if err := json.Unmarshal([]byte(raw), &parsed); err != nil {
		out := truncateRunes(raw, 180)
		return &out
	}
	obj, ok := parsed.(map[string]any)
	if !ok {
		out := truncateRunes(raw, 180)
		return &out
	}
	pairs := orderedJSONObjectPairs(raw)
	if len(pairs) == 0 && len(obj) > 0 {
		keys := make([]string, 0, len(obj))
		for k := range obj {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			pairs = append(pairs, orderedPair{k, fmt.Sprint(obj[k])})
		}
	}
	parts := make([]string, 0, len(pairs))
	for _, p := range pairs {
		parts = append(parts, p.Key+"="+p.Val)
	}
	out := truncateRunes(strings.Join(parts, " · "), 180)
	return &out
}

func orderedJSONObjectPairs(raw string) []orderedPair {
	dec := json.NewDecoder(strings.NewReader(raw))
	tok, err := dec.Token()
	if err != nil || tok != json.Delim('{') {
		return nil
	}
	var pairs []orderedPair
	for dec.More() {
		ktok, err := dec.Token()
		if err != nil {
			break
		}
		key, ok := ktok.(string)
		if !ok {
			break
		}
		var val any
		if err := dec.Decode(&val); err != nil {
			break
		}
		var s string
		switch v := val.(type) {
		case string:
			s = v
		case nil:
			s = "null"
		case bool:
			s = strconv.FormatBool(v)
		case float64:
			s = strconv.FormatFloat(v, 'f', -1, 64)
		default:
			b, _ := json.Marshal(v)
			s = string(b)
		}
		pairs = append(pairs, orderedPair{key, s})
	}
	_, _ = dec.Token()
	return pairs
}

func truncateRunes(s string, n int) string {
	rs := []rune(s)
	if len(rs) <= n {
		return s
	}
	return string(rs[:n])
}
