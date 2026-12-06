import { and, count, desc, eq, isNotNull, isNull, like, ne, or, type SQL } from "drizzle-orm";
import type { Context } from "hono";
import { Hono } from "hono";
import { getAuth } from "../auth";
import { createDb, type GymlogDb } from "../db";
import { user } from "../db/auth-schema";
import {
  adminAudit,
  exercises,
  sets as setRows,
  userApproval,
  workoutExercises,
  workouts,
} from "../db/schema";
import type { AppBindings } from "../env";
import { isAdminRole, PENDING_APPROVAL_REASON, userState } from "../lib/approval";
import { csrfTokenIsValid, issueCsrfToken } from "../lib/csrf";
import { formReader, sameOrigin, trustedAuthHeaders } from "../lib/forms";
import { currentPath, pageLocale } from "../lib/locale";
import { noIndexHeaders } from "../lib/security";
import { t, type Locale } from "../i18n";
import {
  approveUser,
  countActiveAdmins,
  rejectUser,
  revokeUserAccess,
} from "../services/accounts";
import { recordAdminAudit } from "../services/admin-audit";
import { deleteUserData } from "../services/user-data";
import {
  AdminAuditPage,
  AdminDashboardPage,
  AdminUsersPage,
  AdminWorkoutPage,
  AdminWorkoutsPage,
  type AdminAuditView,
  type AdminExerciseView,
  type AdminUserView,
  type AdminWorkoutView,
} from "../views/admin";
import { MessagePage } from "../views/pages";

const PAGE_SIZE = 50;
const MAX_SCAN = 1000;

export const adminPanelRoutes = new Hono<AppBindings>();

adminPanelRoutes.use("*", noIndexHeaders);

adminPanelRoutes.use("*", async (c, next) => {
  const locale = pageLocale(c);
  const session = await getAuth(c.env).api.getSession({ headers: c.req.raw.headers });
  if (!session) {
    // A POST target is not a valid post-login page; send the admin to the
    // dashboard instead of a POST-only URL.
    const nextPath = c.req.method === "GET" ? currentPath(c) : "/admin/panel";
    return c.redirect(
      `/sign-in?next=${encodeURIComponent(nextPath)}&lang=${locale}`,
    );
  }
  if (!isAdminRole((session.user as { role?: string | null }).role)) {
    return c.html(
      <MessagePage
        title={t(locale, "admin.noAccessTitle")}
        message={t(locale, "admin.noAccessMessage")}
        locale={locale}
        currentPath={currentPath(c)}
        noindex
      />,
      403,
    );
  }
  c.set("adminUser", {
    id: session.user.id,
    email: session.user.email,
    name: session.user.name,
    role: (session.user as { role?: string | null }).role ?? null,
  });
  await next();
});

function adminUser(c: Context<AppBindings>) {
  const value = c.get("adminUser");
  if (!value) throw new Error("admin middleware did not run");
  return value;
}

type UserRow = {
  id: string;
  email: string;
  name: string;
  role: string | null;
  banned: boolean | null;
  banReason: string | null;
  createdAt: Date | number;
  approvalStatus: string | null;
  requestedAt: number | null;
  reviewedAt: number | null;
};

function toUserView(row: UserRow): AdminUserView {
  return {
    id: row.id,
    email: row.email,
    name: row.name,
    role: row.role,
    banned: row.banned,
    banReason: row.banReason,
    state: userState({
      role: row.role,
      banned: row.banned,
      banReason: row.banReason,
      approvalStatus: row.approvalStatus,
    }),
    createdAt: row.createdAt,
    requestedAt: row.requestedAt,
    reviewedAt: row.reviewedAt,
  };
}

const userSelection = {
  id: user.id,
  email: user.email,
  name: user.name,
  role: user.role,
  banned: user.banned,
  banReason: user.banReason,
  createdAt: user.createdAt,
  approvalStatus: userApproval.status,
  requestedAt: userApproval.requestedAt,
  reviewedAt: userApproval.reviewedAt,
};

