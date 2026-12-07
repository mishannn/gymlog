import type { Child } from "hono/jsx";
import type { Locale } from "../../i18n";
import { AdminLayout } from "./AdminLayout";
import { PageHeader } from "../components/PageHeader";
import { AdminNotice } from "./widgets/AdminNotice";

export function AdminPage(props: {
  locale: Locale;
  currentPath?: string;
  email: string;
  csrf: string;
  title: string;
  documentTitle?: string;
  subtitle?: Child;
  back?: { href: string; label: string };
  actions?: Child;
  notice?: string | null;
  children: Child;
}) {
  return (
    <AdminLayout
      title={props.documentTitle ?? props.title}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.email}
      csrf={props.csrf}
    >
      <PageHeader
        title={props.title}
        subtitle={props.subtitle}
        back={props.back}
        actions={props.actions}
      />
      <AdminNotice locale={props.locale} notice={props.notice} />
      {props.children}
    </AdminLayout>
  );
}
