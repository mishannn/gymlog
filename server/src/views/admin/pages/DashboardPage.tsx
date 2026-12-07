import { t, type Locale } from "../../../i18n";
import { AdminPage } from "../AdminPage";
import { Card } from "../../components/Card";
import { LinkButton } from "../../components/Button";
import { AuditFeed } from "../widgets/AuditFeed";
import { DashboardStats } from "../widgets/DashboardStats";
import { PendingQueue } from "../widgets/PendingQueue";
import type { AdminAuditView, AdminStats, AdminUserView } from "../types";

export function AdminDashboardPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  stats: AdminStats;
  pending: AdminUserView[];
  audit: AdminAuditView[];
  selfId: string;
  activeAdmins: number;
}) {
  return (
    <AdminPage
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      title={t(props.locale, "admin.dashboard.heading")}
      subtitle={t(props.locale, "admin.dashboard.subtitle")}
      notice={props.notice}
    >
      <DashboardStats locale={props.locale} stats={props.stats} />

      <Card
        title={t(props.locale, "admin.dashboard.queue")}
        description={t(props.locale, "signIn.pendingNotice")}
        actions={
          <LinkButton href="/admin/panel/users?status=pending" variant="secondary" size="small">
            {t(props.locale, "admin.dashboard.openUsers")}
          </LinkButton>
        }
      >
        <PendingQueue
          locale={props.locale}
          users={props.pending}
          csrf={props.csrf}
          selfId={props.selfId}
          activeAdmins={props.activeAdmins}
        />
      </Card>

      <Card
        title={t(props.locale, "admin.dashboard.recentAudit")}
        actions={
          <LinkButton href="/admin/panel/audit" variant="secondary" size="small">
            {t(props.locale, "admin.nav.audit")}
          </LinkButton>
        }
      >
        <AuditFeed
          locale={props.locale}
          rows={props.audit}
          empty={t(props.locale, "admin.dashboard.noAudit")}
          compact
        />
      </Card>
    </AdminPage>
  );
}
