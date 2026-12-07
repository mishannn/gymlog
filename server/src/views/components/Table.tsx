import type { Child } from "hono/jsx";

export function Table(props: { head: Child[]; class?: string; children: Child }) {
  return (
    <div class="table-box">
      <table class={props.class}>
        <thead>
          <tr>
            {props.head.map((cell) => (
              <th scope="col">{cell}</th>
            ))}
          </tr>
        </thead>
        <tbody>{props.children}</tbody>
      </table>
    </div>
  );
}
