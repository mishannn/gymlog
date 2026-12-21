package httpapi

import (
	"encoding/json"
	"time"

	"gymlog/internal/database/sqlc"
	"gymlog/internal/domain"
	"gymlog/internal/jsonutil"
)

func asString(v any) string { return jsonutil.AsString(v) }

func asMap(v any) map[string]any { return jsonutil.AsMap(v) }

func boolVal(v *bool) bool { return v != nil && *v }

func isBanned(v *bool) bool { return domain.BoolPtrValue(v) }

func jsonStrings(v *string) []string {
	if v == nil || *v == "" {
		return nil
	}
	var out []string
	if err := json.Unmarshal([]byte(*v), &out); err != nil {
		return nil
	}
	return out
}

func jsonStringsValue(v string) []string {
	if v == "" {
		return nil
	}
	var out []string
	if err := json.Unmarshal([]byte(v), &out); err != nil {
		return nil
	}
	return out
}

func sqlcDeleteUserSessionsExcept(userID, sessionID string) sqlc.DeleteUserSessionsExceptParams {
	return sqlc.DeleteUserSessionsExceptParams{UserId: userID, ID: sessionID}
}

func sqlcRevokeAccessTokenParams(jti string, now time.Time) sqlc.RevokeOAuthAccessTokenParams {
	return sqlc.RevokeOAuthAccessTokenParams{ID: jti, Revoked: &now}
}

func sqlcRevokeRefreshParams(id string, now time.Time) sqlc.RevokeOAuthRefreshTokenParams {
	return sqlc.RevokeOAuthRefreshTokenParams{ID: id, Revoked: &now}
}
