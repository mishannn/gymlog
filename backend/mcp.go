package main

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"

	"gorm.io/gorm"
)

type mcpToolSpec struct {
	Name        string
	Title       string
	Description string
	Schema      map[string]any
}

func prop(typ, desc string) map[string]any {
	m := map[string]any{"type": typ}
	if desc != "" {
		m["description"] = desc
	}
	return m
}

func schemaObject(props map[string]any, required ...string) map[string]any {
	if props == nil {
		props = map[string]any{}
	}
	s := map[string]any{"type": "object", "properties": props}
	if len(required) > 0 {
		s["required"] = required
	}
	return s
}

func setInputSchema() map[string]any {
	return schemaObject(map[string]any{
		"weight": prop("number", "Weight in kg"),
		"reps":   prop("integer", "Number of reps"),
	}, "weight", "reps")
}

var mcpToolsSpecs = []mcpToolSpec{
	{
		Name: "get_exercise_facets", Title: "Exercise vocabulary",
		Description: "Return all muscle groups, equipment, categories and targets with exercise counts. Call this first if you do not know the ids for search_exercises.",
		Schema:      schemaObject(nil),
	},
	{
		Name: "list_muscle_groups", Title: "Muscle groups",
		Description: "List the 11 canonical muscle groups. include_counts=true adds the exercise count.",
		Schema: schemaObject(map[string]any{
			"include_counts": prop("boolean", ""),
		}),
	},
	{
		Name: "list_equipment", Title: "Equipment",
		Description: "List equipment with Russian labels. kind filters free_weight, machine, bodyweight, cardio, other.",
		Schema: schemaObject(map[string]any{
			"kind": map[string]any{"type": "string", "enum": []string{"free_weight", "machine", "bodyweight", "cardio", "other"}},
		}),
	},
	{
		Name: "list_exercise_categories", Title: "Exercise categories",
		Description: "List the 10 dataset categories with Russian labels.",
		Schema:      schemaObject(nil),
	},
	{
		Name: "search_exercises", Title: "Search exercises",
		Description: "Find exercises by name and/or filters. Filters accept an id or a Russian label. Call get_exercise_facets first if you do not know a group or equipment id.",
		Schema: schemaObject(map[string]any{
			"query":             prop("string", ""),
			"muscle_group":      prop("string", ""),
			"equipment":         prop("string", ""),
			"category":          prop("string", ""),
			"target":            prop("string", ""),
			"include_secondary": prop("boolean", ""),
			"limit":             map[string]any{"type": "integer", "minimum": 1, "maximum": 50},
		}),
	},
	{
		Name: "get_exercise", Title: "Exercise card",
		Description: "Full card: instructions, media, all groups, history, PR and e1RM. Use after search_exercises.",
		Schema: schemaObject(map[string]any{
			"exercise_id": prop("string", ""),
			"name":        prop("string", ""),
		}),
	},
	{
		Name: "get_context", Title: "User context",
		Description: "Profile, local date, weekly totals and the latest workout. Call at the start of a conversation.",
		Schema:      schemaObject(nil),
	},
	{
		Name: "get_workout", Title: "Workout",
		Description: "Workout with exercises and sets by id or date (YYYY-MM-DD).",
		Schema: schemaObject(map[string]any{
			"id":   prop("string", ""),
			"date": prop("string", "YYYY-MM-DD"),
		}),
	},
	{
		Name: "list_workouts", Title: "Workout history",
		Description: "Workout summaries for a period. Returns exercises as ExerciseRef without duplicates.",
		Schema: schemaObject(map[string]any{
			"from":  prop("string", "YYYY-MM-DD"),
			"to":    prop("string", "YYYY-MM-DD"),
			"limit": map[string]any{"type": "integer", "minimum": 1, "maximum": 100},
		}),
	},
	{
		Name: "get_exercise_history", Title: "Exercise history",
		Description: "History of a single exercise: PR, e1RM, sessions. Use get_exercise for instructions and GIFs.",
		Schema: schemaObject(map[string]any{
			"exercise": prop("string", ""),
			"limit":    map[string]any{"type": "integer", "minimum": 1, "maximum": 50},
		}, "exercise"),
	},
	{
		Name: "get_week_summary", Title: "Week summary",
		Description: "Volume, sets and workouts broken down by muscle group and equipment.",
		Schema: schemaObject(map[string]any{
			"from": prop("string", "YYYY-MM-DD"),
			"to":   prop("string", "YYYY-MM-DD"),
		}),
	},
	{
		Name: "log_workout", Title: "Log workout",
		Description: "Create a workout with exercises and sets. request_id is required and makes retries safe.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
			"exercises": map[string]any{
				"type": "array", "minItems": 1,
				"items": map[string]any{
					"type": "object",
					"properties": map[string]any{
						"exercise": prop("string", "Exercise id or name"),
						"sets":     map[string]any{"type": "array", "minItems": 1, "items": setInputSchema()},
					},
					"required": []string{"exercise", "sets"},
				},
			},
			"date": prop("string", "YYYY-MM-DD; defaults to today in the timezone"),
			"note": prop("string", ""),
		}, "request_id", "exercises"),
	},
	{
		Name: "append_sets", Title: "Append sets",
		Description: "Append sets to an existing workout. request_id is required.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
			"workout_id": prop("string", ""),
			"exercise":   prop("string", ""),
			"sets":       map[string]any{"type": "array", "minItems": 1, "items": setInputSchema()},
		}, "request_id", "workout_id", "exercise", "sets"),
	},
	{
		Name: "update_set", Title: "Update set",
		Description: "Update a set's weight and/or reps. request_id is required.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
			"set_id":     prop("string", ""),
			"weight":     map[string]any{"type": "number", "minimum": 0, "maximum": 500},
			"reps":       map[string]any{"type": "integer", "minimum": 1, "maximum": 100},
		}, "request_id", "set_id"),
	},
	{
		Name: "delete_set", Title: "Delete set",
		Description: "Soft-delete a set. request_id is required.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
			"set_id":     prop("string", ""),
		}, "request_id", "set_id"),
	},
	{
		Name: "delete_workout", Title: "Delete workout",
		Description: "Two-step deletion: without confirm_token returns a preview and a one-time token valid for 5 minutes; with the token it deletes.",
		Schema: schemaObject(map[string]any{
			"request_id":    prop("string", ""),
			"workout_id":    prop("string", ""),
			"confirm_token": prop("string", ""),
		}, "request_id", "workout_id"),
	},
	{
		Name: "create_custom_exercise", Title: "Create custom exercise",
		Description: "Create a personal exercise. muscle_group, equipment, category and target accept an id or a Russian label.",
		Schema: schemaObject(map[string]any{
			"request_id":   prop("string", ""),
			"name":         prop("string", ""),
			"muscle_group": prop("string", ""),
			"equipment":    prop("string", ""),
			"name_ru":      prop("string", ""),
			"category":     prop("string", ""),
			"target":       prop("string", ""),
			"instructions": map[string]any{"type": "array", "items": map[string]any{"type": "string"}},
		}, "request_id", "name", "muscle_group", "equipment"),
	},
	{
		Name: "set_profile", Title: "Profile settings",
		Description: "Update experience, mode, workout count, focus groups or timezone.",
		Schema: schemaObject(map[string]any{
			"request_id":    prop("string", ""),
			"experience":    map[string]any{"type": "string", "enum": []string{"beginner", "intermediate", "advanced"}},
			"mode":          map[string]any{"type": "string", "enum": []string{"growth", "maintain"}},
			"days_per_week": map[string]any{"type": "integer", "minimum": 2, "maximum": 6},
			"focus_groups":  map[string]any{"type": "array", "maxItems": 3, "items": map[string]any{"type": "string"}},
			"timezone":      prop("string", ""),
		}, "request_id"),
	},
	{
		Name: "undo_last_change", Title: "Undo last change",
		Description: "Roll back the last write made through MCP. request_id is required.",
		Schema: schemaObject(map[string]any{
			"request_id": prop("string", ""),
		}, "request_id"),
	},
}

