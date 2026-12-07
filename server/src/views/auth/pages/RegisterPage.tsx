import { t, type Locale } from "../../../i18n";
import { AuthLayout } from "../../layouts/AuthLayout";
import { Notice } from "../../components/Notice";
import { AuthFineprint } from "../widgets/AuthFineprint";
import { AuthHeading } from "../widgets/AuthHeading";
import { AuthLinks } from "../widgets/AuthLinks";
import { RegisterForm } from "../widgets/RegisterForm";
import { signInHref } from "../links";

export function RegisterPage(props: {
  oauthQuery?: string;
  next?: string;
  error?: string;
  email?: string;
  name?: string;
  csrf: string;
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
}) {
  return (
    <AuthLayout
      title={t(props.locale, "register.title")}
      locale={props.locale}
      currentPath={props.currentPath}
    >
      <AuthHeading
        eyebrow="Gymlog"
        title={t(props.locale, "register.heading")}
        description={t(props.locale, "register.description")}
      />
      {props.error ? <Notice tone="error">{props.error}</Notice> : null}
      <RegisterForm
        csrf={props.csrf}
        locale={props.locale}
        oauthQuery={props.oauthQuery}
        next={props.next}
        email={props.email}
        name={props.name}
      />
      <AuthLinks locale={props.locale} currentPath={props.currentPath} homeUrl={props.homeUrl}>
        <a href={signInHref(props)}>{t(props.locale, "register.haveAccount")}</a>
      </AuthLinks>
      <AuthFineprint>{t(props.locale, "register.approvalNote")}</AuthFineprint>
    </AuthLayout>
  );
}
