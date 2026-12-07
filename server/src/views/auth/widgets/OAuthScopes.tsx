import { scopeLabel, type Locale } from "../../../i18n";

export function OAuthScopes(props: { locale: Locale; scopes: string[] }) {
  return (
    <ul class="scopes">
      {props.scopes.map((scope) => (
        <li>
          <span class="scope-pair">
            <span>{scopeLabel(props.locale, scope)}</span>
            <code>{scope}</code>
          </span>
        </li>
      ))}
    </ul>
  );
}
