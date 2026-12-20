package main

import (
	"encoding/json"
	"math"
	"regexp"
	"sort"
	"strings"

	"github.com/google/uuid"
	"gorm.io/gorm"
)

type ExerciseRow struct {
	ID                   string  `gorm:"column:id"`
	DatasetID            *string `gorm:"column:dataset_id"`
	OwnerID              *string `gorm:"column:owner_id"`
	NameEn               string  `gorm:"column:name_en"`
	NameRu               string  `gorm:"column:name_ru"`
	SearchText           string  `gorm:"column:search_text"`
	PrimaryMuscleGroupID string  `gorm:"column:primary_muscle_group_id"`
	EquipmentID          string  `gorm:"column:equipment_id"`
	CategoryID           string  `gorm:"column:category_id"`
	TargetID             *string `gorm:"column:target_id"`
	InstructionsRu       *string `gorm:"column:instructions_ru"`
	MediaURL             *string `gorm:"column:media_url"`
	Attribution          *string `gorm:"column:attribution"`
	IsCustom             bool    `gorm:"column:is_custom"`
	IsActive             bool    `gorm:"column:is_active"`
	CreatedAt            int64   `gorm:"column:created_at"`
	UpdatedAt            int64   `gorm:"column:updated_at"`
	PrimaryGroupLabel    string  `gorm:"column:primary_group_label"`
	EquipmentLabel       string  `gorm:"column:equipment_label"`
	EquipmentKind        string  `gorm:"column:equipment_kind"`
	CategoryLabel        string  `gorm:"column:category_label"`
	TargetLabel          *string `gorm:"column:target_label"`
}

type exerciseFacets struct {
	MuscleGroups []MuscleGroup
	Equipment    []Equipment
	Categories   []ExerciseCategory
	Targets      []ExerciseTarget
}

func exerciseStatement(db *gorm.DB) *gorm.DB {
	return db.Table("exercises AS e").
		Select(`e.id, e.dataset_id, e.owner_id, e.name_en, e.name_ru, e.search_text,
			e.primary_muscle_group_id, e.equipment_id, e.category_id, e.target_id,
			e.instructions_ru, e.media_url, e.attribution, e.is_custom, e.is_active,
			e.created_at, e.updated_at,
			mg.label_ru AS primary_group_label, eq.label_ru AS equipment_label,
			eq.kind AS equipment_kind, ec.label_ru AS category_label,
			et.label_ru AS target_label`).
		Joins("JOIN muscle_groups mg ON mg.id = e.primary_muscle_group_id").
		Joins("JOIN equipment eq ON eq.id = e.equipment_id").
		Joins("JOIN exercise_categories ec ON ec.id = e.category_id").
		Joins("LEFT JOIN exercise_targets et ON et.id = e.target_id")
}

func visibleCondition(db *gorm.DB, userID string) *gorm.DB {
	return db.Where("e.is_active = ?", true).Where("(e.owner_id IS NULL OR e.owner_id = ?)", userID)
}

func loadExerciseRows(db *gorm.DB, ids []string, userID string) (map[string]ExerciseRow, error) {
	result := map[string]ExerciseRow{}
	unique := uniqueStrings(ids)
	for _, part := range chunkStrings(unique, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []ExerciseRow
		q := exerciseStatement(db).Where("e.id IN ?", part)
		err := visibleCondition(q, userID).Scan(&rows).Error
		if err != nil {
			return nil, err
		}
		for _, row := range rows {
			result[row.ID] = row
		}
	}
	return result, nil
}

func uniqueStrings(items []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(items))
	for _, it := range items {
		if !seen[it] {
			seen[it] = true
			out = append(out, it)
		}
	}
	return out
}

func chunkStrings(items []string, size int) [][]string {
	var out [][]string
	for i := 0; i < len(items); i += size {
		end := i + size
		if end > len(items) {
			end = len(items)
		}
		out = append(out, items[i:end])
	}
	return out
}

