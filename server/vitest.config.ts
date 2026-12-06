import { cloudflareTest, readD1Migrations } from "@cloudflare/vitest-pool-workers";
import { defineConfig } from "vitest/config";

export default defineConfig(async () => {
  const migrations = await readD1Migrations("./migrations");
  return {
    plugins: [
      cloudflareTest({
        wrangler: { configPath: "./wrangler.jsonc" },
        miniflare: {
          bindings: {
            TEST_MIGRATIONS: migrations,
            BETTER_AUTH_URL: "https://example.com",
            APP_ORIGIN: "https://mishannn.github.io",
            APP_HOME_URL: "https://mishannn.github.io/gymlog/",
            BETTER_AUTH_SECRET: "test-secret-at-least-32-characters-long",
            ADMIN_BOOTSTRAP_TOKEN: "test-bootstrap-token",
          },
        },
      }),
    ],
    test: {
      testTimeout: 60_000,
      hookTimeout: 60_000,
    },
  };
});
