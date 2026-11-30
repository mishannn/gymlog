export interface Env {
  DB: D1Database;
  BETTER_AUTH_URL: string;
  MCP_RESOURCE: string;
  API_RESOURCE: string;
  APP_ORIGIN: string;
  BETTER_AUTH_SECRET: string;
  ADMIN_BOOTSTRAP_TOKEN: string;
}

export type AppBindings = {
  Bindings: Env;
  Variables: {
    userId: string;
    userEmail: string;
    userRole: string;
  };
};
