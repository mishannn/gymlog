package audit

import (
	"context"
	"strings"

	"github.com/google/uuid"

	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/jsonutil"
	"gymlog/internal/timeutil"
)

// RecordAdminAudit appends an admin/account audit row without secrets.
func RecordAdminAudit(ctx context.Context, store *database.Store, actorUserID *string, action, targetType string, targetID *string, detail map[string]any, ipAddress *string) error {
	var detailJSON *string
	if detail != nil {
		d := jsonutil.Marshal(detail)
		detailJSON = &d
	}
	return store.InsertAdminAudit(ctx, sqlc.InsertAdminAuditParams{
		ID: uuid.NewString(), ActorUserID: actorUserID, Action: action,
		TargetType: targetType, TargetID: targetID, DetailJson: detailJSON,
		IpAddress: ipAddress, CreatedAt: timeutil.NowMS(),
	})
}

// RecordMCPAudit stores an MCP tool call with optional before/after snapshots.
func RecordMCPAudit(ctx context.Context, store *database.Store, userID string, clientID *string, tool string, args any, resultSummary string, before, after map[string]any) error {
	if args == nil {
		args = map[string]any{}
	}
	argsJSON := jsonutil.Marshal(args)
	var beforeJSON, afterJSON *string
	if len(before) > 0 {
		s := jsonutil.Marshal(before)
		beforeJSON = &s
	}
	if len(after) > 0 {
		s := jsonutil.Marshal(after)
		afterJSON = &s
	}
	var summary *string
	if strings.TrimSpace(resultSummary) != "" {
		s := resultSummary
		summary = &s
	}
	return store.InsertMcpAudit(ctx, sqlc.InsertMcpAuditParams{
		ID: uuid.NewString(), UserID: userID, ClientID: clientID, Tool: tool,
		ArgsJson: argsJSON, ResultSummary: summary, BeforeJson: beforeJSON,
		AfterJson: afterJSON, CreatedAt: timeutil.NowMS(),
	})
}
