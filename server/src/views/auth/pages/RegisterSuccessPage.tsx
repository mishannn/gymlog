import { t, type Locale } from "../../../i18n";
import { AuthLayout } from "../../layouts/AuthLayout";
import { LinkButton } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { AuthHeading } from "../widgets/AuthHeading";
import { AuthLede } from "../widgets/AuthLede";
import { AuthLinks } from "../widgets/AuthLinks";
import { signInHref } from "../links";

export function RegisterSuccessPage(props: {
  oauthQuery?: string;
  next?: string;
  locale: Locale;
  currentPath?: string;
}) {
  return (
    <AuthLayout
      title={t(props.locale, "register.successTitle")}
      locale={props.locale}
      currentPath={props.currentPath}
    >
      <AuthHeading eyebrow="Gymlog" title={t(props.locale, "register.successTitle")} />
      <Notice>{t(props.locale, "register.successMessage")}</Notice>
      <AuthLede>{t(props.locale, "register.approvalNote")}</AuthLede>
      <LinkButton href={signInHref(props)}>{t(props.locale, "register.successSignIn")}</LinkButton>
      <AuthLinks locale={props.locale} currentPath={props.currentPath}>
        <a href="/">{t(props.locale, "message.home")}</a>
      </AuthLinks>
    </AuthLayout>
  );
}
