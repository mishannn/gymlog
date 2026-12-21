package exercises

import (
	"context"
	"sort"
	"strings"

	sq "github.com/Masterminds/squirrel"

	"gymlog/internal/apperr"
	"gymlog/internal/catalog"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
)

func (s *Service) SearchExercises(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	limit := 8
	if v, ok := input["limit"]; ok && jsonutil.Truthy(v) {
		if n, ok2 := jsonutil.AsInt(v); ok2 {
			limit = n
		}
	}
	if limit < 1 {
		limit = 1
	}
	if limit > 50 {
		limit = 50
	}
	query := strings.TrimSpace(jsonutil.AsString(input["query"]))
	muscleGroup := jsonutil.AsString(input["muscle_group"])
	equipment := jsonutil.AsString(input["equipment"])
	category := jsonutil.AsString(input["category"])
	target := jsonutil.AsString(input["target"])
	includeSecondary := false
	if v, ok := input["include_secondary"]; ok {
		includeSecondary = jsonutil.Truthy(v)
	}
	hasFilter := muscleGroup != "" || equipment != "" || category != "" || target != ""
	if query == "" && !hasFilter {
		return nil, apperr.Tool("EMPTY_QUERY", "Provide query or at least one filter.",
			apperr.WithHint("Call get_exercise_facets first if you do not know a group or equipment id."))
	}
	facets, err := s.LoadFacets(ctx)
	if err != nil {
		return nil, err
	}
	q := sq.Select(exerciseSelectColumns).
		From("exercises e").
		Join("muscle_groups mg ON mg.id = e.primary_muscle_group_id").
		Join("equipment eq ON eq.id = e.equipment_id").
		Join("exercise_categories ec ON ec.id = e.category_id").
		LeftJoin("exercise_targets et ON et.id = e.target_id").
		Where("e.is_active = TRUE").
		Where("(e.owner_id IS NULL OR e.owner_id = ?)", userID).
		PlaceholderFormat(sq.Dollar)
	if muscleGroup != "" {
		group, err := FindFacetBy(facets.MuscleGroups, muscleGroup, "UNKNOWN_FACET",
			func(g sqlc.MuscleGroup) string { return g.ID }, func(g sqlc.MuscleGroup) string { return g.LabelRu })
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
		eq, err := FindFacetBy(facets.Equipment, equipment, "UNKNOWN_FACET",
			func(e sqlc.Equipment) string { return e.ID }, func(e sqlc.Equipment) string { return e.LabelRu })
		if err != nil {
			return nil, err
		}
		q = q.Where("e.equipment_id = ?", eq.ID)
	}
	if category != "" {
		cat, err := FindFacetBy(facets.Categories, category, "UNKNOWN_FACET",
			func(c sqlc.ExerciseCategory) string { return c.ID }, func(c sqlc.ExerciseCategory) string { return c.LabelRu })
		if err != nil {
			return nil, err
		}
		q = q.Where("e.category_id = ?", cat.ID)
	}
	if target != "" {
		tgt, err := FindFacetBy(facets.Targets, target, "UNKNOWN_FACET",
			func(t sqlc.ExerciseTarget) string { return t.ID }, func(t sqlc.ExerciseTarget) string { return t.LabelRu })
		if err != nil {
			return nil, err
		}
		q = q.Where("e.target_id = ?", tgt.ID)
	}
	normalizedQuery := catalog.NormalizeText(query)
	for _, token := range strings.Fields(normalizedQuery) {
		q = q.Where("e.search_text LIKE ?", "%"+token+"%")
	}
	sqlText, args, err := q.OrderBy("e.name_ru").Limit(300).ToSql()
	if err != nil {
		return nil, err
	}
	rowsRaw, err := s.Store.QueryContext(ctx, sqlText, args...)
	if err != nil {
		return nil, err
	}
	rows, err := scanExerciseRows(rowsRaw)
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(rows))
	for _, row := range rows {
		ids = append(ids, row.ID)
	}
	wanted := map[string]bool{}
	for _, id := range ids {
		wanted[id] = true
	}
	uid := userID
	aliasRows, err := s.Store.ListVisibleAliases(ctx, &uid)
	if err != nil {
		return nil, err
	}
	aliasesByExercise := map[string][]string{}
	for _, a := range aliasRows {
		if wanted[a.ExerciseID] {
			aliasesByExercise[a.ExerciseID] = append(aliasesByExercise[a.ExerciseID], a.NormalizedAlias)
		}
	}
	usageRows, err := s.Store.UsageCountsForUser(ctx, userID)
	if err != nil {
		return nil, err
	}
	usageByExercise := map[string]int{}
	for _, u := range usageRows {
		usageByExercise[u.ExerciseID] = int(u.Cnt)
	}
	secondary, err := s.LoadSecondaryGroups(ctx, ids)
	if err != nil {
		return nil, err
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
		nameEn := catalog.NormalizeText(row.NameEn)
		nameRu := catalog.NormalizeText(row.NameRu)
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
		ref := ToExerciseRef(row, secondary[row.ID])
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

func intMin(a, b int) int {
	if a < b {
		return a
	}
	return b
}
