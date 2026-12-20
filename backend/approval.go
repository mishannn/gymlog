package main

import "strings"

const (
	PENDING_APPROVAL_REASON  = "Pending administrator approval."
	REJECTED_APPROVAL_REASON = "Registration rejected."
)

func isAdminRole(role *string) bool {
	if role == nil {
		return false
	}
	for _, item := range strings.Split(*role, ",") {
		if strings.TrimSpace(item) == "admin" {
			return true
		}
	}
	return false
}

func isAdminRoleStr(role string) bool {
	for _, item := range strings.Split(role, ",") {
		if strings.TrimSpace(item) == "admin" {
			return true
		}
	}
	return false
}

func boolPtrValue(v *bool) bool {
	return v != nil && *v
}

func strPtrValue(v *string) string {
	if v == nil {
		return ""
	}
	return *v
}

func userState(role *string, banned *bool, banReason *string, approvalStatus string) string {
	isBanned := boolPtrValue(banned)
	if approvalStatus == "pending" {
		return "pending"
	}
	if approvalStatus == "rejected" {
		return "rejected"
	}
	if approvalStatus == "" && isBanned && banReason != nil && *banReason == PENDING_APPROVAL_REASON {
		return "pending"
	}
	if approvalStatus == "" && isBanned && banReason != nil && *banReason == REJECTED_APPROVAL_REASON {
		return "rejected"
	}
	if isBanned {
		return "banned"
	}
	if isAdminRole(role) {
		return "admin"
	}
	return "approved"
}
