import { applyD1Migrations, env, SELF } from "cloudflare:test";
import { beforeAll, describe, expect, it } from "vitest";

beforeAll(async () => {
  await applyD1Migrations(env.DB, env.TEST_MIGRATIONS);
});

describe("foundation", () => {
  it("serves health", async () => {
    const response = await SELF.fetch("https://example.com/health");
    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toMatchObject({ ok: true });
  });

  it("serves discovery", async () => {
    const resource = await SELF.fetch("https://example.com/.well-known/oauth-protected-resource/mcp");
    expect(resource.status).toBe(200);
    await expect(resource.json()).resolves.toMatchObject({
      resource: "https://example.com/mcp",
    });
    const server = await SELF.fetch(
      "https://example.com/.well-known/oauth-authorization-server/api/auth",
    );
    expect(server.status).toBe(200);
    await expect(server.json()).resolves.toMatchObject({
      issuer: "https://example.com/api/auth",
    });
    const api = await SELF.fetch("https://example.com/.well-known/oauth-protected-resource/api");
    expect(api.status).toBe(200);
    await expect(api.json()).resolves.toMatchObject({
      resource: "https://example.com/api",
    });
  });

  it("answers CORS preflight for the SPA", async () => {
    for (const path of ["/api/sync", "/api/auth/spa/exchange"]) {
      const response = await SELF.fetch(`https://example.com${path}`, {
        method: "OPTIONS",
        headers: {
          origin: "https://mishannn.github.io",
          "access-control-request-method": "POST",
        },
      });
      expect(response.status).toBe(204);
      expect(response.headers.get("access-control-allow-origin")).toBe("https://mishannn.github.io");
    }
  });

  it("rejects sync without a bearer token", async () => {
    const response = await SELF.fetch("https://example.com/api/sync");
    expect(response.status).toBe(401);
  });

  it("answers MCP without token with a challenge", async () => {
    const response = await SELF.fetch("https://example.com/mcp", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list" }),
    });
    expect(response.status).toBe(401);
    expect(response.headers.get("www-authenticate")).toContain("resource_metadata=");
  });
});
