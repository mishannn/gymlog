package domain

import "strings"

const (
	PendingApprovalReason  = "Pending administrator approval."
	RejectedApprovalReason = "Registration rejected."
)

func IsAdminRole(role *string) bool {
	if role == nil {
		return false
	}
	return IsAdminRoleStr(*role)
}

func IsAdminRoleStr(role string) bool {
	for _, item := range strings.Split(role, ",") {
		if strings.TrimSpace(item) == "admin" {
			return true
		}
	}
	return false
}

func BoolPtrValue(v *bool) bool { return v != nil && *v }

func StrPtrValue(v *string) string {
	if v == nil {
		return ""
	}
	return *v
}

func UserState(role *string, banned *bool, banReason *string, approvalStatus string) string {
	isBanned := BoolPtrValue(banned)
	if approvalStatus == "pending" {
		return "pending"
	}
	if approvalStatus == "rejected" {
		return "rejected"
	}
	if approvalStatus == "" && isBanned && banReason != nil && *banReason == PendingApprovalReason {
		return "pending"
	}
	if approvalStatus == "" && isBanned && banReason != nil && *banReason == RejectedApprovalReason {
		return "rejected"
	}
	if isBanned {
		return "banned"
	}
	if IsAdminRole(role) {
		return "admin"
	}
	return "approved"
}
