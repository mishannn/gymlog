import { t, type Locale } from "../../../i18n";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";

export function ConsentForm(props: {
  csrf: string;
  locale: Locale;
  oauthQuery: string;
}) {
  return (
    <PostForm
      action="/consent"
      csrf={props.csrf}
      locale={props.locale}
      class="consent-form"
    >
      <input type="hidden" name="oauth_query" value={props.oauthQuery} />
      <div class="button-row">
        <SubmitButton name="decision" value="allow">
          {t(props.locale, "consent.allow")}
        </SubmitButton>
        <SubmitButton name="decision" value="deny" variant="secondary">
          {t(props.locale, "consent.deny")}
        </SubmitButton>
      </div>
    </PostForm>
  );
}
