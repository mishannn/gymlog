package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"html"
	"html/template"
	"io"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const PageTitleHome = "Gymlog API"

var pageTitles = map[string]string{
	"home.html":             "Gymlog API",
	"sign_in.html":          "Sign in",
	"register.html":         "Create account",
	"register_success.html": "Registration submitted",
	"consent.html":          "Consent",
	"account.html":          "Account",
	"admin_dashboard.html":  "Dashboard",
	"admin_users.html":      "Users",
	"admin_workouts.html":   "Workouts",
	"admin_workout.html":    "Workout details",
	"admin_audit.html":      "Audit log",
}

func formatWhen(locale string, value any) string {
	tm, ok := asTime(value)
	if !ok {
		return "—"
	}
	return formatMediumDateTime(locale, tm.UTC())
}

func formatDate(locale string, value any) string {
	tm, ok := asTime(value)
	if !ok {
		return "—"
	}
	return formatMediumDate(locale, tm.UTC())
}

func asTime(value any) (time.Time, bool) {
	switch v := value.(type) {
	case nil:
		return time.Time{}, false
	case time.Time:
		if v.IsZero() {
			return time.Time{}, false
		}
		return v, true
	case *time.Time:
		if v == nil {
			return time.Time{}, false
		}
		return *v, true
	case int64:
		if v == 0 {
			return time.Time{}, false
		}
		return time.UnixMilli(v).UTC(), true
	case *int64:
		if v == nil {
			return time.Time{}, false
		}
		return time.UnixMilli(*v).UTC(), true
	case int:
		if v == 0 {
			return time.Time{}, false
		}
		return time.UnixMilli(int64(v)).UTC(), true
	case float64:
		if v == 0 {
			return time.Time{}, false
		}
		return time.UnixMilli(int64(v)).UTC(), true
	default:
		return time.Time{}, false
	}
}

