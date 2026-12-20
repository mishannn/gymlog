package main

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
	"golang.org/x/crypto/argon2"
	"golang.org/x/crypto/scrypt"
	"golang.org/x/text/unicode/norm"
	"gorm.io/gorm"
)

func hashPassword(password string) string {
	salt := make([]byte, 16)
	_, _ = rand.Read(salt)
	key := argon2.IDKey([]byte(password), salt, 2, 19456, 1, 32)
	return fmt.Sprintf("$argon2id$v=19$m=19456,t=2,p=1$%s$%s",
		base64.RawStdEncoding.EncodeToString(salt),
		base64.RawStdEncoding.EncodeToString(key))
}

func decodeB64Any(s string) ([]byte, error) {
	if b, err := base64.RawStdEncoding.DecodeString(s); err == nil {
		return b, nil
	}
	return base64.StdEncoding.DecodeString(s)
}

func verifyArgon2(password, stored string) (bool, bool) {
	parts := strings.Split(stored, "$")
	// ["", "argon2id", "v=19", "m=...,t=...,p=...", salt, hash]
	if len(parts) < 6 || parts[1] != "argon2id" {
		return false, false
	}
	var m uint32 = 65536
	var ti uint32 = 3
	var p uint8 = 4
	for _, kv := range strings.Split(parts[3], ",") {
		k, v, ok := strings.Cut(kv, "=")
		if !ok {
			continue
		}
		n, err := strconv.ParseUint(v, 10, 32)
		if err != nil {
			return false, false
		}
		switch k {
		case "m":
			m = uint32(n)
		case "t":
			ti = uint32(n)
		case "p":
			p = uint8(n)
		}
	}
	salt, err := decodeB64Any(parts[4])
	if err != nil {
		return false, false
	}
	expected, err := decodeB64Any(parts[5])
	if err != nil || len(expected) == 0 {
		return false, false
	}
	key := argon2.IDKey([]byte(password), salt, ti, m, p, uint32(len(expected)))
	valid := subtle.ConstantTimeCompare(key, expected) == 1
	needsRehash := valid && (m != 19456 || ti != 2 || p != 1 || len(key) != 32)
	return valid, needsRehash
}

func verifyLegacyScrypt(password, stored string) bool {
	salt, expected, ok := strings.Cut(stored, ":")
	if !ok {
		return false
	}
	key, err := scrypt.Key([]byte(norm.NFKC.String(password)), []byte(salt), 16384, 16, 1, 64)
	if err != nil {
		return false
	}
	return subtle.ConstantTimeCompare([]byte(hex.EncodeToString(key)), []byte(expected)) == 1
}

func verifyPassword(password string, stored *string) (bool, bool) {
	if stored == nil || *stored == "" {
		return false, false
	}
	s := *stored
	if strings.HasPrefix(s, "$argon2") {
		return verifyArgon2(password, s)
	}
	valid := verifyLegacyScrypt(password, s)
	return valid, valid
}

func normalizeEmail(email string) string {
	return strings.ToLower(strings.TrimSpace(email))
}

func getUserByEmail(db *gorm.DB, email string) (*User, error) {
	var user User
	err := db.Where("lower(email) = ?", normalizeEmail(email)).Take(&user).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &user, nil
}

func getUser(db *gorm.DB, id string) (*User, error) {
	var user User
	err := db.Where("id = ?", id).Take(&user).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &user, nil
}

func getLoginRecord(db *gorm.DB, email string) (*User, *AuthAccount, string, error) {
	user, err := getUserByEmail(db, email)
	if err != nil || user == nil {
		return nil, nil, "", err
	}
	var account AuthAccount
	err = db.Where("\"userId\" = ? AND \"providerId\" = ?", user.ID, "credential").Take(&account).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		account = AuthAccount{}
	} else if err != nil {
		return nil, nil, "", err
	}
	approval := ""
	var ua UserApproval
	err = db.Where("user_id = ?", user.ID).Take(&ua).Error
	if err == nil {
		approval = ua.Status
	} else if !errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil, "", err
	}
	var accPtr *AuthAccount
	if account.ID != "" {
		accPtr = &account
	}
	return user, accPtr, approval, nil
}

func getAuthAccount(db *gorm.DB, userID string) (*AuthAccount, error) {
	var acc AuthAccount
	err := db.Where("\"userId\" = ? AND \"providerId\" = ?", userID, "credential").Take(&acc).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &acc, nil
}

