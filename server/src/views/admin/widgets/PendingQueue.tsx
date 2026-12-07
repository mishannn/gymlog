import { t, type Locale } from "../../../i18n";
import { EmptyState } from "../../components/EmptyState";
import { formatWhen } from "../../lib/format";
import type { AdminUserView } from "../types";
import { UserActions } from "./UserActions";
import { UserIdentity } from "./UserIdentity";

export function PendingQueue(props: {
  locale: Locale;
  users: AdminUserView[];
  csrf: string;
  selfId: string;
  activeAdmins: number;
}) {
  if (!props.users.length) {
    return <EmptyState>{t(props.locale, "admin.dashboard.noPending")}</EmptyState>;
  }
  return (
    <div class="queue-list">
      {props.users.map((user) => (
        <article class="queue-item">
          <div class="queue-main">
            <UserIdentity name={user.name} email={user.email} />
            <span class="queue-when">
              {t(props.locale, "common.created")}:{" "}
              {formatWhen(props.locale, user.requestedAt ?? user.createdAt)}
            </span>
          </div>
          <div class="queue-actions">
            <UserActions
              user={user}
              locale={props.locale}
              csrf={props.csrf}
              selfId={props.selfId}
              activeAdmins={props.activeAdmins}
            />
          </div>
        </article>
      ))}
    </div>
  );
}