func mcpResult(payload map[string]any, isError bool) map[string]any {
	text := marshalJSON(payload)
	return map[string]any{
		"content":           []map[string]any{{"type": "text", "text": text}},
		"structuredContent": payload,
		"isError":           isError,
	}
}

func mcpSafeResult(payload map[string]any, err error) map[string]any {
	if err != nil {
		return mcpResult(errorResult(err), true)
	}
	return mcpResult(payload, false)
}

func hasScope(identity *OAuthIdentity, scope string) bool {
	for _, s := range identity.Scopes {
		if s == scope {
			return true
		}
	}
	return false
}

func mcpEnsureScope(identity *OAuthIdentity, scope string) error {
	if !hasScope(identity, scope) {
		return toolErr("FORBIDDEN", "Missing required scope "+scope)
	}
	return nil
}

func mcpWrite(userID, clientID string, identity *OAuthIdentity, tool string, requestIDVal any, fn func(tx *gorm.DB) (map[string]any, error)) (map[string]any, error) {
	requestID, err := requireRequestID(requestIDVal)
	if err != nil {
		return nil, err
	}
	if err := mcpEnsureScope(identity, scopeWrite); err != nil {
		return nil, err
	}
	return withIdempotency(DB, userID, requestID, tool, fn)
}

func boolArg(args map[string]any, key string) bool {
	v, ok := args[key]
	if !ok || v == nil {
		return false
	}
	switch x := v.(type) {
	case bool:
		return x
	case string:
		return x == "true" || x == "1"
	}
	return false
}

