import { Hono } from "hono";
import { z } from "zod";
import type { AppBindings } from "../env";
import { getAuth } from "../auth-instance";

const exchangeSchema = z.object({
  code: z.string().min(1).max(5000),
  code_verifier: z.string().min(43).max(128),
  client_id: z.string().min(1).max(200),
  redirect_uri: z.string().min(1).max(2000),
});

/**
 * PKCE code exchange on the Worker.
 *
 * The SPA is a public client and never holds a secret. This route exists so the
 * browser does not depend on the authorization server's token endpoint CORS
 * policy; it forwards the code and verifier to Better Auth and returns its JSON
 * response unchanged.
 */
export const spaAuthRoutes = new Hono<AppBindings>();

spaAuthRoutes.post("/exchange", async (c) => {
  const body = exchangeSchema.parse(await c.req.json());
  const auth = getAuth(c.env);
  const form = new URLSearchParams({
    grant_type: "authorization_code",
    code: body.code,
    code_verifier: body.code_verifier,
    client_id: body.client_id,
    redirect_uri: body.redirect_uri,
  });
  const response = await auth.handler(
    new Request(new URL("/api/auth/oauth2/token", c.env.BETTER_AUTH_URL), {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    }),
  );
  const text = await response.text();
  c.header("Cache-Control", "no-store");
  return c.body(text, response.status as 400, {
    "content-type": response.headers.get("content-type") ?? "application/json",
  });
});

const refreshSchema = z.object({
  refresh_token: z.string().min(1).max(5000),
  client_id: z.string().min(1).max(200),
});

spaAuthRoutes.post("/refresh", async (c) => {
  const body = refreshSchema.parse(await c.req.json());
  const auth = getAuth(c.env);
  const form = new URLSearchParams({
    grant_type: "refresh_token",
    refresh_token: body.refresh_token,
    client_id: body.client_id,
  });
  const response = await auth.handler(
    new Request(new URL("/api/auth/oauth2/token", c.env.BETTER_AUTH_URL), {
      method: "POST",
      headers: { "content-type": "application/x-www-form-urlencoded" },
      body: form.toString(),
    }),
  );
  const text = await response.text();
  c.header("Cache-Control", "no-store");
  return c.body(text, response.status as 400);
});
