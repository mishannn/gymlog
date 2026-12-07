import type { UserState } from "../../lib/approval";
import type { BadgeTone } from "../components/Badge";

export type UserStatusKey =
  | "admin.users.status.pending"
  | "admin.users.status.approved"
  | "admin.users.status.rejected"
  | "admin.users.status.banned"
  | "admin.users.status.admin";

export function userStatusKey(state: UserState): UserStatusKey {
  if (state === "pending") return "admin.users.status.pending";
  if (state === "rejected") return "admin.users.status.rejected";
  if (state === "banned") return "admin.users.status.banned";
  if (state === "admin") return "admin.users.status.admin";
  return "admin.users.status.approved";
}

export function userStatusTone(state: UserState): BadgeTone {
  return state;
}
