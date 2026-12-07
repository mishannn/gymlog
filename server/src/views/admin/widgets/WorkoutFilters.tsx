import { t, type Locale } from "../../../i18n";
import { Field } from "../../components/Field";
import { FilterForm } from "../../components/FilterForm";

export function WorkoutFilters(props: {
  locale: Locale;
  filters: { email: string; date: string; id: string; status: string };
}) {
  return (
    <FilterForm action="/admin/panel/workouts" locale={props.locale} resetHref="/admin/panel/workouts">
      <Field id="email" label={t(props.locale, "admin.workouts.emailFilter")}>
        <input
          id="email"
          name="email"
          type="search"
          value={props.filters.email}
          placeholder="user@example.com"
        />
      </Field>
      <Field id="date" label={t(props.locale, "admin.workouts.dateFilter")}>
        <input id="date" name="date" type="date" value={props.filters.date} />
      </Field>
      <Field id="id" label={t(props.locale, "admin.workouts.idFilter")}>
        <input id="id" name="id" type="search" value={props.filters.id} />
      </Field>
      <Field id="wstatus" label={t(props.locale, "admin.workouts.statusFilter")}>
        <select id="wstatus" name="status">
          <option value="" selected={!props.filters.status}>
            {t(props.locale, "common.all")}
          </option>
          <option value="active" selected={props.filters.status === "active"}>
            {t(props.locale, "admin.workouts.active")}
          </option>
          <option value="deleted" selected={props.filters.status === "deleted"}>
            {t(props.locale, "admin.workouts.deleted")}
          </option>
        </select>
      </Field>
    </FilterForm>
  );
}