func loadSecondaryGroups(db *gorm.DB, exerciseIDs []string) (map[string][]map[string]any, error) {
	result := map[string][]map[string]any{}
	unique := uniqueStrings(exerciseIDs)
	for _, part := range chunkStrings(unique, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []struct {
			ExerciseID string `gorm:"column:exercise_id"`
			ID         string `gorm:"column:id"`
			LabelRu    string `gorm:"column:label_ru"`
			Position   int    `gorm:"column:position"`
		}
		err := db.Table("exercise_secondary_muscle_groups AS smg").
			Select("smg.exercise_id, mg.id, mg.label_ru, smg.position").
			Joins("JOIN muscle_groups mg ON mg.id = smg.muscle_group_id").
			Where("smg.exercise_id IN ?", part).
			Order("smg.position").
			Scan(&rows).Error
		if err != nil {
			return nil, err
		}
		for _, r := range rows {
			result[r.ExerciseID] = append(result[r.ExerciseID], map[string]any{
				"id": r.ID, "label_ru": r.LabelRu,
			})
		}
	}
	return result, nil
}

func toExerciseRef(row ExerciseRow, secondary []map[string]any) map[string]any {
	if secondary == nil {
		secondary = []map[string]any{}
	}
	var target any
	if row.TargetID != nil && *row.TargetID != "" && row.TargetLabel != nil && *row.TargetLabel != "" {
		target = map[string]any{"id": *row.TargetID, "label_ru": *row.TargetLabel}
	}
	return map[string]any{
		"id":      row.ID,
		"name_ru": row.NameRu,
		"name_en": row.NameEn,
		"primary_muscle_group": map[string]any{
			"id": row.PrimaryMuscleGroupID, "label_ru": row.PrimaryGroupLabel,
		},
		"secondary_muscle_groups": secondary,
		"equipment": map[string]any{
			"id": row.EquipmentID, "label_ru": row.EquipmentLabel, "kind": row.EquipmentKind,
		},
		"category": map[string]any{"id": row.CategoryID, "label_ru": row.CategoryLabel},
		"target":   target,
	}
}

func loadExerciseRefs(db *gorm.DB, ids []string, userID string) (map[string]map[string]any, error) {
	rows, err := loadExerciseRows(db, ids, userID)
	if err != nil {
		return nil, err
	}
	secondary, err := loadSecondaryGroups(db, ids)
	if err != nil {
		return nil, err
	}
	out := map[string]map[string]any{}
	for key, row := range rows {
		out[key] = toExerciseRef(row, secondary[key])
	}
	return out, nil
}

func loadFacets(db *gorm.DB) (exerciseFacets, error) {
	var out exerciseFacets
	if err := db.Order("sort_order").Find(&out.MuscleGroups).Error; err != nil {
		return out, err
	}
	if err := db.Order("sort_order").Find(&out.Equipment).Error; err != nil {
		return out, err
	}
	if err := db.Order("sort_order").Find(&out.Categories).Error; err != nil {
		return out, err
	}
	if err := db.Order("id").Find(&out.Targets).Error; err != nil {
		return out, err
	}
	return out, nil
}

func findFacetBy[T any](values []T, value, code string, idOf func(T) string, labelOf func(T) string) (T, error) {
	var zero T
	normalized := normalizeText(value)
	for _, item := range values {
		if idOf(item) == value || normalizeText(labelOf(item)) == normalized {
			return item, nil
		}
	}
	return zero, toolErr(code, "Unknown value: "+value, withHint("Call get_exercise_facets and use an id or label_ru from the response."))
}

func findFacet(values []any, value, code string, idOf func(any) string, labelOf func(any) string) (any, error) {
	normalized := normalizeText(value)
	for _, item := range values {
		if idOf(item) == value || normalizeText(labelOf(item)) == normalized {
			return item, nil
		}
	}
	return nil, toolErr(code, "Unknown value: "+value, withHint("Call get_exercise_facets and use an id or label_ru from the response."))
}

func facetCounts(db *gorm.DB, userID, column string) (map[string]int, error) {
	var rows []struct {
		Key string `gorm:"column:k"`
		Cnt int    `gorm:"column:cnt"`
	}
	err := visibleCondition(db.Table("exercises AS e"), userID).
		Select("e." + column + " AS k, COUNT(*) AS cnt").
		Where("e." + column + " IS NOT NULL").
		Group("e." + column).Scan(&rows).Error
	out := map[string]int{}
	for _, r := range rows {
		if r.Key != "" {
			out[r.Key] = r.Cnt
		}
	}
	return out, err
}

