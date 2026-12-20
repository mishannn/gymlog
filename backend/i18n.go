package main

import (
	"embed"
	"encoding/json"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
)

//go:embed assets
var assetsFS embed.FS

func assetBytes(path string) []byte {
	b, err := assetsFS.ReadFile(path)
	if err != nil {
		return nil
	}
	return b
}

var (
	i18nOnce sync.Once
	i18nDics map[string]map[string]string
)

type catalogI18nDoc struct {
	I18n    map[string]map[string]string `json:"i18n"`
	Catalog json.RawMessage              `json:"catalog"`
}

func loadI18n() {
	i18nOnce.Do(func() {
		raw := assetBytes("assets/catalog_i18n.json")
		var doc catalogI18nDoc
		_ = json.Unmarshal(raw, &doc)
		if doc.I18n == nil {
			doc.I18n = map[string]map[string]string{}
		}
		i18nDics = doc.I18n
	})
}

func normalizeLocale(value string) string {
	if value == "" {
		return ""
	}
	base := strings.ToLower(strings.TrimSpace(value))
	idx := strings.IndexAny(base, "-_")
	if idx >= 0 {
		base = base[:idx]
	}
	if base == "en" || base == "ru" {
		return base
	}
	return ""
}

type acceptEntry struct {
	tag     string
	quality float64
	index   int
}

func acceptLanguageEntries(header string) []acceptEntry {
	entries := []acceptEntry{}
	for index, part := range strings.Split(header, ",") {
		pieces := strings.Split(strings.TrimSpace(part), ";")
		tag := ""
		if len(pieces) > 0 {
			tag = strings.TrimSpace(pieces[0])
		}
		quality := 1.0
		for _, param := range pieces[1:] {
			param = strings.TrimSpace(param)
			name, raw, _ := strings.Cut(param, "=")
			if strings.EqualFold(strings.TrimSpace(name), "q") {
				if q, err := strconv.ParseFloat(strings.TrimSpace(raw), 64); err == nil {
					quality = q
				} else {
					quality = 0
				}
			}
		}
		if tag != "" && quality > 0 {
			entries = append(entries, acceptEntry{tag: tag, quality: quality, index: index})
		}
	}
	sort.SliceStable(entries, func(i, j int) bool {
		if entries[i].quality == entries[j].quality {
			return entries[i].index < entries[j].index
		}
		return entries[i].quality > entries[j].quality
	})
	return entries
}

func detectLocale(header string) string {
	if header == "" {
		return "en"
	}
	for _, e := range acceptLanguageEntries(header) {
		if loc := normalizeLocale(e.tag); loc != "" {
			return loc
		}
	}
	return "en"
}

func resolveLocale(explicit, cookie, acceptLanguage string) string {
	if loc := normalizeLocale(explicit); loc != "" {
		return loc
	}
	if loc := normalizeLocale(cookie); loc != "" {
		return loc
	}
	return detectLocale(acceptLanguage)
}

var placeholderRe = regexp.MustCompile(`\{(\w+)\}`)

func t(locale, key string, params ...map[string]any) string {
	loadI18n()
	dic := i18nDics[locale]
	if dic == nil {
		dic = i18nDics["en"]
	}
	template := ""
	if dic != nil {
		template = dic[key]
	}
	if template == "" && i18nDics["en"] != nil {
		template = i18nDics["en"][key]
	}
	if template == "" {
		template = key
	}
	if len(params) == 0 || params[0] == nil {
		return template
	}
	return placeholderRe.ReplaceAllStringFunc(template, func(m string) string {
		sub := placeholderRe.FindStringSubmatch(m)
		if len(sub) < 2 {
			return m
		}
		if val, ok := params[0][sub[1]]; ok {
			return formatAny(val)
		}
		return m
	})
}

func formatAny(v any) string {
	switch x := v.(type) {
	case string:
		return x
	case int:
		return strconv.Itoa(x)
	case int64:
		return strconv.FormatInt(x, 10)
	case float64:
		return strconv.FormatFloat(x, 'f', -1, 64)
	default:
		b, _ := json.Marshal(v)
		return string(b)
	}
}

func scopeLabel(locale, scope string) string {
	loadI18n()
	key := "scope." + scope
	if i18nDics["en"] != nil {
		if _, ok := i18nDics["en"][key]; ok {
			return t(locale, key)
		}
	}
	return scope
}
