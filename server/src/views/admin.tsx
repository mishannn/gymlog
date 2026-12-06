import { t, type Locale } from "../i18n";
import type { UserState } from "../lib/approval";
import { AdminLayout } from "./layout";

type StatusKey =
  | "admin.users.status.pending"
  | "admin.users.status.approved"
  | "admin.users.status.rejected"
  | "admin.users.status.banned"
  | "admin.users.status.admin";

function statusKey(state: UserState): StatusKey {
  if (state === "pending") return "admin.users.status.pending";
  if (state === "rejected") return "admin.users.status.rejected";
  if (state === "banned") return "admin.users.status.banned";
  if (state === "admin") return "admin.users.status.admin";
  return "admin.users.status.approved";
}

function StatusBadge(props: { state: UserState; locale: Locale }) {
  return (
    <span class={`badge ${props.state === "approved" ? "approved" : props.state}`}>
      {t(props.locale, statusKey(props.state))}
    </span>
  );
}

function WorkoutBadge(props: { deleted: boolean; locale: Locale }) {
  return (
    <span class={`badge ${props.deleted ? "deleted" : "approved"}`}>
      {t(props.locale, props.deleted ? "admin.workouts.deleted" : "admin.workouts.active")}
    </span>
  );
}

function formatWhen(locale: Locale, value: number | Date | null | undefined) {
  if (value === null || value === undefined) return "—";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(locale === "ru" ? "ru-RU" : "en-US", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  }).format(date);
}

function formatDate(locale: Locale, value: number | Date | null | undefined) {
  if (value === null || value === undefined) return "—";
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(locale === "ru" ? "ru-RU" : "en-US", {
    dateStyle: "medium",
    timeZone: "UTC",
  }).format(date);
}

function withQuery(path: string, params: Record<string, string | number | undefined | null>) {
  const url = new URL(path, "https://gymlog.invalid");
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") url.searchParams.set(key, String(value));
  }
  return `${url.pathname}${url.search}`;
}

function noticeText(locale: Locale, notice?: string | null) {
  switch (notice) {
    case "approved":
      return t(locale, "admin.notice.approved");
    case "rejected":
      return t(locale, "admin.notice.rejected");
    case "banned":
      return t(locale, "admin.notice.banned");
    case "unbanned":
      return t(locale, "admin.notice.unbanned");
    case "roleUpdated":
      return t(locale, "admin.notice.roleUpdated");
    case "workoutDeleted":
      return t(locale, "admin.notice.workoutDeleted");
    case "workoutRestored":
      return t(locale, "admin.notice.workoutRestored");
    case "userDeleted":
      return t(locale, "admin.notice.userDeleted");
    case "deleteConfirm":
      return t(locale, "admin.notice.deleteConfirm");
    case "actionFailed":
      return t(locale, "admin.notice.actionFailed");
    default:
      return null;
  }
}

export interface AdminUserView {
  id: string;
  email: string;
  name: string;
  role: string | null;
  banned: boolean | null;
  banReason: string | null;
  state: UserState;
  createdAt: number | Date | null;
  requestedAt?: number | null;
  reviewedAt?: number | null;
}

export interface AdminAuditView {
  id: string;
  actorEmail: string | null;
  action: string;
  targetType: string;
  targetId: string | null;
  createdAt: number | Date;
  detail: string | null;
}

export interface AdminWorkoutView {
  id: string;
  date: string;
  note: string | null;
  source: string;
  createdAt: number;
  updatedAt: number;
  deletedAt: number | null;
  userEmail: string;
  userName: string;
}

function Notice(props: { locale: Locale; notice?: string | null }) {
  const text = noticeText(props.locale, props.notice);
  return text ? <div class="success">{text}</div> : null;
}

