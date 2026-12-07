import { isAdminRole } from "../../../lib/approval";
import { t, type Locale } from "../../../i18n";
import { Notice } from "../../components/Notice";
import { PageHeader } from "../../components/PageHeader";
import { Stack } from "../../components/Stack";
import { AccountLayout } from "../AccountLayout";
import { accountNoticeFor } from "../status";
import type { AccountProfileView } from "../types";
import { DeleteAccountCard } from "../widgets/DeleteAccountCard";
import { PasswordCard } from "../widgets/PasswordCard";
import { ProfileCard } from "../widgets/ProfileCard";

export function AccountPage(props: {
  profile: AccountProfileView;
  lastAdmin: boolean;
  csrf: string;
  locale: Locale;
  currentPath?: string;
  homeUrl?: string;
  error?: string;
  notice?: string | null;
}) {
  const notice = accountNoticeFor(props.locale, props.notice);
  return (
    <AccountLayout
      title={t(props.locale, "account.title")}
      locale={props.locale}
      currentPath={props.currentPath}
      email={props.profile.email}
      csrf={props.csrf}
      homeUrl={props.homeUrl}
      isAdmin={isAdminRole(props.profile.role)}
    >
      <PageHeader
        title={t(props.locale, "account.heading")}
        subtitle={t(props.locale, "account.subtitle")}
      />
      {notice ? <Notice>{notice}</Notice> : null}
      {props.error ? <Notice tone="error">{props.error}</Notice> : null}

      <div class="split">
        <Stack>
          <ProfileCard locale={props.locale} profile={props.profile} />
          <PasswordCard locale={props.locale} csrf={props.csrf} />
        </Stack>
        <DeleteAccountCard
          locale={props.locale}
          csrf={props.csrf}
          email={props.profile.email}
          lastAdmin={props.lastAdmin}
        />
      </div>
    </AccountLayout>
  );
}