func getExerciseFacets(db *gorm.DB, userID string) (map[string]any, error) {
	facets, err := loadFacets(db)
	if err != nil {
		return nil, err
	}
	groupCounts, err := facetCounts(db, userID, "primary_muscle_group_id")
	if err != nil {
		return nil, err
	}
	equipCounts, err := facetCounts(db, userID, "equipment_id")
	if err != nil {
		return nil, err
	}
	catCounts, err := facetCounts(db, userID, "category_id")
	if err != nil {
		return nil, err
	}
	targetCounts, err := facetCounts(db, userID, "target_id")
	if err != nil {
		return nil, err
	}
	groups := make([]map[string]any, 0, len(facets.MuscleGroups))
	for _, g := range facets.MuscleGroups {
		groups = append(groups, map[string]any{
			"id": g.ID, "label_ru": g.LabelRu, "label_en": g.LabelEn,
			"hint_ru": g.HintRu, "exercise_count": groupCounts[g.ID],
		})
	}
	equipment := make([]map[string]any, 0, len(facets.Equipment))
	for _, e := range facets.Equipment {
		equipment = append(equipment, map[string]any{
			"id": e.ID, "label_ru": e.LabelRu, "label_en": e.LabelEn,
			"kind": e.Kind, "exercise_count": equipCounts[e.ID],
		})
	}
	categories := make([]map[string]any, 0, len(facets.Categories))
	for _, c := range facets.Categories {
		categories = append(categories, map[string]any{
			"id": c.ID, "label_ru": c.LabelRu, "label_en": c.LabelEn,
			"exercise_count": catCounts[c.ID],
		})
	}
	targets := make([]map[string]any, 0, len(facets.Targets))
	for _, t := range facets.Targets {
		targets = append(targets, map[string]any{
			"id": t.ID, "label_ru": t.LabelRu, "label_en": t.LabelEn,
			"exercise_count": targetCounts[t.ID],
		})
	}
	return map[string]any{
		"muscle_groups": groups,
		"equipment":     equipment,
		"categories":    categories,
		"targets":       targets,
		"usage_hint":    "Filter search_exercises by id from this response; do not invent group names.",
	}, nil
}