func setPassword(db *gorm.DB, userID, password string) error {
	acc, err := getAuthAccount(db, userID)
	if err != nil {
		return err
	}
	now := nowUTC()
	hashed := hashPassword(password)
	if acc != nil {
		return db.Model(&AuthAccount{}).Where("id = ?", acc.ID).Updates(map[string]any{
			"password": hashed, "updatedAt": now,
		}).Error
	}
	var defaultAcc User
	_ = defaultAcc
	newAcc := AuthAccount{
		ID: uuid.NewString(), AccountID: userID, ProviderID: "credential", UserID: userID,
		Password: &hashed, CreatedAt: now, UpdatedAt: now,
	}
	return db.Create(&newAcc).Error
}

func approvalStatus(db *gorm.DB, userID string) (string, error) {
	var ua UserApproval
	err := db.Where("user_id = ?", userID).Take(&ua).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	return ua.Status, nil
}

func userMaySignIn(db *gorm.DB, user *User) (bool, error) {
	if boolPtrValue(user.Banned) {
		return false, nil
	}
	approval, err := approvalStatus(db, user.ID)
	if err != nil {
		return false, err
	}
	return approval == "" || approval == "approved", nil
}

func createUser(db *gorm.DB, email, password, name, role string, approved bool, reviewerID *string) (*User, error) {
	normalized := normalizeEmail(email)
	existing, err := getUserByEmail(db, normalized)
	if err != nil {
		return nil, err
	}
	if existing != nil {
		_ = hashPassword(password)
		return nil, errors.New("USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL")
	}
	now := nowUTC()
	userID := uuid.NewString()
	banned := !approved
	roleCopy := role
	user := User{
		ID: userID, Name: name, Email: normalized, EmailVerified: false,
		CreatedAt: now, UpdatedAt: now, Role: &roleCopy, Banned: &banned,
	}
	if !approved {
		r := PENDING_APPROVAL_REASON
		user.BanReason = &r
	}
	if err := db.Create(&user).Error; err != nil {
		return nil, err
	}
	hashed := hashPassword(password)
	acc := AuthAccount{
		ID: uuid.NewString(), AccountID: userID, ProviderID: "credential", UserID: userID,
		Password: &hashed, CreatedAt: now, UpdatedAt: now,
	}
	if err := db.Create(&acc).Error; err != nil {
		return nil, err
	}
	nowms := nowMS()
	if approved {
		ua := UserApproval{
			UserID: userID, Status: "approved", RequestedAt: nowms,
			ReviewedAt: &nowms, ReviewedBy: reviewerID,
		}
		if err := db.Create(&ua).Error; err != nil {
			return nil, err
		}
	} else {
		ua := UserApproval{UserID: userID, Status: "pending", RequestedAt: nowms}
		if err := db.Create(&ua).Error; err != nil {
			return nil, err
		}
	}
	return &user, nil
}

func approveUser(db *gorm.DB, userID, reviewerID string) error {
	nowms := nowMS()
	var approval UserApproval
	err := db.Where("user_id = ?", userID).Take(&approval).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		approval = UserApproval{
			UserID: userID, Status: "approved", RequestedAt: nowms,
			ReviewedAt: &nowms, ReviewedBy: &reviewerID,
		}
		if err := db.Create(&approval).Error; err != nil {
			return err
		}
	} else if err != nil {
		return err
	} else {
		if err := db.Model(&UserApproval{}).Where("user_id = ?", userID).Updates(map[string]any{
			"status": "approved", "reviewed_at": nowms, "reviewed_by": reviewerID,
		}).Error; err != nil {
			return err
		}
	}
	user, err := getUser(db, userID)
	if err != nil {
		return err
	}
	if user != nil {
		return db.Model(&User{}).Where("id = ?", userID).Updates(map[string]any{
			"banned": false, "banReason": nil, "banExpires": nil, "updatedAt": nowUTC(),
		}).Error
	}
	return nil
}

