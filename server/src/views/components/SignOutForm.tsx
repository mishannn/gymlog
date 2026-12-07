import { t, type Locale } from "../../i18n";
import { SubmitButton } from "./Button";

export function SignOutForm(props: { locale: Locale; csrf: string }) {
  return (
    <form method="post" action="/sign-out" class="sign-out-form">
      <input type="hidden" name="csrf" value={props.csrf} />
      <input type="hidden" name="lang" value={props.locale} />
      <SubmitButton variant="secondary" size="small">
        {t(props.locale, "common.signOut")}
      </SubmitButton>
    </form>
  );
}
