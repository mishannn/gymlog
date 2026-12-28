package accounts

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"

	"gymlog/internal/audit"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/database/sqlc"
	"gymlog/internal/domain"
	"gymlog/internal/security"
	"gymlog/internal/timeutil"
)

var ErrUserExists = errors.New("USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL")

// Service owns users, credential accounts, sessions and approval state.
type Service struct {
	Store    *database.Store
	Settings *config.Settings
}

func New(store *database.Store, settings *config.Settings) *Service {
	return &Service{Store: store, Settings: settings}
}

func NormalizeEmail(email string) string {
	return strings.ToLower(strings.TrimSpace(email))
}

func (s *Service) GetUserByEmail(ctx context.Context, email string) (*sqlc.User, error) {
	user, err := s.Store.GetUserByEmail(ctx, NormalizeEmail(email))
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &user, nil
}

func (s *Service) GetUserByID(ctx context.Context, id string) (*sqlc.User, error) {
	user, err := s.Store.GetUserByID(ctx, id)
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &user, nil
}

func (s *Service) GetLoginRecord(ctx context.Context, email string) (*sqlc.User, *sqlc.Account, string, error) {
	user, err := s.GetUserByEmail(ctx, email)
	if err != nil || user == nil {
		return nil, nil, "", err
	}
	account, err := s.GetAuthAccount(ctx, user.ID)
	if err != nil {
		return nil, nil, "", err
	}
	approval, err := s.ApprovalStatus(ctx, user.ID)
	if err != nil {
		return nil, nil, "", err
	}
	return user, account, approval, nil
}

func (s *Service) GetAuthAccount(ctx context.Context, userID string) (*sqlc.Account, error) {
	acc, err := s.Store.GetAuthAccountByUser(ctx, userID)
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &acc, nil
}

func (s *Service) SetPassword(ctx context.Context, userID, password string) error {
	acc, err := s.GetAuthAccount(ctx, userID)
	if err != nil {
		return err
	}
	now := timeutil.NowUTC()
	hashed := security.HashPassword(password)
	if acc != nil {
		return s.Store.UpdateAuthAccountPassword(ctx, sqlc.UpdateAuthAccountPasswordParams{
			ID: acc.ID, Password: &hashed, UpdatedAt: now,
		})
	}
	return s.Store.InsertAuthAccount(ctx, sqlc.InsertAuthAccountParams{
		ID: uuid.NewString(), AccountId: userID, ProviderId: "credential", UserId: userID,
		Password: &hashed, CreatedAt: now, UpdatedAt: now,
	})
}

func (s *Service) ApprovalStatus(ctx context.Context, userID string) (string, error) {
	ua, err := s.Store.GetApprovalByUserID(ctx, userID)
	if database.IsNotFound(err) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	return ua.Status, nil
}

func (s *Service) UserMaySignIn(ctx context.Context, user *sqlc.User) (bool, error) {
	if domain.BoolPtrValue(user.Banned) {
		return false, nil
	}
	approval, err := s.ApprovalStatus(ctx, user.ID)
	if err != nil {
		return false, err
	}
	return approval == "" || approval == "approved", nil
}

