export function UserIdentity(props: {
  name: string;
  email: string;
  size?: "default" | "small";
}) {
  const words = props.name.trim().split(/\s+/).filter(Boolean);
  const initials =
    words
      .slice(0, 2)
      .map((word) => word[0]?.toUpperCase() ?? "")
      .join("") ||
    props.email[0]?.toUpperCase() ||
    "?";
  return (
    <div class={props.size === "small" ? "user-cell small" : "user-cell"}>
      <span class="avatar" aria-hidden="true">
        {initials}
      </span>
      <span class="user-cell-text">
        <strong>{props.name}</strong>
        <span class="sub" title={props.email}>
          {props.email}
        </span>
      </span>
    </div>
  );
}
