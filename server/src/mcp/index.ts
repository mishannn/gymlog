import { requireMcpAuth } from "@better-auth/mcp";
import { createInsufficientScopeError } from "better-auth/oauth2";
import { createMcpHandler, McpServer } from "@modelcontextprotocol/server";
import { MCP_SCOPES, SCOPES, type GymlogAuth } from "../auth";
import { mcpResource, type AppBindings } from "../env";
import { createDb } from "../db";
import { registerGymlogTools, type ToolContext } from "./tools";

const WRITE_TOOLS = new Set([
  "log_workout",
  "append_sets",
  "update_set",
  "delete_set",
  "delete_workout",
  "create_custom_exercise",
  "set_profile",
  "undo_last_change",
]);

async function requiredScopeForRequest(request: Request): Promise<string | null> {
  if (request.method !== "POST") return null;
  let body: unknown;
  try {
    body = await request.clone().json();
  } catch {
    return null;
  }
  const messages = Array.isArray(body) ? body : [body];
  let needsRead = false;
  for (const message of messages) {
    if (!message || typeof message !== "object") continue;
    const method = (message as { method?: unknown }).method;
    if (method === "tools/list") needsRead = true;
    if (method === "tools/call") {
      const name = (message as { params?: { name?: unknown } }).params?.name;
      if (typeof name === "string" && WRITE_TOOLS.has(name)) return SCOPES.write;
      needsRead = true;
    }
  }
  return needsRead ? SCOPES.read : null;
}

export function createMcpRoute(auth: GymlogAuth, env: AppBindings["Bindings"]) {
  const handler = createMcpHandler(
    (requestContext) => {
      const authInfo = requestContext.authInfo;
      const userId = String(authInfo?.extra?.userId ?? "");
      const db = createDb(env.DB);
      const server = new McpServer(
        { name: "gymlog", version: "0.1.0" },
        {
          instructions:
            "Gymlog workout diary. Start with get_exercise_facets or get_context, then search and write. All write tools require request_id.",
        },
      );
      if (!userId) {
        // The MCP endpoint never reaches the factory without verified auth.
        throw new Error("MCP request without user identity");
      }
      const scopes = new Set(
        authInfo?.scopes ?? String((authInfo?.extra?.scope as string | undefined) ?? "").split(" "),
      );
      const ctx: ToolContext = {
        db,
        userId,
        clientId: authInfo?.clientId ?? null,
        scopes,
      };
      registerGymlogTools(server, ctx);
      return server;
    },
    { responseMode: "json", legacy: "stateless" },
  );

  return requireMcpAuth(
    auth,
    async (request, claims) => {
      const scope = typeof claims.scope === "string" ? claims.scope.split(" ") : [];
      const required = await requiredScopeForRequest(request);
      if (required && !scope.includes(required)) {
        throw createInsufficientScopeError(
          [required],
          `Missing required scope ${required}`,
        );
      }
      return handler.fetch(request, {
        authInfo: {
          token: "",
          clientId: String(claims.client_id ?? claims.azp ?? "unknown"),
          scopes: scope,
          expiresAt: typeof claims.exp === "number" ? claims.exp : undefined,
          extra: { userId: claims.sub, scope, claims },
        },
      });
    },
    {
      resource: mcpResource(env),
      challengeScopes: [...MCP_SCOPES],
    },
  );
}

const routes = new WeakMap<GymlogAuth, ReturnType<typeof createMcpRoute>>();

/** The MCP handler is expensive to build; one per auth instance is enough. */
export function getMcpRoute(auth: GymlogAuth, env: AppBindings["Bindings"]) {
  let route = routes.get(auth);
  if (!route) {
    route = createMcpRoute(auth, env);
    routes.set(auth, route);
  }
  return route;
}