function pendingCondition() {
  return or(
    eq(userApproval.status, "pending"),
    and(
      isNull(userApproval.userId),
      eq(user.banned, true),
      eq(user.banReason, PENDING_APPROVAL_REASON),
    ),
  );
}

function pageNumber(value?: string | null) {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 1 ? Math.floor(parsed) : 1;
}

function pageSlice<T>(rows: T[], page: number) {
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const current = Math.min(page, pages);
  return {
    items: rows.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE),
    total,
    pages,
    page: current,
  };
}

function parseDetail(value: string | null) {
  if (!value) return null;
  try {
    const parsed = JSON.parse(value) as Record<string, unknown>;
    return Object.entries(parsed)
      .map(([key, item]) => `${key}=${String(item)}`)
      .join(" · ")
      .slice(0, 180);
  } catch {
    return value.slice(0, 180);
  }
}

async function auditRows(db: GymlogDb, where?: SQL): Promise<AdminAuditView[]> {
  const query = db
    .select({
      id: adminAudit.id,
      actorEmail: user.email,
      action: adminAudit.action,
      targetType: adminAudit.targetType,
      targetId: adminAudit.targetId,
      detailJson: adminAudit.detailJson,
      createdAt: adminAudit.createdAt,
    })
    .from(adminAudit)
    .leftJoin(user, eq(adminAudit.actorUserId, user.id));
  const rows = where
    ? await query.where(where).orderBy(desc(adminAudit.createdAt)).limit(200)
    : await query.orderBy(desc(adminAudit.createdAt)).limit(200);
  return rows.map((row) => ({
    id: row.id,
    actorEmail: row.actorEmail ?? null,
    action: row.action,
    targetType: row.targetType,
    targetId: row.targetId,
    createdAt: row.createdAt,
    detail: parseDetail(row.detailJson),
  }));
}

function auditHref(path: string, notice: string, lang: Locale) {
  const url = new URL(path, "https://gymlog.invalid");
  url.searchParams.set("notice", notice);
  url.searchParams.set("lang", lang);
  return `${url.pathname}${url.search}`;
}

type FormGuard =
  | { form: (key: string) => string; locale: Locale }
  | { response: Response };

async function guardForm(c: Context<AppBindings>): Promise<FormGuard> {
  if (!sameOrigin(c)) {
    const locale = pageLocale(c);
    return {
      response: c.html(
        <MessagePage
          title={t(locale, "security.forbiddenTitle")}
          message={t(locale, "security.forbiddenMessage")}
          locale={locale}
          currentPath={currentPath(c)}
          noindex
        />,
        403,
      ) as Response,
    };
  }
  const form = await formReader(c);
  const locale = pageLocale(c, form("lang"));
  if (!csrfTokenIsValid(c, form("csrf"))) {
    return {
      response: c.html(
        <MessagePage
          title={t(locale, "security.forbiddenTitle")}
          message={t(locale, "consent.csrfFailed")}
          locale={locale}
          currentPath={currentPath(c)}
          noindex
        />,
        400,
      ) as Response,
    };
  }
  return { form, locale };
}

async function targetUser(db: GymlogDb, id: string) {
  const rows = await db
    .select(userSelection)
    .from(user)
    .leftJoin(userApproval, eq(userApproval.userId, user.id))
    .where(eq(user.id, id))
    .limit(1);
  return rows[0] ?? null;
}

