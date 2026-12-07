import type { Child } from "hono/jsx";
import { t, type Locale } from "../../../i18n";
import { localeHref } from "../../components/LocaleSwitch";

export function AuthLinks(props: {
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
  alternateHref?: string;
  children?: Child;
}) {
  return (
    <div class="link-row">
      <div class="link-row-primary">{props.children}</div>
      <div class="link-row-secondary">
        {props.homeUrl ? <a href={props.homeUrl}>{t(props.locale, "common.openApp")}</a> : null}
        <a
          href={
            props.alternateHref ??
            localeHref(props.currentPath ?? "/", props.locale === "ru" ? "en" : "ru")
          }
        >
          {props.locale === "ru" ? "English" : "Русский"}
        </a>
      </div>
    </div>
  );
}
