import { isAdminRole } from "../../../lib/approval";
import { t, type Locale } from "../../../i18n";
import { Badge } from "../../components/Badge";
import { Card } from "../../components/Card";
import { KeyValueList } from "../../components/KeyValue";
import { formatDate } from "../../lib/format";
import { userStatusTone } from "../../lib/user-status";
import { accountStatusLabel, approvalKey, approvalTone } from "../status";
import type { AccountProfileView } from "../types";

export function ProfileCard(props: { locale: Locale; profile: AccountProfileView }) {
  return (
    <Card
      title={t(props.locale, "account.profile")}
      description={t(props.locale, "account.profile.description")}
      actions={
        <Badge tone={userStatusTone(props.profile.state)} dot>
          {accountStatusLabel(props.locale, props.profile.state)}
        </Badge>
      }
    >
      <KeyValueList
        items={[
          { label: t(props.locale, "common.email"), value: props.profile.email },
          { label: t(props.locale, "common.name"), value: props.profile.name },
          {
            label: t(props.locale, "common.role"),
            value: isAdminRole(props.profile.role)
              ? t(props.locale, "account.role.admin")
              : t(props.locale, "account.role.user"),
          },
          {
            label: t(props.locale, "common.created"),
            value: formatDate(props.locale, props.profile.createdAt),
          },
          {
            label: t(props.locale, "account.approval"),
            value: (
              <Badge tone={approvalTone(props.profile.state)} dot>
                {t(props.locale, approvalKey(props.profile.state))}
              </Badge>
            ),
          },
        ]}
      />
    </Card>
  );
}
