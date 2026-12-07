import { t, type Locale } from "../../../i18n";
import { AdminPage } from "../AdminPage";
import { Card } from "../../components/Card";
import { formatDay } from "../../lib/format";
import type { AdminAuditView, AdminExerciseView, AdminWorkoutView } from "../types";
import { AuditFeed } from "../widgets/AuditFeed";
import { WorkoutExercises } from "../widgets/WorkoutExercises";
import { WorkoutSummary } from "../widgets/WorkoutSummary";

export function AdminWorkoutPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  workout: AdminWorkoutView;
  exercises: AdminExerciseView[];
  audit: AdminAuditView[];
}) {
  return (
    <AdminPage
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      title={t(props.locale, "admin.workout.heading")}
      documentTitle={`${t(props.locale, "admin.workout.heading")} · ${props.workout.date}`}
      subtitle={formatDay(props.locale, props.workout.date)}
      back={{ href: "/admin/panel/workouts", label: t(props.locale, "admin.workout.back") }}
      notice={props.notice}
    >
      <div class="split">
        <div>
          <WorkoutExercises
            locale={props.locale}
            exercises={props.exercises}
            deleted={Boolean(props.workout.deletedAt)}
          />
          <Card title={t(props.locale, "admin.workout.audit")}>
            <AuditFeed
              locale={props.locale}
              rows={props.audit}
              empty={t(props.locale, "admin.workout.noAudit")}
              compact
            />
          </Card>
        </div>
        <WorkoutSummary locale={props.locale} workout={props.workout} csrf={props.csrf} />
      </div>
    </AdminPage>
  );
}