adminPanelRoutes.get("/", async (c) => {
  const db = createDb(c.env.DB);
  const locale = pageLocale(c);
  const admin = adminUser(c);
  const csrf = issueCsrfToken(c);

  const [
    usersCount,
    pendingCount,
    activeCount,
    bannedCount,
    adminsCount,
    workoutsCount,
    deletedWorkoutsCount,
    pendingRows,
    activeAdmins,
    audit,
  ] = await Promise.all([
    db.select({ value: count() }).from(user),
    db
      .select({ value: count() })
      .from(user)
      .leftJoin(userApproval, eq(userApproval.userId, user.id))
      .where(pendingCondition()),
    db
      .select({ value: count() })
      .from(user)
      .where(eq(user.banned, false)),
    db
      .select({ value: count() })
      .from(user)
      .leftJoin(userApproval, eq(userApproval.userId, user.id))
      .where(
        and(
          eq(user.banned, true),
          or(isNull(userApproval.status), eq(userApproval.status, "approved")),
          ne(user.banReason, PENDING_APPROVAL_REASON),
        ),
      ),
    db
      .select({ value: count() })
      .from(user)
      .where(and(like(user.role, "%admin%"), eq(user.banned, false))),
    db.select({ value: count() }).from(workouts),
    db.select({ value: count() }).from(workouts).where(isNotNull(workouts.deletedAt)),
    db
      .select(userSelection)
      .from(user)
      .leftJoin(userApproval, eq(userApproval.userId, user.id))
      .where(pendingCondition())
      .orderBy(desc(user.createdAt))
      .limit(10),
    countActiveAdmins(db),
    auditRows(db),
  ]);

  return c.html(
    <AdminDashboardPage
      locale={locale}
      currentPath={currentPath(c)}
      email={admin.email}
      csrf={csrf}
      notice={c.req.query("notice") ?? null}
      stats={{
        users: Number(usersCount[0]?.value ?? 0),
        pending: Number(pendingCount[0]?.value ?? 0),
        active: Number(activeCount[0]?.value ?? 0),
        banned: Number(bannedCount[0]?.value ?? 0),
        admins: Number(adminsCount[0]?.value ?? 0),
        workouts: Number(workoutsCount[0]?.value ?? 0),
        deletedWorkouts: Number(deletedWorkoutsCount[0]?.value ?? 0),
      }}
      pending={pendingRows.map((row) => toUserView(row as UserRow))}
      audit={audit.slice(0, 10)}
      selfId={admin.id}
      activeAdmins={activeAdmins}
    />,
  );
});

adminPanelRoutes.get("/users", async (c) => {
  const db = createDb(c.env.DB);
  const locale = pageLocale(c);
  const admin = adminUser(c);
  const csrf = issueCsrfToken(c);
  const q = (c.req.query("q") ?? "").trim().slice(0, 120);
  const status = c.req.query("status") ?? "";

  const rows = await db
    .select(userSelection)
    .from(user)
    .leftJoin(userApproval, eq(userApproval.userId, user.id))
    .where(q ? or(like(user.email, `%${q}%`), like(user.name, `%${q}%`)) : undefined)
    .orderBy(desc(user.createdAt))
    .limit(MAX_SCAN);
  const all = rows.map((row) => toUserView(row as UserRow));
  const filtered = status ? all.filter((row) => row.state === status) : all;
  const paged = pageSlice(filtered, pageNumber(c.req.query("page")));
  const activeAdmins = await countActiveAdmins(db);

  return c.html(
    <AdminUsersPage
      locale={locale}
      currentPath={currentPath(c)}
      email={admin.email}
      csrf={csrf}
      notice={c.req.query("notice") ?? null}
      users={paged.items}
      q={q}
      status={status}
      page={paged.page}
      pages={paged.pages}
      total={paged.total}
      selfId={admin.id}
      activeAdmins={activeAdmins}
    />,
  );
});

