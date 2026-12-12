/**
 * Provisions the production OAuth clients and resources in Neon.
 *
 *   npm run provision:clients
 *
 * The production URLs live here, so run this only against the production
 * database. It is idempotent: re-running updates known clients/resources and
 * leaves the others alone. `disabled` is intentionally not overwritten:
 * revoking a client means setting `disabled = true` (here or through the admin
 * API), not deleting its row. When the Worker domain changes, update the URLs
 * here and in `wrangler.jsonc`.
 */
import { config } from "dotenv";
import { fileURLToPath } from "node:url";
import { oauthClient, oauthClientResource, oauthResource } from "../src/db/auth-schema";
import { createDb } from "../src/db";

config({ path: fileURLToPath(new URL("../.dev.vars", import.meta.url)) });
config();

const connectionString = process.env.DATABASE_URL_UNPOOLED ?? process.env.DATABASE_URL;
if (!connectionString) {
  throw new Error("Set DATABASE_URL_UNPOOLED or DATABASE_URL (see server/.dev.vars.example).");
}

const BASE = "https://gymlog-api.bxedi.workers.dev";
const NOW = new Date();
const SCOPES = ["openid", "profile", "email", "offline_access", "gymlog:read", "gymlog:write"];
const RESOURCES = [
  { id: "res_gymlog_mcp", identifier: `${BASE}/mcp`, name: "Gymlog MCP" },
  { id: "res_gymlog_api", identifier: `${BASE}/api`, name: "Gymlog sync API" },
] as const;

const CLIENTS = [
  {
    id: "client_gymlog_agent",
    clientId: "gymlog-agent",
    name: "Gymlog Agent",
    redirectUris: ["https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback"],
  },
  {
    id: "client_gymlog_spa",
    clientId: "gymlog-spa",
    name: "Gymlog SPA",
    redirectUris: [
      "https://mishannn.github.io/gymlog/oauth/callback",
      "http://localhost:5173/oauth/callback",
    ],
  },
] as const;

const db = createDb(connectionString);

for (const resource of RESOURCES) {
  await db
    .insert(oauthResource)
    .values({
      id: resource.id,
      identifier: resource.identifier,
      name: resource.name,
      accessTokenTtl: 3600,
      refreshTokenTtl: 30 * 24 * 60 * 60,
      allowedScopes: ["gymlog:read", "gymlog:write"],
      disabled: false,
      policyVersion: 1,
      createdAt: NOW,
      updatedAt: NOW,
    })
    .onConflictDoUpdate({
      target: oauthResource.identifier,
      set: {
        name: resource.name,
        accessTokenTtl: 3600,
        refreshTokenTtl: 30 * 24 * 60 * 60,
        allowedScopes: ["gymlog:read", "gymlog:write"],
        policyVersion: 1,
        updatedAt: NOW,
      },
    });
}

for (const client of CLIENTS) {
  await db
    .insert(oauthClient)
    .values({
      id: client.id,
      clientId: client.clientId,
      clientSecret: null,
      disabled: false,
      scopes: [...SCOPES],
      clientCredentialsScopes: [],
      name: client.name,
      redirectUris: [...client.redirectUris],
      tokenEndpointAuthMethod: "none",
      applicationType: "web",
      grantTypes: ["authorization_code", "refresh_token"],
      responseTypes: ["code"],
      requirePKCE: true,
      createdAt: NOW,
      updatedAt: NOW,
    })
    .onConflictDoUpdate({
      target: oauthClient.clientId,
      set: {
        name: client.name,
        redirectUris: [...client.redirectUris],
        scopes: [...SCOPES],
        updatedAt: NOW,
      },
    });
}

for (const client of CLIENTS) {
  for (const resource of RESOURCES) {
    await db
      .insert(oauthClientResource)
      .values({
        id: `link_${client.clientId.replaceAll("-", "_")}_${resource.id.replace("res_gymlog_", "")}`,
        clientId: client.clientId,
        resourceId: resource.identifier,
        createdAt: NOW,
      })
      .onConflictDoNothing();
  }
}

console.log(
  `Provisioned ${RESOURCES.length} resources, ${CLIENTS.length} clients and ${RESOURCES.length * CLIENTS.length} links.`,
);
