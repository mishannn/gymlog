import { t, type Locale } from "../../../i18n";
import { AdminPage } from "../AdminPage";
import { Card } from "../../components/Card";
import { EmptyState } from "../../components/EmptyState";
import { Pagination } from "../../components/Pagination";
import { pageHref } from "../../lib/format";
import type { AdminUserView } from "../types";
import { UserFilters } from "../widgets/UserFilters";
import { UsersTable } from "../widgets/UsersTable";

export function AdminUsersPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  users: AdminUserView[];
  q: string;
  status: string;
  page: number;
  pages: number;
  total: number;
  selfId: string;
  activeAdmins: number;
}) {
  return (
    <AdminPage
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      title={t(props.locale, "admin.users.heading")}
      subtitle={t(props.locale, "admin.users.subtitle")}
      notice={props.notice}
    >
      <Card>
        <UserFilters locale={props.locale} q={props.q} status={props.status} />
        {props.users.length ? (
          <>
            <UsersTable
              locale={props.locale}
              users={props.users}
              csrf={props.csrf}
              selfId={props.selfId}
              activeAdmins={props.activeAdmins}
            />
            <Pagination
              locale={props.locale}
              page={props.page}
              pages={props.pages}
              total={props.total}
              href={(page) =>
                pageHref("/admin/panel/users", { q: props.q, status: props.status }, page)
              }
            />
          </>
        ) : (
          <EmptyState>{t(props.locale, "admin.users.empty")}</EmptyState>
        )}
      </Card>
    </AdminPage>
  );
}