function UserActions(props: {
  user: AdminUserView;
  locale: Locale;
  csrf: string;
  selfId: string;
  activeAdmins: number;
  showDelete?: boolean;
}) {
  const user = props.user;
  const self = user.id === props.selfId;
  const isAdmin = user.state === "admin";
  const lastAdmin = isAdmin && props.activeAdmins <= 1;
  return (
    <div class="button-row">
      {user.state === "pending" || user.state === "rejected" ? (
        <>
          <form class="inline-form" method="post" action={`/admin/panel/users/${user.id}/approve`}>
            <input type="hidden" name="csrf" value={props.csrf} />
            <input type="hidden" name="lang" value={props.locale} />
            <button class="button small" type="submit">
              {t(props.locale, "admin.users.approve")}
            </button>
          </form>
          {user.state === "pending" ? (
            <form class="inline-form" method="post" action={`/admin/panel/users/${user.id}/reject`}>
              <input type="hidden" name="csrf" value={props.csrf} />
              <input type="hidden" name="lang" value={props.locale} />
              <button class="button secondary small" type="submit">
                {t(props.locale, "admin.users.reject")}
              </button>
            </form>
          ) : null}
        </>
      ) : null}
      {user.state === "banned" ? (
        <form class="inline-form" method="post" action={`/admin/panel/users/${user.id}/unban`}>
          <input type="hidden" name="csrf" value={props.csrf} />
          <input type="hidden" name="lang" value={props.locale} />
          <button class="button small" type="submit">
            {t(props.locale, "admin.users.unban")}
          </button>
        </form>
      ) : null}
      {user.state === "approved" || user.state === "admin" ? (
        <>
          <form class="inline-form" method="post" action={`/admin/panel/users/${user.id}/role`}>
            <input type="hidden" name="csrf" value={props.csrf} />
            <input type="hidden" name="lang" value={props.locale} />
            <input type="hidden" name="role" value={isAdmin ? "user" : "admin"} />
            <button
              class="button secondary small"
              type="submit"
              disabled={self || lastAdmin}
            >
              {isAdmin
                ? t(props.locale, "admin.users.makeUser")
                : t(props.locale, "admin.users.makeAdmin")}
            </button>
          </form>
          <form class="inline-form" method="post" action={`/admin/panel/users/${user.id}/ban`}>
            <input type="hidden" name="csrf" value={props.csrf} />
            <input type="hidden" name="lang" value={props.locale} />
            <input
              name="ban_reason"
              type="text"
              maxlength={200}
              placeholder={t(props.locale, "admin.users.banReasonPlaceholder")}
              aria-label={t(props.locale, "admin.users.banReason")}
            />
            <button class="button danger small" type="submit" disabled={self || lastAdmin}>
              {t(props.locale, "admin.users.ban")}
            </button>
          </form>
        </>
      ) : null}
      {props.showDelete ? (
        self ? (
          <span class="muted">{t(props.locale, "admin.users.deleteSelf")}</span>
        ) : lastAdmin ? (
          <span class="muted">{t(props.locale, "admin.users.deleteLastAdmin")}</span>
        ) : (
          <details class="danger-block">
            <summary class="button danger small">
              {t(props.locale, "admin.users.deletePermanently")}
            </summary>
            <form
              class="form-grid danger-form"
              method="post"
              action={`/admin/panel/users/${user.id}/delete`}
            >
              <input type="hidden" name="csrf" value={props.csrf} />
              <input type="hidden" name="lang" value={props.locale} />
              <p class="meta">{t(props.locale, "admin.users.deleteHint")}</p>
              <div class="field">
                <label for={`delete-email-${user.id}`}>
                  {t(props.locale, "admin.users.deleteConfirmLabel", { email: user.email })}
                </label>
                <input
                  id={`delete-email-${user.id}`}
                  name="confirm_email"
                  type="email"
                  autocomplete="off"
                  inputmode="email"
                  placeholder={user.email}
                  required
                />
              </div>
              <button class="button danger small" type="submit">
                {t(props.locale, "admin.users.deleteSubmit")}
              </button>
            </form>
          </details>
        )
      ) : null}
      {self ? <span class="muted">{t(props.locale, "admin.users.self")}</span> : null}
      {lastAdmin ? <span class="muted">{t(props.locale, "admin.users.lastAdmin")}</span> : null}
    </div>
  );
}

