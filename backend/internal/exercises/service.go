package exercises

import (
	"context"
	"encoding/json"
	"math"
	"regexp"
	"strings"

	"github.com/google/uuid"

	"gymlog/internal/apperr"
	"gymlog/internal/catalog"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

var CyrillicRe = regexp.MustCompile(`(?i)[а-яё]`)

type ExerciseRow struct {
	ID                   string
	DatasetID            *string
	OwnerID              *string
	NameEn               string
	NameRu               string
	SearchText           string
	PrimaryMuscleGroupID string
	EquipmentID          string
	CategoryID           string
	TargetID             *string
	InstructionsRu       *string
	MediaUrl             *string
	Attribution          *string
	IsCustom             bool
	IsActive             bool
	CreatedAt            int64
	UpdatedAt            int64
	PrimaryGroupLabel    string
	EquipmentLabel       string
	EquipmentKind        string
	CategoryLabel        string
	TargetLabel          *string
}

type Facets struct {
	MuscleGroups []sqlc.MuscleGroup
	Equipment    []sqlc.Equipment
	Categories   []sqlc.ExerciseCategory
	Targets      []sqlc.ExerciseTarget
}

type Resolved struct {
	Row   ExerciseRow
	Ref   map[string]any
	Match string
}

type Service struct {
	Store *database.Store
}

func New(store *database.Store) *Service { return &Service{Store: store} }

func rowFromSQLC(e sqlc.Exercise) ExerciseRow {
	return ExerciseRow{
		ID: e.ID, DatasetID: e.DatasetID, OwnerID: e.OwnerID, NameEn: e.NameEn,
		NameRu: e.NameRu, SearchText: e.SearchText, PrimaryMuscleGroupID: e.PrimaryMuscleGroupID,
		EquipmentID: e.EquipmentID, CategoryID: e.CategoryID, TargetID: e.TargetID,
		InstructionsRu: e.InstructionsRu, MediaUrl: e.MediaUrl, Attribution: e.Attribution,
		IsCustom: e.IsCustom, IsActive: e.IsActive, CreatedAt: e.CreatedAt, UpdatedAt: e.UpdatedAt,
	}
}

func rowFromJoined(
	id string, datasetID, ownerID *string, nameEn, nameRu, searchText, primaryID, equipmentID, categoryID string,
	targetID *string, instructionsRu, mediaURL, attribution *string, isCustom, isActive bool,
	createdAt, updatedAt int64, primaryLabel, equipmentLabel, equipmentKind, categoryLabel string, targetLabel *string,
) ExerciseRow {
	return ExerciseRow{
		ID: id, DatasetID: datasetID, OwnerID: ownerID, NameEn: nameEn, NameRu: nameRu,
		SearchText: searchText, PrimaryMuscleGroupID: primaryID, EquipmentID: equipmentID,
		CategoryID: categoryID, TargetID: targetID, InstructionsRu: instructionsRu,
		MediaUrl: mediaURL, Attribution: attribution, IsCustom: isCustom, IsActive: isActive,
		CreatedAt: createdAt, UpdatedAt: updatedAt, PrimaryGroupLabel: primaryLabel,
		EquipmentLabel: equipmentLabel, EquipmentKind: equipmentKind, CategoryLabel: categoryLabel,
		TargetLabel: targetLabel,
	}
}

const exerciseSelectColumns = `e.id, e.dataset_id, e.owner_id, e.name_en, e.name_ru, e.search_text,
	e.primary_muscle_group_id, e.equipment_id, e.category_id, e.target_id,
	e.instructions_ru, e.media_url, e.attribution, e.is_custom, e.is_active,
	e.created_at, e.updated_at,
	mg.label_ru AS primary_group_label, eq.label_ru AS equipment_label,
	eq.kind AS equipment_kind, ec.label_ru AS category_label,
	et.label_ru AS target_label`

const exerciseJoins = ` FROM exercises e
	JOIN muscle_groups mg ON mg.id = e.primary_muscle_group_id
	JOIN equipment eq ON eq.id = e.equipment_id
	JOIN exercise_categories ec ON ec.id = e.category_id
	LEFT JOIN exercise_targets et ON et.id = e.target_id`

func scanExerciseRows(rows interface {
	Next() bool
	Scan(dest ...any) error
	Close() error
	Err() error
}) ([]ExerciseRow, error) {
	var out []ExerciseRow
	for rows.Next() {
		var r ExerciseRow
		if err := rows.Scan(
			&r.ID, &r.DatasetID, &r.OwnerID, &r.NameEn, &r.NameRu, &r.SearchText,
			&r.PrimaryMuscleGroupID, &r.EquipmentID, &r.CategoryID, &r.TargetID,
			&r.InstructionsRu, &r.MediaUrl, &r.Attribution, &r.IsCustom, &r.IsActive,
			&r.CreatedAt, &r.UpdatedAt, &r.PrimaryGroupLabel, &r.EquipmentLabel,
			&r.EquipmentKind, &r.CategoryLabel, &r.TargetLabel,
		); err != nil {
			_ = rows.Close()
			return nil, err
		}
		out = append(out, r)
	}
	if err := rows.Close(); err != nil {
		return nil, err
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

func (s *Service) LoadExerciseRows(ctx context.Context, ids []string, userID string) (map[string]ExerciseRow, error) {
	result := map[string]ExerciseRow{}
	unique := UniqueStrings(ids)
	for _, part := range chunkStrings(unique, 200) {
		if len(part) == 0 {
			continue
		}
		args := make([]any, 0, len(part)+1)
		placeholders := make([]string, 0, len(part))
		for i, id := range part {
			args = append(args, id)
			placeholders = append(placeholders, "$"+itoa(i+1))
		}
		args = append(args, userID)
		query := "SELECT " + exerciseSelectColumns + exerciseJoins +
			" WHERE e.is_active = TRUE AND (e.owner_id IS NULL OR e.owner_id = $" + itoa(len(part)+1) +
			") AND e.id IN (" + strings.Join(placeholders, ",") + ")"
		rows, err := s.Store.QueryContext(ctx, query, args...)
		if err != nil {
			return nil, err
		}
		items, err := scanExerciseRows(rows)
		if err != nil {
			return nil, err
		}
		for _, row := range items {
			result[row.ID] = row
		}
	}
	return result, nil
}

func itoa(n int) string {
	if n == 0 {
		return "0"
	}
	var b [20]byte
	i := len(b)
	for n > 0 {
		i--
		b[i] = byte('0' + n%10)
		n /= 10
	}
	return string(b[i:])
}

func UniqueStrings(items []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(items))
	for _, item := range items {
		if !seen[item] {
			seen[item] = true
			out = append(out, item)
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

func (s *Service) LoadSecondaryGroups(ctx context.Context, exerciseIDs []string) (map[string][]map[string]any, error) {
	result := map[string][]map[string]any{}
	rows, err := s.Store.SecondaryGroupsByExerciseIDs(ctx, UniqueStrings(exerciseIDs))
	if err != nil {
		return nil, err
	}
	for _, r := range rows {
		result[r.ExerciseID] = append(result[r.ExerciseID], map[string]any{
			"id": r.ID, "label_ru": r.LabelRu,
		})
	}
	return result, nil
}

func ToExerciseRef(row ExerciseRow, secondary []map[string]any) map[string]any {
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

func (s *Service) LoadExerciseRefs(ctx context.Context, ids []string, userID string) (map[string]map[string]any, error) {
	rows, err := s.LoadExerciseRows(ctx, ids, userID)
	if err != nil {
		return nil, err
	}
	secondary, err := s.LoadSecondaryGroups(ctx, ids)
	if err != nil {
		return nil, err
	}
	out := map[string]map[string]any{}
	for key, row := range rows {
		out[key] = ToExerciseRef(row, secondary[key])
	}
	return out, nil
}

func (s *Service) LoadFacets(ctx context.Context) (Facets, error) {
	var out Facets
	var err error
	if out.MuscleGroups, err = s.Store.ListMuscleGroups(ctx); err != nil {
		return out, err
	}
	if out.Equipment, err = s.Store.ListEquipment(ctx); err != nil {
		return out, err
	}
	if out.Categories, err = s.Store.ListExerciseCategories(ctx); err != nil {
		return out, err
	}
	if out.Targets, err = s.Store.ListExerciseTargets(ctx); err != nil {
		return out, err
	}
	return out, nil
}

func FindFacetBy[T any](values []T, value, code string, idOf func(T) string, labelOf func(T) string) (T, error) {
	var zero T
	normalized := catalog.NormalizeText(value)
	for _, item := range values {
		if idOf(item) == value || catalog.NormalizeText(labelOf(item)) == normalized {
			return item, nil
		}
	}
	return zero, apperr.Tool(code, "Unknown value: "+value,
		apperr.WithHint("Call get_exercise_facets and use an id or label_ru from the response."))
}

func (s *Service) GetExerciseFacets(ctx context.Context, userID string) (map[string]any, error) {
	facets, err := s.LoadFacets(ctx)
	if err != nil {
		return nil, err
	}
	uid := userID
	groupRows, err := s.Store.CountExercisesByMuscleGroup(ctx, &uid)
	if err != nil {
		return nil, err
	}
	equipRows, err := s.Store.CountExercisesByEquipment(ctx, &uid)
	if err != nil {
		return nil, err
	}
	catRows, err := s.Store.CountExercisesByCategory(ctx, &uid)
	if err != nil {
		return nil, err
	}
	targetRows, err := s.Store.CountExercisesByTarget(ctx, &uid)
	if err != nil {
		return nil, err
	}
	groupCounts := map[string]int64{}
	for _, r := range groupRows {
		groupCounts[r.PrimaryMuscleGroupID] = r.Cnt
	}
	equipCounts := map[string]int64{}
	for _, r := range equipRows {
		equipCounts[r.EquipmentID] = r.Cnt
	}
	catCounts := map[string]int64{}
	for _, r := range catRows {
		catCounts[r.CategoryID] = r.Cnt
	}
	targetCounts := map[string]int64{}
	for _, r := range targetRows {
		if r.TargetID != nil && *r.TargetID != "" {
			targetCounts[*r.TargetID] = r.Cnt
		}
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

func (s *Service) ResolveExercise(ctx context.Context, userID, value string) (*Resolved, error) {
	raw := strings.TrimSpace(value)
	if raw == "" {
		return nil, apperr.Tool("INVALID_INPUT", "Exercise name or id is empty.")
	}
	uid := userID
	byID, err := s.LoadExerciseRows(ctx, []string{raw}, userID)
	if err != nil {
		return nil, err
	}
	if row, ok := byID[raw]; ok {
		secondary, err := s.LoadSecondaryGroups(ctx, []string{raw})
		if err != nil {
			return nil, err
		}
		return &Resolved{Row: row, Ref: ToExerciseRef(row, secondary[raw]), Match: "id"}, nil
	}
	normalized := catalog.NormalizeText(raw)
	candidateRows, err := s.Store.ResolveExerciseCandidates(ctx, sqlc.ResolveExerciseCandidatesParams{
		OwnerID: &uid, SearchText: "%" + normalized + "%", NormalizedAlias: normalized, UserID: &uid,
	})
	if err != nil {
		return nil, err
	}
	rows := make([]ExerciseRow, 0, len(candidateRows))
	for _, r := range candidateRows {
		rows = append(rows, rowFromJoined(r.ID, r.DatasetID, r.OwnerID, r.NameEn, r.NameRu, r.SearchText,
			r.PrimaryMuscleGroupID, r.EquipmentID, r.CategoryID, r.TargetID, r.InstructionsRu,
			r.MediaUrl, r.Attribution, r.IsCustom, r.IsActive, r.CreatedAt, r.UpdatedAt,
			r.PrimaryGroupLabel, r.EquipmentLabel, r.EquipmentKind, r.CategoryLabel, r.TargetLabel))
	}
	ids := make([]string, 0, len(rows))
	for _, r := range rows {
		ids = append(ids, r.ID)
	}
	aliasesByExercise, err := s.aliasesByExerciseIDs(ctx, ids, userID)
	if err != nil {
		return nil, err
	}
	secondary, err := s.LoadSecondaryGroups(ctx, ids)
	if err != nil {
		return nil, err
	}
	var exact []ExerciseRow
	for _, row := range rows {
		if catalog.NormalizeText(row.NameEn) == normalized || catalog.NormalizeText(row.NameRu) == normalized ||
			containsString(aliasesByExercise[row.ID], normalized) {
			exact = append(exact, row)
		}
	}
	if len(exact) == 1 {
		row := exact[0]
		match := "exact"
		if containsString(aliasesByExercise[row.ID], normalized) {
			match = "alias"
		}
		return &Resolved{Row: row, Ref: ToExerciseRef(row, secondary[row.ID]), Match: match}, nil
	}
	if len(exact) > 1 {
		return nil, ambiguousExercise(exact, secondary, raw)
	}
	if len([]rune(normalized)) >= 3 {
		var prefix []ExerciseRow
		for _, row := range rows {
			if strings.HasPrefix(catalog.NormalizeText(row.NameEn), normalized) ||
				strings.HasPrefix(catalog.NormalizeText(row.NameRu), normalized) {
				prefix = append(prefix, row)
			}
		}
		if len(prefix) == 1 {
			row := prefix[0]
			return &Resolved{Row: row, Ref: ToExerciseRef(row, secondary[row.ID]), Match: "exact"}, nil
		}
		if len(prefix) > 1 {
			return nil, ambiguousExercise(prefix, secondary, raw)
		}
	}
	allIDs, err := s.Store.ListVisibleExerciseIDs(ctx, &uid)
	if err != nil {
		return nil, err
	}
	allRows, err := s.LoadExerciseRows(ctx, allIDs, userID)
	if err != nil {
		return nil, err
	}
	allAliases, err := s.aliasesByExerciseIDs(ctx, allIDs, userID)
	if err != nil {
		return nil, err
	}
	allSecondary, err := s.LoadSecondaryGroups(ctx, allIDs)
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
		names := append([]string{catalog.NormalizeText(row.NameEn), catalog.NormalizeText(row.NameRu)}, allAliases[id]...)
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
		return &Resolved{Row: row, Ref: ToExerciseRef(row, allSecondary[bestID]), Match: "fuzzy"}, nil
	}
	if len(rows) > 1 {
		return nil, ambiguousExercise(rows, secondary, raw)
	}
	return nil, apperr.Tool("NOT_FOUND", "Exercise not found: "+raw,
		apperr.WithHint("Call search_exercises with query or get_exercise_facets."))
}

func (s *Service) aliasesByExerciseIDs(ctx context.Context, ids []string, userID string) (map[string][]string, error) {
	result := map[string][]string{}
	uid := userID
	rows, err := s.Store.ListVisibleAliases(ctx, &uid)
	if err != nil {
		return nil, err
	}
	wanted := map[string]bool{}
	for _, id := range ids {
		wanted[id] = true
	}
	for _, r := range rows {
		if len(wanted) == 0 || wanted[r.ExerciseID] {
			result[r.ExerciseID] = append(result[r.ExerciseID], r.NormalizedAlias)
		}
	}
	return result, nil
}

func ambiguousExercise(rows []ExerciseRow, secondary map[string][]map[string]any, raw string) *apperr.ToolError {
	max := len(rows)
	if max > 10 {
		max = 10
	}
	candidates := make([]map[string]any, 0, max)
	for _, row := range rows[:max] {
		candidates = append(candidates, ToExerciseRef(row, secondary[row.ID]))
	}
	return &apperr.ToolError{
		Code:       "AMBIGUOUS_EXERCISE",
		Message:    `Clarify the exercise: "` + raw + `" matches several options.`,
		Candidates: candidates,
		Hint:       "Choose one of the candidates and pass its id.",
	}
}

func containsString(list []string, v string) bool {
	for _, item := range list {
		if item == v {
			return true
		}
	}
	return false
}

func hasPrefixAny(list []string, v string) bool {
	for _, item := range list {
		if strings.HasPrefix(item, v) {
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

func (s *Service) GetExerciseCard(ctx context.Context, userID, value string) (map[string]any, error) {
	resolved, err := s.ResolveExercise(ctx, userID, value)
	if err != nil {
		return nil, err
	}
	row := resolved.Row
	uid := userID
	aliasRows, err := s.Store.ListAliasesForExercise(ctx, sqlc.ListAliasesForExerciseParams{
		ExerciseID: row.ID, UserID: &uid,
	})
	if err != nil {
		return nil, err
	}
	secondary, err := s.LoadSecondaryGroups(ctx, []string{row.ID})
	if err != nil {
		return nil, err
	}
	stats, err := s.Store.ListExerciseCardSets(ctx, sqlc.ListExerciseCardSetsParams{
		UserID: userID, ExerciseID: row.ID,
	})
	if err != nil {
		return nil, err
	}
	pr := 0.0
	e1rm := 0.0
	maxReps := 0
	lastUsed := ""
	for _, item := range stats {
		if item.WeightKg > 0 && item.WeightKg > pr {
			pr = item.WeightKg
		}
		est := item.WeightKg * (1 + float64(item.Reps)/30)
		if est > e1rm {
			e1rm = est
		}
		if item.Reps > maxReps {
			maxReps = item.Reps
		}
		if item.Date > lastUsed {
			lastUsed = item.Date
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
	ref := ToExerciseRef(row, secondary[row.ID])
	ref["aliases"] = aliases
	ref["instructions_ru"] = instructions
	ref["media_url"] = row.MediaUrl
	ref["attribution"] = row.Attribution
	ref["last_used"] = lastUsedOut
	ref["usage_count"] = len(stats)
	ref["pr"] = pr
	ref["pr_reps"] = maxReps
	ref["e1rm"] = math.RoundToEven(e1rm*10) / 10
	return ref, nil
}

func (s *Service) ListMuscleGroups(ctx context.Context, userID string, includeCounts bool) ([]map[string]any, error) {
	facets, err := s.GetExerciseFacets(ctx, userID)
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

func (s *Service) ListEquipmentValues(ctx context.Context, kind string) ([]map[string]any, error) {
	facets, err := s.LoadFacets(ctx)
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

func (s *Service) ListExerciseCategories(ctx context.Context) ([]map[string]any, error) {
	facets, err := s.LoadFacets(ctx)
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

func (s *Service) CreateCustomExercise(ctx context.Context, userID string, input map[string]any) (map[string]any, error) {
	name := strings.TrimSpace(jsonutil.AsString(input["name"]))
	if name == "" {
		return nil, apperr.Tool("INVALID_INPUT", "Exercise name is empty.")
	}
	facets, err := s.LoadFacets(ctx)
	if err != nil {
		return nil, err
	}
	groupRaw := jsonutil.AsString(input["muscleGroup"])
	if groupRaw == "" {
		groupRaw = jsonutil.AsString(input["muscle_group"])
	}
	group, err := FindFacetBy(facets.MuscleGroups, groupRaw, "UNKNOWN_FACET",
		func(g sqlc.MuscleGroup) string { return g.ID }, func(g sqlc.MuscleGroup) string { return g.LabelRu })
	if err != nil {
		return nil, err
	}
	equipment, err := FindFacetBy(facets.Equipment, jsonutil.AsString(input["equipment"]), "UNKNOWN_FACET",
		func(e sqlc.Equipment) string { return e.ID }, func(e sqlc.Equipment) string { return e.LabelRu })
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
	var category sqlc.ExerciseCategory
	if c := jsonutil.AsString(input["category"]); c != "" {
		category, err = FindFacetBy(facets.Categories, c, "UNKNOWN_FACET",
			func(c sqlc.ExerciseCategory) string { return c.ID }, func(c sqlc.ExerciseCategory) string { return c.LabelRu })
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
	var target *sqlc.ExerciseTarget
	if t := jsonutil.AsString(input["target"]); t != "" {
		tv, err := FindFacetBy(facets.Targets, t, "UNKNOWN_FACET",
			func(t sqlc.ExerciseTarget) string { return t.ID }, func(t sqlc.ExerciseTarget) string { return t.LabelRu })
		if err != nil {
			return nil, err
		}
		target = &tv
	}
	nameRuInput := jsonutil.AsString(input["nameRu"])
	if nameRuInput == "" {
		nameRuInput = jsonutil.AsString(input["name_ru"])
	}
	aliasRu := strings.TrimSpace(nameRuInput)
	if aliasRu == "" {
		if a, ok := catalog.GetAlias(name); ok {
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
	now := timeutil.NowMS()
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
	instrStr := string(instrRaw)
	var targetID *string
	if target != nil {
		t := target.ID
		targetID = &t
	}
	uid := userID
	if err := s.Store.InsertExercise(ctx, sqlc.InsertExerciseParams{
		ID: exerciseID, DatasetID: nil, OwnerID: &uid, NameEn: name, NameRu: nameRu,
		SearchText:           catalog.BuildSearchText(name, nameRu, aliasRu),
		PrimaryMuscleGroupID: group.ID, EquipmentID: equipment.ID,
		CategoryID: category.ID, TargetID: targetID,
		InstructionsRu: &instrStr, MediaUrl: nil, Attribution: nil,
		IsCustom: true, IsActive: true, CreatedAt: now, UpdatedAt: now,
	}); err != nil {
		return nil, err
	}
	var aliasValues []string
	for _, v := range []string{aliasRu, nameRuInput} {
		if v != "" && !containsString(aliasValues, v) {
			aliasValues = append(aliasValues, v)
		}
	}
	for _, alias := range aliasValues {
		locale := "en"
		if CyrillicRe.MatchString(alias) {
			locale = "ru"
		}
		a := jsonutil.StrPtr(alias)
		_ = a
		if err := s.Store.InsertExerciseAlias(ctx, sqlc.InsertExerciseAliasParams{
			ID: uuid.NewString(), ExerciseID: exerciseID, Alias: alias,
			NormalizedAlias: catalog.NormalizeText(alias), Locale: locale, UserID: &uid, Source: "user",
		}); err != nil {
			return nil, err
		}
	}
	loaded, err := s.Store.GetExerciseRowByID(ctx, sqlc.GetExerciseRowByIDParams{ID: exerciseID, OwnerID: &uid})
	if err != nil {
		return nil, apperr.Tool("INTERNAL", "Could not create the exercise.")
	}
	row := rowFromJoined(loaded.ID, loaded.DatasetID, loaded.OwnerID, loaded.NameEn, loaded.NameRu,
		loaded.SearchText, loaded.PrimaryMuscleGroupID, loaded.EquipmentID, loaded.CategoryID,
		loaded.TargetID, loaded.InstructionsRu, loaded.MediaUrl, loaded.Attribution, loaded.IsCustom,
		loaded.IsActive, loaded.CreatedAt, loaded.UpdatedAt, loaded.PrimaryGroupLabel,
		loaded.EquipmentLabel, loaded.EquipmentKind, loaded.CategoryLabel, loaded.TargetLabel)
	return map[string]any{"id": exerciseID, "row": row, "ref": ToExerciseRef(row, nil)}, nil
}

func (s *Service) UndoCustomExercise(ctx context.Context, userID, exerciseID string) error {
	count, err := s.Store.CountSetsByExerciseID(ctx, exerciseID)
	if err != nil {
		return err
	}
	if count > 0 {
		return s.Store.DeactivateOwnedExercise(ctx, sqlc.DeactivateOwnedExerciseParams{
			ID: exerciseID, OwnerID: &userID, UpdatedAt: timeutil.NowMS(),
		})
	}
	if err := s.Store.DeleteAliasesByExerciseID(ctx, exerciseID); err != nil {
		return err
	}
	if err := s.Store.DeleteSecondaryGroupsByExerciseID(ctx, exerciseID); err != nil {
		return err
	}
	return s.Store.DeleteOwnedExercise(ctx, sqlc.DeleteOwnedExerciseParams{ID: exerciseID, OwnerID: &userID})
}