func searchExercises(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	limit := 8
	if v, ok := input["limit"]; ok && truthy(v) {
		if n, ok2 := asInt(v); ok2 {
			limit = n
		}
	}
	if limit < 1 {
		limit = 1
	}
	if limit > 50 {
		limit = 50
	}
	query := strings.TrimSpace(asString(input["query"]))
	muscleGroup := asString(input["muscle_group"])
	equipment := asString(input["equipment"])
	category := asString(input["category"])
	target := asString(input["target"])
	includeSecondary := false
	if v, ok := input["include_secondary"]; ok {
		includeSecondary = truthy(v)
	}
	hasFilter := muscleGroup != "" || equipment != "" || category != "" || target != ""
	if query == "" && !hasFilter {
		return nil, toolErr("EMPTY_QUERY", "Provide query or at least one filter.",
			withHint("Call get_exercise_facets first if you do not know a group or equipment id."))
	}
	facets, err := loadFacets(db)
	if err != nil {
		return nil, err
	}
	q := visibleCondition(exerciseStatement(db), userID)
	if muscleGroup != "" {
		group, err := findFacetBy(facets.MuscleGroups, muscleGroup, "UNKNOWN_FACET",
			func(g MuscleGroup) string { return g.ID }, func(g MuscleGroup) string { return g.LabelRu })
		if err != nil {
			return nil, err
		}
		if includeSecondary {
			q = q.Where("(e.primary_muscle_group_id = ? OR EXISTS (SELECT 1 FROM exercise_secondary_muscle_groups smg WHERE smg.exercise_id = e.id AND smg.muscle_group_id = ?))", group.ID, group.ID)
		} else {
			q = q.Where("e.primary_muscle_group_id = ?", group.ID)
		}
	}
	if equipment != "" {
		eq, err := findFacetBy(facets.Equipment, equipment, "UNKNOWN_FACET",
			func(e Equipment) string { return e.ID }, func(e Equipment) string { return e.LabelRu })
		if err != nil {
			return nil, err
		}
		q = q.Where("e.equipment_id = ?", eq.ID)
	}
	if category != "" {
		cat, err := findFacetBy(facets.Categories, category, "UNKNOWN_FACET",
			func(c ExerciseCategory) string { return c.ID }, func(c ExerciseCategory) string { return c.LabelRu })
		if err != nil {
			return nil, err
		}
		q = q.Where("e.category_id = ?", cat.ID)
	}
	if target != "" {
		tgt, err := findFacetBy(facets.Targets, target, "UNKNOWN_FACET",
			func(t ExerciseTarget) string { return t.ID }, func(t ExerciseTarget) string { return t.LabelRu })
		if err != nil {
			return nil, err
		}
		q = q.Where("e.target_id = ?", tgt.ID)
	}
	normalizedQuery := normalizeText(query)
	for _, token := range strings.Fields(normalizedQuery) {
		q = q.Where("e.search_text LIKE ?", "%"+token+"%")
	}
	var rows []ExerciseRow
	if err := q.Order("e.name_ru").Limit(300).Scan(&rows).Error; err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(rows))
	for _, row := range rows {
		ids = append(ids, row.ID)
	}
	var aliasRows []struct {
		ExerciseID      string `gorm:"column:exercise_id"`
		NormalizedAlias string `gorm:"column:normalized_alias"`
	}
	var usageRows []struct {
		ExerciseID string `gorm:"column:exercise_id"`
		Cnt        int    `gorm:"column:cnt"`
	}
	for _, part := range chunkStrings(ids, 50) {
		if len(part) == 0 {
			continue
		}
		var partAliases []struct {
			ExerciseID      string `gorm:"column:exercise_id"`
			NormalizedAlias string `gorm:"column:normalized_alias"`
		}
		if err := db.Table("exercise_aliases").
			Select("exercise_id, normalized_alias").
			Where("exercise_id IN ?", part).
			Where("(user_id IS NULL OR user_id = ?)", userID).
			Scan(&partAliases).Error; err != nil {
			return nil, err
		}
		aliasRows = append(aliasRows, partAliases...)
		var partUsage []struct {
			ExerciseID string `gorm:"column:exercise_id"`
			Cnt        int    `gorm:"column:cnt"`
		}
		if err := db.Table("sets AS s").
			Select("s.exercise_id, COUNT(*) AS cnt").
			Joins("JOIN workouts AS w ON w.id = s.workout_id").
			Where("w.user_id = ? AND s.deleted_at IS NULL AND s.exercise_id IN ?", userID, part).
			Group("s.exercise_id").Scan(&partUsage).Error; err != nil {
			return nil, err
		}
		usageRows = append(usageRows, partUsage...)
	}
	secondary, err := loadSecondaryGroups(db, ids)
	if err != nil {
		return nil, err
	}
	aliasesByExercise := map[string][]string{}
	for _, a := range aliasRows {
		aliasesByExercise[a.ExerciseID] = append(aliasesByExercise[a.ExerciseID], a.NormalizedAlias)
	}
	usageByExercise := map[string]int{}
	for _, u := range usageRows {
		usageByExercise[u.ExerciseID] = u.Cnt
	}
	rank := map[string]int{"exact": 4, "alias": 3, "prefix": 2, "contains": 1}
	type scoredItem struct {
		data map[string]any
		r    int
		use  int
		name string
	}
	scored := make([]scoredItem, 0, len(rows))
	for _, row := range rows {
		nameEn := normalizeText(row.NameEn)
		nameRu := normalizeText(row.NameRu)
		aliases := aliasesByExercise[row.ID]
		match := "contains"
		if normalizedQuery == "" || nameEn == normalizedQuery || nameRu == normalizedQuery {
			match = "exact"
		} else if containsString(aliases, normalizedQuery) {
			match = "alias"
		} else if strings.HasPrefix(nameEn, normalizedQuery) || strings.HasPrefix(nameRu, normalizedQuery) ||
			hasPrefixAny(aliases, normalizedQuery) {
			match = "prefix"
		}
		ref := toExerciseRef(row, secondary[row.ID])
		ref["match"] = match
		ref["usage_count"] = usageByExercise[row.ID]
		scored = append(scored, scoredItem{ref, rank[match], usageByExercise[row.ID], row.NameRu})
	}
	sort.SliceStable(scored, func(i, j int) bool {
		if scored[i].r != scored[j].r {
			return scored[i].r > scored[j].r
		}
		if scored[i].use != scored[j].use {
			return scored[i].use > scored[j].use
		}
		return scored[i].name < scored[j].name
	})
	items := make([]map[string]any, 0, intMin(limit, len(scored)))
	for i := 0; i < len(scored) && i < limit; i++ {
		items = append(items, scored[i].data)
	}
	var queryOut any
	if query != "" {
		queryOut = query
	}
	optStr := func(v string) any {
		if v == "" {
			return nil
		}
		return v
	}
	return map[string]any{
		"ok":    true,
		"query": queryOut,
		"filters": map[string]any{
			"muscle_group": optStr(muscleGroup), "equipment": optStr(equipment),
			"category": optStr(category), "target": optStr(target),
			"include_secondary": includeSecondary,
		},
		"count": len(scored),
		"items": items,
	}, nil
}

func truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case float64:
		return x != 0
	case int:
		return x != 0
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	return true
}

func containsString(list []string, v string) bool {
	for _, s := range list {
		if s == v {
			return true
		}
	}
	return false
}

func hasPrefixAny(list []string, v string) bool {
	for _, s := range list {
		if strings.HasPrefix(s, v) {
			return true
		}
	}
	return false
}

func levenshtein(left, right string) int {
	if left == right {
		return 0
	}
	lb := []rune(left)
	rb := []rune(right)
	if len(lb) == 0 {
		return len(rb)
	}
	if len(rb) == 0 {
		return len(lb)
	}
	previous := make([]int, len(rb)+1)
	for j := range previous {
		previous[j] = j
	}
	for i, lc := range lb {
		current := make([]int, len(rb)+1)
		current[0] = i + 1
		for j, rc := range rb {
			cost := 1
			if lc == rc {
				cost = 0
			}
			a := current[j] + 1
			b := previous[j+1] + 1
			c := previous[j] + cost
			if b < a {
				a = b
			}
			if c < a {
				a = c
			}
			current[j+1] = a
		}
		previous = current
	}
	return previous[len(rb)]
}

func aliasesFor(db *gorm.DB, ids []string, userID string) (map[string][]string, error) {
	result := map[string][]string{}
	for _, part := range chunkStrings(ids, 50) {
		if len(part) == 0 {
			continue
		}
		var rows []struct {
			ExerciseID      string `gorm:"column:exercise_id"`
			NormalizedAlias string `gorm:"column:normalized_alias"`
		}
		if err := db.Table("exercise_aliases").
			Select("exercise_id, normalized_alias").
			Where("exercise_id IN ?", part).
			Where("(user_id IS NULL OR user_id = ?)", userID).
			Scan(&rows).Error; err != nil {
			return nil, err
		}
		for _, r := range rows {
			result[r.ExerciseID] = append(result[r.ExerciseID], r.NormalizedAlias)
		}
	}
	return result, nil
}

type resolvedExercise struct {
	Row   ExerciseRow
	Ref   map[string]any
	Match string
}