export function AdminDashboardPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  stats: {
    users: number;
    pending: number;
    active: number;
    banned: number;
    admins: number;
    workouts: number;
    deletedWorkouts: number;
  };
  pending: AdminUserView[];
  audit: AdminAuditView[];
  selfId: string;
  activeAdmins: number;
}) {
  return (
    <AdminLayout
      title={t(props.locale, "admin.dashboard.heading")}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
    >
      <h1 class="page-title">{t(props.locale, "admin.dashboard.heading")}</h1>
      <p class="page-subtitle">{t(props.locale, "admin.dashboard.subtitle")}</p>
      <Notice locale={props.locale} notice={props.notice} />
      <div class="stat-grid">
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.users")}</div>
          <div class="stat-value">{props.stats.users}</div>
        </div>
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.pending")}</div>
          <div class="stat-value accent">{props.stats.pending}</div>
        </div>
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.active")}</div>
          <div class="stat-value">{props.stats.active}</div>
        </div>
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.admins")}</div>
          <div class="stat-value">{props.stats.admins}</div>
        </div>
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.banned")}</div>
          <div class="stat-value">{props.stats.banned}</div>
        </div>
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.workouts")}</div>
          <div class="stat-value">{props.stats.workouts}</div>
        </div>
        <div class="stat">
          <div class="stat-label">{t(props.locale, "admin.dashboard.deletedWorkouts")}</div>
          <div class="stat-value">{props.stats.deletedWorkouts}</div>
        </div>
      </div>

      <section class="card">
        <div class="card-head">
          <div>
            <h2>{t(props.locale, "admin.dashboard.queue")}</h2>
            <p class="meta">{t(props.locale, "signIn.pendingNotice")}</p>
          </div>
          <a class="button secondary small" href="/admin/panel/users?status=pending">
            {t(props.locale, "admin.dashboard.openUsers")}
          </a>
        </div>
        {props.pending.length ? (
          <div class="stack">
            {props.pending.map((user) => (
              <div class="exercise-block" style="margin-bottom:0">
                <div class="exercise-head">
                  <div>
                    <strong>{user.name}</strong>
                    <div class="sub">{user.email}</div>
                  </div>
                  <span class="badge pending">{t(props.locale, "admin.users.status.pending")}</span>
                </div>
                <div class="meta" style="margin-bottom:10px">
                  {t(props.locale, "common.created")}: {formatWhen(props.locale, user.requestedAt ?? user.createdAt)}
                </div>
                <UserActions
                  user={user}
                  locale={props.locale}
                  csrf={props.csrf}
                  selfId={props.selfId}
                  activeAdmins={props.activeAdmins}
                />
              </div>
            ))}
          </div>
        ) : (
          <div class="empty">{t(props.locale, "admin.dashboard.noPending")}</div>
        )}
      </section>

      <section class="card">
        <div class="card-head">
          <h2>{t(props.locale, "admin.dashboard.recentAudit")}</h2>
          <a class="button secondary small" href="/admin/panel/audit">
            {t(props.locale, "admin.nav.audit")}
          </a>
        </div>
        <AuditList
          locale={props.locale}
          rows={props.audit}
          empty={t(props.locale, "admin.dashboard.noAudit")}
        />
      </section>
    </AdminLayout>
  );
}