func rejectUser(db *gorm.DB, userID, reviewerID string, note *string) error {
	nowms := nowMS()
	var approval UserApproval
	err := db.Where("user_id = ?", userID).Take(&approval).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		approval = UserApproval{
			UserID: userID, Status: "rejected", RequestedAt: nowms,
			ReviewedAt: &nowms, ReviewedBy: &reviewerID, Note: note,
		}
		if err := db.Create(&approval).Error; err != nil {
			return err
		}
	} else if err != nil {
		return err
	} else {
		updates := map[string]any{"status": "rejected", "reviewed_at": nowms, "reviewed_by": reviewerID}
		if note != nil && *note != "" {
			updates["note"] = *note
		}
		if err := db.Model(&UserApproval{}).Where("user_id = ?", userID).Updates(updates).Error; err != nil {
			return err
		}
	}
	user, err := getUser(db, userID)
	if err != nil {
		return err
	}
	if user != nil {
		if err := db.Model(&User{}).Where("id = ?", userID).Updates(map[string]any{
			"banned": true, "banReason": REJECTED_APPROVAL_REASON, "banExpires": nil, "updatedAt": nowUTC(),
		}).Error; err != nil {
			return err
		}
	}
	return revokeUserAccess(db, userID)
}

func countActiveAdmins(db *gorm.DB) int64 {
	var count int64
	db.Model(&User{}).Where("role LIKE ? AND banned = ?", "%admin%", false).Count(&count)
	return count
}

func revokeUserOAuthGrants(db *gorm.DB, userID string) error {
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthAccessToken{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthRefreshToken{}).Error; err != nil {
		return err
	}
	if err := db.Where("\"userId\" = ?", userID).Delete(&OauthConsent{}).Error; err != nil {
		return err
	}
	return db.Where("\"userId\" = ?", userID).Delete(&OauthAuthorizationCode{}).Error
}

func revokeUserAccess(db *gorm.DB, userID string) error {
	if err := db.Where("\"userId\" = ?", userID).Delete(&AuthSession{}).Error; err != nil {
		return err
	}
	return revokeUserOAuthGrants(db, userID)
}

func createSession(db *gorm.DB, user *User, r *http.Request, settings *Settings) (string, error) {
	if settings == nil {
		settings = getSettings()
	}
	rawToken := newToken(32)
	now := nowUTC()
	sess := AuthSession{
		ID: uuid.NewString(), ExpiresAt: now.Add(time.Duration(settings.SessionTTLSeconds) * time.Second),
		Token: sha256Hex(rawToken), CreatedAt: now, UpdatedAt: now, UserID: user.ID,
	}
	if r != nil {
		ip := clientIP(r)
		sess.IPAddress = &ip
		if ua := r.Header.Get("User-Agent"); ua != "" {
			sess.UserAgent = &ua
		}
	}
	if err := db.Create(&sess).Error; err != nil {
		return "", err
	}
	return rawToken, nil
}

func getSession(db *gorm.DB, rawToken string) (*AuthSession, error) {
	if rawToken == "" {
		return nil, nil
	}
	var sess AuthSession
	err := db.Where("token = ?", sha256Hex(rawToken)).Take(&sess).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if !sess.ExpiresAt.After(nowUTC()) {
		db.Delete(&AuthSession{}, "id = ?", sess.ID)
		return nil, nil
	}
	return &sess, nil
}

func deleteSession(db *gorm.DB, rawToken string) error {
	if rawToken == "" {
		return nil
	}
	return db.Where("token = ?", sha256Hex(rawToken)).Delete(&AuthSession{}).Error
}

func getSessionUser(db *gorm.DB, rawToken string) (*AuthSession, *User, error) {
	if rawToken == "" {
		return nil, nil, nil
	}
	var sess AuthSession
	err := db.Where("token = ?", sha256Hex(rawToken)).Take(&sess).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil, nil
	}
	if err != nil {
		return nil, nil, err
	}
	if !sess.ExpiresAt.After(nowUTC()) {
		db.Delete(&AuthSession{}, "id = ?", sess.ID)
		return nil, nil, nil
	}
	user, err := getUser(db, sess.UserID)
	if err != nil {
		return nil, nil, err
	}
	if user == nil {
		return nil, nil, nil
	}
	return &sess, user, nil
}

func publicUser(user *User, approval string) map[string]any {
	role := "user"
	if user.Role != nil && *user.Role != "" {
		role = *user.Role
	}
	banned := boolPtrValue(user.Banned)
	appr := approval
	if appr == "" {
		if !banned {
			appr = "approved"
		} else if user.BanReason != nil && *user.BanReason == REJECTED_APPROVAL_REASON {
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