func resolveExercise(db *gorm.DB, userID, value string) (*resolvedExercise, error) {
	raw := strings.TrimSpace(value)
	if raw == "" {
		return nil, toolErr("INVALID_INPUT", "Exercise name or id is empty.")
	}
	byID, err := loadExerciseRows(db, []string{raw}, userID)
	if err != nil {
		return nil, err
	}
	if row, ok := byID[raw]; ok {
		secondary, err := loadSecondaryGroups(db, []string{raw})
		if err != nil {
			return nil, err
		}
		return &resolvedExercise{Row: row, Ref: toExerciseRef(row, secondary[raw]), Match: "id"}, nil
	}
	normalized := normalizeText(raw)
	var rows []ExerciseRow
	q := visibleCondition(exerciseStatement(db), userID)
	err = q.Where("(e.search_text LIKE ? OR e.id IN (SELECT exercise_id FROM exercise_aliases WHERE normalized_alias = ? AND (user_id IS NULL OR user_id = ?)))",
		"%"+normalized+"%", normalized, userID).Limit(300).Scan(&rows).Error
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(rows))
	for _, r := range rows {
		ids = append(ids, r.ID)
	}
	aliasesByExercise, err := aliasesFor(db, ids, userID)
	if err != nil {
		return nil, err
	}
	secondary, err := loadSecondaryGroups(db, ids)
	if err != nil {
		return nil, err
	}
	var exact []ExerciseRow
	for _, row := range rows {
		if normalizeText(row.NameEn) == normalized || normalizeText(row.NameRu) == normalized || containsString(aliasesByExercise[row.ID], normalized) {
			exact = append(exact, row)
		}
	}
	if len(exact) == 1 {
		row := exact[0]
		match := "exact"
		if containsString(aliasesByExercise[row.ID], normalized) {
			match = "alias"
		}
		return &resolvedExercise{Row: row, Ref: toExerciseRef(row, secondary[row.ID]), Match: match}, nil
	}
	if len(exact) > 1 {
		return nil, ambiguousExercise(exact, secondary, raw)
	}
	if len([]rune(normalized)) >= 3 {
		var prefix []ExerciseRow
		for _, row := range rows {
			if strings.HasPrefix(normalizeText(row.NameEn), normalized) || strings.HasPrefix(normalizeText(row.NameRu), normalized) {
				prefix = append(prefix, row)
			}
		}
		if len(prefix) == 1 {
			row := prefix[0]
			return &resolvedExercise{Row: row, Ref: toExerciseRef(row, secondary[row.ID]), Match: "exact"}, nil
		}
		if len(prefix) > 1 {
			return nil, ambiguousExercise(prefix, secondary, raw)
		}
	}
	var allIDs []string
	if err := visibleCondition(db.Table("exercises AS e"), userID).Pluck("e.id", &allIDs).Error; err != nil {
		return nil, err
	}
	allRows, err := loadExerciseRows(db, allIDs, userID)
	if err != nil {
		return nil, err
	}
	allAliases, err := aliasesFor(db, allIDs, userID)
	if err != nil {
		return nil, err
	}
	allSecondary, err := loadSecondaryGroups(db, allIDs)
	if err != nil {
		return nil, err
	}
	bestID := ""
	bestDist := 0
	threshold := int(math.Floor(float64(len([]rune(normalized))) * 0.3))
	if threshold < 1 {
		threshold = 1
	}
	for id, row := range allRows {
		names := append([]string{normalizeText(row.NameEn), normalizeText(row.NameRu)}, allAliases[id]...)
		for _, name := range names {
			d := levenshtein(normalized, name)
			if d <= threshold && (bestID == "" || d < bestDist) {
				bestID = id
				bestDist = d
			}
		}
	}
	if bestID != "" {
		row := allRows[bestID]
		return &resolvedExercise{Row: row, Ref: toExerciseRef(row, allSecondary[bestID]), Match: "fuzzy"}, nil
	}
	if len(rows) > 1 {
		return nil, ambiguousExercise(rows, secondary, raw)
	}
	return nil, toolErr("NOT_FOUND", "Exercise not found: "+raw,
		withHint("Call search_exercises with query or get_exercise_facets."))
}

func ambiguousExercise(rows []ExerciseRow, secondary map[string][]map[string]any, raw string) *ToolError {
	max := len(rows)
	if max > 10 {
		max = 10
	}
	candidates := make([]map[string]any, 0, max)
	for _, row := range rows[:max] {
		candidates = append(candidates, toExerciseRef(row, secondary[row.ID]))
	}
	return &ToolError{
		Code:       "AMBIGUOUS_EXERCISE",
		Message:    `Clarify the exercise: "` + raw + `" matches several options.`,
		Candidates: candidates,
		Hint:       "Choose one of the candidates and pass its id.",
	}
}

