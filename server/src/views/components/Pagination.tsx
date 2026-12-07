import { t, type Locale } from "../../i18n";
import { LinkButton } from "./Button";

export function Pagination(props: {
  locale: Locale;
  page: number;
  pages: number;
  total: number;
  href: (page: number) => string;
}) {
  const pages = Math.max(1, props.pages);
  return (
    <nav class="pagination" aria-label={t(props.locale, "common.page", { page: props.page, pages })}>
      <span class="pagination-info">
        {t(props.locale, "common.page", { page: props.page, pages })} · {props.total}
      </span>
      <div class="pagination-actions">
        <LinkButton
          href={props.href(Math.max(1, props.page - 1))}
          variant="secondary"
          size="small"
          disabled={props.page <= 1}
        >
          {t(props.locale, "common.previous")}
        </LinkButton>
        <LinkButton
          href={props.href(Math.min(pages, props.page + 1))}
          variant="secondary"
          size="small"
          disabled={props.page >= pages}
        >
          {t(props.locale, "common.next")}
        </LinkButton>
      </div>
    </nav>
  );
}
