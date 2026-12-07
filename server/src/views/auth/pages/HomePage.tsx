import { t, type Locale } from "../../../i18n";
import { AuthLayout } from "../../layouts/AuthLayout";
import { LinkButton } from "../../components/Button";
import { AuthHeading } from "../widgets/AuthHeading";

export function HomePage(props: { locale: Locale; currentPath?: string; homeUrl?: string }) {
  return (
    <AuthLayout title="Gymlog API" locale={props.locale} currentPath={props.currentPath}>
      <AuthHeading
        eyebrow="Gymlog API"
        title={t(props.locale, "home.description")}
        description={
          <>
            MCP: <code>/mcp</code> · Sync: <code>/api/sync</code> · Auth: <code>/api/auth</code>
          </>
        }
      />
      <div class="button-row">
        {props.homeUrl ? (
          <LinkButton href={props.homeUrl}>{t(props.locale, "common.openApp")}</LinkButton>
        ) : null}
        <LinkButton
          href="/sign-in"
          variant={props.homeUrl ? "secondary" : "primary"}
        >
          {t(props.locale, "signIn.submit")}
        </LinkButton>
        <LinkButton href="/health" variant="secondary">
          /health
        </LinkButton>
      </div>
    </AuthLayout>
  );
}
