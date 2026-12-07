import { t, type Locale } from "../../../i18n";

export function ConsentMeta(props: {
  locale: Locale;
  email: string;
  clientId: string;
}) {
  return (
    <>
      <p class="meta">{t(props.locale, "consent.user", { email: props.email })}</p>
      <p class="meta consent-client">
        {t(props.locale, "consent.clientId", { id: props.clientId })}
      </p>
    </>
  );
}
