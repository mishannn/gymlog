import { t, type Locale } from "../../i18n";

export function localeHref(path: string, locale: Locale) {
  try {
    const url = new URL(path || "/", "https://gymlog.invalid");
    url.searchParams.set("lang", locale);
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return `/?lang=${locale}`;
  }
}

export function LocaleSwitch(props: {
  locale: Locale;
  currentPath?: string;
  hrefs?: { en: string; ru: string };
}) {
  const path = props.currentPath ?? "/";
  return (
    <nav class="lang-switch" aria-label={t(props.locale, "language.label")}>
      <a
        href={props.hrefs?.en ?? localeHref(path, "en")}
        aria-current={props.locale === "en" ? "true" : undefined}
        lang="en"
      >
        EN
      </a>
      <a
        href={props.hrefs?.ru ?? localeHref(path, "ru")}
        aria-current={props.locale === "ru" ? "true" : undefined}
        lang="ru"
      >
        RU
      </a>
    </nav>
  );
}
