import { Hono, type MiddlewareHandler } from "hono";
import { HTTPException } from "hono/http-exception";
import { ZodError } from "zod";
import { ApiAuthError } from "./api-auth";
import { getAuth, MCP_SCOPES } from "./auth";
import { createDb } from "./db";
import { apiResource, baseUrl, type AppBindings } from "./env";
import { ToolError } from "./lib/errors";
import { jsonError } from "./lib/http";
import { securityHeaders } from "./lib/security";
import { getMcpRoute } from "./mcp";
import { authRateLimit } from "./middleware/auth-rate-limit";
import { accountRoutes } from "./routes/account";
import { adminRoutes } from "./routes/admin";
import { adminPanelRoutes } from "./routes/admin-panel";
import { pageRoutes } from "./routes/pages";
import { spaAuthRoutes } from "./routes/spa-auth";
import { syncRoutes } from "./routes/sync";

const app = new Hono<AppBindings>();

app.use("*", securityHeaders);

// Bind the Drizzle client once per request. The URL is cached by `createDb`,
// so the Neon fetch wrapper is shared within the isolate.
app.use("*", async (c, next) => {
  if (!c.env.DB) c.env.DB = createDb(c.env.DATABASE_URL);
  await next();
});

// Durable brute-force protection for Better Auth's own endpoints. SSR forms
// have their own checks in `routes/pages.tsx` so they can render a localized
// page, but both share the same database keys for sign-in.
app.use(
  "/api/auth/sign-in/*",
  authRateLimit("login", { email: true }),
);
app.use("/api/auth/sign-up/*", authRateLimit("register"));
app.use(
  "/api/auth/oauth2/token",
  authRateLimit("token", { tokenFields: ["refresh_token", "code"] }),
);
app.use(
  "/api/auth/spa/refresh",
  authRateLimit("token", { tokenFields: ["refresh_token"] }),
);
app.use("/api/auth/spa/exchange", authRateLimit("token", { tokenFields: ["code"] }));
app.use("/admin/bootstrap", authRateLimit("bootstrap"));

/** The SPA is the only cross-origin caller. */
const cors: MiddlewareHandler<AppBindings> = async (c, next) => {
  c.header("Vary", "Origin");
  const origin = c.req.header("origin");
  if (origin && origin === c.env.APP_ORIGIN) {
    c.header("Access-Control-Allow-Origin", origin);
    c.header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS");
    c.header("Access-Control-Allow-Headers", "Authorization, Content-Type");
    c.header("Access-Control-Max-Age", "86400");
  }
  if (c.req.method === "OPTIONS") return c.body(null, 204);
  await next();
};

for (const path of ["/api/sync", "/api/sync/*", "/api/auth/spa/*"]) {
  app.use(path, cors);
}

app.get("/health", (c) => c.json({ ok: true, service: "gymlog-api" }));

app.get("/.well-known/oauth-protected-resource/api", (c) =>
  c.json({
    resource: apiResource(c.env),
    authorization_servers: [`${baseUrl(c.env)}/api/auth`],
    bearer_methods_supported: ["header"],
    scopes_supported: [...MCP_SCOPES],
  }),
);

app.all("/.well-known/*", (c) => getAuth(c.env).handler(c.req.raw));
app.route("/api/auth/spa", spaAuthRoutes);
app.all("/api/auth/*", (c) => getAuth(c.env).handler(c.req.raw));
app.route("/api/sync", syncRoutes);
app.get("/admin", (c) => {
  const lang = c.req.query("lang");
  return c.redirect(`/admin/panel${lang === "ru" || lang === "en" ? `?lang=${lang}` : ""}`);
});
app.route("/admin/panel", adminPanelRoutes);
app.route("/admin", adminRoutes);
app.route("/account", accountRoutes);
app.all("/mcp", (c) => getMcpRoute(getAuth(c.env), c.env)(c.req.raw));
app.route("/", pageRoutes);

app.notFound((c) => jsonError(c, 404, "NOT_FOUND", "Route not found."));

app.onError((error, c) => {
  if (error instanceof ApiAuthError) {
    if (error.challenge) c.header("WWW-Authenticate", error.challenge);
    return jsonError(
      c,
      error.status,
      error.status === 403 ? "FORBIDDEN" : "UNAUTHORIZED",
      error.message,
    );
  }
  if (error instanceof ToolError) {
    const status =
      error.code === "WORKOUT_ID_CONFLICT" || error.code === "SET_ID_CONFLICT" ? 409 : 400;
    return jsonError(c, status, error.code, error.message);
  }
  if (error instanceof ZodError) {
    return jsonError(
      c,
      400,
      "INVALID_INPUT",
      error.issues.map((issue) => `${issue.path.join(".")}: ${issue.message}`).join("; "),
    );
  }
  if (error instanceof HTTPException) return error.getResponse();

  console.error("gymlog-api error", error);
  return jsonError(c, 500, "INTERNAL", "Internal server error.");
});

export default app;
