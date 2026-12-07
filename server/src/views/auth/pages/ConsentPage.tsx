import { t, type Locale } from "../../../i18n";
import { AuthLayout } from "../../layouts/AuthLayout";
import { Notice } from "../../components/Notice";
import { AuthHeading } from "../widgets/AuthHeading";
import { ConsentForm } from "../widgets/ConsentForm";
import { ConsentMeta } from "../widgets/ConsentMeta";
import { OAuthScopes } from "../widgets/OAuthScopes";

export function ConsentPage(props: {
  clientName: string;
  clientId: string;
  email: string;
  scopes: string[];
  oauthQuery: string;
  csrf: string;
  error?: string;
  locale: Locale;
  currentPath?: string;
  localeHrefs?: { en: string; ru: string };
}) {
  return (
    <AuthLayout
      title={t(props.locale, "consent.title")}
      locale={props.locale}
      currentPath={props.currentPath}
      localeHrefs={props.localeHrefs}
    >
      <AuthHeading
        eyebrow="Gymlog OAuth"
        title={t(props.locale, "consent.heading")}
        description={t(props.locale, "consent.request", { client: props.clientName })}
      />
      {props.error ? <Notice tone="error">{props.error}</Notice> : null}
      <ConsentMeta locale={props.locale} email={props.email} clientId={props.clientId} />
      <OAuthScopes locale={props.locale} scopes={props.scopes} />
      <ConsentForm csrf={props.csrf} locale={props.locale} oauthQuery={props.oauthQuery} />
    </AuthLayout>
  );
}