func strArg(args map[string]any, key string) string {
	v, ok := args[key]
	if !ok || v == nil {
		return ""
	}
	if s, ok := v.(string); ok {
		return s
	}
	return asString(v)
}

func argValue(args map[string]any, keys ...string) any {
	for _, key := range keys {
		if v, ok := args[key]; ok && v != nil {
			return v
		}
	}
	return nil
}

func mapStringAnyFromSlice(raw any) []map[string]any {
	list, ok := raw.([]any)
	if !ok {
		return nil
	}
	out := make([]map[string]any, 0, len(list))
	for _, item := range list {
		if m, ok := item.(map[string]any); ok {
			out = append(out, m)
		}
	}
	return out
}

func dispatchMCPTool(db *gorm.DB, identity *OAuthIdentity, name string, args map[string]any) (map[string]any, error) {
	userID := identity.UserID
	clientPtr := identity.ClientID
	if clientPtr == "" {
		clientPtr = ""
	}
	clientIDPtr := &clientPtr
	switch name {
	case "get_exercise_facets":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		facets, err := getExerciseFacets(db, userID)
		if err != nil {
			return nil, err
		}
		out := map[string]any{"ok": true}
		for k, v := range facets {
			out[k] = v
		}
		return out, nil
	case "list_muscle_groups":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		items, err := listMuscleGroups(db, userID, boolArg(args, "include_counts"))
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "items": items}, nil
	case "list_equipment":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		kind := strArg(args, "kind")
		if kind != "" {
			allowed := map[string]bool{"free_weight": true, "machine": true, "bodyweight": true, "cardio": true, "other": true}
			if !allowed[kind] {
				return nil, toolErr("INVALID_INPUT", "kind: free_weight | machine | bodyweight | cardio | other")
			}
		}
		items, err := listEquipmentValues(db, kind)
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "items": items}, nil
	case "list_exercise_categories":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		items, err := listExerciseCategories(db)
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "items": items}, nil
	case "search_exercises":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		input := map[string]any{
			"query": args["query"], "muscle_group": args["muscle_group"],
			"equipment": args["equipment"], "category": args["category"],
			"target": args["target"], "include_secondary": args["include_secondary"],
			"limit": args["limit"],
		}
		return searchExercises(db, userID, input)
	case "get_exercise":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		value := strArg(args, "exercise_id")
		if value == "" {
			value = strArg(args, "name")
		}
		if value == "" {
			return nil, toolErr("INVALID_INPUT", "Provide exercise_id or name.")
		}
		card, err := getExerciseCard(db, userID, value)
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "exercise": card}, nil
	case "get_context":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		return getContext(db, userID)
	case "get_workout":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		id := strArg(args, "id")
		date := strArg(args, "date")
		if id == "" && date == "" {
			return nil, toolErr("INVALID_INPUT", "Provide id or date.")
		}
		workout, err := getWorkout(db, userID, map[string]any{"id": id, "date": date})
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "workout": workout}, nil
	case "list_workouts":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		fromVal := strArg(args, "from")
		if fromVal == "" {
			fromVal = strArg(args, "from_date")
		}
		return listWorkouts(db, userID, map[string]any{
			"from": fromVal, "to": strArg(args, "to"), "limit": args["limit"],
		})
	case "get_exercise_history":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		limit := 10
		if v, ok := asInt(args["limit"]); ok && v > 0 {
			limit = v
		}
		return getExerciseHistory(db, userID, strArg(args, "exercise"), limit)
	case "get_week_summary":
		if err := mcpEnsureScope(identity, scopeRead); err != nil {
			return nil, err
		}
		fromVal := strArg(args, "from")
		if fromVal == "" {
			fromVal = strArg(args, "from_date")
		}
		toVal := strArg(args, "to")
		if toVal == "" {
			toVal = strArg(args, "to_date")
		}
		return getWeekSummary(db, userID, map[string]any{"from": fromVal, "to": toVal})
	case "log_workout":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		rawExercises, ok := args["exercises"].([]any)
		if !ok || len(rawExercises) == 0 {
			return nil, toolErr("INVALID_INPUT", "Add at least one exercise.")
		}
		exercises := make([]any, 0, len(rawExercises))
		for _, raw := range rawExercises {
			m, ok := raw.(map[string]any)
			if !ok {
				return nil, toolErr("INVALID_INPUT", "Invalid exercise input.")
			}
			rawSets, okSets := m["sets"].([]any)
			if !okSets || len(rawSets) == 0 {
				return nil, toolErr("INVALID_INPUT", "Each exercise needs at least one set.")
			}
			exercises = append(exercises, m)
		}
		date := args["date"]
		note := args["note"]
		return mcpWrite(userID, clientPtr, identity, "log_workout", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			response, err := logWorkout(tx, userID, map[string]any{
				"date": date, "note": note, "exercises": exercises,
			})
			if err != nil {
				return nil, err
			}
			wid := asString(asMap(asMap(response["workout"])["workout"])["id"])
			if err := recordAudit(tx, userID, clientIDPtr, "log_workout", map[string]any{
				"request_id": args["request_id"], "date": date, "note": note, "exercises": exercises,
			}, "workout "+wid, nil, map[string]any{"kind": "workout", "workout": response["workout"]}); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "append_sets":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		workoutID := strArg(args, "workout_id")
		exercise := strArg(args, "exercise")
		rawSets, ok := args["sets"].([]any)
		if !ok || len(rawSets) == 0 {
			return nil, toolErr("INVALID_INPUT", "At least one set is required.")
		}
		return mcpWrite(userID, clientPtr, identity, "append_sets", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			before, err := workoutSnapshot(tx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			response, err := appendSets(tx, userID, map[string]any{
				"workout_id": workoutID, "exercise": exercise, "sets": rawSets,
			})
			if err != nil {
				return nil, err
			}
			var beforeSnap map[string]any
			if before != nil {
				beforeSnap = map[string]any{"kind": "workout", "workout": before}
			}
			if err := recordAudit(tx, userID, clientIDPtr, "append_sets", map[string]any{
				"request_id": args["request_id"], "workout_id": workoutID, "exercise": exercise, "sets": rawSets,
			}, "workout "+workoutID, beforeSnap, map[string]any{"kind": "workout", "workout": response["workout"]}); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "update_set":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		setID := strArg(args, "set_id")
		weight := args["weight"]
		reps := args["reps"]
		return mcpWrite(userID, clientPtr, identity, "update_set", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			before, err := setSnapshot(tx, userID, setID)
			if err != nil {
				return nil, err
			}
			patch := map[string]any{"set_id": setID}
			if v, ok := args["weight"]; ok {
				patch["weight"] = v
			}
			if v, ok := args["reps"]; ok {
				patch["reps"] = v
			}
			response, err := updateSet(tx, userID, patch)
			if err != nil {
				return nil, err
			}
			after, err := setSnapshot(tx, userID, setID)
			if err != nil {
				return nil, err
			}
			if err := recordAudit(tx, userID, clientIDPtr, "update_set", map[string]any{
				"request_id": args["request_id"], "set_id": setID, "weight": weight, "reps": reps,
			}, "set "+setID, before, after); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "delete_set":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		setID := strArg(args, "set_id")
		return mcpWrite(userID, clientPtr, identity, "delete_set", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			before, err := setSnapshot(tx, userID, setID)
			if err != nil {
				return nil, err
			}
			response, err := deleteSet(tx, userID, setID)
			if err != nil {
				return nil, err
			}
			after, err := setSnapshot(tx, userID, setID)
			if err != nil {
				return nil, err
			}
			if err := recordAudit(tx, userID, clientIDPtr, "delete_set", map[string]any{
				"request_id": args["request_id"], "set_id": setID,
			}, "set "+setID, before, after); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "delete_workout":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		workoutID := strArg(args, "workout_id")
		confirmToken := strArg(args, "confirm_token")
		return mcpWrite(userID, clientPtr, identity, "delete_workout", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			if confirmToken == "" {
				preview, err := workoutSnapshot(tx, userID, workoutID)
				if err != nil {
					return nil, err
				}
				if preview == nil {
					return nil, toolErr("WORKOUT_NOT_FOUND", "Workout not found.")
				}
				confirm, err := createDeleteWorkoutConfirm(tx, userID, workoutID)
				if err != nil {
					return nil, err
				}
				return map[string]any{
					"ok": true, "requires_confirmation": true, "preview": preview,
					"confirm_token": confirm["token"], "expires_at": confirm["expiresAt"],
					"hint": "Show the preview to the user. To proceed, call delete_workout with confirm_token.",
				}, nil
			}
			payload, err := consumeConfirmToken(tx, userID, confirmToken, "delete_workout")
			if err != nil {
				return nil, err
			}
			if asString(payload["workoutId"]) != workoutID {
				return nil, toolErr("CONFIRM_INVALID", "The token was issued for a different workout.")
			}
			before, err := workoutSnapshot(tx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			response, err := softDeleteWorkout(tx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			after, err := workoutSnapshot(tx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			var beforeSnap, afterSnap map[string]any
			if before != nil {
				beforeSnap = map[string]any{"kind": "workout", "workout": before}
			}
			if after != nil {
				afterSnap = map[string]any{"kind": "workout", "workout": after}
			}
			if err := recordAudit(tx, userID, clientIDPtr, "delete_workout", map[string]any{
				"request_id": args["request_id"], "workout_id": workoutID, "confirm_token": confirmToken,
			}, "workout "+workoutID, beforeSnap, afterSnap); err != nil {
				return nil, err
			}
			deletedWorkoutID := asString(asMap(asMap(response["workout"])["workout"])["id"])
			return map[string]any{
				"ok": true, "requires_confirmation": false,
				"deleted_workout_id": deletedWorkoutID, "deleted_at": response["deleted_at"],
				"workout": response["workout"],
			}, nil
		})
	case "create_custom_exercise":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		name := strArg(args, "name")
		muscleGroup := strArg(args, "muscle_group")
		equipment := strArg(args, "equipment")
		nameRu := strArg(args, "name_ru")
		category := strArg(args, "category")
		target := strArg(args, "target")
		instructions := args["instructions"]
		return mcpWrite(userID, clientPtr, identity, "create_custom_exercise", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			created, err := createCustomExercise(tx, userID, map[string]any{
				"name": name, "nameRu": nameRu, "muscleGroup": muscleGroup,
				"equipment": equipment, "category": category, "target": target,
				"instructions": instructions,
			})
			if err != nil {
				return nil, err
			}
			createdID := asString(created["id"])
			if err := recordAudit(tx, userID, clientIDPtr, "create_custom_exercise", map[string]any{
				"request_id": args["request_id"], "name": name, "name_ru": nameRu,
				"muscle_group": muscleGroup, "equipment": equipment, "category": category,
				"target": target, "instructions": instructions,
			}, "exercise "+createdID, nil, map[string]any{"kind": "exercise", "exerciseId": createdID}); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "exercise": created["ref"]}, nil
		})
	case "set_profile":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		experience := args["experience"]
		mode := args["mode"]
		days := args["days_per_week"]
		focus := args["focus_groups"]
		timezone := args["timezone"]
		return mcpWrite(userID, clientPtr, identity, "set_profile", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			before, err := profileSnapshot(tx, userID)
			if err != nil {
				return nil, err
			}
			profile, err := updateProfile(tx, userID, map[string]any{
				"experience": experience, "mode": mode, "days_per_week": days,
				"focus_groups": focus, "timezone": timezone,
			})
			if err != nil {
				return nil, err
			}
			if err := recordAudit(tx, userID, clientIDPtr, "set_profile", map[string]any{
				"request_id": args["request_id"], "experience": experience, "mode": mode,
				"days_per_week": days, "focus_groups": focus, "timezone": timezone,
			}, "profile", before, map[string]any{"kind": "profile", "profile": profile}); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "profile": profile}, nil
		})
	case "undo_last_change":
		if err := mcpEnsureScope(identity, scopeWrite); err != nil {
			return nil, err
		}
		return mcpWrite(userID, clientPtr, identity, "undo_last_change", args["request_id"], func(tx *gorm.DB) (map[string]any, error) {
			return undoLastChange(tx, userID)
		})
	default:
		return nil, toolErr("INVALID_INPUT", "Unknown tool: "+name)
	}
}

func mcpAuthenticate(r *http.Request) (*OAuthIdentity, *ApiAuthError) {
	settings := getSettings()
	header := r.Header.Get("Authorization")
	challengeBase := `Bearer resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
	if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
		return nil, &ApiAuthError{Status: 401, Message: "Authentication required.", Challenge: challengeBase}
	}
	token := strings.TrimSpace(header[7:])
	if token == "" {
		return nil, &ApiAuthError{Status: 401, Message: "Empty access token.", Challenge: challengeBase}
	}
	identity, err := verifyAccessToken(DB, token, settings.MCPResource(), nil, settings)
	if err != nil {
		if ae, ok := err.(*ApiAuthError); ok {
			if ae.Status == 401 {
				ae.Challenge = `Bearer error="invalid_token", resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
			}
			return nil, ae
		}
		return nil, &ApiAuthError{Status: 401, Message: "Invalid access token.", Challenge: challengeBase}
	}
	return identity, nil
}