func getExerciseCard(db *gorm.DB, userID, value string) (map[string]any, error) {
	resolved, err := resolveExercise(db, userID, value)
	if err != nil {
		return nil, err
	}
	row := resolved.Row
	var aliasRows []struct {
		Alias  string `gorm:"column:alias"`
		Locale string `gorm:"column:locale"`
	}
	if err := db.Table("exercise_aliases").Select("alias, locale").
		Where("exercise_id = ?", row.ID).
		Where("(user_id IS NULL OR user_id = ?)", userID).
		Order("alias").Scan(&aliasRows).Error; err != nil {
		return nil, err
	}
	secondary, err := loadSecondaryGroups(db, []string{row.ID})
	if err != nil {
		return nil, err
	}
	var stats []struct {
		WeightKg float64 `gorm:"column:weight_kg"`
		Reps     int     `gorm:"column:reps"`
		Date     string  `gorm:"column:date"`
	}
	if err := db.Table("sets AS s").Select("s.weight_kg, s.reps, w.date").
		Joins("JOIN workouts AS w ON w.id = s.workout_id").
		Where("w.user_id = ? AND s.exercise_id = ? AND w.deleted_at IS NULL AND s.deleted_at IS NULL", userID, row.ID).
		Scan(&stats).Error; err != nil {
		return nil, err
	}
	pr := 0.0
	e1rm := 0.0
	maxReps := 0
	lastUsed := ""
	for _, s := range stats {
		if s.WeightKg > 0 && s.WeightKg > pr {
			pr = s.WeightKg
		}
		est := s.WeightKg * (1 + float64(s.Reps)/30)
		if est > e1rm {
			e1rm = est
		}
		if s.Reps > maxReps {
			maxReps = s.Reps
		}
		if s.Date > lastUsed {
			lastUsed = s.Date
		}
	}
	aliases := make([]map[string]any, 0, len(aliasRows))
	for _, a := range aliasRows {
		aliases = append(aliases, map[string]any{"alias": a.Alias, "locale": a.Locale})
	}
	var instructions any = []any{}
	if row.InstructionsRu != nil && *row.InstructionsRu != "" {
		var parsed any
		if err := json.Unmarshal([]byte(*row.InstructionsRu), &parsed); err == nil {
			instructions = parsed
		}
	}
	var lastUsedOut any
	if lastUsed != "" {
		lastUsedOut = lastUsed
	}
	ref := toExerciseRef(row, secondary[row.ID])
	ref["aliases"] = aliases
	ref["instructions_ru"] = instructions
	ref["media_url"] = row.MediaURL
	ref["attribution"] = row.Attribution
	ref["last_used"] = lastUsedOut
	ref["usage_count"] = len(stats)
	ref["pr"] = pr
	if pr == 0 {
		ref["pr"] = 0
	}
	ref["pr_reps"] = maxReps
	ref["e1rm"] = math.RoundToEven(e1rm*10) / 10
	return ref, nil
}

func listMuscleGroups(db *gorm.DB, userID string, includeCounts bool) ([]map[string]any, error) {
	facets, err := getExerciseFacets(db, userID)
	if err != nil {
		return nil, err
	}
	groups, _ := facets["muscle_groups"].([]map[string]any)
	items := make([]map[string]any, 0, len(groups))
	for _, g := range groups {
		value := map[string]any{
			"id": g["id"], "label_ru": g["label_ru"], "label_en": g["label_en"], "hint_ru": g["hint_ru"],
		}
		if includeCounts {
			value["exercise_count"] = g["exercise_count"]
		}
		items = append(items, value)
	}
	return items, nil
}

func listEquipmentValues(db *gorm.DB, kind string) ([]map[string]any, error) {
	facets, err := loadFacets(db)
	if err != nil {
		return nil, err
	}
	items := make([]map[string]any, 0, len(facets.Equipment))
	for _, item := range facets.Equipment {
		if kind != "" && item.Kind != kind {
			continue
		}
		items = append(items, map[string]any{
			"id": item.ID, "label_ru": item.LabelRu, "label_en": item.LabelEn, "kind": item.Kind,
		})
	}
	return items, nil
}

func listExerciseCategories(db *gorm.DB) ([]map[string]any, error) {
	facets, err := loadFacets(db)
	if err != nil {
		return nil, err
	}
	items := make([]map[string]any, 0, len(facets.Categories))
	for _, item := range facets.Categories {
		items = append(items, map[string]any{
			"id": item.ID, "label_ru": item.LabelRu, "label_en": item.LabelEn,
		})
	}
	return items, nil
}

var cyrillicRe = regexp.MustCompile(`(?i)[а-яё]`)

