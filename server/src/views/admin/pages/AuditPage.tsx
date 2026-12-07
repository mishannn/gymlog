import { t, type Locale } from "../../../i18n";
import { AdminPage } from "../AdminPage";
import { Card } from "../../components/Card";
import type { AdminAuditView } from "../types";
import { AuditFeed } from "../widgets/AuditFeed";

export function AdminAuditPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  rows: AdminAuditView[];
}) {
  return (
    <AdminPage
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      title={t(props.locale, "admin.audit.heading")}
      subtitle={t(props.locale, "admin.audit.subtitle")}
    >
      <Card>
        <AuditFeed
          locale={props.locale}
          rows={props.rows}
          empty={t(props.locale, "admin.audit.empty")}
        />
      </Card>
    </AdminPage>
  );
}
