import { t, type Locale } from "../../../i18n";
import { Card } from "../../components/Card";
import { Field } from "../../components/Field";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";

export function PasswordCard(props: { locale: Locale; csrf: string }) {
  return (
    <Card
      title={t(props.locale, "account.security")}
      description={t(props.locale, "account.security.description")}
    >
      <PostForm
        action="/account/password"
        csrf={props.csrf}
        locale={props.locale}
        class="form-grid"
      >
        <Field id="current_password" label={t(props.locale, "account.currentPassword")}>
          <input
            id="current_password"
            name="current_password"
            type="password"
            autocomplete="current-password"
            required
          />
        </Field>
        <Field
          id="new_password"
          label={t(props.locale, "account.newPassword")}
          hint={t(props.locale, "register.passwordTooShort")}
        >
          <input
            id="new_password"
            name="new_password"
            type="password"
            autocomplete="new-password"
            minlength={8}
            maxlength={200}
            required
          />
        </Field>
        <Field id="new_password_confirm" label={t(props.locale, "account.confirmPassword")}>
          <input
            id="new_password_confirm"
            name="new_password_confirm"
            type="password"
            autocomplete="new-password"
            minlength={8}
            maxlength={200}
            required
          />
        </Field>
        <SubmitButton>{t(props.locale, "account.changePassword")}</SubmitButton>
      </PostForm>
      <p class="fineprint">{t(props.locale, "account.security.fineprint")}</p>
    </Card>
  );
}
