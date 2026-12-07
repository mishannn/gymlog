import { t, type Locale } from "../../../i18n";
import { Field } from "../../components/Field";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";

export function RegisterForm(props: {
  csrf: string;
  locale: Locale;
  oauthQuery?: string;
  next?: string;
  email?: string;
  name?: string;
}) {
  return (
    <PostForm action="/register" csrf={props.csrf} locale={props.locale} class="form-grid">
      <input type="hidden" name="oauth_query" value={props.oauthQuery ?? ""} />
      <input type="hidden" name="next" value={props.next ?? ""} />
      <div class="hp" aria-hidden="true">
        <label for="website">Website</label>
        <input id="website" name="website" type="text" tabindex={-1} autocomplete="off" />
      </div>
      <Field id="name" label={t(props.locale, "register.name")}>
        <input
          id="name"
          name="name"
          type="text"
          autocomplete="name"
          maxlength={100}
          value={props.name ?? ""}
          required
        />
      </Field>
      <Field id="email" label={t(props.locale, "register.email")}>
        <input
          id="email"
          name="email"
          type="email"
          autocomplete="username"
          inputmode="email"
          value={props.email ?? ""}
          required
        />
      </Field>
      <Field
        id="password"
        label={t(props.locale, "register.password")}
        hint={t(props.locale, "register.passwordTooShort")}
      >
        <input
          id="password"
          name="password"
          type="password"
          autocomplete="new-password"
          minlength={8}
          maxlength={200}
          required
        />
      </Field>
      <Field id="password_confirm" label={t(props.locale, "register.passwordConfirm")}>
        <input
          id="password_confirm"
          name="password_confirm"
          type="password"
          autocomplete="new-password"
          minlength={8}
          maxlength={200}
          required
        />
      </Field>
      <SubmitButton>{t(props.locale, "register.submit")}</SubmitButton>
    </PostForm>
  );
}
