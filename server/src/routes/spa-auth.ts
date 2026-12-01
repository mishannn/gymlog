import type { Context } from "hono";
import { Hono } from "hono";
import type { ContentfulStatusCode } from "hono/utils/http-status";
import { z } from "zod";
import { getAuth } from "../auth";
import { baseUrl, type AppBindings } from "../env";

const exchangeSchema = z.object({
  code: z.string().min(1).max(5000),
  code_verifier: z.string().min(43).max(128),
  client_id: z.string().min(1).max(200),
  redirect_uri: z.string().min(1).max(2000),
});

const refreshSchema = z.object({
  refresh_token: z.string().min(1).max(5000),
  client_id: z.string().min(1).max(200),
});

export const spaAuthRoutes = new Hono<AppBindings>();

/**
 * PKCE token exchange on the Worker.
 *
 * The SPA is a public client and never holds a secret. These routes exist so
 * the browser does not depend on the authorization server's token endpoint
 * CORS policy; the Worker forwards the code/refresh token to Better Auth and
 * returns its response unchanged.
 */
async function forwardTokenRequest(c: Context<AppBindings>, form: URLSearchParams) {
  const response = await getAuth(c.env).handler(
    new Request(`${baseUrl(c.env)}/api/auth/oauth2/token`, {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    }),
  );
  return c.body(await response.text(), response.status as ContentfulStatusCode, {
    "content-type": response.headers.get("content-type") ?? "application/json",
    "cache-control": "no-store",
  });
}

spaAuthRoutes.post("/exchange", async (c) => {
  const body = exchangeSchema.parse(await c.req.json());
  return forwardTokenRequest(
    c,
    new URLSearchParams({
      grant_type: "authorization_code",
      code: body.code,
      code_verifier: body.code_verifier,
      client_id: body.client_id,
      redirect_uri: body.redirect_uri,
    }),
  );
});

spaAuthRoutes.post("/refresh", async (c) => {
  const body = refreshSchema.parse(await c.req.json());
  return forwardTokenRequest(
    c,
    new URLSearchParams({
      grant_type: "refresh_token",
      refresh_token: body.refresh_token,
      client_id: body.client_id,
    }),
  );
});
