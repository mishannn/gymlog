import { t, type Locale } from "../../../i18n";
import { AdminPage } from "../AdminPage";
import { Card } from "../../components/Card";
import { EmptyState } from "../../components/EmptyState";
import { Pagination } from "../../components/Pagination";
import { pageHref } from "../../lib/format";
import type { AdminWorkoutView } from "../types";
import { WorkoutFilters } from "../widgets/WorkoutFilters";
import { WorkoutsTable } from "../widgets/WorkoutsTable";

export function AdminWorkoutsPage(props: {
  locale: Locale;
  currentPath: string;
  email: string;
  csrf: string;
  notice?: string | null;
  workouts: AdminWorkoutView[];
  filters: { email: string; date: string; id: string; status: string };
  page: number;
  pages: number;
  total: number;
}) {
  return (
    <AdminPage
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
      title={t(props.locale, "admin.workouts.heading")}
      subtitle={t(props.locale, "admin.workouts.subtitle")}
      notice={props.notice}
    >
      <Card>
        <WorkoutFilters locale={props.locale} filters={props.filters} />
        {props.workouts.length ? (
          <>
            <WorkoutsTable
              locale={props.locale}
              workouts={props.workouts}
              csrf={props.csrf}
            />
            <Pagination
              locale={props.locale}
              page={props.page}
              pages={props.pages}
              total={props.total}
              href={(page) =>
                pageHref(
                  "/admin/panel/workouts",
                  {
                    email: props.filters.email,
                    date: props.filters.date,
                    id: props.filters.id,
                    status: props.filters.status,
                  },
                  page,
                )
              }
            />
          </>
        ) : (
          <EmptyState>{t(props.locale, "admin.workouts.empty")}</EmptyState>
        )}
      </Card>
    </AdminPage>
  );
}
