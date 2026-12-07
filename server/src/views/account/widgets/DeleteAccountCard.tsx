import { t, type Locale } from "../../../i18n";
import { Card } from "../../components/Card";
import { Field } from "../../components/Field";
import { Notice } from "../../components/Notice";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";

export function DeleteAccountCard(props: {
  locale: Locale;
  csrf: string;
  email: string;
  lastAdmin: boolean;
}) {
  return (
    <Card
      title={<span class="danger-text">{t(props.locale, "account.danger.title")}</span>}
      description={t(props.locale, "account.danger.description")}
    >
      {props.lastAdmin ? (
        <Notice tone="warning">
          <strong>{t(props.locale, "account.delete.lastAdminWarning")}</strong>
        </Notice>
      ) : null}
      <PostForm
        action="/account/delete"
        csrf={props.csrf}
        locale={props.locale}
        class="form-grid"
      >
        <Field id="delete_password" label={t(props.locale, "account.currentPassword")}>
          <input
            id="delete_password"
            name="current_password"
            type="password"
            autocomplete="current-password"
            required
          />
        </Field>
        <Field
          id="delete_email"
          label={t(props.locale, "account.delete.emailLabel")}
          hint={t(props.locale, "account.delete.emailHint", { email: props.email })}
        >
          <input
            id="delete_email"
            name="confirm_email"
            type="email"
            autocomplete="off"
            inputmode="email"
            placeholder={props.email}
            required
          />
        </Field>
        {props.lastAdmin ? (
          <label class="check-field">
            <input type="checkbox" name="confirm_last_admin" value="yes" />
            <span>{t(props.locale, "account.delete.lastAdminCheckbox")}</span>
          </label>
        ) : null}
        <p class="fineprint">{t(props.locale, "account.delete.localCopy")}</p>
        <SubmitButton variant="danger">
          {t(props.locale, "account.delete.submit")}
        </SubmitButton>
      </PostForm>
    </Card>
  );
}
