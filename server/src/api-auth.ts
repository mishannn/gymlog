import { getLocalJwksSource } from "@better-auth/oauth-provider/internal";
import { requestToResourceInput, verifyAccessTokenRequest } from "better-auth/oauth2";
import { decodeJwt } from "jose";
import type { GymlogAuth } from "./auth";
import type { Env } from "./env";

export class ApiAuthError extends Error {
  constructor(
    readonly status: 401 | 403,
    message: string,
    readonly challenge?: string,
  ) {
    super(message);
  }
}

export interface ApiIdentity {
  userId: string;
  scopes: string[];
  claims: Record<string, unknown>;
}

const READ_SCOPE = "gymlog:read";
const WRITE_SCOPE = "gymlog:write";

export async function authenticateApi(
  request: Request,
  auth: GymlogAuth,
  env: Env,
  requiredScopes: string[] = [READ_SCOPE],
): Promise<ApiIdentity> {
  const header = request.headers.get("authorization");
  if (!header?.toLowerCase().startsWith("bearer ")) {
    throw new ApiAuthError(401, "Требуется Bearer access token.", "Bearer");
  }
  const token = header.slice(7).trim();
  if (!token) throw new ApiAuthError(401, "Пустой access token.", "Bearer");

  let issuer: string;
  try {
    const unverified = decodeJwt(token);
    if (typeof unverified.iss !== "string") throw new Error("no iss");
    issuer = unverified.iss;
  } catch {
    throw new ApiAuthError(401, "Некорректный access token.", "Bearer error=\"invalid_token\"");
  }

  const base = env.BETTER_AUTH_URL.replace(/\/+$/, "");
  const allowedIssuers = new Set([base, `${base}/api/auth`]);
  if (!allowedIssuers.has(issuer.replace(/\/+$/, ""))) {
    throw new ApiAuthError(401, "Неизвестный issuer.", "Bearer error=\"invalid_token\"");
  }

  const context = await auth.$context;
  const local = getLocalJwksSource(context as Parameters<typeof getLocalJwksSource>[0], request);
  let claims;
  try {
    claims = await verifyAccessTokenRequest(requestToResourceInput(request), {
      verifyOptions: {
        issuer,
        audience: env.API_RESOURCE,
      },
      requiredScopes,
      ...(local ?? { jwksUrl: `${base}/api/auth/jwks` }),
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Ошибка проверки токена";
    throw new ApiAuthError(
      401,
      message,
      `Bearer error="invalid_token", resource_metadata="${base}/.well-known/oauth-protected-resource/api"`,
    );
  }

  const userId = typeof claims.sub === "string" ? claims.sub : "";
  if (!userId) throw new ApiAuthError(401, "В токене нет sub.", "Bearer error=\"invalid_token\"");
  const scopes =
    typeof claims.scope === "string" ? claims.scope.split(" ").filter(Boolean) : [];
  return { userId, scopes, claims: claims as Record<string, unknown> };
}

export { READ_SCOPE, WRITE_SCOPE };
