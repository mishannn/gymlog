import { t, type Locale } from "../../../i18n";
import { PostForm } from "../../components/PostForm";
import { SubmitButton } from "../../components/Button";
import { Card } from "../../components/Card";
import { KeyValueList } from "../../components/KeyValue";
import { formatDay, formatWhen } from "../../lib/format";
import type { AdminWorkoutView } from "../types";
import { WorkoutStatusBadge } from "./StatusBadges";

export function WorkoutSummary(props: {
  locale: Locale;
  workout: AdminWorkoutView;
  csrf: string;
}) {
  const deleted = Boolean(props.workout.deletedAt);
  const items = [
    {
      label: "ID",
      value: <code>{props.workout.id}</code>,
      class: "mono",
    },
    {
      label: t(props.locale, "admin.workout.owner"),
      value: (
        <>
          <div>{props.workout.userName}</div>
          <div class="sub">{props.workout.userEmail}</div>
        </>
      ),
    },
    {
      label: t(props.locale, "common.date"),
      value: (
        <time datetime={props.workout.date}>
          {formatDay(props.locale, props.workout.date)}
        </time>
      ),
    },
    {
      label: t(props.locale, "admin.workouts.note"),
      value: props.workout.note || "—",
    },
    {
      label: t(props.locale, "common.status"),
      value: <WorkoutStatusBadge deleted={deleted} locale={props.locale} />,
    },
    ...(props.workout.deletedAt
      ? [
          {
            label: t(props.locale, "admin.workout.deletedAt"),
            value: formatWhen(props.locale, props.workout.deletedAt),
          },
        ]
      : []),
    {
      label: t(props.locale, "common.created"),
      value: formatWhen(props.locale, props.workout.createdAt),
    },
  ];

  return (
    <Card title={t(props.locale, "admin.workouts.workout")} class="workout-summary">
      <KeyValueList items={items} />
      <p class="meta workout-hint">
        {deleted
          ? t(props.locale, "admin.workout.restoreHint")
          : t(props.locale, "admin.workout.deleteHint")}
      </p>
      <PostForm
        action={`/admin/panel/workouts/${props.workout.id}/${deleted ? "restore" : "delete"}`}
        csrf={props.csrf}
        locale={props.locale}
        class="workout-action-form"
      >
        <SubmitButton variant={deleted ? "primary" : "danger"}>
          {deleted
            ? t(props.locale, "admin.workouts.restore")
            : t(props.locale, "admin.workouts.delete")}
        </SubmitButton>
      </PostForm>
    </Card>
  );
}
