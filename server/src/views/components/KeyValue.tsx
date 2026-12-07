import type { Child } from "hono/jsx";

export interface KeyValueItem {
  label: Child;
  value: Child;
  class?: string;
}

export function KeyValueList(props: { items: KeyValueItem[] }) {
  return (
    <dl class="kv">
      {props.items.map((item) => (
        <>
          <dt>{item.label}</dt>
          <dd class={item.class}>{item.value}</dd>
        </>
      ))}
    </dl>
  );
}
