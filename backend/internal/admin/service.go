package admin

import (
	"context"
	"encoding/json"
	"strings"
	"time"

	sq "github.com/Masterminds/squirrel"
	"github.com/google/uuid"

	"gymlog/internal/accounts"
	"gymlog/internal/audit"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/domain"
	"gymlog/internal/jsonutil"
	"gymlog/internal/oauth"
)

const MaxScan = 1000

type Service struct {
	Store    *database.Store
	Settings *config.Settings
	Accounts *accounts.Service
	OAuth    *oauth.Service
	Audit    *audit.Service
}

func New(store *database.Store, settings *config.Settings) *Service {
	return &Service{
		Store: store, Settings: settings,
		Accounts: accounts.New(store, settings),
		OAuth:    oauth.New(store, settings),
		Audit:    audit.New(store),
	}
}

type userFields struct {
	ID                  string
	Email               string
	Name                string
	Role                *string
	Banned              *bool
	BanReason           *string
	CreatedAt           time.Time
	ApprovalStatus      *string
	ApprovalRequestedAt *int64
	ApprovalReviewedAt  *int64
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

func userView(u userFields) map[string]any {
	approvalStatus := ""
	if u.ApprovalStatus != nil {
		approvalStatus = *u.ApprovalStatus
	}
	state := domain.UserState(u.Role, u.Banned, u.BanReason, approvalStatus)
	var role any
	if u.Role != nil {
		role = *u.Role
	}
	var banReason any
	if u.BanReason != nil {
		banReason = *u.BanReason
	}
	var requestedAt any
	var reviewedAt any
	if u.ApprovalRequestedAt != nil && *u.ApprovalRequestedAt != 0 {
		requestedAt = *u.ApprovalRequestedAt
	}
	if u.ApprovalReviewedAt != nil {
		reviewedAt = *u.ApprovalReviewedAt
	}
	var createdAt any
	if !u.CreatedAt.IsZero() {
		createdAt = u.CreatedAt.UnixMilli()
	}
	view := map[string]any{
		"id":              u.ID,
		"email":           u.Email,
		"name":            u.Name,
		"role":            role,
		"banned":          domain.BoolPtrValue(u.Banned),
		"ban_reason":      banReason,
		"created_at":      createdAt,
		"state":           state,
		"approval_status": nil,
		"requested_at":    requestedAt,
		"reviewed_at":     reviewedAt,
		"initials":        initials(u.Name, u.Email),
	}
	if approvalStatus != "" {
		view["approval_status"] = approvalStatus
	}
	return view
}

func fieldsFromListRow(r sqlc.ListUsersWithApprovalRow) userFields {
	return userFields{r.ID, r.Email, r.Name, r.Role, r.Banned, r.BanReason, r.CreatedAt,
		r.ApprovalStatus, r.ApprovalRequestedAt, r.ApprovalReviewedAt}
}

func fieldsFromSearchRow(r sqlc.SearchUsersWithApprovalRow) userFields {
	return userFields{r.ID, r.Email, r.Name, r.Role, r.Banned, r.BanReason, r.CreatedAt,
		r.ApprovalStatus, r.ApprovalRequestedAt, r.ApprovalReviewedAt}
}

func fieldsFromAdminListRow(r sqlc.AdminListUsersWithApprovalRow) userFields {
	return userFields{r.ID, r.Email, r.Name, r.Role, r.Banned, r.BanReason, r.CreatedAt,
		r.ApprovalStatus, r.ApprovalRequestedAt, r.ApprovalReviewedAt}
}

func fieldsFromAdminSearchRow(r sqlc.AdminSearchUsersWithApprovalRow) userFields {
	return userFields{r.ID, r.Email, r.Name, r.Role, r.Banned, r.BanReason, r.CreatedAt,
		r.ApprovalStatus, r.ApprovalRequestedAt, r.ApprovalReviewedAt}
}

func fieldsFromPendingRow(r sqlc.ListPendingUsersWithApprovalRow) userFields {
	return userFields{r.ID, r.Email, r.Name, r.Role, r.Banned, r.BanReason, r.CreatedAt,
		r.ApprovalStatus, r.ApprovalRequestedAt, r.ApprovalReviewedAt}
}

func fieldsFromGetRow(r sqlc.GetUserWithApprovalRow) userFields {
	return userFields{r.ID, r.Email, r.Name, r.Role, r.Banned, r.BanReason, r.CreatedAt,
		r.ApprovalStatus, r.ApprovalRequestedAt, r.ApprovalReviewedAt}
}

func (s *Service) AdminUserRows(ctx context.Context, q string, limit int) ([]map[string]any, error) {
	q = strings.TrimSpace(q)
	var rows []userFields
	if q == "" {
		if limit <= 0 {
			items, err := s.Store.ListUsersWithApproval(ctx)
			if err != nil {
				return nil, err
			}
			for _, r := range items {
				rows = append(rows, fieldsFromListRow(r))
			}
		} else {
			items, err := s.Store.AdminListUsersWithApproval(ctx, int32(limit))
			if err != nil {
				return nil, err
			}
			for _, r := range items {
				rows = append(rows, fieldsFromAdminListRow(r))
			}
		}
	} else {
		if limit <= 0 {
			limit = MaxScan
		}
		like := "%" + strings.ToLower(q) + "%"
		items, err := s.Store.AdminSearchUsersWithApproval(ctx, sqlc.AdminSearchUsersWithApprovalParams{
			Email: like, Name: like, Limit: int32(limit),
		})
		if err != nil {
			return nil, err
		}
		for _, r := range items {
			rows = append(rows, fieldsFromAdminSearchRow(r))
		}
	}
	out := make([]map[string]any, 0, len(rows))
	for _, r := range rows {
		out = append(out, userView(r))
	}
	return out, nil
}

func (s *Service) ListUsers(ctx context.Context) ([]map[string]any, error) {
	items, err := s.Store.ListUsersWithApproval(ctx)
	if err != nil {
		return nil, err
	}
	out := make([]map[string]any, 0, len(items))
	for _, r := range items {
		out = append(out, userView(fieldsFromListRow(r)))
	}
	return out, nil
}

func (s *Service) PendingUsers(ctx context.Context, limit int) ([]map[string]any, error) {
	reason := domain.PendingApprovalReason
	items, err := s.Store.ListPendingUsersWithApproval(ctx, sqlc.ListPendingUsersWithApprovalParams{
		BanReason: &reason, Limit: int32(limit),
	})
	if err != nil {
		return nil, err
	}
	out := make([]map[string]any, 0, len(items))
	for _, r := range items {
		out = append(out, userView(fieldsFromPendingRow(r)))
	}
	return out, nil
}

func (s *Service) UserByID(ctx context.Context, id string) (map[string]any, error) {
	row, err := s.Store.GetUserWithApproval(ctx, id)
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return userView(fieldsFromGetRow(row)), nil
}

type DashboardCounts struct {
	Users, Pending, Active, Admins, Banned, Workouts, DeletedWorkouts int64
}

func (s *Service) DashboardCounts(ctx context.Context) (DashboardCounts, error) {
	var c DashboardCounts
	var err error
	if c.Users, err = s.Store.CountUsers(ctx); err != nil {
		return c, err
	}
	reason := domain.PendingApprovalReason
	if c.Pending, err = s.Store.CountPendingUsers(ctx, &reason); err != nil {
		return c, err
	}
	if c.Active, err = s.Store.CountActiveUsers(ctx); err != nil {
		return c, err
	}
	if c.Banned, err = s.Store.CountBannedUsers(ctx, &reason); err != nil {
		return c, err
	}
	if c.Admins, err = s.Store.CountActiveAdmins(ctx); err != nil {
		return c, err
	}
	if c.Workouts, err = s.Store.CountWorkouts(ctx); err != nil {
		return c, err
	}
	if c.DeletedWorkouts, err = s.Store.CountDeletedWorkouts(ctx); err != nil {
		return c, err
	}
	return c, nil
}

type WorkoutFilters struct {
	Email  string
	Date   string
	ID     string
	Status string
}

type AdminWorkoutRow struct {
	ID        string
	UserID    string
	Date      string
	StartTime *string
	EndTime   *string
	Note      *string
	Source    string
	CreatedAt int64
	UpdatedAt int64
	DeletedAt *int64
	UserEmail *string
	UserName  *string
}

func (s *Service) AdminWorkouts(ctx context.Context, filters WorkoutFilters) ([]map[string]any, error) {
	q := sq.Select("w.id", "w.user_id", "w.date", "w.start_time", "w.end_time", "w.note", "w.source",
		"w.created_at", "w.updated_at", "w.deleted_at", "u.email AS user_email", "u.name AS user_name").
		From("workouts w").LeftJoin(`"user" u ON w.user_id = u.id`).
		PlaceholderFormat(sq.Dollar)
	if filters.Email != "" {
		q = q.Where("LOWER(u.email) LIKE ?", "%"+strings.ToLower(filters.Email)+"%")
	}
	if filters.Date != "" {
		q = q.Where("w.date = ?", filters.Date)
	}
	if filters.ID != "" {
		q = q.Where("w.id = ?", filters.ID)
	}
	if filters.Status == "deleted" {
		q = q.Where("w.deleted_at IS NOT NULL")
	}
	if filters.Status == "active" {
		q = q.Where("w.deleted_at IS NULL")
	}
	sqlText, args, err := q.OrderBy("w.date DESC", "w.created_at DESC").Limit(MaxScan).ToSql()
	if err != nil {
		return nil, err
	}
	rows, err := s.Store.QueryContext(ctx, sqlText, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var items []AdminWorkoutRow
	for rows.Next() {
		var r AdminWorkoutRow
		if err := rows.Scan(&r.ID, &r.UserID, &r.Date, &r.StartTime, &r.EndTime, &r.Note,
			&r.Source, &r.CreatedAt, &r.UpdatedAt, &r.DeletedAt, &r.UserEmail, &r.UserName); err != nil {
			return nil, err
		}
		items = append(items, r)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	views := make([]map[string]any, 0, len(items))
	for _, row := range items {
		userEmail := "—"
		if row.UserEmail != nil && *row.UserEmail != "" {
			userEmail = *row.UserEmail
		}
		userName := "—"
		if row.UserName != nil && *row.UserName != "" {
			userName = *row.UserName
		}
		var note any
		if row.Note != nil {
			note = *row.Note
		}
		var deletedAt any
		if row.DeletedAt != nil {
			deletedAt = *row.DeletedAt
		}
		rawName, rawEmail := "", ""
		if row.UserName != nil {
			rawName = *row.UserName
		}
		if row.UserEmail != nil {
			rawEmail = *row.UserEmail
		}
		views = append(views, map[string]any{
			"id": row.ID, "date": row.Date, "note": note, "source": row.Source,
			"created_at": row.CreatedAt, "updated_at": row.UpdatedAt, "deleted_at": deletedAt,
			"user_email": userEmail, "user_name": userName, "initials": initials(rawName, rawEmail),
		})
	}
	return views, nil
}

func (s *Service) AdminWorkoutDetail(ctx context.Context, workoutID string) (map[string]any, []map[string]any, []map[string]any, error) {
	row, err := s.Store.GetAdminWorkout(ctx, workoutID)
	if database.IsNotFound(err) {
		return nil, nil, nil, nil
	}
	if err != nil {
		return nil, nil, nil, err
	}
	entries, err := s.Store.ListAdminWorkoutEntries(ctx, workoutID)
	if err != nil {
		return nil, nil, nil, err
	}
	allSets, err := s.Store.ListSetsForAdminByWorkoutID(ctx, workoutID)
	if err != nil {
		return nil, nil, nil, err
	}
	setsByExercise := map[string][]sqlc.Set{}
	for _, set := range allSets {
		setsByExercise[set.ExerciseID] = append(setsByExercise[set.ExerciseID], set)
	}
	exercises := make([]map[string]any, 0, len(entries))
	for _, e := range entries {
		sets := make([]map[string]any, 0, len(setsByExercise[e.ExerciseID]))
		for _, set := range setsByExercise[e.ExerciseID] {
			var deletedAt any
			if set.DeletedAt != nil {
				deletedAt = *set.DeletedAt
			}
			sets = append(sets, map[string]any{
				"id": set.ID, "position": set.Position, "weight": set.WeightKg,
				"reps": set.Reps, "deleted_at": deletedAt,
			})
		}
		exercises = append(exercises, map[string]any{
			"entry_id": e.ID, "exercise_id": e.ExerciseID, "name": e.NameEn,
			"name_ru": e.NameRu, "position": e.Position, "sets": sets,
		})
	}
	auditRows, err := s.Audit.AdminAuditRowsForTarget(ctx, "workout", workoutID, 200)
	if err != nil {
		return nil, nil, nil, err
	}
	userEmail := "—"
	if row.UserEmail != nil && *row.UserEmail != "" {
		userEmail = *row.UserEmail
	}
	userName := "—"
	if row.UserName != nil && *row.UserName != "" {
		userName = *row.UserName
	}
	var note any
	if row.Note != nil {
		note = *row.Note
	}
	var deletedAt any
	if row.DeletedAt != nil {
		deletedAt = *row.DeletedAt
	}
	workout := map[string]any{
		"id": row.ID, "date": row.Date, "note": note, "source": row.Source,
		"created_at": row.CreatedAt, "updated_at": row.UpdatedAt, "deleted_at": deletedAt,
		"user_email": userEmail, "user_name": userName,
	}
	return workout, exercises, auditRows, nil
}

type OAuthClientInput struct {
	ClientID     string
	Name         string
	RedirectURIs []string
	Scopes       []string
}

func (s *Service) UpsertOAuthClient(ctx context.Context, actorID string, input OAuthClientInput, ip *string) (map[string]any, error) {
	if err := s.OAuth.EnsureResources(ctx); err != nil {
		return nil, err
	}
	scopes := input.Scopes
	if len(scopes) == 0 {
		scopes = append([]string{}, oauth.OAuthScopes...)
	}
	now := time.Now().UTC()
	client, err := s.OAuth.GetClient(ctx, input.ClientID)
	if err != nil {
		return nil, err
	}
	scopesJSON := marshalJSON(scopes)
	redirectJSON := marshalJSON(input.RedirectURIs)
	name := input.Name
	if client == nil {
		disabled, skip, pkce := false, false, true
		authMethod, appType := "none", "web"
		grantJSON := marshalJSON([]string{"authorization_code", "refresh_token"})
		responseJSON := marshalJSON([]string{"code"})
		if err := s.Store.InsertOAuthClient(ctx, sqlc.InsertOAuthClientParams{
			ID: uuid.NewString(), ClientId: input.ClientID,
			Name: &name, RedirectUris: redirectJSON, Scopes: &scopesJSON,
			TokenEndpointAuthMethod: &authMethod, ApplicationType: &appType,
			GrantTypes: &grantJSON, ResponseTypes: &responseJSON, RequirePKCE: &pkce,
			Disabled: &disabled, SkipConsent: &skip, CreatedAt: &now, UpdatedAt: &now,
		}); err != nil {
			return nil, err
		}
	} else {
		if err := s.Store.UpdateOAuthClient(ctx, sqlc.UpdateOAuthClientParams{
			ClientId: input.ClientID, Name: &name, RedirectUris: redirectJSON,
			Scopes: &scopesJSON, UpdatedAt: &now,
		}); err != nil {
			return nil, err
		}
	}
	for _, item := range []struct{ identifier, resourceName string }{
		{s.Settings.MCPResource(), "Gymlog MCP"},
		{s.Settings.APIResource(), "Gymlog sync API"},
	} {
		if _, err := s.Store.GetOAuthResourceByIdentifier(ctx, item.identifier); database.IsNotFound(err) {
			ttlA, ttlR, policy, disabled := 3600, 30*24*3600, 1, false
			allowed := marshalJSON(oauth.MCPScopes)
			if err := s.Store.InsertOAuthResource(ctx, sqlc.InsertOAuthResourceParams{
				ID: uuid.NewString(), Identifier: item.identifier, Name: item.resourceName,
				AccessTokenTtl: &ttlA, RefreshTokenTtl: &ttlR, AllowedScopes: &allowed,
				Disabled: &disabled, PolicyVersion: &policy, CreatedAt: &now, UpdatedAt: &now,
			}); err != nil {
				return nil, err
			}
		} else if err != nil {
			return nil, err
		}
		if _, err := s.Store.GetOAuthClientResource(ctx, sqlc.GetOAuthClientResourceParams{
			ClientId: input.ClientID, ResourceId: item.identifier,
		}); database.IsNotFound(err) {
			if err := s.Store.InsertOAuthClientResource(ctx, sqlc.InsertOAuthClientResourceParams{
				ID: uuid.NewString(), ClientId: input.ClientID, ResourceId: item.identifier, CreatedAt: &now,
			}); err != nil {
				return nil, err
			}
		} else if err != nil {
			return nil, err
		}
	}
	actor := actorID
	if err := audit.RecordAdminAudit(ctx, s.Store, &actor, "oauth-client.upsert", "oauth-client", &input.ClientID,
		map[string]any{"redirectUris": input.RedirectURIs, "scopes": scopes}, ip); err != nil {
		return nil, err
	}
	return map[string]any{
		"clientId": input.ClientID, "name": name, "redirectUris": input.RedirectURIs, "scopes": scopes,
	}, nil
}

func (s *Service) OAuthClientViews(ctx context.Context) ([]map[string]any, error) {
	rows, err := s.Store.ListOAuthClients(ctx)
	if err != nil {
		return nil, err
	}
	items := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		var createdAt any
		if row.CreatedAt != nil {
			createdAt = row.CreatedAt.UnixMilli()
		}
		var name any
		if row.Name != nil {
			name = *row.Name
		}
		items = append(items, map[string]any{
			"clientId": row.ClientId, "name": name,
			"redirectUris": parseStringList(&row.RedirectUris),
			"scopes":       parseStringSlice(row.Scopes),
			"disabled":     domain.BoolPtrValue(row.Disabled),
			"createdAt":    createdAt,
		})
	}
	return items, nil
}

func marshalJSON(v any) string { return jsonutil.Marshal(v) }

func parseStringSlice(v *string) []string {
	if v == nil || *v == "" {
		return []string{}
	}
	var out []string
	if err := json.Unmarshal([]byte(*v), &out); err != nil {
		return []string{}
	}
	return out
}

func parseStringList(v *string) []string { return parseStringSlice(v) }
