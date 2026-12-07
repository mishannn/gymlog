import { t, type Locale } from "../../../i18n";
import type { UserState } from "../../../lib/approval";
import { Badge } from "../../components/Badge";
import { userStatusKey, userStatusTone } from "../status";

export function UserStatusBadge(props: { state: UserState; locale: Locale }) {
  return (
    <Badge tone={userStatusTone(props.state)} dot>
      {t(props.locale, userStatusKey(props.state))}
    </Badge>
  );
}

export function WorkoutStatusBadge(props: { deleted: boolean; locale: Locale }) {
  return (
    <Badge tone={props.deleted ? "deleted" : "approved"} dot>
      {t(props.locale, props.deleted ? "admin.workouts.deleted" : "admin.workouts.active")}
    </Badge>
  );
}
