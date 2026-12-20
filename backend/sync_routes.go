package main

import (
	"encoding/json"
	"io"
	"net/http"
	"strconv"

	"unicode/utf8"

	"gorm.io/gorm"
)

func validateSyncShape(payload map[string]any) error {
	workouts, ok := payload["workouts"].([]any)
	if !ok || len(workouts) > 5000 {
		return toolErr("INVALID_INPUT", "workouts must be an array of at most 5000 items.")
	}
	for _, bundleRaw := range workouts {
		bundle, ok := bundleRaw.(map[string]any)
		if !ok {
			return toolErr("INVALID_INPUT", "Invalid workout bundle.")
		}
		exercises, ok := bundle["exercises"].([]any)
		if !ok || len(exercises) > 200 {
			return toolErr("INVALID_INPUT", "exercises must be an array of at most 200 items.")
		}
		for _, itemRaw := range exercises {
			item, ok := itemRaw.(map[string]any)
			if !ok {
				return toolErr("INVALID_INPUT", "sets must be an array of at most 500 items.")
			}
			sets, ok := item["sets"].([]any)
			if !ok || len(sets) > 500 {
				return toolErr("INVALID_INPUT", "sets must be an array of at most 500 items.")
			}
		}
	}
	for _, key := range []string{"deletedWorkoutIds", "deletedSetIds", "deletedExerciseIds"} {
		value, present := payload[key]
		if !present || value == nil {
			continue
		}
		list, ok := value.([]any)
		if !ok || len(list) > 5000 {
			return toolErr("INVALID_INPUT", key+" must be an array of ids.")
		}
		for _, item := range list {
			s, ok := item.(string)
			if !ok || utf8.RuneCountInString(s) < 1 || utf8.RuneCountInString(s) > 200 {
				return toolErr("INVALID_INPUT", key+" must be an array of ids.")
			}
		}
	}
	if value, present := payload["customExercises"]; present && value != nil {
		list, ok := value.([]any)
		if !ok || len(list) > 5000 {
			return toolErr("INVALID_INPUT", "customExercises must be an array of at most 5000 items.")
		}
	}
	return nil
}

func handleSyncGet(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	identity, err := authenticateAPI(r, DB, settings.APIResource(), []string{scopeRead})
	if err != nil {
		return err
	}
	state, err := getFullSyncState(DB, identity.UserID)
	if err != nil {
		return err
	}
	writeJSON(w, 200, state)
	return nil
}

func handleSyncPost(w http.ResponseWriter, r *http.Request) error {
	settings := getSettings()
	if lengthHeader := r.Header.Get("Content-Length"); lengthHeader != "" {
		if n, err := strconv.Atoi(lengthHeader); err == nil && n > settings.MaxSyncPayloadBytes {
			jsonError(w, 413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
			return nil
		}
	}
	identity, err := authenticateAPI(r, DB, settings.APIResource(), []string{scopeWrite})
	if err != nil {
		return err
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, int64(settings.MaxSyncPayloadBytes)+1))
	if err != nil {
		return err
	}
	if len(raw) > settings.MaxSyncPayloadBytes {
		jsonError(w, 413, "PAYLOAD_TOO_LARGE", "Maximum 8 MB.")
		return nil
	}
	var anyPayload any
	if err := json.Unmarshal(raw, &anyPayload); err != nil {
		jsonError(w, 400, "INVALID_INPUT", "Invalid JSON.")
		return nil
	}
	payload, ok := anyPayload.(map[string]any)
	if !ok {
		return toolErr("INVALID_INPUT", "Invalid JSON body.")
	}
	if err := validateSyncShape(payload); err != nil {
		return err
	}
	var state map[string]any
	err = DB.Transaction(func(tx *gorm.DB) error {
		var e error
		state, e = syncAll(tx, identity.UserID, payload)
		return e
	})
	if err != nil {
		return err
	}
	writeJSON(w, 200, state)
	return nil
}
