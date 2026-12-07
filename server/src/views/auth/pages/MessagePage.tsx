import { t, type Locale } from "../../../i18n";
import { AuthLayout } from "../../layouts/AuthLayout";
import { LinkButton } from "../../components/Button";
import { AuthHeading } from "../widgets/AuthHeading";

export function MessagePage(props: {
  title: string;
  message: string;
  locale: Locale;
  currentPath?: string;
  noindex?: boolean;
}) {
  return (
    <AuthLayout
      title={props.title}
      locale={props.locale}
      currentPath={props.currentPath}
      noindex={props.noindex}
    >
      <AuthHeading eyebrow="Gymlog" title={props.title} description={props.message} />
      <LinkButton href="/">{t(props.locale, "message.home")}</LinkButton>
    </AuthLayout>
  );
}
