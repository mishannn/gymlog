import type { Child } from "hono/jsx";

export function AuthHeading(props: {
  eyebrow?: Child;
  title: Child;
  description?: Child;
}) {
  return (
    <>
      {props.eyebrow !== undefined ? <p class="eyebrow">{props.eyebrow}</p> : null}
      <h1>{props.title}</h1>
      {props.description !== undefined ? <p class="lede">{props.description}</p> : null}
    </>
  );
}