var monthsEn = []string{"", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"}
var monthsRu = []string{"", "янв.", "февр.", "мар.", "апр.", "мая", "июн.", "июл.", "авг.", "сент.", "окт.", "нояб.", "дек."}

func formatMediumDate(locale string, tm time.Time) string {
	if locale == "ru" {
		return fmt.Sprintf("%d %s %d г.", tm.Day(), monthsRu[int(tm.Month())], tm.Year())
	}
	return fmt.Sprintf("%s %d, %d", monthsEn[int(tm.Month())], tm.Day(), tm.Year())
}

func formatMediumDateTime(locale string, tm time.Time) string {
	if locale == "ru" {
		return fmt.Sprintf("%d %s %d г., %02d:%02d:%02d", tm.Day(), monthsRu[int(tm.Month())], tm.Year(), tm.Hour(), tm.Minute(), tm.Second())
	}
	h := tm.Hour()
	ampm := "AM"
	if h >= 12 {
		ampm = "PM"
	}
	h12 := h % 12
	if h12 == 0 {
		h12 = 12
	}
	return fmt.Sprintf("%s %d, %d, %d:%02d:%02d %s", monthsEn[int(tm.Month())], tm.Day(), tm.Year(), h12, tm.Minute(), tm.Second(), ampm)
}

func formatDay(locale string, value *string) string {
	if value == nil || *value == "" {
		return "—"
	}
	raw := *value
	tm, err := time.Parse("2006-01-02", raw)
	if err != nil {
		tm, err = time.Parse(time.RFC3339, raw)
	}
	if err != nil {
		tm, err = time.Parse("2006-01-02T15:04:05", raw)
	}
	if err != nil {
		return raw
	}
	return formatMediumDate(locale, tm)
}

func formatDayStr(locale, value string) string {
	if value == "" {
		return "—"
	}
	return formatDay(locale, &value)
}

func formatWeight(locale string, value float64) string {
	if value == 0 {
		return "0"
	}
	neg := value < 0
	if neg {
		value = -value
	}
	rounded := float64(int64(value*100+0.5)) / 100
	intPart := int64(rounded)
	frac := int64((rounded-float64(intPart))*100 + 0.5)
	whole := strconv.FormatInt(intPart, 10)
	if locale == "en" {
		whole = addThousands(whole, ",")
	} else {
		whole = addThousands(whole, "\u00a0")
	}
	decSep := "."
	if locale == "ru" {
		decSep = ","
	}
	out := whole
	if frac > 0 {
		f := fmt.Sprintf("%02d", frac)
		f = strings.TrimRight(f, "0")
		out += decSep + f
	}
	if neg {
		return "-" + out
	}
	return out
}

func addThousands(s, sep string) string {
	if len(s) <= 3 {
		return s
	}
	var parts []string
	for len(s) > 3 {
		parts = append([]string{s[len(s)-3:]}, parts...)
		s = s[:len(s)-3]
	}
	parts = append([]string{s}, parts...)
	return strings.Join(parts, sep)
}

func formatWeightAny(locale string, value any) string {
	switch v := value.(type) {
	case float64:
		return formatWeight(locale, v)
	case float32:
		return formatWeight(locale, float64(v))
	case int:
		return formatWeight(locale, float64(v))
	case int64:
		return formatWeight(locale, float64(v))
	default:
		f, _ := strconv.ParseFloat(fmt.Sprint(value), 64)
		return formatWeight(locale, f)
	}
}

func localeHref(path, locale string) string {
	if path == "" {
		path = "/"
	}
	p, q, _ := strings.Cut(path, "?")
	if p == "" {
		p = "/"
	}
	pairs := parseQueryPairs(q)
	var out []kvPair
	for _, pair := range pairs {
		if pair.k != "lang" {
			out = append(out, pair)
		}
	}
	out = append(out, kvPair{"lang", locale})
	return p + "?" + encodePairs(out)
}

func switchLocaleHref(locale, currentPath string) string {
	if locale == "ru" {
		return localeHref(currentPath, "en")
	}
	return localeHref(currentPath, "ru")
}

func pageHref(path string, params map[string]string, page int) string {
	keys := make([]string, 0, len(params))
	for k := range params {
		if params[k] != "" {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	var pairs []kvPair
	for _, k := range keys {
		pairs = append(pairs, kvPair{k, params[k]})
	}
	pairs = append(pairs, kvPair{"page", strconv.Itoa(page)})
	return path + "?" + encodePairs(pairs)
}

func initials(name, email string) string {
	words := strings.Fields(strings.TrimSpace(name))
	var b strings.Builder
	for i, w := range words {
		if i >= 2 {
			break
		}
		rs := []rune(w)
		if len(rs) > 0 {
			b.WriteString(strings.ToUpper(string(rs[0])))
		}
	}
	if b.Len() == 0 && email != "" {
		rs := []rune(email)
		if len(rs) > 0 {
			return strings.ToUpper(string(rs[0]))
		}
		return "?"
	}
	if b.Len() == 0 {
		return "?"
	}
	return b.String()
}

type orderedPair struct {
	Key string
	Val string
}

func auditDetail(value *string) *string {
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
	// Preserve JSON key order by scanning object tokens.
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

func adminNotice(locale, notice string) (string, string) {
	mapping := map[string][2]string{
		"approved":        {"admin.notice.approved", "success"},
		"rejected":        {"admin.notice.rejected", "success"},
		"banned":          {"admin.notice.banned", "success"},
		"unbanned":        {"admin.notice.unbanned", "success"},
		"roleUpdated":     {"admin.notice.roleUpdated", "success"},
		"workoutDeleted":  {"admin.notice.workoutDeleted", "success"},
		"workoutRestored": {"admin.notice.workoutRestored", "success"},
		"userDeleted":     {"admin.notice.userDeleted", "success"},
		"deleteConfirm":   {"admin.notice.deleteConfirm", "warning"},
		"actionFailed":    {"admin.notice.actionFailed", "error"},
	}
	if item, ok := mapping[notice]; ok {
		return t(locale, item[0]), item[1]
	}
	return "", "success"
}

type navItem struct {
	Href    string
	Label   string
	Current bool
}

func consoleNav(locale, current string, isAdmin bool, homeURL string) []map[string]any {
	path, _, _ := strings.Cut(current, "?")
	if isAdmin {
		items := []struct {
			href, key string
			exact     bool
		}{
			{"/admin/panel", "admin.nav.dashboard", true},
			{"/admin/panel/users", "admin.nav.users", false},
			{"/admin/panel/workouts", "admin.nav.workouts", false},
			{"/admin/panel/audit", "admin.nav.audit", false},
			{"/account", "admin.nav.account", true},
		}
		out := make([]map[string]any, 0, len(items))
		for _, it := range items {
			cur := false
			if it.exact {
				cur = path == it.href
			} else {
				cur = path == it.href || strings.HasPrefix(path, it.href+"/")
			}
			out = append(out, map[string]any{"href": it.href, "label": t(locale, it.key), "current": cur})
		}
		return out
	}
	items := []struct{ href, key string }{{"/account", "account.nav.account"}}
	if homeURL != "" {
		items = append(items, struct{ href, key string }{homeURL, "common.openApp"})
	}
	out := make([]map[string]any, 0, len(items))
	for _, it := range items {
		cur := !strings.HasPrefix(it.href, "http") && path == it.href
		out = append(out, map[string]any{"href": it.href, "label": t(locale, it.key), "current": cur})
	}
	return out
}

func appStyles() string     { return string(assetBytes("assets/static/app.css")) }
func consoleStyles() string { return string(assetBytes("assets/static/console.css")) }

func safeHTML(s string) template.HTML { return template.HTML(s) }

func escAttr(s string) string { return html.EscapeString(s) }

func brandIcon(klass string) template.HTML {
	return template.HTML(fmt.Sprintf(`<span class="%s"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 6.5v11M17.5 6.5v11M3.5 9v6M20.5 9v6M6.5 12h11"/></svg></span>`, escAttr(klass)))
}

func brand() template.HTML {
	return template.HTML(`<a class="brand" href="/">` + string(brandIcon("brand-mark")) + `<span>gymlog<span class="brand-dot">.</span></span></a>`)
}

func localeSwitch(locale, currentPath string, hrefs any) template.HTML {
	if currentPath == "" {
		currentPath = "/"
	}
	enHref := localeHref(currentPath, "en")
	ruHref := localeHref(currentPath, "ru")
	if m, ok := hrefs.(map[string]string); ok {
		if v := m["en"]; v != "" {
			enHref = v
		}
		if v := m["ru"]; v != "" {
			ruHref = v
		}
	}
	enCur := ""
	ruCur := ""
	if locale == "en" {
		enCur = ` aria-current="true"`
	}
	if locale == "ru" {
		ruCur = ` aria-current="true"`
	}
	return template.HTML(fmt.Sprintf(`<nav class="lang-switch" aria-label="%s">
  <a href="%s"%s lang="en">EN</a>
  <a href="%s"%s lang="ru">RU</a>
</nav>`, escAttr(t(locale, "language.label")), escAttr(enHref), enCur, escAttr(ruHref), ruCur))
}

func notice(message string, args ...any) template.HTML {
	tone := "success"
	if len(args) > 0 {
		if s, ok := args[0].(string); ok && s != "" {
			tone = s
		}
	}
	cls := "success"
	role := "status"
	if tone == "error" {
		cls = "error"
		role = "alert"
	} else if tone == "warning" {
		cls = "notice"
	}
	return template.HTML(fmt.Sprintf(`<div class="%s" role="%s">%s</div>`, cls, role, html.EscapeString(message)))
}

func badge(text any, args ...any) template.HTML {
	tone := ""
	dot := false
	for _, a := range args {
		switch v := a.(type) {
		case string:
			tone = v
		case bool:
			dot = v
		}
	}
	s := fmt.Sprint(text)
	cls := "badge"
	if tone != "" && tone != "neutral" {
		cls += " " + tone
	}
	if dot {
		cls += " badge-status"
	}
	return template.HTML(fmt.Sprintf(`<span class="%s">%s</span>`, escAttr(cls), html.EscapeString(s)))
}

func button(text, variant, size, name, value string, disabled bool) template.HTML {
	cls := "button"
	if variant != "" {
		cls += " " + variant
	}
	if size != "" {
		cls += " " + size
	}
	var b strings.Builder
	b.WriteString(`<button class="` + escAttr(cls) + `" type="submit"`)
	if name != "" {
		b.WriteString(` name="` + escAttr(name) + `"`)
	}
	if value != "" {
		b.WriteString(` value="` + escAttr(value) + `"`)
	}
	if disabled {
		b.WriteString(` disabled`)
	}
	b.WriteString(`>` + html.EscapeString(text) + `</button>`)
	return template.HTML(b.String())
}

func postHidden(csrf, locale string) template.HTML {
	return template.HTML(fmt.Sprintf(`<input type="hidden" name="csrf" value="%s">
<input type="hidden" name="lang" value="%s">`, escAttr(csrf), escAttr(locale)))
}

func dict(kv ...any) map[string]any {
	out := map[string]any{}
	for i := 0; i+1 < len(kv); i += 2 {
		if k, ok := kv[i].(string); ok {
			out[k] = kv[i+1]
		}
	}
	return out
}

func isAdminTpl(v any) bool {
	switch x := v.(type) {
	case *string:
		return isAdminRole(x)
	case string:
		return isAdminRoleStr(x)
	case nil:
		return false
	default:
		s := fmt.Sprint(x)
		return isAdminRoleStr(s)
	}
}

func intMax(a, b int) int {
	if a > b {
		return a
	}
	return b
}
func intMin(a, b int) int {
	if a < b {
		return a
	}
	return b
}

var tplFuncs template.FuncMap
var tplCache = map[string]*template.Template{}
var tplMu sync.Mutex

func initTplFuncs() {
	tplFuncs = template.FuncMap{
		"t":                t,
		"scopeLabel":       scopeLabel,
		"formatWhen":       formatWhen,
		"formatDate":       formatDate,
		"formatDay":        formatDayStr,
		"formatWeight":     formatWeightAny,
		"localeHref":       localeHref,
		"switchLocaleHref": switchLocaleHref,
		"pageHref":         pageHref,
		"brand":            brand,
		"localeSwitch":     localeSwitch,
		"notice":           notice,
		"badge":            badge,
		"button":           button,
		"postHidden":       postHidden,
		"dict":             dict,
		"isAdmin":          isAdminTpl,
		"max":              intMax,
		"min":              intMin,
		"add":              func(a, b int) int { return a + b },
		"sub":              func(a, b int) int { return a - b },
		"printf":           fmt.Sprintf,
	}
}

func loadTemplate(page string) (*template.Template, error) {
	tplMu.Lock()
	defer tplMu.Unlock()
	if t, ok := tplCache[page]; ok {
		return t, nil
	}
	if tplFuncs == nil {
		initTplFuncs()
	}
	root := template.New(page).Funcs(tplFuncs)
	files := []string{"assets/templates/base.html"}
	switch {
	case strings.HasPrefix(page, "admin_"):
		files = append(files, "assets/templates/console.html")
	case page == "account.html":
		files = append(files, "assets/templates/console.html")
	case page == "message.html" || page == "home.html" || page == "sign_in.html" || page == "register.html" || page == "register_success.html" || page == "consent.html":
		files = append(files, "assets/templates/auth.html")
	}
	files = append(files, "assets/templates/"+page)
	var err error
	root, err = root.ParseFS(assetsFS, files...)
	if err != nil {
		return nil, err
	}
	tplCache[page] = root
	return root, nil
}

func renderPage(w http.ResponseWriter, r *http.Request, page string, context map[string]any, status int, locale string, noindex bool, console bool) {
	settings := getSettings()
	if locale == "" {
		locale = requestLocale(r, "")
	}
	token := csrfToken()
	styles := appStyles()
	if console {
		styles += "\n" + consoleStyles()
	}
	title := "Gymlog"
	if pt, ok := pageTitles[page]; ok {
		title = pt
	}
	values := map[string]any{
		"locale":       locale,
		"csrf":         token,
		"current_path": currentPath(r),
		"home_url":     settings.AppHome(),
		"noindex":      noindex,
		"styles":       template.CSS(styles),
		"title":        title,
		"locale_hrefs": map[string]string{},
	}
	for k, v := range context {
		values[k] = v
	}
	if page == "message.html" {
		if pt, ok := values["page_title"].(string); ok && pt != "" {
			values["title"] = pt
		} else {
			values["title"] = "Gymlog"
		}
	}
	tpl, err := loadTemplate(page)
	if err != nil {
		http.Error(w, "template error: "+err.Error(), 500)
		return
	}
	var buf bytes.Buffer
	if err := tpl.ExecuteTemplate(&buf, "base.html", values); err != nil {
		http.Error(w, "template render error: "+err.Error(), 500)
		return
	}
	setCSRFCookie(w, token, settings)
	setLocaleCookie(w, locale, settings)
	if noindex {
		w.Header().Set("X-Robots-Tag", "noindex, nofollow, noarchive")
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(status)
	_, _ = io.Copy(w, &buf)
}

func writeRedirect(w http.ResponseWriter, r *http.Request, url string, status int) {
	w.Header().Set("Location", url)
	w.WriteHeader(status)
}