export function AdminUsersPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  users: AdminUserView[];
  q: string;
  status: string;
  page: number;
  pages: number;
  total: number;
  selfId: string;
  activeAdmins: number;
}) {
  const pageHref = (page: number) =>
    withQuery("/admin/panel/users", { q: props.q, status: props.status, page });
  return (
    <AdminLayout
      title={t(props.locale, "admin.users.heading")}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
    >
      <h1 class="page-title">{t(props.locale, "admin.users.heading")}</h1>
      <p class="page-subtitle">{t(props.locale, "admin.users.subtitle")}</p>
      <Notice locale={props.locale} notice={props.notice} />
      <section class="card">
        <form class="filter-form" method="get" action="/admin/panel/users">
          <div class="field">
            <label for="q">{t(props.locale, "common.search")}</label>
            <input
              id="q"
              name="q"
              type="search"
              value={props.q}
              placeholder={t(props.locale, "admin.users.searchPlaceholder")}
            />
          </div>
          <div class="field">
            <label for="status">{t(props.locale, "admin.users.statusFilter")}</label>
            <select id="status" name="status">
              <option value="" selected={!props.status}>
                {t(props.locale, "common.all")}
              </option>
              {(["pending", "approved", "rejected", "banned", "admin"] as const).map((status) => (
                <option value={status} selected={props.status === status}>
                  {t(props.locale, statusKey(status))}
                </option>
              ))}
            </select>
          </div>
          <button class="button" type="submit">
            {t(props.locale, "common.filter")}
          </button>
        </form>
        {props.users.length ? (
          <div class="table-box">
            <table>
              <thead>
                <tr>
                  <th>{t(props.locale, "admin.users.user")}</th>
                  <th>{t(props.locale, "common.role")}</th>
                  <th>{t(props.locale, "common.status")}</th>
                  <th>{t(props.locale, "common.created")}</th>
                  <th>{t(props.locale, "admin.users.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {props.users.map((user) => (
                  <tr>
                    <td>
                      <strong>{user.name}</strong>
                      <div class="sub">{user.email}</div>
                    </td>
                    <td class="nowrap">{user.role ?? "user"}</td>
                    <td>
                      <StatusBadge state={user.state} locale={props.locale} />
                      {user.banReason ? <div class="sub">{user.banReason}</div> : null}
                    </td>
                    <td class="nowrap">{formatDate(props.locale, user.createdAt)}</td>
                    <td>
                      <UserActions
                        user={user}
                        locale={props.locale}
                        csrf={props.csrf}
                        selfId={props.selfId}
                        activeAdmins={props.activeAdmins}
                        showDelete
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div class="empty">{t(props.locale, "admin.users.empty")}</div>
        )}
        <div class="pagination">
          <span>
            {t(props.locale, "common.page", {
              page: props.page,
              pages: Math.max(1, props.pages),
            })}{" "}
            · {props.total}
          </span>
          <div class="button-row">
            <a
              class={`button secondary small${props.page <= 1 ? " muted" : ""}`}
              href={pageHref(Math.max(1, props.page - 1))}
            >
              {t(props.locale, "common.previous")}
            </a>
            <a
              class={`button secondary small${props.page >= props.pages ? " muted" : ""}`}
              href={pageHref(Math.min(Math.max(1, props.pages), props.page + 1))}
            >
              {t(props.locale, "common.next")}
            </a>
          </div>
        </div>
      </section>
    </AdminLayout>
  );
}

export function AdminWorkoutsPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  workouts: AdminWorkoutView[];
  filters: { email: string; date: string; id: string; status: string };
  page: number;
  pages: number;
  total: number;
}) {
  const pageHref = (page: number) =>
    withQuery("/admin/panel/workouts", {
      email: props.filters.email,
      date: props.filters.date,
      id: props.filters.id,
      status: props.filters.status,
      page,
    });
  return (
    <AdminLayout
      title={t(props.locale, "admin.workouts.heading")}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
    >
      <h1 class="page-title">{t(props.locale, "admin.workouts.heading")}</h1>
      <p class="page-subtitle">{t(props.locale, "admin.workouts.subtitle")}</p>
      <Notice locale={props.locale} notice={props.notice} />
      <section class="card">
        <form class="filter-form" method="get" action="/admin/panel/workouts">
          <div class="field">
            <label for="email">{t(props.locale, "admin.workouts.emailFilter")}</label>
            <input
              id="email"
              name="email"
              type="search"
              value={props.filters.email}
              placeholder="user@example.com"
            />
          </div>
          <div class="field">
            <label for="date">{t(props.locale, "admin.workouts.dateFilter")}</label>
            <input id="date" name="date" type="date" value={props.filters.date} />
          </div>
          <div class="field">
            <label for="id">{t(props.locale, "admin.workouts.idFilter")}</label>
            <input id="id" name="id" type="search" value={props.filters.id} />
          </div>
          <div class="field">
            <label for="wstatus">{t(props.locale, "admin.workouts.statusFilter")}</label>
            <select id="wstatus" name="status">
              <option value="" selected={!props.filters.status}>
                {t(props.locale, "common.all")}
              </option>
              <option value="active" selected={props.filters.status === "active"}>
                {t(props.locale, "admin.workouts.active")}
              </option>
              <option value="deleted" selected={props.filters.status === "deleted"}>
                {t(props.locale, "admin.workouts.deleted")}
              </option>
            </select>
          </div>
          <button class="button" type="submit">
            {t(props.locale, "common.filter")}
          </button>
        </form>
        {props.workouts.length ? (
          <div class="table-box">
            <table>
              <thead>
                <tr>
                  <th>{t(props.locale, "admin.workouts.workout")}</th>
                  <th>{t(props.locale, "admin.workouts.user")}</th>
                  <th>{t(props.locale, "admin.workouts.note")}</th>
                  <th>{t(props.locale, "common.status")}</th>
                  <th>{t(props.locale, "common.actions")}</th>
                </tr>
              </thead>
              <tbody>
                {props.workouts.map((workout) => (
                  <tr>
                    <td>
                      <a href={`/admin/panel/workouts/${workout.id}`}>{workout.date}</a>
                      <div class="sub">
                        <code>{workout.id}</code>
                      </div>
                    </td>
                    <td>
                      {workout.userName}
                      <div class="sub">{workout.userEmail}</div>
                    </td>
                    <td>{workout.note || "—"}</td>
                    <td>
                      <WorkoutBadge deleted={Boolean(workout.deletedAt)} locale={props.locale} />
                    </td>
                    <td>
                      <div class="button-row">
                        <a
                          class="button secondary small"
                          href={`/admin/panel/workouts/${workout.id}`}
                        >
                          {t(props.locale, "admin.workouts.open")}
                        </a>
                        {workout.deletedAt ? (
                          <form
                            class="inline-form"
                            method="post"
                            action={`/admin/panel/workouts/${workout.id}/restore`}
                          >
                            <input type="hidden" name="csrf" value={props.csrf} />
                            <input type="hidden" name="lang" value={props.locale} />
                            <button class="button small" type="submit">
                              {t(props.locale, "admin.workouts.restore")}
                            </button>
                          </form>
                        ) : (
                          <form
                            class="inline-form"
                            method="post"
                            action={`/admin/panel/workouts/${workout.id}/delete`}
                          >
                            <input type="hidden" name="csrf" value={props.csrf} />
                            <input type="hidden" name="lang" value={props.locale} />
                            <button class="button danger small" type="submit">
                              {t(props.locale, "admin.workouts.delete")}
                            </button>
                          </form>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div class="empty">{t(props.locale, "admin.workouts.empty")}</div>
        )}
        <div class="pagination">
          <span>
            {t(props.locale, "common.page", {
              page: props.page,
              pages: Math.max(1, props.pages),
            })}{" "}
            · {props.total}
          </span>
          <div class="button-row">
            <a
              class={`button secondary small${props.page <= 1 ? " muted" : ""}`}
              href={pageHref(Math.max(1, props.page - 1))}
            >
              {t(props.locale, "common.previous")}
            </a>
            <a
              class={`button secondary small${props.page >= props.pages ? " muted" : ""}`}
              href={pageHref(Math.min(Math.max(1, props.pages), props.page + 1))}
            >
              {t(props.locale, "common.next")}
            </a>
          </div>
        </div>
      </section>
    </AdminLayout>
  );
}

export interface AdminSetView {
  id: string;
  position: number;
  weight: number;
  reps: number;
  deletedAt: number | Date | null;
}

export interface AdminExerciseView {
  entryId: string;
  exerciseId: string;
  name: string;
  nameRu: string;
  position: number;
  sets: AdminSetView[];
}

export function AdminWorkoutPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  workout: AdminWorkoutView;
  exercises: AdminExerciseView[];
  audit: AdminAuditView[];
}) {
  return (
    <AdminLayout
      title={`${t(props.locale, "admin.workout.heading")} · ${props.workout.date}`}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
    >
      <p class="meta">
        <a href="/admin/panel/workouts">{t(props.locale, "admin.workout.back")}</a>
      </p>
      <h1 class="page-title">{t(props.locale, "admin.workout.heading")}</h1>
      <p class="page-subtitle">{props.workout.date}</p>
      <Notice locale={props.locale} notice={props.notice} />
      <div class="split">
        <div>
          <section class="card">
            <div class="card-head">
              <h2>{t(props.locale, "admin.workout.exercises")}</h2>
              <WorkoutBadge deleted={Boolean(props.workout.deletedAt)} locale={props.locale} />
            </div>
            {props.exercises.length ? (
              props.exercises.map((exercise) => (
                <div class="exercise-block">
                  <div class="exercise-head">
                    <div>
                      <strong>{props.locale === "ru" ? exercise.nameRu : exercise.name}</strong>
                      <div class="sub">
                        {exercise.name} · <code>{exercise.exerciseId}</code>
                      </div>
                    </div>
                    <span class="badge">{exercise.sets.length}</span>
                  </div>
                  {exercise.sets.length ? (
                    <div class="set-list">
                      {exercise.sets.map((set) => (
                        <div class={`set-row${set.deletedAt ? " deleted" : ""}`}>
                          <span class="num">{set.position}</span>
                          <span class="num">{set.weight} kg</span>
                          <span class="num">{set.reps} reps</span>
                          {set.deletedAt ? (
                            <span class="badge deleted">
                              {t(props.locale, "admin.workout.setDeleted")}
                            </span>
                          ) : (
                            <span />
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p class="meta">{t(props.locale, "admin.workout.noSets")}</p>
                  )}
                </div>
              ))
            ) : (
              <div class="empty">{t(props.locale, "admin.workout.noExercises")}</div>
            )}
          </section>
          <section class="card">
            <h2>{t(props.locale, "admin.workout.audit")}</h2>
            <AuditList
              locale={props.locale}
              rows={props.audit}
              empty={t(props.locale, "admin.workout.noAudit")}
            />
          </section>
        </div>
        <aside class="card">
          <h2>{t(props.locale, "admin.workouts.workout")}</h2>
          <dl class="kv">
            <dt>ID</dt>
            <dd><code>{props.workout.id}</code></dd>
            <dt>{t(props.locale, "admin.workout.owner")}</dt>
            <dd>
              {props.workout.userName}
              <div class="sub">{props.workout.userEmail}</div>
            </dd>
            <dt>{t(props.locale, "common.date")}</dt>
            <dd>{props.workout.date}</dd>
            <dt>{t(props.locale, "admin.workouts.note")}</dt>
            <dd>{props.workout.note || "—"}</dd>
            <dt>{t(props.locale, "common.status")}</dt>
            <dd>
              <WorkoutBadge deleted={Boolean(props.workout.deletedAt)} locale={props.locale} />
            </dd>
            {props.workout.deletedAt ? (
              <>
                <dt>{t(props.locale, "admin.workout.deletedAt")}</dt>
                <dd>{formatWhen(props.locale, props.workout.deletedAt)}</dd>
              </>
            ) : null}
            <dt>{t(props.locale, "common.created")}</dt>
            <dd>{formatWhen(props.locale, props.workout.createdAt)}</dd>
          </dl>
          <p class="meta" style="margin-top:16px">
            {props.workout.deletedAt
              ? t(props.locale, "admin.workout.restoreHint")
              : t(props.locale, "admin.workout.deleteHint")}
          </p>
          {props.workout.deletedAt ? (
            <form method="post" action={`/admin/panel/workouts/${props.workout.id}/restore`}>
              <input type="hidden" name="csrf" value={props.csrf} />
              <input type="hidden" name="lang" value={props.locale} />
              <button class="button" type="submit" style="width:100%">
                {t(props.locale, "admin.workouts.restore")}
              </button>
            </form>
          ) : (
            <form method="post" action={`/admin/panel/workouts/${props.workout.id}/delete`}>
              <input type="hidden" name="csrf" value={props.csrf} />
              <input type="hidden" name="lang" value={props.locale} />
              <button class="button danger" type="submit" style="width:100%">
                {t(props.locale, "admin.workouts.delete")}
              </button>
            </form>
          )}
        </aside>
      </div>
    </AdminLayout>
  );
}

function AuditList(props: { locale: Locale; rows: AdminAuditView[]; empty: string }) {
  if (!props.rows.length) return <div class="empty">{props.empty}</div>;
  return (
    <div class="audit-list">
      {props.rows.map((row) => (
        <div class="audit-row">
          <div>
            <strong>{row.actorEmail ?? t(props.locale, "admin.audit.system")}</strong>
          </div>
          <div>
            <span class="badge">{row.action}</span>
          </div>
          <div>
            <span class="muted">{row.targetType}</span>{" "}
            <code>{row.targetId ?? "—"}</code>
            {row.detail ? <div class="sub">{row.detail}</div> : null}
          </div>
          <div class="meta nowrap">{formatWhen(props.locale, row.createdAt)}</div>
        </div>
      ))}
    </div>
  );
}

export function AdminAuditPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  rows: AdminAuditView[];
}) {
  return (
    <AdminLayout
      title={t(props.locale, "admin.audit.heading")}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
    >
      <h1 class="page-title">{t(props.locale, "admin.audit.heading")}</h1>
      <p class="page-subtitle">{t(props.locale, "admin.audit.subtitle")}</p>
      <section class="card">
        <AuditList
          locale={props.locale}
          rows={props.rows}
          empty={t(props.locale, "admin.audit.empty")}
        />
      </section>
    </AdminLayout>
  );
}
