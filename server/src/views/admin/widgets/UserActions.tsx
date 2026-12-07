import { t, type Locale } from "../../../i18n";
import { Field } from "../../components/Field";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";
import type { AdminUserView } from "../types";

function DeleteUserControl(props: {
  user: AdminUserView;
  locale: Locale;
  csrf: string;
}) {
  const inputId = `delete-email-${props.user.id}`;
  return (
    <details class="danger-block">
      <summary class="button danger small">
        {t(props.locale, "admin.users.deletePermanently")}
      </summary>
      <PostForm
        action={`/admin/panel/users/${props.user.id}/delete`}
        csrf={props.csrf}
        locale={props.locale}
        class="form-grid danger-form"
      >
        <p class="meta">{t(props.locale, "admin.users.deleteHint")}</p>
        <Field
          id={inputId}
          label={t(props.locale, "admin.users.deleteConfirmLabel", { email: props.user.email })}
        >
          <input
            id={inputId}
            name="confirm_email"
            type="email"
            autocomplete="off"
            inputmode="email"
            placeholder={props.user.email}
            required
          />
        </Field>
        <SubmitButton variant="danger" size="small">
          {t(props.locale, "admin.users.deleteSubmit")}
        </SubmitButton>
      </PostForm>
    </details>
  );
}

function AccessControls(props: {
  user: AdminUserView;
  locale: Locale;
  csrf: string;
  lastAdmin: boolean;
}) {
  const isAdmin = props.user.state === "admin";
  return (
    <div class="menu-section">
      <span class="menu-label">{t(props.locale, "admin.users.access")}</span>
      <PostForm
        action={`/admin/panel/users/${props.user.id}/role`}
        csrf={props.csrf}
        locale={props.locale}
        class="menu-form"
      >
        <input type="hidden" name="role" value={isAdmin ? "user" : "admin"} />
        <SubmitButton variant="secondary" size="small" disabled={props.lastAdmin}>
          {isAdmin
            ? t(props.locale, "admin.users.makeUser")
            : t(props.locale, "admin.users.makeAdmin")}
        </SubmitButton>
      </PostForm>
      <PostForm
        action={`/admin/panel/users/${props.user.id}/ban`}
        csrf={props.csrf}
        locale={props.locale}
        class="menu-form"
      >
        <input
          name="ban_reason"
          type="text"
          maxlength={200}
          placeholder={t(props.locale, "admin.users.banReasonPlaceholder")}
          aria-label={t(props.locale, "admin.users.banReason")}
        />
        <SubmitButton variant="danger" size="small" disabled={props.lastAdmin}>
          {t(props.locale, "admin.users.ban")}
        </SubmitButton>
      </PostForm>
      {props.lastAdmin ? (
        <p class="meta menu-hint">{t(props.locale, "admin.users.lastAdmin")}</p>
      ) : null}
    </div>
  );
}

export function UserActions(props: {
  user: AdminUserView;
  locale: Locale;
  csrf: string;
  selfId: string;
  activeAdmins: number;
  showDelete?: boolean;
}) {
  const user = props.user;
  const self = user.id === props.selfId;
  const lastAdmin = user.state === "admin" && props.activeAdmins <= 1;
  const canApprove = user.state === "pending" || user.state === "rejected";
  const canReject = user.state === "pending";
  const canUnban = user.state === "banned";
  const canManage = (user.state === "approved" || user.state === "admin") && !self && !lastAdmin;

  if (self) {
    return (
      <div class="row-actions row-actions-hint">
        <span class="muted">{t(props.locale, "admin.users.self")}</span>
      </div>
    );
  }

  if (lastAdmin) {
    return (
      <div class="row-actions row-actions-hint">
        <span class="muted">{t(props.locale, "admin.users.lastAdmin")}</span>
      </div>
    );
  }

  const showDeleteMenu = Boolean(props.showDelete);
  const showDeleteOnlyMenu = showDeleteMenu && !canManage;

  return (
    <div class="row-actions">
      {canApprove ? (
        <PostForm
          action={`/admin/panel/users/${user.id}/approve`}
          csrf={props.csrf}
          locale={props.locale}
        >
          <SubmitButton size="small">{t(props.locale, "admin.users.approve")}</SubmitButton>
        </PostForm>
      ) : null}
      {canReject ? (
        <PostForm
          action={`/admin/panel/users/${user.id}/reject`}
          csrf={props.csrf}
          locale={props.locale}
        >
          <SubmitButton variant="secondary" size="small">
            {t(props.locale, "admin.users.reject")}
          </SubmitButton>
        </PostForm>
      ) : null}
      {canUnban ? (
        <PostForm
          action={`/admin/panel/users/${user.id}/unban`}
          csrf={props.csrf}
          locale={props.locale}
        >
          <SubmitButton size="small">{t(props.locale, "admin.users.unban")}</SubmitButton>
        </PostForm>
      ) : null}

      {canManage || showDeleteOnlyMenu ? (
        <details class="row-menu">
          <summary class="button secondary small">{t(props.locale, "admin.users.manage")}</summary>
          <div class="row-menu-panel">
            {canManage ? (
              <AccessControls
                user={user}
                locale={props.locale}
                csrf={props.csrf}
                lastAdmin={lastAdmin}
              />
            ) : null}
            {showDeleteMenu ? (
              <DeleteUserControl user={user} locale={props.locale} csrf={props.csrf} />
            ) : null}
          </div>
        </details>
      ) : null}
    </div>
  );
}
