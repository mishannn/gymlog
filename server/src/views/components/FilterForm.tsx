import type { Child } from "hono/jsx";
import { t, type Locale } from "../../i18n";

export function FilterForm(props: {
  action: string;
  locale: Locale;
  children: Child;
  resetHref?: string;
}) {
  return (
    <form class="filter-form" method="get" action={props.action}>
      <input type="hidden" name="lang" value={props.locale} />
      <div class="filter-fields">{props.children}</div>
      <div class="filter-actions">
        <button class="button" type="submit">
          {t(props.locale, "common.filter")}
        </button>
        <a class="button secondary" href={props.resetHref ?? props.action}>
          {t(props.locale, "common.reset")}
        </a>
      </div>
    </form>
  );
}
