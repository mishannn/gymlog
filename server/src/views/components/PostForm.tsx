import type { Child } from "hono/jsx";
import type { Locale } from "../../i18n";

export function PostForm(props: {
  action: string;
  csrf: string;
  locale: Locale;
  class?: string;
  children: Child;
}) {
  return (
    <form class={props.class ?? "inline-form"} method="post" action={props.action}>
      <input type="hidden" name="csrf" value={props.csrf} />
      <input type="hidden" name="lang" value={props.locale} />
      {props.children}
    </form>
  );
}
