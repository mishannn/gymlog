import type { GymlogDb } from "../db";
import { adminAudit } from "../db/schema";

export interface AdminAuditInput {
  actorUserId?: string | null;
  action: string;
  targetType: "user" | "workout" | "system" | "oauth-client";
  targetId?: string | null;
  detail?: Record<string, unknown> | null;
  ipAddress?: string | null;
}

/** Never pass passwords, session cookies, bootstrap tokens or OAuth tokens here. */
export async function recordAdminAudit(db: GymlogDb, input: AdminAuditInput) {
  await db.insert(adminAudit).values({
    id: crypto.randomUUID(),
    actorUserId: input.actorUserId ?? null,
    action: input.action,
    targetType: input.targetType,
    targetId: input.targetId ?? null,
    detailJson: input.detail ? JSON.stringify(input.detail) : null,
    ipAddress: input.ipAddress ?? null,
    createdAt: Date.now(),
  });
}
