import type { Locale } from "../../../i18n";
import { Notice } from "../../components/Notice";
import { noticeFor } from "../status";

export function AdminNotice(props: { locale: Locale; notice?: string | null }) {
  const view = noticeFor(props.locale, props.notice);
  if (!view) return null;
  return <Notice tone={view.tone}>{view.text}</Notice>;
}
