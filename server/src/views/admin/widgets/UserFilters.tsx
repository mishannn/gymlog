import { t, type Locale } from "../../../i18n";
import type { UserState } from "../../../lib/approval";
import { Field } from "../../components/Field";
import { FilterForm } from "../../components/FilterForm";
import { userStatusKey } from "../status";

const STATUSES: UserState[] = ["pending", "approved", "rejected", "banned", "admin"];

export function UserFilters(props: { locale: Locale; q: string; status: string }) {
  return (
    <FilterForm action="/admin/panel/users" locale={props.locale} resetHref="/admin/panel/users">
      <Field id="q" label={t(props.locale, "common.search")}>
        <input
          id="q"
          name="q"
          type="search"
          value={props.q}
          placeholder={t(props.locale, "admin.users.searchPlaceholder")}
        />
      </Field>
      <Field id="status" label={t(props.locale, "admin.users.statusFilter")}>
        <select id="status" name="status">
          <option value="" selected={!props.status}>
            {t(props.locale, "common.all")}
          </option>
          {STATUSES.map((status) => (
            <option value={status} selected={props.status === status}>
              {t(props.locale, userStatusKey(status))}
            </option>
          ))}
        </select>
      </Field>
    </FilterForm>
  );
}
