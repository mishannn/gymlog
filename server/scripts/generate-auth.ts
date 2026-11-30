/**
 * Generates the Better Auth D1 migration from Better Auth's own schema
 * description. The Drizzle definitions in `src/db/auth-schema.ts` mirror the
 * generated SQL and must be updated by hand when plugins change.
 *
 * `@better-auth/cli` has no 1.7.x release on npm, so this script performs the
 * same job as `auth generate` using the public `getAuthTables()` API. Run it
 * after changing Better Auth plugins:
 *
 *   npm run auth:generate
 */
import { getAuthTables } from "better-auth/db";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { buildAuthOptions } from "../src/auth-options";

const options = buildAuthOptions({
  MCP_RESOURCE: "https://api.example.com/mcp",
  API_RESOURCE: "https://api.example.com/api",
  BETTER_AUTH_URL: "https://api.example.com",
  APP_ORIGIN: "https://mishannn.github.io",
  BETTER_AUTH_SECRET: "x".repeat(40),
});

type Field = {
  type: string;
  required?: boolean;
  unique?: boolean;
  fieldName?: string;
  defaultValue?: unknown;
  references?: { model: string; field: string; onDelete?: string };
};

const tables = getAuthTables(options as never) as Record<
  string,
  { modelName: string; fields: Record<string, Field>; indexes?: { fields: string[]; unique?: boolean; name?: string }[] }
>;

const order: string[] = [];
const visiting = new Set<string>();
const visited = new Set<string>();

function visit(name: string) {
  if (visited.has(name)) return;
  if (visiting.has(name)) return;
  visiting.add(name);
  const table = tables[name]!;
  for (const field of Object.values(table.fields)) {
    if (field.references && field.references.model !== name) visit(field.references.model);
  }
  visiting.delete(name);
  visited.add(name);
  order.push(name);
}
for (const name of Object.keys(tables)) visit(name);

function sqlType(type: string) {
  switch (type) {
    case "number":
    case "boolean":
    case "date":
      return "integer";
    case "json":
    case "string[]":
    case "number[]":
      return "text";
    default:
      return "text";
  }
}

function qi(name: string) {
  return `\`${name}\``;
}

const lines: string[] = [
  "-- Better Auth tables for D1.",
  "-- Generated from Better Auth's official schema description by",
  "-- scripts/generate-auth.ts; do not edit by hand.",
  "",
];

for (const name of order) {
  const table = tables[name]!;
  const columns: string[] = [`  ${qi("id")} text PRIMARY KEY NOT NULL`];
  const unique: Array<{ columns: string[]; name: string }> = [];
  for (const [key, field] of Object.entries(table.fields)) {
    const column = field.fieldName ?? key;
    let def = `  ${qi(column)} ${sqlType(field.type)}`;
    if (field.required) def += " NOT NULL";
    if (field.defaultValue === false) def += " DEFAULT 0";
    if (field.defaultValue === true) def += " DEFAULT 1";
    if (field.references) {
      def += ` REFERENCES ${qi(field.references.model)} (${qi(field.references.field)})`;
      if (field.references.onDelete) def += ` ON DELETE ${field.references.onDelete.toUpperCase()}`;
    }
    columns.push(def);
    if (field.unique) unique.push({ columns: [column], name: `${table.modelName}_${column}_unique` });
  }
  if (columns.length === 1) columns.push(`  ${qi("placeholder")} integer`);
  lines.push(`CREATE TABLE ${qi(table.modelName)} (\n${columns.join(",\n")}\n);`);
  for (const item of unique) {
    lines.push(
      `CREATE UNIQUE INDEX ${qi(item.name)} ON ${qi(table.modelName)} (${item.columns.map(qi).join(", ")});`,
    );
  }
  for (const item of table.indexes ?? []) {
    const columns = item.fields.map((field) => tables[name]!.fields[field]?.fieldName ?? field);
    const idxName = item.name ?? `${table.modelName}_${columns.join("_")}_idx`;
    lines.push(
      `CREATE ${item.unique ? "UNIQUE " : ""}INDEX ${qi(idxName)} ON ${qi(table.modelName)} (${columns.map(qi).join(", ")});`,
    );
  }
  lines.push("");
}

const output = fileURLToPath(new URL("../migrations/0001_better_auth.sql", import.meta.url));
writeFileSync(output, lines.join("\n"));
console.log(`Wrote ${output} (${order.length} tables)`);