func (s *Service) CreateUser(ctx context.Context, email, password, name, role string, approved bool, reviewerID *string) (*sqlc.User, error) {
	normalized := NormalizeEmail(email)
	existing, err := s.GetUserByEmail(ctx, normalized)
	if err != nil {
		return nil, err
	}
	if existing != nil {
		_ = security.HashPassword(password)
		return nil, ErrUserExists
	}
	now := timeutil.NowUTC()
	userID := uuid.NewString()
	banned := !approved
	roleCopy := role
	user := sqlc.User{
		ID: userID, Name: name, Email: normalized, EmailVerified: false,
		CreatedAt: now, UpdatedAt: now, Role: &roleCopy, Banned: &banned,
	}
	if !approved {
		r := domain.PendingApprovalReason
		user.BanReason = &r
	}
	if err := s.Store.InsertUser(ctx, sqlc.InsertUserParams{
		ID: user.ID, Name: user.Name, Email: user.Email, EmailVerified: user.EmailVerified,
		Image: user.Image, CreatedAt: user.CreatedAt, UpdatedAt: user.UpdatedAt,
		Role: user.Role, Banned: user.Banned, BanReason: user.BanReason, BanExpires: user.BanExpires,
	}); err != nil {
		return nil, err
	}
	hashed := security.HashPassword(password)
	if err := s.Store.InsertAuthAccount(ctx, sqlc.InsertAuthAccountParams{
		ID: uuid.NewString(), AccountId: userID, ProviderId: "credential", UserId: userID,
		Password: &hashed, CreatedAt: now, UpdatedAt: now,
	}); err != nil {
		return nil, err
	}
	nowms := timeutil.NowMS()
	status := "pending"
	var reviewedAt *int64
	var reviewedBy *string
	if approved {
		status = "approved"
		reviewedAt = &nowms
		reviewedBy = reviewerID
	}
	if err := s.Store.InsertApproval(ctx, sqlc.InsertApprovalParams{
		UserID: userID, Status: status, RequestedAt: nowms,
		ReviewedAt: reviewedAt, ReviewedBy: reviewedBy,
	}); err != nil {
		return nil, err
	}
	return &user, nil
}

func (s *Service) ApproveUser(ctx context.Context, userID, reviewerID string) error {
	nowms := timeutil.NowMS()
	_, err := s.Store.GetApprovalByUserID(ctx, userID)
	if database.IsNotFound(err) {
		if err := s.Store.InsertApproval(ctx, sqlc.InsertApprovalParams{
			UserID: userID, Status: "approved", RequestedAt: nowms,
			ReviewedAt: &nowms, ReviewedBy: &reviewerID,
		}); err != nil {
			return err
		}
	} else if err != nil {
		return err
	} else {
		if err := s.Store.UpdateApproval(ctx, sqlc.UpdateApprovalParams{
			UserID: userID, Status: "approved", ReviewedAt: &nowms, ReviewedBy: &reviewerID,
		}); err != nil {
			return err
		}
	}
	user, err := s.GetUserByID(ctx, userID)
	if err != nil {
		return err
	}
	if user != nil {
		return s.Store.UnbanUser(ctx, sqlc.UnbanUserParams{ID: userID, UpdatedAt: timeutil.NowUTC()})
	}
	return nil
}

func (s *Service) RejectUser(ctx context.Context, userID, reviewerID string, note *string) error {
	nowms := timeutil.NowMS()
	_, err := s.Store.GetApprovalByUserID(ctx, userID)
	if database.IsNotFound(err) {
		if err := s.Store.InsertApproval(ctx, sqlc.InsertApprovalParams{
			UserID: userID, Status: "rejected", RequestedAt: nowms,
			ReviewedAt: &nowms, ReviewedBy: &reviewerID, Note: note,
		}); err != nil {
			return err
		}
	} else if err != nil {
		return err
	} else {
		noteVal := ""
		if note != nil {
			noteVal = *note
		}
		if err := s.Store.UpdateApprovalRejected(ctx, sqlc.UpdateApprovalRejectedParams{
			UserID: userID, ReviewedAt: &nowms, ReviewedBy: &reviewerID, Column4: noteVal,
		}); err != nil {
			return err
		}
	}
	user, err := s.GetUserByID(ctx, userID)
	if err != nil {
		return err
	}
	if user != nil {
		reason := domain.RejectedApprovalReason
		if err := s.Store.BanUser(ctx, sqlc.BanUserParams{
			ID: userID, BanReason: &reason, UpdatedAt: timeutil.NowUTC(),
		}); err != nil {
			return err
		}
	}
	return s.RevokeUserAccess(ctx, userID)
}

