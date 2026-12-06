export type ApprovalStatus = "pending" | "approved" | "rejected";

export const PENDING_APPROVAL_REASON = "Pending administrator approval.";
export const REJECTED_APPROVAL_REASON = "Registration rejected.";

/**
 * Derived user state shown in the admin panel. A missing approval row means
 * the account was created by an administrator (approved by definition), with
 * the legacy ban reason checked as a fallback for an interrupted registration.
 */
export type UserState = "pending" | "approved" | "rejected" | "banned" | "admin";

export function userState(input: {
  role?: string | null;
  banned?: boolean | null;
  banReason?: string | null;
  approvalStatus?: ApprovalStatus | string | null;
}): UserState {
  const approval = input.approvalStatus ?? null;
  const banned = Boolean(input.banned);
  if (approval === "pending") return "pending";
  if (approval === "rejected") return "rejected";
  if (!approval && banned && input.banReason === PENDING_APPROVAL_REASON) return "pending";
  if (!approval && banned && input.banReason === REJECTED_APPROVAL_REASON) return "rejected";
  if (banned) return "banned";
  if ((input.role ?? "").split(",").map((item) => item.trim()).includes("admin")) return "admin";
  return "approved";
}

export function isAdminRole(role?: string | null) {
  return (role ?? "").split(",").map((item) => item.trim()).includes("admin");
}
