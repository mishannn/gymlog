import { t, type Locale } from "../../../i18n";
import { Table } from "../../components/Table";
import { formatDate } from "../../lib/format";
import type { AdminUserView } from "../types";
import { UserActions } from "./UserActions";
import { UserIdentity } from "./UserIdentity";
import { UserStatusBadge } from "./StatusBadges";

export function UsersTable(props: {
  locale: Locale;
  users: AdminUserView[];
  csrf: string;
  selfId: string;
  activeAdmins: number;
}) {
  return (
    <Table
      class="users-table"
      head={[
        t(props.locale, "admin.users.user"),
        t(props.locale, "common.role"),
        t(props.locale, "common.status"),
        t(props.locale, "common.created"),
        t(props.locale, "admin.users.actions"),
      ]}
    >
      {props.users.map((user) => (
        <tr>
          <td>
            <UserIdentity name={user.name} email={user.email} />
          </td>
          <td class="nowrap">
            <span class={user.state === "admin" ? "role-pill admin" : "role-pill"}>
              {user.role ?? "user"}
            </span>
          </td>
          <td>
            <UserStatusBadge state={user.state} locale={props.locale} />
            {user.state === "banned" && user.banReason ? (
              <div class="sub ban-reason">{user.banReason}</div>
            ) : null}
          </td>
          <td class="nowrap meta">
            {user.createdAt === null ? "—" : formatDate(props.locale, user.createdAt)}
          </td>
          <td>
            <UserActions
              user={user}
              locale={props.locale}
              csrf={props.csrf}
              selfId={props.selfId}
              activeAdmins={props.activeAdmins}
              showDelete
            />
          </td>
        </tr>
      ))}
    </Table>
  );
}
