package catalog

import (
	"encoding/json"
	"fmt"
	"regexp"
	"sort"
	"strings"
	"sync"
	"unicode"

	"gymlog/internal/assets"
)

type MuscleGroupDef struct {
	ID            string   `json:"id"`
	Label         string   `json:"label"`
	Hint          string   `json:"hint"`
	SizeWeight    float64  `json:"size_weight"`
	GrowthBase    int      `json:"growth_base"`
	Category      *string  `json:"category"`
	TargetAliases []string `json:"target_aliases"`
}

type ExerciseData struct {
	ID               string   `json:"id"`
	Name             string   `json:"name"`
	NameRu           string   `json:"name_ru"`
	Category         string   `json:"category"`
	Equipment        string   `json:"equipment"`
	Target           string   `json:"target"`
	MuscleGroup      string   `json:"muscle_group"`
	SecondaryMuscles []string `json:"secondary_muscles"`
	StepsRu          []string `json:"steps_ru"`
	StepsEn          []string `json:"steps_en"`
	Image            string   `json:"image"`
	Gif              string   `json:"gif"`
	Attribution      string   `json:"attribution"`
	AliasRu          string   `json:"-"`
}

type Defs struct {
	MuscleGroups     []MuscleGroupDef
	CategoryOrder    []string
	CategoryLabels   map[string]string
	EquipmentOrder   []string
	EquipmentLabels  map[string]string
	EquipmentKinds   map[string]string
	TargetLabels     map[string]string
	Aliases          map[string]string
	CategoryFallback map[string]*string
	KnownTargets     []string
	MediaBase        string
	MuscleLabelsEn   map[string]string
}

var (
	catalogOnce sync.Once
	catalogDefs Defs
)

type rawDefs struct {
	MuscleGroups     []MuscleGroupDef   `json:"muscle_groups"`
	CategoryOrder    []string           `json:"category_order"`
	CategoryLabels   map[string]string  `json:"category_labels"`
	EquipmentOrder   []string           `json:"equipment_order"`
	EquipmentLabels  map[string]string  `json:"equipment_labels"`
	EquipmentKinds   map[string]string  `json:"equipment_kinds"`
	TargetLabels     map[string]string  `json:"target_labels"`
	Aliases          map[string]string  `json:"aliases"`
	CategoryFallback map[string]*string `json:"category_fallback"`
	KnownTargets     []string           `json:"known_targets"`
	MediaBase        string             `json:"media_base"`
	MuscleLabelsEn   map[string]string  `json:"muscle_labels_en"`
}

type assetDoc struct {
	Catalog json.RawMessage `json:"catalog"`
}

func DefsData() *Defs {
	catalogOnce.Do(func() {
		raw := assets.Bytes("assets/catalog_i18n.json")
		var doc assetDoc
		_ = json.Unmarshal(raw, &doc)
		var r rawDefs
		_ = json.Unmarshal(doc.Catalog, &r)
		catalogDefs = Defs{
			MuscleGroups: r.MuscleGroups, CategoryOrder: r.CategoryOrder, CategoryLabels: r.CategoryLabels,
			EquipmentOrder: r.EquipmentOrder, EquipmentLabels: r.EquipmentLabels,
			EquipmentKinds: r.EquipmentKinds, TargetLabels: r.TargetLabels, Aliases: r.Aliases,
			CategoryFallback: r.CategoryFallback, KnownTargets: r.KnownTargets,
			MediaBase: r.MediaBase, MuscleLabelsEn: r.MuscleLabelsEn,
		}
		if catalogDefs.MediaBase == "" {
			catalogDefs.MediaBase = MediaBaseConst
		}
	})
	return &catalogDefs
}

const MediaBaseConst = "https://cdn.jsdelivr.net/gh/hasaneyldrm/exercises-dataset@main/"

var knownTargetsConst = []string{
	"abs", "quads", "pectorals", "lats", "delts", "glutes", "hamstrings", "calves",
	"biceps", "triceps", "forearms", "traps", "spine", "upper back", "levator scapulae",
	"serratus anterior", "adductors", "abductors", "cardiovascular system",
}

func KnownTargets() []string {
	defs := DefsData()
	if len(defs.KnownTargets) == 0 {
		return append([]string{}, knownTargetsConst...)
	}
	return defs.KnownTargets
}

func GetAlias(name string) (string, bool) {
	defs := DefsData()
	v, ok := defs.Aliases[strings.ToLower(name)]
	return v, ok
}

func NormalizeText(value string) string {
	value = strings.ToLower(strings.TrimSpace(value))
	var b strings.Builder
	prevSep := false
	for _, r := range value {
		isDash := r == '_' || r == '-' || (r >= 0x2010 && r <= 0x2015)
		if r == 'ё' || r == 'Ё' {
			r = 'е'
		}
		if isDash {
			if !prevSep {
				b.WriteByte(' ')
				prevSep = true
			}
			continue
		}
		if r == '_' {
			r = ' '
		}
		if unicode.IsLetter(r) || unicode.IsDigit(r) || unicode.IsMark(r) || unicode.IsSpace(r) || r == '_' {
			b.WriteRune(r)
			prevSep = unicode.IsSpace(r)
		} else {
			if !prevSep {
				b.WriteByte(' ')
				prevSep = true
			}
		}
	}
	return strings.Join(strings.Fields(b.String()), " ")
}