adminPanelRoutes.post("/users/:id/approve", async (c) => {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  const admin = adminUser(c);
  const db = createDb(c.env.DB);
  const target = await targetUser(db, id);
  if (!target) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  try {
    await approveUser(c.env, id, admin.id);
    await recordAdminAudit(db, {
      actorUserId: admin.id,
      action: "user.approve",
      targetType: "user",
      targetId: id,
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  return c.redirect(auditHref("/admin/panel/users", "approved", guard.locale));
});

adminPanelRoutes.post("/users/:id/reject", async (c) => {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  const admin = adminUser(c);
  if (id === admin.id) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const db = createDb(c.env.DB);
  const target = await targetUser(db, id);
  if (!target) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  try {
    await rejectUser(c.env, id, admin.id);
    await recordAdminAudit(db, {
      actorUserId: admin.id,
      action: "user.reject",
      targetType: "user",
      targetId: id,
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  return c.redirect(auditHref("/admin/panel/users", "rejected", guard.locale));
});

adminPanelRoutes.post("/users/:id/ban", async (c) => {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  const admin = adminUser(c);
  if (id === admin.id) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const db = createDb(c.env.DB);
  const target = await targetUser(db, id);
  if (!target) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const activeAdmins = await countActiveAdmins(db);
  if (isAdminRole(target.role) && activeAdmins <= 1) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const reason = guard.form("ban_reason").trim().slice(0, 200);
  try {
    await getAuth(c.env).api.banUser({
      body: {
        userId: id,
        ...(reason ? { banReason: reason } : {}),
      },
      headers: trustedAuthHeaders(c),
    });
    await revokeUserAccess(db, id);
    await recordAdminAudit(db, {
      actorUserId: admin.id,
      action: "user.ban",
      targetType: "user",
      targetId: id,
      detail: reason ? { reason } : null,
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  return c.redirect(auditHref("/admin/panel/users", "banned", guard.locale));
});

adminPanelRoutes.post("/users/:id/unban", async (c) => {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  const admin = adminUser(c);
  const db = createDb(c.env.DB);
  const target = await targetUser(db, id);
  if (!target || target.approvalStatus === "pending" || target.approvalStatus === "rejected") {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  try {
    await getAuth(c.env).api.unbanUser({
      body: { userId: id },
      headers: trustedAuthHeaders(c),
    });
    await recordAdminAudit(db, {
      actorUserId: admin.id,
      action: "user.unban",
      targetType: "user",
      targetId: id,
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  return c.redirect(auditHref("/admin/panel/users", "unbanned", guard.locale));
});

adminPanelRoutes.post("/users/:id/role", async (c) => {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  const admin = adminUser(c);
  const role = guard.form("role");
  if (role !== "admin" && role !== "user") {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  if (id === admin.id && role === "user") {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const db = createDb(c.env.DB);
  const target = await targetUser(db, id);
  if (!target) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const activeAdmins = await countActiveAdmins(db);
  if (role === "user" && isAdminRole(target.role) && activeAdmins <= 1) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  try {
    await getAuth(c.env).api.setRole({
      body: { userId: id, role },
      headers: trustedAuthHeaders(c),
    });
    await recordAdminAudit(db, {
      actorUserId: admin.id,
      action: "user.role",
      targetType: "user",
      targetId: id,
      detail: { role },
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  return c.redirect(auditHref("/admin/panel/users", "roleUpdated", guard.locale));
});

adminPanelRoutes.post("/users/:id/delete", async (c) => {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  const admin = adminUser(c);
  if (id === admin.id) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const db = createDb(c.env.DB);
  const target = await targetUser(db, id);
  if (!target) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const activeAdmins = await countActiveAdmins(db);
  if (isAdminRole(target.role) && !target.banned && activeAdmins <= 1) {
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  const confirmEmail = (guard.form("confirm_email") || guard.form("email"))
    .trim()
    .toLowerCase();
  if (!confirmEmail || confirmEmail !== target.email.trim().toLowerCase()) {
    return c.redirect(auditHref("/admin/panel/users", "deleteConfirm", guard.locale));
  }
  try {
    await deleteUserData(c.env, id, {
      actorUserId: admin.id,
      action: "user.delete",
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch (error) {
    console.error(
      "admin user deletion failed",
      error instanceof Error ? error.message : "unknown error",
    );
    return c.redirect(auditHref("/admin/panel/users", "actionFailed", guard.locale));
  }
  return c.redirect(auditHref("/admin/panel/users", "userDeleted", guard.locale));
});

adminPanelRoutes.get("/workouts", async (c) => {
  const db = createDb(c.env.DB);
  const locale = pageLocale(c);
  const admin = adminUser(c);
  const csrf = issueCsrfToken(c);
  const email = (c.req.query("email") ?? "").trim().slice(0, 200);
  const date = (c.req.query("date") ?? "").trim().slice(0, 20);
  const id = (c.req.query("id") ?? "").trim().slice(0, 100);
  const status = c.req.query("status") ?? "";

  const conditions = [];
  if (email) conditions.push(like(user.email, `%${email}%`));
  if (date) conditions.push(eq(workouts.date, date));
  if (id) conditions.push(eq(workouts.id, id));
  if (status === "deleted") conditions.push(isNotNull(workouts.deletedAt));
  if (status === "active") conditions.push(isNull(workouts.deletedAt));

  const rows = await db
    .select({
      id: workouts.id,
      date: workouts.date,
      note: workouts.note,
      source: workouts.source,
      createdAt: workouts.createdAt,
      updatedAt: workouts.updatedAt,
      deletedAt: workouts.deletedAt,
      userEmail: user.email,
      userName: user.name,
    })
    .from(workouts)
    .leftJoin(user, eq(workouts.userId, user.id))
    .where(conditions.length ? and(...conditions) : undefined)
    .orderBy(desc(workouts.date), desc(workouts.createdAt))
    .limit(MAX_SCAN);

  const views: AdminWorkoutView[] = rows.map((row) => ({
    id: row.id,
    date: row.date,
    note: row.note,
    source: row.source,
    createdAt: row.createdAt,
    updatedAt: row.updatedAt,
    deletedAt: row.deletedAt,
    userEmail: row.userEmail ?? "—",
    userName: row.userName ?? "—",
  }));
  const paged = pageSlice(views, pageNumber(c.req.query("page")));

  return c.html(
    <AdminWorkoutsPage
      locale={locale}
      currentPath={currentPath(c)}
      email={admin.email}
      csrf={csrf}
      notice={c.req.query("notice") ?? null}
      workouts={paged.items}
      filters={{ email, date, id, status }}
      page={paged.page}
      pages={paged.pages}
      total={paged.total}
    />,
  );
});

adminPanelRoutes.get("/workouts/:id", async (c) => {
  const db = createDb(c.env.DB);
  const locale = pageLocale(c);
  const admin = adminUser(c);
  const csrf = issueCsrfToken(c);
  const id = c.req.param("id");

  const rows = await db
    .select({
      id: workouts.id,
      date: workouts.date,
      note: workouts.note,
      source: workouts.source,
      createdAt: workouts.createdAt,
      updatedAt: workouts.updatedAt,
      deletedAt: workouts.deletedAt,
      userEmail: user.email,
      userName: user.name,
    })
    .from(workouts)
    .leftJoin(user, eq(workouts.userId, user.id))
    .where(eq(workouts.id, id))
    .limit(1);
  const row = rows[0];
  if (!row) {
    return c.html(
      <MessagePage
        title={t(locale, "admin.workout.heading")}
        message={t(locale, "admin.workouts.empty")}
        locale={locale}
        currentPath={currentPath(c)}
        noindex
      />,
      404,
    );
  }

  const entries = await db
    .select({
      entryId: workoutExercises.id,
      exerciseId: workoutExercises.exerciseId,
      position: workoutExercises.position,
      nameEn: exercises.nameEn,
      nameRu: exercises.nameRu,
    })
    .from(workoutExercises)
    .innerJoin(exercises, eq(workoutExercises.exerciseId, exercises.id))
    .where(eq(workoutExercises.workoutId, id))
    .orderBy(workoutExercises.position);

  const allSets = await db
    .select()
    .from(setRows)
    .where(eq(setRows.workoutId, id))
    .orderBy(setRows.exerciseId, setRows.position);

  const setsByExercise = new Map<string, typeof allSets>();
  for (const set of allSets) {
    const list = setsByExercise.get(set.exerciseId) ?? [];
    list.push(set);
    setsByExercise.set(set.exerciseId, list);
  }
  const exerciseViews: AdminExerciseView[] = entries.map((entry) => ({
    entryId: entry.entryId,
    exerciseId: entry.exerciseId,
    name: entry.nameEn,
    nameRu: entry.nameRu,
    position: entry.position,
    sets: (setsByExercise.get(entry.exerciseId) ?? []).map((set) => ({
      id: set.id,
      position: set.position,
      weight: set.weightKg,
      reps: set.reps,
      deletedAt: set.deletedAt,
    })),
  }));

  const audit = await auditRows(
    db,
    and(eq(adminAudit.targetType, "workout"), eq(adminAudit.targetId, id)),
  );

  return c.html(
    <AdminWorkoutPage
      locale={locale}
      currentPath={currentPath(c)}
      email={admin.email}
      csrf={csrf}
      notice={c.req.query("notice") ?? null}
      workout={{
        id: row.id,
        date: row.date,
        note: row.note,
        source: row.source,
        createdAt: row.createdAt,
        updatedAt: row.updatedAt,
        deletedAt: row.deletedAt,
        userEmail: row.userEmail ?? "—",
        userName: row.userName ?? "—",
      }}
      exercises={exerciseViews}
      audit={audit}
    />,
  );
});

async function changeWorkoutDeleted(
  c: Context<AppBindings>,
  restore: boolean,
): Promise<Response> {
  const guard = await guardForm(c);
  if ("response" in guard) return guard.response;
  const id = c.req.param("id");
  if (!id) return c.redirect(auditHref("/admin/panel/workouts", "actionFailed", guard.locale));
  const admin = adminUser(c);
  const db = createDb(c.env.DB);
  const rows = await db.select().from(workouts).where(eq(workouts.id, id)).limit(1);
  const workout = rows[0];
  if (!workout) {
    return c.redirect(auditHref("/admin/panel/workouts", "actionFailed", guard.locale));
  }
  try {
    const now = Date.now();
    await db
      .update(workouts)
      .set({ deletedAt: restore ? null : now, updatedAt: now })
      .where(eq(workouts.id, id));
    await recordAdminAudit(db, {
      actorUserId: admin.id,
      action: restore ? "workout.restore" : "workout.delete",
      targetType: "workout",
      targetId: id,
      detail: { date: workout.date, userId: workout.userId },
      ipAddress: c.req.header("cf-connecting-ip") ?? null,
    });
  } catch {
    return c.redirect(auditHref(`/admin/panel/workouts/${id}`, "actionFailed", guard.locale));
  }
  return c.redirect(
    auditHref(
      `/admin/panel/workouts/${id}`,
      restore ? "workoutRestored" : "workoutDeleted",
      guard.locale,
    ),
  );
}

adminPanelRoutes.post("/workouts/:id/delete", (c) => changeWorkoutDeleted(c, false));
adminPanelRoutes.post("/workouts/:id/restore", (c) => changeWorkoutDeleted(c, true));

adminPanelRoutes.get("/audit", async (c) => {
  const db = createDb(c.env.DB);
  const locale = pageLocale(c);
  const admin = adminUser(c);
  const csrf = issueCsrfToken(c);
  const rows = await auditRows(db);
  return c.html(
    <AdminAuditPage
      locale={locale}
      currentPath={currentPath(c)}
      email={admin.email}
      csrf={csrf}
      rows={rows}
    />,
  );
});