func (s *Service) CountActiveAdmins(ctx context.Context) (int64, error) {
	return s.Store.CountActiveAdmins(ctx)
}

func (s *Service) RevokeUserOAuthGrants(ctx context.Context, userID string) error {
	uid := userID
	if err := s.Store.DeleteOAuthAccessTokensForUser(ctx, &uid); err != nil {
		return err
	}
	if err := s.Store.DeleteOAuthRefreshTokensForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteOAuthConsentsForUser(ctx, &uid); err != nil {
		return err
	}
	return s.Store.DeleteAuthorizationCodesForUser(ctx, userID)
}

func (s *Service) RevokeUserAccess(ctx context.Context, userID string) error {
	if err := s.Store.DeleteUserSessions(ctx, userID); err != nil {
		return err
	}
	return s.RevokeUserOAuthGrants(ctx, userID)
}

func (s *Service) CreateSession(ctx context.Context, user *sqlc.User, ipAddress, userAgent string) (string, error) {
	rawToken := security.NewToken(32)
	now := timeutil.NowUTC()
	ttl := s.Settings.SessionTTLSeconds
	if ttl <= 0 {
		ttl = 60 * 60 * 24 * 7
	}
	var ipPtr, uaPtr *string
	if ipAddress != "" {
		v := ipAddress
		ipPtr = &v
	}
	if userAgent != "" {
		v := userAgent
		uaPtr = &v
	}
	err := s.Store.InsertSession(ctx, sqlc.InsertSessionParams{
		ID: uuid.NewString(), ExpiresAt: now.Add(time.Duration(ttl) * time.Second),
		Token: security.SHA256Hex(rawToken), CreatedAt: now, UpdatedAt: now,
		IpAddress: ipPtr, UserAgent: uaPtr, UserId: user.ID,
	})
	if err != nil {
		return "", err
	}
	return rawToken, nil
}