func createCustomExercise(db *gorm.DB, userID string, input map[string]any) (map[string]any, error) {
	name := strings.TrimSpace(asString(input["name"]))
	if name == "" {
		return nil, toolErr("INVALID_INPUT", "Exercise name is empty.")
	}
	facets, err := loadFacets(db)
	if err != nil {
		return nil, err
	}
	groupRaw := asString(input["muscleGroup"])
	if groupRaw == "" {
		groupRaw = asString(input["muscle_group"])
	}
	group, err := findFacetBy(facets.MuscleGroups, groupRaw, "UNKNOWN_FACET",
		func(g MuscleGroup) string { return g.ID }, func(g MuscleGroup) string { return g.LabelRu })
	if err != nil {
		return nil, err
	}
	equipment, err := findFacetBy(facets.Equipment, asString(input["equipment"]), "UNKNOWN_FACET",
		func(e Equipment) string { return e.ID }, func(e Equipment) string { return e.LabelRu })
	if err != nil {
		return nil, err
	}
	groupCategory := map[string]string{
		"chest": "chest", "back": "back", "shoulders": "shoulders",
		"biceps": "upper arms", "triceps": "upper arms", "forearms": "lower arms",
		"core": "waist", "quads": "upper legs", "hamstrings": "upper legs",
		"glutes": "upper legs", "calves": "lower legs",
	}[group.ID]
	if groupCategory == "" {
		groupCategory = "waist"
	}
	var category ExerciseCategory
	if c := asString(input["category"]); c != "" {
		category, err = findFacetBy(facets.Categories, c, "UNKNOWN_FACET",
			func(c ExerciseCategory) string { return c.ID }, func(c ExerciseCategory) string { return c.LabelRu })
		if err != nil {
			return nil, err
		}
	} else {
		found := false
		for _, item := range facets.Categories {
			if item.ID == groupCategory {
				category = item
				found = true
				break
			}
		}
		if !found && len(facets.Categories) > 0 {
			category = facets.Categories[0]
		}
	}
	var target *ExerciseTarget
	if t := asString(input["target"]); t != "" {
		tv, err := findFacetBy(facets.Targets, t, "UNKNOWN_FACET",
			func(t ExerciseTarget) string { return t.ID }, func(t ExerciseTarget) string { return t.LabelRu })
		if err != nil {
			return nil, err
		}
		target = &tv
	}
	nameRuInput := asString(input["nameRu"])
	if nameRuInput == "" {
		nameRuInput = asString(input["name_ru"])
	}
	aliasRu := strings.TrimSpace(nameRuInput)
	if aliasRu == "" {
		if a, ok := getAlias(name); ok {
			aliasRu = a
		}
	}
	nameRu := strings.TrimSpace(nameRuInput)
	if nameRu == "" {
		nameRu = strings.TrimSpace(aliasRu)
	}
	if nameRu == "" {
		nameRu = name
	}
	now := nowMS()
	exerciseID := uuid.NewString()
	var instructions []any
	if raw, ok := input["instructions"]; ok && raw != nil {
		if s, ok := raw.([]any); ok {
			instructions = s
		}
	}
	if instructions == nil {
		instructions = []any{}
	}
	instrRaw, _ := json.Marshal(instructions)
	var targetID *string
	if target != nil {
		t := target.ID
		targetID = &t
	}
	row := Exercise{
		ID: exerciseID, OwnerID: &userID, NameEn: name, NameRu: nameRu,
		SearchText:           buildSearchText(name, nameRu, aliasRu),
		PrimaryMuscleGroupID: group.ID, EquipmentID: equipment.ID,
		CategoryID: category.ID, TargetID: targetID,
		InstructionsRu: strPtr(string(instrRaw)), IsCustom: true, IsActive: true,
		CreatedAt: now, UpdatedAt: now,
	}
	err = db.Transaction(func(tx *gorm.DB) error {
		if err := tx.Create(&row).Error; err != nil {
			return err
		}
		var aliasValues []string
		for _, v := range []string{aliasRu, nameRuInput} {
			if v != "" && !containsString(aliasValues, v) {
				aliasValues = append(aliasValues, v)
			}
		}
		for _, alias := range aliasValues {
			locale := "en"
			if cyrillicRe.MatchString(alias) {
				locale = "ru"
			}
			aid := userID
			a := ExerciseAlias{
				ID: uuid.NewString(), ExerciseID: exerciseID, Alias: alias,
				NormalizedAlias: normalizeText(alias), Locale: locale, UserID: &aid, Source: "user",
			}
			if err := tx.Create(&a).Error; err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	loaded, err := loadExerciseRows(db, []string{exerciseID}, userID)
	if err != nil {
		return nil, err
	}
	loadedRow, ok := loaded[exerciseID]
	if !ok {
		return nil, toolErr("INTERNAL", "Could not create the exercise.")
	}
	return map[string]any{"id": exerciseID, "row": loadedRow, "ref": toExerciseRef(loadedRow, nil)}, nil
}

// aliasesValidationTime silences unused import when time used only conditionally.
