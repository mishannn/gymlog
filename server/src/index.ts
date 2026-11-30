import { Hono, type MiddlewareHandler } from "hono";
import { ZodError } from "zod";
import type { AppBindings } from "./env";
import { getAuth } from "./auth-instance";
import { adminRoutes } from "./routes/admin";
import { pageRoutes } from "./routes/pages";
import { syncRoutes } from "./routes/sync";
import { createMcpRoute } from "./mcp";
import { spaAuthRoutes } from "./routes/spa-auth";

const app = new Hono<AppBindings>();

const corsAllowlist: MiddlewareHandler<AppBindings> = async (c, next) => {
  const origin = c.req.header("origin");
  if (origin && origin === c.env.APP_ORIGIN) {
    c.header("Access-Control-Allow-Origin", origin);
    c.header("Vary", "Origin");
    c.header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS");
    c.header("Access-Control-Allow-Headers", "Authorization, Content-Type");
    c.header("Access-Control-Max-Age", "86400");
  }
  if (c.req.method === "OPTIONS") return c.body(null, 204);
  await next();
};

app.use("/api/sync", corsAllowlist);
app.use("/api/sync/*", corsAllowlist);
app.use("/api/auth/spa/*", corsAllowlist);

app.get("/", (c) =>
  c.html(
    `<!doctype html><html lang="ru"><meta charset="utf-8"><title>Gymlog API</title><body style="font:16px system-ui;padding:40px;max-width:640px;margin:auto"><h1>Gymlog API</h1><p>MCP: <code>/mcp</code> · Sync: <code>/api/sync</code> · Auth: <code>/api/auth</code></p><p><a href="/health">/health</a></p></body></html>`,
  ),
);

app.get("/health", (c) => c.json({ ok: true, service: "gymlog-api" }));

app.get("/.well-known/oauth-protected-resource/api", (c) =>
  c.json({
    resource: c.env.API_RESOURCE,
    authorization_servers: [`${c.env.BETTER_AUTH_URL.replace(/\/+$/, "")}/api/auth`],
    bearer_methods_supported: ["header"],
    scopes_supported: ["gymlog:read", "gymlog:write"],
  }),
);

app.all("/.well-known/*", async (c) => getAuth(c.env).handler(c.req.raw));
app.route("/api/auth/spa", spaAuthRoutes);
app.all("/api/auth/*", async (c) => getAuth(c.env).handler(c.req.raw));
app.route("/api/sync", syncRoutes);
app.route("/admin", adminRoutes);
app.route("/", pageRoutes);

app.all("/mcp", async (c) => {
  const auth = getAuth(c.env);
  const handler = createMcpRoute(auth, c.env);
  return handler(c.req.raw);
});

app.notFound((c) => c.json({ ok: false, error: { code: "NOT_FOUND", message: "Маршрут не найден." } }, 404));

app.onError((error, c) => {
  if (error instanceof ZodError) {
    return c.json(
      {
        ok: false,
        error: {
          code: "INVALID_INPUT",
          message: error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`).join("; "),
        },
      },
      400,
    );
  }
  console.error("gymlog-api error", error);
  return c.json({ ok: false, error: { code: "INTERNAL", message: "Внутренняя ошибка сервера." } }, 500);
});

export default app;
