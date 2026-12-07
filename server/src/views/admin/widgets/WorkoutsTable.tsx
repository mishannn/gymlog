import { t, type Locale } from "../../../i18n";
import { LinkButton, SubmitButton } from "../../components/Button";
import { PostForm } from "../../components/PostForm";
import { Table } from "../../components/Table";
import { formatDay } from "../../lib/format";
import type { AdminWorkoutView } from "../types";
import { UserIdentity } from "./UserIdentity";
import { WorkoutStatusBadge } from "./StatusBadges";

export function WorkoutsTable(props: {
  locale: Locale;
  workouts: AdminWorkoutView[];
  csrf: string;
}) {
  return (
    <Table
      class="workouts-table"
      head={[
        t(props.locale, "admin.workouts.workout"),
        t(props.locale, "admin.workouts.user"),
        t(props.locale, "admin.workouts.note"),
        t(props.locale, "common.status"),
        t(props.locale, "common.actions"),
      ]}
    >
      {props.workouts.map((workout) => {
        const detailHref = `/admin/panel/workouts/${workout.id}`;
        return (
          <tr>
            <td>
              <a class="table-link" href={detailHref}>
                <time datetime={workout.date}>{formatDay(props.locale, workout.date)}</time>
              </a>
              <div class="sub mono">
                <code>{workout.id}</code>
              </div>
            </td>
            <td>
              <UserIdentity name={workout.userName} email={workout.userEmail} size="small" />
            </td>
            <td class="note-cell">{workout.note || <span class="muted">—</span>}</td>
            <td>
              <WorkoutStatusBadge deleted={Boolean(workout.deletedAt)} locale={props.locale} />
            </td>
            <td>
              <div class="row-actions">
                <LinkButton href={detailHref} variant="secondary" size="small">
                  {t(props.locale, "admin.workouts.open")}
                </LinkButton>
                {workout.deletedAt ? (
                  <PostForm
                    action={`${detailHref}/restore`}
                    csrf={props.csrf}
                    locale={props.locale}
                  >
                    <SubmitButton size="small">
                      {t(props.locale, "admin.workouts.restore")}
                    </SubmitButton>
                  </PostForm>
                ) : (
                  <PostForm
                    action={`${detailHref}/delete`}
                    csrf={props.csrf}
                    locale={props.locale}
                  >
                    <SubmitButton variant="danger" size="small">
                      {t(props.locale, "admin.workouts.delete")}
                    </SubmitButton>
                  </PostForm>
                )}
              </div>
            </td>
          </tr>
        );
      })}
    </Table>
  );
}
