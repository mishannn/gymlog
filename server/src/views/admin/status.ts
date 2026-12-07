import { t, type Locale } from "../../i18n";

export {
  userStatusKey,
  userStatusTone,
  type UserStatusKey,
} from "../lib/user-status";

type NoticeTone = "success" | "warning" | "error";

export interface AdminNoticeView {
  text: string;
  tone: NoticeTone;
}

const noticeKeys = {
  approved: "admin.notice.approved",
  rejected: "admin.notice.rejected",
  banned: "admin.notice.banned",
  unbanned: "admin.notice.unbanned",
  roleUpdated: "admin.notice.roleUpdated",
  workoutDeleted: "admin.notice.workoutDeleted",
  workoutRestored: "admin.notice.workoutRestored",
  userDeleted: "admin.notice.userDeleted",
  deleteConfirm: "admin.notice.deleteConfirm",
  actionFailed: "admin.notice.actionFailed",
} as const;

const noticeTones: Record<string, NoticeTone> = {
  deleteConfirm: "warning",
  actionFailed: "error",
};

export function noticeFor(locale: Locale, notice?: string | null): AdminNoticeView | null {
  if (!notice || !(notice in noticeKeys)) return null;
  const key = noticeKeys[notice as keyof typeof noticeKeys];
  return {
    text: t(locale, key),
    tone: noticeTones[notice] ?? "success",
  };
}
