import { isAdminRole, type UserState } from "../lib/approval";
import { t, type Locale } from "../i18n";
import { AccountLayout } from "./layout";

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

type ApprovalKey =
  | "account.approval.pending"
  | "account.approval.approved"
  | "account.approval.rejected"
  | "account.approval.banned";

function approvalKey(state: UserState): ApprovalKey {
  if (state === "pending") return "account.approval.pending";
  if (state === "rejected") return "account.approval.rejected";
  if (state === "banned") return "account.approval.banned";
  return "account.approval.approved";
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

function noticeText(locale: Locale, notice?: string | null) {
  if (notice === "passwordChanged") return t(locale, "account.passwordChanged");
  return null;
}

export interface AccountProfileView {
  email: string;
  name: string;
  role: string | null;
  createdAt: number | Date | null;
  state: UserState;
}

export function AccountPage(props: {
  profile: AccountProfileView;
  activeAdmins: number;
  lastAdmin: boolean;
  csrf: string;
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
  error?: string;
  notice?: string | null;
}) {
  const notice = noticeText(props.locale, props.notice);
  return (
    <AccountLayout
      title={t(props.locale, "account.title")}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.profile.email}
      csrf={props.csrf}
      homeUrl={props.homeUrl}
      isAdmin={isAdminRole(props.profile.role)}
    >
      <h1 class="page-title">{t(props.locale, "account.heading")}</h1>
      <p class="page-subtitle">{t(props.locale, "account.subtitle")}</p>
      {notice ? <div class="success">{notice}</div> : null}
      {props.error ? <div class="error">{props.error}</div> : null}

      <div class="split">
        <div>
          <section class="card">
            <div class="card-head">
              <div>
                <h2>{t(props.locale, "account.profile")}</h2>
                <p class="meta">{t(props.locale, "account.profile.description")}</p>
              </div>
              <span class={`badge ${props.profile.state === "approved" ? "approved" : props.profile.state}`}>
                {t(props.locale, statusKey(props.profile.state))}
              </span>
            </div>
            <dl class="kv">
              <dt>{t(props.locale, "common.email")}</dt>
              <dd>{props.profile.email}</dd>
              <dt>{t(props.locale, "common.name")}</dt>
              <dd>{props.profile.name}</dd>
              <dt>{t(props.locale, "common.role")}</dt>
              <dd>
                {isAdminRole(props.profile.role)
                  ? t(props.locale, "account.role.admin")
                  : t(props.locale, "account.role.user")}
              </dd>
              <dt>{t(props.locale, "common.created")}</dt>
              <dd>{formatDate(props.locale, props.profile.createdAt)}</dd>
              <dt>{t(props.locale, "account.approval")}</dt>
              <dd>
                <span
                  class={`badge ${
                    approvalKey(props.profile.state) === "account.approval.approved"
                      ? "approved"
                      : props.profile.state
                  }`}
                >
                  {t(props.locale, approvalKey(props.profile.state))}
                </span>
              </dd>
            </dl>
          </section>

          <section class="card">
            <div class="card-head">
              <div>
                <h2>{t(props.locale, "account.security")}</h2>
                <p class="meta">{t(props.locale, "account.security.description")}</p>
              </div>
            </div>
            <form class="form-grid" method="post" action="/account/password">
              <input type="hidden" name="csrf" value={props.csrf} />
              <input type="hidden" name="lang" value={props.locale} />
              <div class="field">
                <label for="current_password">{t(props.locale, "account.currentPassword")}</label>
                <input
                  id="current_password"
                  name="current_password"
                  type="password"
                  autocomplete="current-password"
                  required
                />
              </div>
              <div class="field">
                <label for="new_password">{t(props.locale, "account.newPassword")}</label>
                <input
                  id="new_password"
                  name="new_password"
                  type="password"
                  autocomplete="new-password"
                  minlength={8}
                  maxlength={200}
                  required
                />
                <span class="hint">{t(props.locale, "register.passwordTooShort")}</span>
              </div>
              <div class="field">
                <label for="new_password_confirm">{t(props.locale, "account.confirmPassword")}</label>
                <input
                  id="new_password_confirm"
                  name="new_password_confirm"
                  type="password"
                  autocomplete="new-password"
                  minlength={8}
                  maxlength={200}
                  required
                />
              </div>
              <button class="button" type="submit">
                {t(props.locale, "account.changePassword")}
              </button>
            </form>
            <p class="fineprint">{t(props.locale, "account.security.fineprint")}</p>
          </section>
        </div>

        <section class="card">
          <div class="card-head">
            <div>
              <h2 class="danger-text">{t(props.locale, "account.danger.title")}</h2>
              <p class="meta">{t(props.locale, "account.danger.description")}</p>
            </div>
          </div>
          {props.lastAdmin ? (
            <div class="notice">
              <strong>{t(props.locale, "account.delete.lastAdminWarning")}</strong>
            </div>
          ) : null}
          <form class="form-grid" method="post" action="/account/delete">
            <input type="hidden" name="csrf" value={props.csrf} />
            <input type="hidden" name="lang" value={props.locale} />
            <div class="field">
              <label for="delete_password">{t(props.locale, "account.currentPassword")}</label>
              <input
                id="delete_password"
                name="current_password"
                type="password"
                autocomplete="current-password"
                required
              />
            </div>
            <div class="field">
              <label for="delete_email">{t(props.locale, "account.delete.emailLabel")}</label>
              <input
                id="delete_email"
                name="confirm_email"
                type="email"
                autocomplete="off"
                inputmode="email"
                placeholder={props.profile.email}
                required
              />
              <span class="hint">
                {t(props.locale, "account.delete.emailHint", { email: props.profile.email })}
              </span>
            </div>
            {props.lastAdmin ? (
              <label class="check-field">
                <input type="checkbox" name="confirm_last_admin" value="yes" />
                <span>{t(props.locale, "account.delete.lastAdminCheckbox")}</span>
              </label>
            ) : null}
            <p class="fineprint">{t(props.locale, "account.delete.localCopy")}</p>
            <button class="button danger" type="submit">
              {t(props.locale, "account.delete.submit")}
            </button>
          </form>
        </section>
      </div>
    </AccountLayout>
  );
}
