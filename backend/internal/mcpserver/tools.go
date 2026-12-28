package mcpserver

import (
	"context"

	"gymlog/internal/apperr"
	"gymlog/internal/audit"
	"gymlog/internal/database"
	"gymlog/internal/idempotency"
	"gymlog/internal/jsonutil"
	"gymlog/internal/oauth"
	"gymlog/internal/services"
)

type ToolSpec struct {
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

var coreToolSpecs = []ToolSpec{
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

var ToolSpecs = append(coreToolSpecs, nutritionToolSpecs...)

func Result(payload map[string]any, isError bool) map[string]any {
	text := jsonutil.Marshal(payload)
	return map[string]any{
		"content":           []map[string]any{{"type": "text", "text": text}},
		"structuredContent": payload,
		"isError":           isError,
	}
}

func SafeResult(payload map[string]any, err error) map[string]any {
	if err != nil {
		return Result(apperr.ErrorResult(err), true)
	}
	return Result(payload, false)
}

func hasScope(identity *oauth.Identity, scope string) bool {
	for _, s := range identity.Scopes {
		if s == scope {
			return true
		}
	}
	return false
}

func ensureScope(identity *oauth.Identity, scope string) error {
	if !hasScope(identity, scope) {
		return apperr.Tool("FORBIDDEN", "Missing required scope "+scope)
	}
	return nil
}

func mcpWrite(ctx context.Context, svcs *services.Set, identity *oauth.Identity, tool string, requestIDVal any, fn func(txSvcs *services.Set, tx *database.Store) (map[string]any, error)) (map[string]any, error) {
	requestID, err := idempotency.RequireRequestID(requestIDVal)
	if err != nil {
		return nil, err
	}
	if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
		return nil, err
	}
	return svcs.Idempotency.WithIdempotency(ctx, identity.UserID, requestID, tool, func(txStore *database.Store) (map[string]any, error) {
		txSvcs := svcs.WithStore(txStore)
		return fn(txSvcs, txStore)
	})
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
	return jsonutil.AsString(v)
}

func DispatchTool(ctx context.Context, svcs *services.Set, identity *oauth.Identity, name string, args map[string]any) (map[string]any, error) {
	userID := identity.UserID
	clientPtr := identity.ClientID
	if handled, payload, err := dispatchNutritionTool(ctx, svcs, identity, name, args); handled {
		return payload, err
	}
	switch name {
	case "get_exercise_facets":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		facets, err := svcs.Exercises.GetExerciseFacets(ctx, userID)
		if err != nil {
			return nil, err
		}
		out := map[string]any{"ok": true}
		for k, v := range facets {
			out[k] = v
		}
		return out, nil
	case "list_muscle_groups":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		items, err := svcs.Exercises.ListMuscleGroups(ctx, userID, boolArg(args, "include_counts"))
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "items": items}, nil
	case "list_equipment":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		kind := strArg(args, "kind")
		if kind != "" {
			allowed := map[string]bool{"free_weight": true, "machine": true, "bodyweight": true, "cardio": true, "other": true}
			if !allowed[kind] {
				return nil, apperr.Tool("INVALID_INPUT", "kind: free_weight | machine | bodyweight | cardio | other")
			}
		}
		items, err := svcs.Exercises.ListEquipmentValues(ctx, kind)
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "items": items}, nil
	case "list_exercise_categories":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		items, err := svcs.Exercises.ListExerciseCategories(ctx)
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "items": items}, nil
	case "search_exercises":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		input := map[string]any{
			"query": args["query"], "muscle_group": args["muscle_group"],
			"equipment": args["equipment"], "category": args["category"],
			"target": args["target"], "include_secondary": args["include_secondary"],
			"limit": args["limit"],
		}
		return svcs.Exercises.SearchExercises(ctx, userID, input)
	case "get_exercise":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		value := strArg(args, "exercise_id")
		if value == "" {
			value = strArg(args, "name")
		}
		if value == "" {
			return nil, apperr.Tool("INVALID_INPUT", "Provide exercise_id or name.")
		}
		card, err := svcs.Exercises.GetExerciseCard(ctx, userID, value)
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "exercise": card}, nil
	case "get_context":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		return svcs.Workouts.GetContext(ctx, userID)
	case "get_workout":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		id := strArg(args, "id")
		date := strArg(args, "date")
		if id == "" && date == "" {
			return nil, apperr.Tool("INVALID_INPUT", "Provide id or date.")
		}
		workout, err := svcs.Workouts.GetWorkout(ctx, userID, map[string]any{"id": id, "date": date})
		if err != nil {
			return nil, err
		}
		return map[string]any{"ok": true, "workout": workout}, nil
	case "list_workouts":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		fromVal := strArg(args, "from")
		if fromVal == "" {
			fromVal = strArg(args, "from_date")
		}
		return svcs.Workouts.ListWorkouts(ctx, userID, map[string]any{
			"from": fromVal, "to": strArg(args, "to"), "limit": args["limit"],
		})
	case "get_exercise_history":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
			return nil, err
		}
		limit := 10
		if v, ok := jsonutil.AsInt(args["limit"]); ok && v > 0 {
			limit = v
		}
		return svcs.Workouts.GetExerciseHistory(ctx, userID, strArg(args, "exercise"), limit)
	case "get_week_summary":
		if err := ensureScope(identity, oauth.ScopeRead); err != nil {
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
		return svcs.Workouts.GetWeekSummary(ctx, userID, map[string]any{"from": fromVal, "to": toVal})
	case "log_workout":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		rawExercises, ok := args["exercises"].([]any)
		if !ok || len(rawExercises) == 0 {
			return nil, apperr.Tool("INVALID_INPUT", "Add at least one exercise.")
		}
		exercisesOut := make([]any, 0, len(rawExercises))
		for _, raw := range rawExercises {
			m, ok := raw.(map[string]any)
			if !ok {
				return nil, apperr.Tool("INVALID_INPUT", "Invalid exercise input.")
			}
			rawSets, okSets := m["sets"].([]any)
			if !okSets || len(rawSets) == 0 {
				return nil, apperr.Tool("INVALID_INPUT", "Each exercise needs at least one set.")
			}
			exercisesOut = append(exercisesOut, m)
		}
		date := args["date"]
		note := args["note"]
		return mcpWrite(ctx, svcs, identity, "log_workout", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			response, err := txSvcs.Workouts.LogWorkout(ctx, userID, map[string]any{
				"date": date, "note": note, "exercises": exercisesOut,
			})
			if err != nil {
				return nil, err
			}
			wid := jsonutil.AsString(jsonutil.AsMap(jsonutil.AsMap(response["workout"])["workout"])["id"])
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "log_workout", map[string]any{
				"request_id": args["request_id"], "date": date, "note": note, "exercises": exercisesOut,
			}, "workout "+wid, nil, map[string]any{"kind": "workout", "workout": response["workout"]}); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "append_sets":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		workoutID := strArg(args, "workout_id")
		exercise := strArg(args, "exercise")
		rawSets, ok := args["sets"].([]any)
		if !ok || len(rawSets) == 0 {
			return nil, apperr.Tool("INVALID_INPUT", "At least one set is required.")
		}
		return mcpWrite(ctx, svcs, identity, "append_sets", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Workouts.WorkoutSnapshot(ctx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			response, err := txSvcs.Workouts.AppendSets(ctx, userID, map[string]any{
				"workout_id": workoutID, "exercise": exercise, "sets": rawSets,
			})
			if err != nil {
				return nil, err
			}
			var beforeSnap map[string]any
			if before != nil {
				beforeSnap = map[string]any{"kind": "workout", "workout": before}
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "append_sets", map[string]any{
				"request_id": args["request_id"], "workout_id": workoutID, "exercise": exercise, "sets": rawSets,
			}, "workout "+workoutID, beforeSnap, map[string]any{"kind": "workout", "workout": response["workout"]}); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "update_set":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		setID := strArg(args, "set_id")
		weight := args["weight"]
		reps := args["reps"]
		return mcpWrite(ctx, svcs, identity, "update_set", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Workouts.SetSnapshot(ctx, userID, setID)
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
			response, err := txSvcs.Workouts.UpdateSet(ctx, userID, patch)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Workouts.SetSnapshot(ctx, userID, setID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "update_set", map[string]any{
				"request_id": args["request_id"], "set_id": setID, "weight": weight, "reps": reps,
			}, "set "+setID, before, after); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "delete_set":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		setID := strArg(args, "set_id")
		return mcpWrite(ctx, svcs, identity, "delete_set", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Workouts.SetSnapshot(ctx, userID, setID)
			if err != nil {
				return nil, err
			}
			response, err := txSvcs.Workouts.DeleteSet(ctx, userID, setID)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Workouts.SetSnapshot(ctx, userID, setID)
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "delete_set", map[string]any{
				"request_id": args["request_id"], "set_id": setID,
			}, "set "+setID, before, after); err != nil {
				return nil, err
			}
			return response, nil
		})
	case "delete_workout":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		workoutID := strArg(args, "workout_id")
		confirmToken := strArg(args, "confirm_token")
		return mcpWrite(ctx, svcs, identity, "delete_workout", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			if confirmToken == "" {
				preview, err := txSvcs.Workouts.WorkoutSnapshot(ctx, userID, workoutID)
				if err != nil {
					return nil, err
				}
				if preview == nil {
					return nil, apperr.Tool("WORKOUT_NOT_FOUND", "Workout not found.")
				}
				confirm, err := txSvcs.Idempotency.CreateDeleteWorkoutConfirm(ctx, userID, workoutID)
				if err != nil {
					return nil, err
				}
				return map[string]any{
					"ok": true, "requires_confirmation": true, "preview": preview,
					"confirm_token": confirm["token"], "expires_at": confirm["expiresAt"],
					"hint": "Show the preview to the user. To proceed, call delete_workout with confirm_token.",
				}, nil
			}
			payload, err := txSvcs.Idempotency.ConsumeConfirmToken(ctx, userID, confirmToken, "delete_workout")
			if err != nil {
				return nil, err
			}
			if jsonutil.AsString(payload["workoutId"]) != workoutID {
				return nil, apperr.Tool("CONFIRM_INVALID", "The token was issued for a different workout.")
			}
			before, err := txSvcs.Workouts.WorkoutSnapshot(ctx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			response, err := txSvcs.Workouts.SoftDeleteWorkout(ctx, userID, workoutID)
			if err != nil {
				return nil, err
			}
			after, err := txSvcs.Workouts.WorkoutSnapshot(ctx, userID, workoutID)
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
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "delete_workout", map[string]any{
				"request_id": args["request_id"], "workout_id": workoutID, "confirm_token": confirmToken,
			}, "workout "+workoutID, beforeSnap, afterSnap); err != nil {
				return nil, err
			}
			deletedWorkoutID := jsonutil.AsString(jsonutil.AsMap(jsonutil.AsMap(response["workout"])["workout"])["id"])
			return map[string]any{
				"ok": true, "requires_confirmation": false,
				"deleted_workout_id": deletedWorkoutID, "deleted_at": response["deleted_at"],
				"workout": response["workout"],
			}, nil
		})
	case "create_custom_exercise":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		name := strArg(args, "name")
		muscleGroup := strArg(args, "muscle_group")
		equipment := strArg(args, "equipment")
		nameRu := strArg(args, "name_ru")
		category := strArg(args, "category")
		target := strArg(args, "target")
		instructions := args["instructions"]
		return mcpWrite(ctx, svcs, identity, "create_custom_exercise", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			created, err := txSvcs.Exercises.CreateCustomExercise(ctx, userID, map[string]any{
				"name": name, "nameRu": nameRu, "muscleGroup": muscleGroup,
				"equipment": equipment, "category": category, "target": target,
				"instructions": instructions,
			})
			if err != nil {
				return nil, err
			}
			createdID := jsonutil.AsString(created["id"])
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "create_custom_exercise", map[string]any{
				"request_id": args["request_id"], "name": name, "name_ru": nameRu,
				"muscle_group": muscleGroup, "equipment": equipment, "category": category,
				"target": target, "instructions": instructions,
			}, "exercise "+createdID, nil, map[string]any{"kind": "exercise", "exerciseId": createdID}); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "exercise": created["ref"]}, nil
		})
	case "set_profile":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		experience := args["experience"]
		mode := args["mode"]
		days := args["days_per_week"]
		focus := args["focus_groups"]
		timezone := args["timezone"]
		return mcpWrite(ctx, svcs, identity, "set_profile", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			before, err := txSvcs.Workouts.ProfileSnapshot(ctx, userID)
			if err != nil {
				return nil, err
			}
			profile, err := txSvcs.Workouts.UpdateProfile(ctx, userID, map[string]any{
				"experience": experience, "mode": mode, "days_per_week": days,
				"focus_groups": focus, "timezone": timezone,
			})
			if err != nil {
				return nil, err
			}
			if err := audit.RecordMCPAudit(ctx, tx, userID, &clientPtr, "set_profile", map[string]any{
				"request_id": args["request_id"], "experience": experience, "mode": mode,
				"days_per_week": days, "focus_groups": focus, "timezone": timezone,
			}, "profile", before, map[string]any{"kind": "profile", "profile": profile}); err != nil {
				return nil, err
			}
			return map[string]any{"ok": true, "profile": profile}, nil
		})
	case "undo_last_change":
		if err := ensureScope(identity, oauth.ScopeWrite); err != nil {
			return nil, err
		}
		return mcpWrite(ctx, svcs, identity, "undo_last_change", args["request_id"], func(txSvcs *services.Set, tx *database.Store) (map[string]any, error) {
			return txSvcs.Audit.UndoLastChange(ctx, userID)
		})
	default:
		return nil, apperr.Tool("INVALID_INPUT", "Unknown tool: "+name)
	}
}
