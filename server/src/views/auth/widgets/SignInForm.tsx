import { t, type Locale } from "../../../i18n";
import { Field } from "../../components/Field";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";

export function SignInForm(props: {
  csrf: string;
  locale: Locale;
  oauthQuery?: string;
  next?: string;
}) {
  return (
    <PostForm action="/sign-in" csrf={props.csrf} locale={props.locale} class="form-grid">
      <input type="hidden" name="oauth_query" value={props.oauthQuery ?? ""} />
      <input type="hidden" name="next" value={props.next ?? ""} />
      <Field id="email" label={t(props.locale, "signIn.email")}>
        <input
          id="email"
          name="email"
          type="email"
          autocomplete="username"
          inputmode="email"
          required
        />
      </Field>
      <Field id="password" label={t(props.locale, "signIn.password")}>
        <input
          id="password"
          name="password"
          type="password"
          autocomplete="current-password"
          required
        />
      </Field>
      <SubmitButton>{t(props.locale, "signIn.submit")}</SubmitButton>
    </PostForm>
  );
}
