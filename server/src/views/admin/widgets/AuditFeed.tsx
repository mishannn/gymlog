import { t, type Locale } from "../../../i18n";
import { Badge } from "../../components/Badge";
import { EmptyState } from "../../components/EmptyState";
import { formatWhen } from "../../lib/format";
import type { AdminAuditView } from "../types";

export function AuditFeed(props: {
  locale: Locale;
  rows: AdminAuditView[];
  empty: string;
  compact?: boolean;
}) {
  if (!props.rows.length) return <EmptyState compact={props.compact}>{props.empty}</EmptyState>;
  return (
    <div class={props.compact ? "audit-feed compact" : "audit-feed"}>
      {props.rows.map((row) => (
        <article class="audit-item">
          <span class="audit-dot" aria-hidden="true" />
          <div class="audit-body">
            <div class="audit-line">
              <strong>{row.actorEmail ?? t(props.locale, "admin.audit.system")}</strong>
              <Badge>{row.action}</Badge>
              <time class="audit-time" datetime={new Date(row.createdAt).toISOString()}>
                {formatWhen(props.locale, row.createdAt)}
              </time>
            </div>
            <div class="audit-target">
              <span class="muted">{row.targetType}</span>
              <code>{row.targetId ?? "—"}</code>
            </div>
            {row.detail ? <p class="audit-detail">{row.detail}</p> : null}
          </div>
        </article>
      ))}
    </div>
  );
}
