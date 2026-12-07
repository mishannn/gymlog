import { t, type Locale } from "../../../i18n";
import { Badge } from "../../components/Badge";
import { Card } from "../../components/Card";
import { EmptyState } from "../../components/EmptyState";
import { formatWeight } from "../../lib/format";
import type { AdminExerciseView } from "../types";
import { WorkoutStatusBadge } from "./StatusBadges";

export function WorkoutExercises(props: {
  locale: Locale;
  exercises: AdminExerciseView[];
  deleted: boolean;
}) {
  return (
    <Card
      title={t(props.locale, "admin.workout.exercises")}
      actions={<WorkoutStatusBadge deleted={props.deleted} locale={props.locale} />}
    >
      {props.exercises.length ? (
        props.exercises.map((exercise) => (
          <article class="exercise-card">
            <header class="exercise-head">
              <div class="exercise-title">
                <h3>{props.locale === "ru" ? exercise.nameRu : exercise.name}</h3>
                <p class="meta">
                  {exercise.name} · <code>{exercise.exerciseId}</code>
                </p>
              </div>
              <Badge title={`${exercise.sets.length} ${t(props.locale, "admin.workout.sets")}`}>
                {exercise.sets.length}
              </Badge>
            </header>
            {exercise.sets.length ? (
              <div class="set-table">
                <div class="set-row set-head">
                  <span>#</span>
                  <span>{t(props.locale, "admin.workout.weight")}</span>
                  <span>{t(props.locale, "admin.workout.reps")}</span>
                  <span />
                </div>
                {exercise.sets.map((set) => (
                  <div class={set.deletedAt ? "set-row deleted" : "set-row"}>
                    <span class="num set-position">{set.position}</span>
                    <span class="num">{formatWeight(props.locale, set.weight)} kg</span>
                    <span class="num">{set.reps}</span>
                    <span class="set-state">
                      {set.deletedAt ? (
                        <Badge tone="deleted">{t(props.locale, "admin.workout.setDeleted")}</Badge>
                      ) : null}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p class="meta">{t(props.locale, "admin.workout.noSets")}</p>
            )}
          </article>
        ))
      ) : (
        <EmptyState>{t(props.locale, "admin.workout.noExercises")}</EmptyState>
      )}
    </Card>
  );
}