func (s *Service) GetSession(ctx context.Context, rawToken string) (*sqlc.Session, error) {
	if rawToken == "" {
		return nil, nil
	}
	sess, err := s.Store.GetSessionByToken(ctx, security.SHA256Hex(rawToken))
	if database.IsNotFound(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if !sess.ExpiresAt.After(timeutil.NowUTC()) {
		_ = s.Store.DeleteSessionByID(ctx, sess.ID)
		return nil, nil
	}
	return &sess, nil
}

func (s *Service) DeleteSession(ctx context.Context, rawToken string) error {
	if rawToken == "" {
		return nil
	}
	return s.Store.DeleteSessionByToken(ctx, security.SHA256Hex(rawToken))
}

func (s *Service) GetSessionUser(ctx context.Context, rawToken string) (*sqlc.Session, *sqlc.User, error) {
	if rawToken == "" {
		return nil, nil, nil
	}
	sess, err := s.Store.GetSessionByToken(ctx, security.SHA256Hex(rawToken))
	if database.IsNotFound(err) {
		return nil, nil, nil
	}
	if err != nil {
		return nil, nil, err
	}
	if !sess.ExpiresAt.After(timeutil.NowUTC()) {
		_ = s.Store.DeleteSessionByID(ctx, sess.ID)
		return nil, nil, nil
	}
	user, err := s.GetUserByID(ctx, sess.UserId)
	if err != nil {
		return nil, nil, err
	}
	if user == nil {
		return nil, nil, nil
	}
	return &sess, user, nil
}

func PublicUser(user *sqlc.User, approval string) map[string]any {
	role := "user"
	if user.Role != nil && *user.Role != "" {
		role = *user.Role
	}
	banned := domain.BoolPtrValue(user.Banned)
	appr := approval
	if appr == "" {
		if !banned {
			appr = "approved"
		} else if user.BanReason != nil && *user.BanReason == domain.RejectedApprovalReason {
			appr = "rejected"
		} else {
			appr = "pending"
		}
	}
	var banReason any
	if user.BanReason != nil {
		banReason = *user.BanReason
	}
	var createdAt any
	if !user.CreatedAt.IsZero() {
		createdAt = user.CreatedAt.UnixMilli()
	}
	return map[string]any{
		"id":             user.ID,
		"email":          user.Email,
		"name":           user.Name,
		"role":           role,
		"banned":         banned,
		"banReason":      banReason,
		"approvalStatus": appr,
		"createdAt":      createdAt,
	}
}

// UpdatePasswordHash stores a new password hash for an existing auth account.
func (s *Service) UpdatePasswordHash(ctx context.Context, accountID, password string) error {
	now := timeutil.NowUTC()
	hashed := security.HashPassword(password)
	return s.Store.UpdateAuthAccountPassword(ctx, sqlc.UpdateAuthAccountPasswordParams{
		ID: accountID, Password: &hashed, UpdatedAt: now,
	})
}

// RotateSessionAfterPasswordChange revokes other sessions and OAuth grants,
// deletes the current session and creates a fresh one.
func (s *Service) RotateSessionAfterPasswordChange(ctx context.Context, accountID, userID, currentSessionID, newPassword string) (string, error) {
	if err := s.UpdatePasswordHash(ctx, accountID, newPassword); err != nil {
		return "", err
	}
	if err := s.Store.DeleteUserSessionsExcept(ctx, sqlc.DeleteUserSessionsExceptParams{
		UserId: userID, ID: currentSessionID,
	}); err != nil {
		return "", err
	}
	uid := userID
	if err := s.Store.DeleteOAuthAccessTokensForUser(ctx, &uid); err != nil {
		return "", err
	}
	if err := s.Store.DeleteOAuthRefreshTokensForUser(ctx, userID); err != nil {
		return "", err
	}
	if err := s.Store.DeleteOAuthConsentsForUser(ctx, &uid); err != nil {
		return "", err
	}
	if err := s.Store.DeleteSessionByID(ctx, currentSessionID); err != nil {
		return "", err
	}
	user, err := s.GetUserByID(ctx, userID)
	if err != nil || user == nil {
		return "", err
	}
	return s.CreateSession(ctx, user, "", "")
}

// DeleteUserData atomically removes all rows owned by userID and records the
// deletion event without personal data.
func (s *Service) DeleteUserData(ctx context.Context, userID, actorUserID, action string, ipAddress *string) error {
	if err := s.Store.DeleteUserWorkoutSets(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteUserWorkoutEntries(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteUserWorkouts(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteUserMealItems(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteUserMeals(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteUserFoodItems(ctx, userID); err != nil {
		return err
	}
	uid := userID
	if err := s.Store.DeleteUserExerciseAliases(ctx, &uid); err != nil {
		return err
	}
	if err := s.Store.DeleteUserExerciseSecondaryGroups(ctx, &uid); err != nil {
		return err
	}
	if err := s.Store.DeleteUserExercises(ctx, &uid); err != nil {
		return err
	}
	if err := s.Store.DeleteUserProfile(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteIdempotencyKeysForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeletePendingActionsForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteMcpAuditForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteApprovalByUserID(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteOAuthAccessTokensForUser(ctx, &uid); err != nil {
		return err
	}
	if err := s.Store.DeleteOAuthRefreshTokensForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteOAuthConsentsForUser(ctx, &uid); err != nil {
		return err
	}
	if err := s.Store.DeleteAuthorizationCodesForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteUserSessions(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.DeleteAuthAccountsForUser(ctx, userID); err != nil {
		return err
	}
	if err := s.Store.ScrubAdminAuditForUser(ctx, sqlc.ScrubAdminAuditForUserParams{
		ActorUserID: &userID, TargetType: "user",
	}); err != nil {
		return err
	}
	actor := actorUserID
	if err := audit.RecordAdminAudit(ctx, s.Store, &actor, action, "user", &userID, nil, ipAddress); err != nil {
		return err
	}
	return s.Store.DeleteUserByID(ctx, userID)
}