func BuildSearchText(name, nameRu, alias string) string {
	parts := []string{}
	for _, p := range []string{name, nameRu, alias} {
		if p != "" {
			parts = append(parts, p)
		}
	}
	return NormalizeText(strings.Join(parts, " "))
}

var targetToGroup map[string]string
var targetMapOnce sync.Once

func buildTargetMap() {
	targetMapOnce.Do(func() {
		defs := DefsData()
		targetToGroup = map[string]string{}
		for _, g := range defs.MuscleGroups {
			for _, alias := range g.TargetAliases {
				targetToGroup[NormalizeText(alias)] = g.ID
			}
		}
	})
}

func GroupFromTarget(value string) string {
	buildTargetMap()
	return targetToGroup[NormalizeText(value)]
}

func GroupFromName(ex ExerciseData, candidates []string) string {
	buildTargetMap()
	defs := DefsData()
	text := NormalizeText(strings.Join([]string{ex.Target, ex.Name, ex.NameRu, ex.AliasRu}, " "))
	allowed := map[string]bool{}
	for _, c := range candidates {
		allowed[c] = true
	}
	bestGroup := ""
	bestLen := -1
	for _, g := range defs.MuscleGroups {
		if len(candidates) > 0 && !allowed[g.ID] {
			continue
		}
		for _, alias := range g.TargetAliases {
			normalized := NormalizeText(alias)
			if len([]rune(normalized)) < 4 || !strings.Contains(text, normalized) {
				continue
			}
			if l := len([]rune(normalized)); l > bestLen {
				bestLen = l
				bestGroup = g.ID
			}
		}
	}
	return bestGroup
}

type legRule struct {
	re    *regexp.Regexp
	group string
}

var legNameRules = []legRule{
	{regexp.MustCompile(`(?i)(calf|calves|икр|голен|носк)`), "calves"},
	{regexp.MustCompile(`(?i)(leg curl|hamstring curl|inverse leg curl|сгибани[ея] ног)`), "hamstrings"},
	{regexp.MustCompile(`(?i)(romanian|stiff[ -]?leg|straight[ -]?leg|good morning|румынск|прям[ыо]х ног)`), "hamstrings"},
	{regexp.MustCompile(`(?i)(leg extension|разгибани[ея] ног)`), "quads"},
	{regexp.MustCompile(`(?i)(leg press|жим ног)`), "quads"},
	{regexp.MustCompile(`(?i)(\brow\b)`), "back"},
	{regexp.MustCompile(`(?i)(squat|присед)`), "quads"},
	{regexp.MustCompile(`(?i)(lunge|step[ -]?up|выпад)`), "quads"},
	{regexp.MustCompile(`(?i)(deadlift|становая)`), "glutes"},
	{regexp.MustCompile(`(?i)(hip thrust|glute bridge|hip extension|kickback|abduction|adduction|ягодич|мост|отведени|приведени)`), "glutes"},
}

func GroupFromLegName(ex ExerciseData) string {
	text := NormalizeText(strings.Join([]string{ex.Name, ex.NameRu, ex.AliasRu}, " "))
	for _, rule := range legNameRules {
		if rule.re.MatchString(text) {
			return rule.group
		}
	}
	return ""
}

func ResolveExerciseMuscleGroup(ex ExerciseData) string {
	defs := DefsData()
	category := NormalizeText(ex.Category)
	if category == "upper legs" {
		if byLeg := GroupFromLegName(ex); byLeg != "" {
			return byLeg
		}
	}
	if byTarget := GroupFromTarget(ex.Target); byTarget != "" {
		return byTarget
	}
	if category == "upper legs" {
		if byName := GroupFromName(ex, []string{"quads", "hamstrings", "glutes"}); byName != "" {
			return byName
		}
	} else if category == "upper arms" {
		if byName := GroupFromName(ex, []string{"biceps", "triceps"}); byName != "" {
			return byName
		}
	}
	if fallback, ok := defs.CategoryFallback[category]; ok && fallback != nil && *fallback != "" {
		return *fallback
	}
	if byName := GroupFromName(ex, nil); byName != "" {
		return byName
	}
	return "core"
}

func SecondaryMuscleGroups(ex ExerciseData, primary string) []string {
	set := map[string]bool{}
	for _, muscle := range ex.SecondaryMuscles {
		group := GroupFromTarget(muscle)
		if group != "" && group != primary {
			set[group] = true
		}
	}
	if targetGroup := GroupFromTarget(ex.Target); targetGroup != "" && targetGroup != primary {
		set[targetGroup] = true
	}
	out := make([]string, 0, len(set))
	for g := range set {
		out = append(out, g)
	}
	sort.Strings(out)
	return out
}

func CapitalizeWords(value string) string {
	rs := []rune(value)
	upper := true
	for i, r := range rs {
		if upper && r >= 'a' && r <= 'z' {
			rs[i] = r - 32
		}
		upper = r == ' ' || r == '-' || r == '\t' || r == '\n'
	}
	return string(rs)
}

var datasetCatalog []ExerciseData
var datasetOnce sync.Once

func LoadDatasetCatalog() ([]ExerciseData, error) {
	var err error
	datasetOnce.Do(func() {
		raw := assets.Bytes("assets/data/exercises.json")
		if err = json.Unmarshal(raw, &datasetCatalog); err != nil {
			err = fmt.Errorf("decode embedded exercises: %w", err)
		}
	})
	return datasetCatalog, err
}
