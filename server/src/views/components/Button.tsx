import type { Child } from "hono/jsx";

export type ButtonVariant = "primary" | "secondary" | "danger";
export type ButtonSize = "default" | "small";

function buttonClass(variant: ButtonVariant, size: ButtonSize, extra?: string) {
  const classes = ["button"];
  if (variant !== "primary") classes.push(variant);
  if (size === "small") classes.push("small");
  if (extra) classes.push(extra);
  return classes.join(" ");
}

export function LinkButton(props: {
  href: string;
  variant?: ButtonVariant;
  size?: ButtonSize;
  disabled?: boolean;
  class?: string;
  title?: string;
  children: Child;
}) {
  const className = buttonClass(props.variant ?? "primary", props.size ?? "default", props.class);
  if (props.disabled) {
    return (
      <span class={`${className} is-disabled`} aria-disabled="true">
        {props.children}
      </span>
    );
  }
  return (
    <a class={className} href={props.href} title={props.title}>
      {props.children}
    </a>
  );
}

export function SubmitButton(props: {
  variant?: ButtonVariant;
  size?: ButtonSize;
  disabled?: boolean;
  class?: string;
  title?: string;
  name?: string;
  value?: string;
  children: Child;
}) {
  return (
    <button
      class={buttonClass(props.variant ?? "primary", props.size ?? "default", props.class)}
      type="submit"
      disabled={props.disabled}
      title={props.title}
      name={props.name}
      value={props.value}
    >
      {props.children}
    </button>
  );
}