func mcpWriteError(w http.ResponseWriter, err *ApiAuthError) {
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
	writeJSON(w, status, map[string]any{
		"error": errorCode, "error_description": err.Message,
	})
}

func mcpHandleMessage(identity *OAuthIdentity, raw any) (map[string]any, bool) {
	msg, ok := raw.(map[string]any)
	if !ok {
		return map[string]any{
			"jsonrpc": "2.0", "id": nil,
			"error": map[string]any{"code": -32600, "message": "Invalid Request"},
		}, true
	}
	method := asString(msg["method"])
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
			"instructions": "Gymlog workout diary. Start with get_exercise_facets or get_context, " +
				"then search and write. All write tools require request_id.",
		}
	case "ping":
		result = map[string]any{}
	case "tools/list":
		tools := make([]map[string]any, 0, len(mcpToolsSpecs))
		for _, spec := range mcpToolsSpecs {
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
			name = asString(params["name"])
			if a, ok := params["arguments"].(map[string]any); ok && a != nil {
				args = a
			}
		}
		if name == "" {
			rpcErr = map[string]any{"code": -32602, "message": "Unknown tool"}
		} else {
			payload, err := dispatchMCPTool(DB, identity, name, args)
			if err != nil {
				var te *ToolError
				if errors.As(err, &te) {
					result = mcpResult(te.ToJSON(), true)
				} else {
					result = mcpResult(errorResult(err), true)
				}
			} else {
				result = mcpResult(payload, false)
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

func requiredScopeForBody(body any) string {
	return requiredScopeForMCPRequest(body)
}

func handleMCP(w http.ResponseWriter, r *http.Request) error {
	if r.Method != http.MethodPost {
		w.Header().Set("Allow", "POST")
		jsonError(w, 405, "METHOD_NOT_ALLOWED", "Method not allowed.")
		return nil
	}
	identity, authErr := mcpAuthenticate(r)
	if authErr != nil {
		mcpWriteError(w, authErr)
		return nil
	}
	settings := getSettings()
	body, err := io.ReadAll(io.LimitReader(r.Body, 8*1024*1024+1))
	if err != nil {
		return err
	}
	if len(body) > 8*1024*1024 {
		jsonError(w, 413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
		return nil
	}
	if len(strings.TrimSpace(string(body))) == 0 {
		writeJSON(w, 400, map[string]any{
			"jsonrpc": "2.0", "id": nil,
			"error": map[string]any{"code": -32700, "message": "Parse error"},
		})
		return nil
	}
	var payload any
	if err := json.Unmarshal(body, &payload); err != nil {
		writeJSON(w, 400, map[string]any{
			"jsonrpc": "2.0", "id": nil,
			"error": map[string]any{"code": -32700, "message": "Parse error"},
		})
		return nil
	}
	required := requiredScopeForBody(payload)
	if required != "" && !hasScope(identity, required) {
		challenge := `Bearer error="insufficient_scope", scope="` + required + `", resource_metadata="` + settings.BaseURL() + `/.well-known/oauth-protected-resource/mcp"`
		w.Header().Set("WWW-Authenticate", challenge)
		writeJSON(w, 403, map[string]any{
			"error":             "insufficient_scope",
			"error_description": "Missing required scope " + required,
		})
		return nil
	}
	if list, ok := payload.([]any); ok {
		if len(list) == 0 {
			writeJSON(w, 400, map[string]any{
				"jsonrpc": "2.0", "id": nil,
				"error": map[string]any{"code": -32600, "message": "Invalid Request"},
			})
			return nil
		}
		responses := make([]any, 0, len(list))
		for _, item := range list {
			resp, send := mcpHandleMessage(identity, item)
			if send && resp != nil {
				responses = append(responses, resp)
			}
		}
		if len(responses) == 0 {
			w.WriteHeader(202)
			return nil
		}
		writeJSON(w, 200, responses)
		return nil
	}
	resp, send := mcpHandleMessage(identity, payload)
	if !send || resp == nil {
		w.WriteHeader(202)
		return nil
	}
	writeJSON(w, 200, resp)
	return nil
}
