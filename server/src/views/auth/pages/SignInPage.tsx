import { t, type Locale } from "../../../i18n";
import { AuthLayout } from "../../layouts/AuthLayout";
import { Notice } from "../../components/Notice";
import { AuthFineprint } from "../widgets/AuthFineprint";
import { AuthHeading } from "../widgets/AuthHeading";
import { AuthLinks } from "../widgets/AuthLinks";
import { SignInForm } from "../widgets/SignInForm";
import { registerHref } from "../links";

export function SignInPage(props: {
  oauthQuery?: string;
  next?: string;
  error?: string;
  deleted?: boolean;
  csrf: string;
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
}) {
  return (
    <AuthLayout
      title={t(props.locale, "signIn.title")}
      locale={props.locale}
      currentPath={props.currentPath}
    >
      <AuthHeading
        eyebrow="Gymlog"
        title={t(props.locale, "signIn.heading")}
        description={t(props.locale, "signIn.description")}
      />
      {props.deleted ? <Notice>{t(props.locale, "signIn.deleted")}</Notice> : null}
      {props.error ? <Notice tone="error">{props.error}</Notice> : null}
      <SignInForm
        csrf={props.csrf}
        locale={props.locale}
        oauthQuery={props.oauthQuery}
        next={props.next}
      />
      <AuthLinks locale={props.locale} currentPath={props.currentPath} homeUrl={props.homeUrl}>
        <a href={registerHref(props)}>{t(props.locale, "signIn.createAccount")}</a>
      </AuthLinks>
      <AuthFineprint>
        {t(props.locale, "signIn.pendingNotice")} {t(props.locale, "signIn.mcpHint")}
      </AuthFineprint>
    </AuthLayout>
  );
}
