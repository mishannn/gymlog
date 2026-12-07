import { t, type Locale } from "../../i18n";
import type { UserState } from "../../lib/approval";
import type { BadgeTone } from "../components/Badge";
import { userStatusKey } from "../lib/user-status";

export type ApprovalKey =
  | "account.approval.pending"
  | "account.approval.approved"
  | "account.approval.rejected"
  | "account.approval.banned";

export function approvalKey(state: UserState): ApprovalKey {
  if (state === "pending") return "account.approval.pending";
  if (state === "rejected") return "account.approval.rejected";
  if (state === "banned") return "account.approval.banned";
  return "account.approval.approved";
}

export function approvalTone(state: UserState): BadgeTone {
  return state === "admin" ? "approved" : state;
}

export function accountNoticeFor(locale: Locale, notice?: string | null) {
  return notice === "passwordChanged" ? t(locale, "account.passwordChanged") : null;
}

export function accountStatusLabel(locale: Locale, state: UserState) {
  return t(locale, userStatusKey(state));
}
