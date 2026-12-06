import { applyD1Migrations, env, SELF } from "cloudflare:test";
import { and, eq, like } from "drizzle-orm";
import { beforeAll, describe, expect, it } from "vitest";
import { createDb } from "../src/db";
import {
  account as authAccount,
  oauthAccessToken,
  oauthConsent,
  oauthRefreshToken,
  session,
  user as authUser,
} from "../src/db/auth-schema";
import {
  adminAudit,
  exerciseAliases,
  exercises,
  idempotencyKeys,
  mcpAudit,
  pendingActions,
  sets,
  userApproval,
  userProfiles,
  workoutExercises,
  workouts,
} from "../src/db/schema";
import { KNOWN_TARGETS, seedDataset, seedReference } from "../src/catalog/seed";
import type { DatasetExercise } from "../src/catalog/reference";

const BASE = "https://example.com";
const APP_HOME = "https://mishannn.github.io/gymlog/";
const REDIRECT = "https://mishannn.github.io/gymlog/oauth/callback";

const dataset: DatasetExercise[] = [
  {
    id: "0001",
    name: "3/4 sit-up",
    name_ru: "Скручивания 3/4",
    category: "waist",
    equipment: "body weight",
    target: "abs",
    muscle_group: "hip flexors",
    secondary_muscles: ["hip flexors", "lower back"],
    steps_ru: ["Лечь", "Подняться"],
    image: "images/0001.jpg",
    gif: "videos/0001.gif",
    attribution: "test",
  },
  {
    id: "0025",
    name: "barbell bench press",
    name_ru: "Жим штанги лёжа",
    category: "chest",
    equipment: "barbell",
    target: "pectorals",
    muscle_group: "pectorals",
    secondary_muscles: ["triceps", "delts"],
    steps_ru: ["Лечь", "Жать"],
    image: "images/0025.jpg",
    gif: "videos/0025.gif",
    attribution: "test",
  },
  {
    id: "0043",
    name: "barbell full squat",
    name_ru: "Приседания со штангой",
    category: "upper legs",
    equipment: "barbell",
    target: "glutes",
    muscle_group: "glutes",
    secondary_muscles: ["quads", "hamstrings"],
    steps_ru: ["Встать", "Присесть"],
    image: "images/0043.jpg",
    gif: "videos/0043.gif",
    attribution: "test",
  },
  {
    id: "0100",
    name: "dumbbell bench press",
    name_ru: "Жим гантелей лёжа",
    category: "chest",
    equipment: "dumbbell",
    target: "pectorals",
    muscle_group: "pectorals",
    secondary_muscles: ["triceps", "delts"],
    steps_ru: ["Лечь", "Жать"],
    image: "images/0100.jpg",
    gif: "videos/0100.gif",
    attribution: "test",
  },
  {
    id: "0200",
    name: "barbell romanian deadlift",
    name_ru: "Румынская тяга",
    category: "upper legs",
    equipment: "barbell",
    target: "hamstrings",
    muscle_group: "hamstrings",
    secondary_muscles: ["glutes"],
    steps_ru: ["Взять", "Тянуть"],
    image: "images/0200.jpg",
    gif: "videos/0200.gif",
    attribution: "test",
  },
];

function cookieHeader(response: Response) {
  return response.headers
    .getSetCookie()
    .map((value) => value.split(";")[0])
    .join("; ");
}

function htmlValue(html: string, name: string) {
  const match = html.match(new RegExp(`name="${name}" value="([^"]*)"`));
  if (!match) throw new Error(`no ${name} in consent page`);
  return match[1]!.replaceAll("&amp;", "&").replaceAll("&quot;", '"');
}

function b64url(bytes: Uint8Array) {
  let value = "";
  for (const byte of bytes) value += String.fromCharCode(byte);
  return btoa(value).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomVerifier() {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  return b64url(bytes);
}

async function challengeFor(verifier: string) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  return b64url(new Uint8Array(digest));
}

async function signIn(email: string, password: string) {
  const response = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
    method: "POST",
    headers: { "content-type": "application/json", origin: BASE },
    body: JSON.stringify({ email, password }),
  });
  expect(response.status).toBe(200);
  return cookieHeader(response);
}

async function oauthToken(cookie: string, resource: string, scope = "gymlog:read gymlog:write offline_access") {
  const verifier = randomVerifier();
  const challenge = await challengeFor(verifier);
  const state = crypto.randomUUID();
  const authorize = new URL(`${BASE}/api/auth/oauth2/authorize`);
  authorize.searchParams.set("client_id", "gymlog-spa");
  authorize.searchParams.set("redirect_uri", REDIRECT);
  authorize.searchParams.set("response_type", "code");
  authorize.searchParams.set("scope", scope);
  authorize.searchParams.set("state", state);
  authorize.searchParams.set("code_challenge", challenge);
  authorize.searchParams.set("code_challenge_method", "S256");
  authorize.searchParams.set("resource", resource);

  let response = await SELF.fetch(authorize, {
    headers: { cookie, accept: "text/html" },
    redirect: "manual",
  });
  let location = response.headers.get("location");
  if (!location) {
    const payload = (await response.json()) as { url?: string };
    location = payload.url ?? null;
  }
  expect(location).toBeTruthy();

  let code: string | null = null;
  if (location!.startsWith(REDIRECT)) {
    code = new URL(location!).searchParams.get("code");
  } else {
    const consentUrl = new URL(location!, BASE);
    const page = await SELF.fetch(consentUrl, {
      headers: { cookie, accept: "text/html" },
      redirect: "manual",
    });
    expect(page.status).toBe(200);
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const oauthQuery = htmlValue(html, "oauth_query");
    const csrfCookie = cookieHeader(page);
    const consent = await SELF.fetch(`${BASE}/consent`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${cookie}; ${csrfCookie}`,
        origin: BASE,
      },
      body: new URLSearchParams({ csrf, oauth_query: oauthQuery, decision: "allow" }),
      redirect: "manual",
    });
    expect(consent.status).toBe(302);
    const redirect = consent.headers.get("location");
    expect(redirect).toBeTruthy();
    code = new URL(redirect!).searchParams.get("code");
  }
  expect(code).toBeTruthy();

  const token = await SELF.fetch(`${BASE}/api/auth/oauth2/token`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      code: code!,
      code_verifier: verifier,
      client_id: "gymlog-spa",
      redirect_uri: REDIRECT,
      resource,
    }),
  });
  expect(token.status).toBe(200);
  const payload = (await token.json()) as {
    access_token: string;
    refresh_token: string;
    scope: string;
  };
  expect(payload.access_token.split(".")).toHaveLength(3);
  return payload;
}

let mcpId = 1;
async function mcpCall(token: string, method: string, params?: unknown) {
  const response = await SELF.fetch(`${BASE}/mcp`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${token}`,
      "content-type": "application/json",
      accept: "application/json, text/event-stream",
    },
    body: JSON.stringify({ jsonrpc: "2.0", id: mcpId++, method, params }),
  });
  const text = await response.text();
  const data = text
    .split("\n")
    .filter((line: string) => line.startsWith("data: "))
    .at(-1);
  const payload = JSON.parse(data ? data.slice(6) : text) as {
    result?: { tools?: Array<{ name: string }>; structuredContent?: Record<string, unknown> };
    error?: { message: string };
  };
  return { status: response.status, payload };
}

async function tool(token: string, name: string, args: Record<string, unknown>) {
  const response = await mcpCall(token, "tools/call", { name, arguments: args });
  expect(response.status).toBe(200);
  return response.payload.result?.structuredContent as Record<string, any>;
}

async function api(token: string, path: string, init?: RequestInit) {
  return SELF.fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${token}`,
      "content-type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
}

let adminCookie = "";
let adminCsrfToken = "";
let adminCsrfCookie = "";
let userACookie = "";
let userBCookie = "";
let userAToken = "";
let userARefreshToken = "";
let userBToken = "";
let userBMcpToken = "";
let userAReadOnlyToken = "";
let loggedWorkoutId = "";

async function refreshAdminCsrf() {
  const response = await SELF.fetch(`${BASE}/admin/csrf`, {
    headers: { cookie: adminCookie },
  });
  expect(response.status).toBe(200);
  const payload = (await response.json()) as { token: string };
  adminCsrfToken = payload.token;
  adminCsrfCookie = cookieHeader(response);
}

function adminJsonHeaders() {
  return {
    "content-type": "application/json",
    cookie: `${adminCookie}; ${adminCsrfCookie}`,
    origin: BASE,
    "x-csrf-token": adminCsrfToken,
  };
}

async function adminMutation(path: string, body: unknown, method = "POST") {
  await refreshAdminCsrf();
  return SELF.fetch(`${BASE}${path}`, {
    method,
    headers: adminJsonHeaders(),
    body: JSON.stringify(body),
  });
}

async function seedOwnedData(
  userId: string,
  workoutId: string,
  customExerciseId: string,
  email: string,
) {
  const db = createDb(env.DB);
  const now = Date.now();
  await db.insert(workouts).values({
    id: workoutId,
    userId,
    date: "2026-12-03",
    createdAt: now,
    updatedAt: now,
    source: "web",
  });
  await db.insert(workoutExercises).values({
    id: `${workoutId}-entry`,
    workoutId,
    exerciseId: "ds-0025",
    position: 1,
    createdAt: now,
    updatedAt: now,
  });
  await db.insert(sets).values({
    id: `${workoutId}-set`,
    workoutId,
    exerciseId: "ds-0025",
    position: 1,
    weightKg: 40,
    reps: 5,
    createdAt: now,
    updatedAt: now,
  });
  await db.insert(exercises).values({
    id: customExerciseId,
    ownerId: userId,
    nameEn: "Owned Press",
    nameRu: "Свой жим",
    searchText: "owned press свой жим",
    primaryMuscleGroupId: "chest",
    equipmentId: "barbell",
    categoryId: "chest",
    targetId: "pectorals",
    instructionsRu: "[]",
    isCustom: true,
    isActive: true,
    createdAt: now,
    updatedAt: now,
  });
  await db.insert(exerciseAliases).values({
    id: `${customExerciseId}-alias`,
    exerciseId: customExerciseId,
    alias: "Owned",
    normalizedAlias: "owned",
    locale: "en",
    userId,
    source: "user",
  });
  await db.insert(userProfiles).values({
    userId,
    createdAt: now,
    updatedAt: now,
  });
  await db.insert(idempotencyKeys).values({
    userId,
    requestId: `${workoutId}-request`,
    tool: "log_workout",
    responseJson: "{}",
    createdAt: now,
  });
  await db.insert(pendingActions).values({
    id: `${workoutId}-pending`,
    userId,
    action: "delete_workout",
    payloadJson: "{}",
    expiresAt: now + 60_000,
  });
  await db.insert(mcpAudit).values({
    id: `${workoutId}-mcp`,
    userId,
    clientId: "gymlog-spa",
    tool: "log_workout",
    argsJson: "{}",
    resultSummary: "ok",
    createdAt: now,
  });
  await db.insert(adminAudit).values({
    id: `${workoutId}-registration-audit`,
    actorUserId: null,
    action: "registration.pending",
    targetType: "user",
    targetId: userId,
    detailJson: JSON.stringify({ email }),
    ipAddress: "198.51.100.210",
    createdAt: now,
  });
  await db.insert(adminAudit).values({
    id: `${workoutId}-actor-audit`,
    actorUserId: userId,
    action: "account.test",
    targetType: "user",
    targetId: userId,
    createdAt: now,
  });
}

async function expectOwnedDataDeleted(
  userId: string,
  workoutId: string,
  customExerciseId: string,
) {
  const db = createDb(env.DB);
  expect(await db.select().from(workouts).where(eq(workouts.userId, userId))).toHaveLength(0);
  expect(await db.select().from(sets).where(eq(sets.workoutId, workoutId))).toHaveLength(0);
  expect(
    await db.select().from(workoutExercises).where(eq(workoutExercises.workoutId, workoutId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(exercises).where(eq(exercises.id, customExerciseId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(exerciseAliases).where(eq(exerciseAliases.userId, userId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(userProfiles).where(eq(userProfiles.userId, userId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(idempotencyKeys).where(eq(idempotencyKeys.userId, userId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(pendingActions).where(eq(pendingActions.userId, userId)),
  ).toHaveLength(0);
  expect(await db.select().from(mcpAudit).where(eq(mcpAudit.userId, userId))).toHaveLength(0);
  expect(
    await db.select().from(userApproval).where(eq(userApproval.userId, userId)),
  ).toHaveLength(0);
  expect(await db.select().from(session).where(eq(session.userId, userId))).toHaveLength(0);
  expect(await db.select().from(authAccount).where(eq(authAccount.userId, userId))).toHaveLength(0);
  expect(
    await db.select().from(oauthAccessToken).where(eq(oauthAccessToken.userId, userId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(oauthRefreshToken).where(eq(oauthRefreshToken.userId, userId)),
  ).toHaveLength(0);
  expect(
    await db.select().from(oauthConsent).where(eq(oauthConsent.userId, userId)),
  ).toHaveLength(0);
  expect(await db.select().from(authUser).where(eq(authUser.id, userId))).toHaveLength(0);
}

beforeAll(async () => {
  await applyD1Migrations(env.DB, env.TEST_MIGRATIONS);
  const db = createDb(env.DB);
  await seedReference(db, KNOWN_TARGETS);
  await seedDataset(db, dataset);

  const bootstrap = await SELF.fetch(`${BASE}/admin/bootstrap`, {
    method: "POST",
    headers: { "content-type": "application/json", "X-Bootstrap-Token": "test-bootstrap-token" },
    body: JSON.stringify({ email: "admin@example.com", password: "password12345", name: "Admin" }),
  });
  expect(bootstrap.status).toBe(201);

  adminCookie = await signIn("admin@example.com", "password12345");
  await refreshAdminCsrf();
  const createA = await adminMutation("/admin/users", {
    email: "a@example.com",
    password: "password12345",
    name: "A",
  });
  expect(createA.status).toBe(201);
  const createB = await adminMutation("/admin/users", {
    email: "b@example.com",
    password: "password12345",
    name: "B",
  });
  expect(createB.status).toBe(201);

  const client = await adminMutation("/admin/oauth-clients", {
    clientId: "gymlog-spa",
    name: "Gymlog SPA",
    redirectUris: [REDIRECT],
  });
  expect(client.status).toBe(200);

  userACookie = await signIn("a@example.com", "password12345");
  userBCookie = await signIn("b@example.com", "password12345");
  const aMcp = await oauthToken(userACookie, `${BASE}/mcp`);
  userAToken = aMcp.access_token;
  userARefreshToken = aMcp.refresh_token;
  userBToken = (await oauthToken(userBCookie, `${BASE}/api`)).access_token;
  userBMcpToken = (await oauthToken(userBCookie, `${BASE}/mcp`)).access_token;
  userAReadOnlyToken = (await oauthToken(userACookie, `${BASE}/mcp`, "gymlog:read")).access_token;
});

describe("admin and OAuth", () => {
  it("does not allow a second bootstrap", async () => {
    const response = await SELF.fetch(`${BASE}/admin/bootstrap`, {
      method: "POST",
      headers: { "content-type": "application/json", "X-Bootstrap-Token": "test-bootstrap-token" },
      body: JSON.stringify({ email: "x@example.com", password: "password12345", name: "X" }),
    });
    expect(response.status).toBe(409);
  });

  it("hides admin routes from a normal user", async () => {
    const response = await SELF.fetch(`${BASE}/admin/users`, { headers: { cookie: userBCookie } });
    expect(response.status).toBe(403);
  });

  it("rejects a write tool with insufficient scope", async () => {
    const response = await mcpCall(userAReadOnlyToken, "tools/call", {
      name: "log_workout",
      arguments: {
        request_id: "read-only-1",
        exercises: [{ exercise: "Жим штанги лёжа", sets: [{ weight: 50, reps: 5 }] }],
      },
    });
    expect(response.status).toBe(403);
  });

  it("refreshes an SPA session through the Worker", async () => {
    const response = await SELF.fetch(`${BASE}/api/auth/spa/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: userARefreshToken, client_id: "gymlog-spa" }),
    });
    expect(response.status).toBe(200);
    const payload = (await response.json()) as { access_token?: string; refresh_token?: string };
    expect(payload.access_token?.split(".")).toHaveLength(3);
    expect(payload.refresh_token).toBeTruthy();
  });

  it("keeps dynamic client registration and Better Auth sign-up closed", async () => {
    const redirect = "https://opencode.solamen.dev/api/mcp/oauth/gymlog/callback";
    const registration = await SELF.fetch(`${BASE}/api/auth/oauth2/register`, {
      method: "POST",
      headers: { "content-type": "application/json", origin: BASE },
      body: JSON.stringify({
        client_name: "OpenCode",
        redirect_uris: [redirect],
        token_endpoint_auth_method: "none",
        grant_types: ["authorization_code", "refresh_token"],
        response_types: ["code"],
      }),
    });
    expect(registration.status).toBe(403);

    // The product registration route is /register; Better Auth's built-in
    // sign-up cannot be used to bypass the approval queue.
    const signUp = await SELF.fetch(`${BASE}/api/auth/sign-up/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.201",
      },
      body: JSON.stringify({
        email: "bypass@example.com",
        password: "password12345",
        name: "Bypass",
      }),
    });
    expect([400, 403]).toContain(signUp.status);
    const db = createDb(env.DB);
    expect(
      await db.select().from(authUser).where(eq(authUser.email, "bypass@example.com")),
    ).toHaveLength(0);

    const created = await adminMutation("/admin/oauth-clients", {
      clientId: "opencode-web",
      name: "OpenCode",
      redirectUris: [redirect],
    });
    expect(created.status).toBe(200);

    const authorize = new URL(`${BASE}/api/auth/oauth2/authorize`);
    authorize.searchParams.set("client_id", "opencode-web");
    authorize.searchParams.set("redirect_uri", redirect);
    authorize.searchParams.set("response_type", "code");
    authorize.searchParams.set("scope", "gymlog:read gymlog:write offline_access");
    authorize.searchParams.set("state", "opencode-state");
    authorize.searchParams.set("code_challenge", await challengeFor(randomVerifier()));
    authorize.searchParams.set("code_challenge_method", "S256");
    authorize.searchParams.set("resource", `${BASE}/mcp`);

    const response = await SELF.fetch(authorize, { redirect: "manual" });
    expect(response.status).toBe(302);
    expect(response.headers.get("location")).toContain("/sign-in?");
  });

  it("enforces audience separation", async () => {
    const response = await api(userAToken, "/api/sync");
    expect(response.status).toBe(401);
  });

  it("revokes OAuth tokens when a user is banned", async () => {
    const created = await adminMutation("/admin/users", {
      email: "c@example.com",
      password: "password12345",
      name: "C",
    });
    expect(created.status).toBe(201);
    const userId = ((await created.json()) as { user: { id: string } }).user.id;
    const cookie = await signIn("c@example.com", "password12345");
    const token = await oauthToken(cookie, `${BASE}/api`);

    const ban = await adminMutation(
      `/admin/users/${userId}`,
      { banned: true },
      "PATCH",
    );
    expect(ban.status).toBe(200);

    const refresh = await SELF.fetch(`${BASE}/api/auth/spa/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: token.refresh_token, client_id: "gymlog-spa" }),
    });
    expect(refresh.status).toBeGreaterThanOrEqual(400);
    expect(refresh.status).toBeLessThan(500);
  });

  it("rejects unsafe client redirect URIs and seed URLs", async () => {
    for (const redirectUri of ["http://evil.example/cb", "javascript:alert(1)", "https://ok.example/cb#frag"]) {
      const response = await adminMutation("/admin/oauth-clients", {
        clientId: "unsafe-client",
        name: "Unsafe",
        redirectUris: [redirectUri],
      });
      expect(response.status).toBe(400);
    }

    const seed = await adminMutation("/admin/seed-exercises", {
      url: "http://169.254.169.254/latest/meta-data",
    });
    expect(seed.status).toBe(400);
  });

  it("lists registered OAuth clients for an admin", async () => {
    const response = await SELF.fetch(`${BASE}/admin/oauth-clients`, {
      headers: { cookie: adminCookie },
    });
    expect(response.status).toBe(200);
    const payload = (await response.json()) as any;
    expect(payload.items.some((item: any) => item.clientId === "gymlog-spa")).toBe(true);
    expect(payload.items.some((item: any) => "clientSecret" in item)).toBe(false);
  });

  it("signs in from forms that omit Origin or send the opaque null origin", async () => {
    // Desktop webviews may omit Origin on a same-origin form POST, and some
    // privacy modes send `Origin: null`. The Worker must validate the CSRF
    // token itself instead of failing in Better Auth.
    for (const origin of [undefined, "null"]) {
      const page = await SELF.fetch(`${BASE}/sign-in?client_id=gymlog-spa`);
      expect(page.status).toBe(200);
      const csrf = htmlValue(await page.text(), "csrf");
      const csrfCookie = cookieHeader(page);

      const response = await SELF.fetch(`${BASE}/sign-in`, {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          cookie: csrfCookie,
          ...(origin ? { origin } : {}),
        },
        body: new URLSearchParams({
          csrf,
          oauth_query: "client_id=gymlog-spa",
          email: "a@example.com",
          password: "password12345",
        }),
        redirect: "manual",
      });
      expect(response.status).toBe(302);
      expect(response.headers.get("location")).toContain("/api/auth/oauth2/authorize?");
      expect(response.headers.getSetCookie().join(";")).toContain("session_token");
    }
  });

  it("protects the sign-in and consent pages from framing", async () => {
    const signIn = await SELF.fetch(`${BASE}/sign-in`);
    expect(signIn.status).toBe(200);
    expect(signIn.headers.get("content-security-policy")).toContain("frame-ancestors 'none'");
    expect(signIn.headers.get("x-frame-options")).toBe("DENY");

    const consent = await SELF.fetch(`${BASE}/consent?client_id=gymlog-spa`);
    expect(consent.headers.get("x-frame-options")).toBe("DENY");
    expect(consent.headers.get("cache-control")).toContain("no-store");
  });

  it("lets the form answer redirect to the client callback", async () => {
    // The browser applies `form-action` to redirects of a form submission, so
    // pinning it to 'self' silently drops the redirect to the client callback
    // and leaves the user on the consent page with no message.
    for (const path of ["/sign-in", "/consent?client_id=gymlog-spa"]) {
      const response = await SELF.fetch(`${BASE}${path}`);
      const policy = response.headers.get("content-security-policy") ?? "";
      expect(policy).not.toContain("form-action");
    }
  });
});

describe("app home routing", () => {
  it("serves the API home page at the Worker root with hardening headers", async () => {
    const response = await SELF.fetch(`${BASE}/`, { redirect: "manual" });
    expect(response.status).toBe(200);
    expect(response.headers.get("location")).toBeNull();
    const html = await response.text();
    expect(html).toContain("Gymlog API");
    expect(html).toContain(`href="${APP_HOME}"`);
    expect(response.headers.get("cache-control")).toContain("no-store");
    expect(response.headers.get("content-security-policy")).toContain("frame-ancestors 'none'");
    expect(response.headers.get("x-frame-options")).toBe("DENY");
    expect(response.headers.get("strict-transport-security")).toContain("max-age=");
  });

  it("keeps /health and /sign-in available", async () => {
    const health = await SELF.fetch(`${BASE}/health`);
    expect(health.status).toBe(200);
    await expect(health.json()).resolves.toMatchObject({ ok: true });

    const signIn = await SELF.fetch(`${BASE}/sign-in`);
    expect(signIn.status).toBe(200);
    expect(await signIn.text()).toContain("Welcome back");
  });

  it("sends a successful form sign-in without next to /account", async () => {
    const page = await SELF.fetch(`${BASE}/sign-in`);
    expect(page.status).toBe(200);
    const html = await page.text();
    expect(html).toContain("Open Gymlog");
    expect(html).toContain(`href="${APP_HOME}"`);
    const csrf = htmlValue(html, "csrf");

    const posted = await SELF.fetch(`${BASE}/sign-in`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(page),
        origin: BASE,
        "cf-connecting-ip": "198.51.100.41",
      },
      body: new URLSearchParams({
        csrf,
        oauth_query: "",
        next: "",
        email: "a@example.com",
        password: "password12345",
        lang: "en",
      }),
      redirect: "manual",
    });
    expect(posted.status).toBe(302);
    expect(posted.headers.get("location")).toBe("/account");
    expect(posted.headers.getSetCookie().join(";")).toContain("session_token");
  });

  it("keeps an explicit local next ahead of /account", async () => {
    const page = await SELF.fetch(`${BASE}/sign-in?next=%2Fsettings`);
    expect(page.status).toBe(200);
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");

    const posted = await SELF.fetch(`${BASE}/sign-in`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(page),
        origin: BASE,
        "cf-connecting-ip": "198.51.100.42",
      },
      body: new URLSearchParams({
        csrf,
        oauth_query: "",
        next: "/settings",
        email: "a@example.com",
        password: "password12345",
        lang: "en",
      }),
      redirect: "manual",
    });
    expect(posted.status).toBe(302);
    expect(posted.headers.get("location")).toBe("/settings");
  });

  it("sends an existing cookie session from the bare sign-in page to /account", async () => {
    const response = await SELF.fetch(`${BASE}/sign-in`, {
      headers: { cookie: userACookie },
      redirect: "manual",
    });
    expect(response.status).toBe(302);
    expect(response.headers.get("location")).toBe("/account");
  });
});

describe("registration approval and admin hardening", () => {
  it("keeps a new registration pending until an admin approves it", async () => {
    const ip = "198.51.100.11";
    const email = "pending@example.com";
    const registerPage = await SELF.fetch(`${BASE}/register?lang=ru`, {
      headers: { "accept-language": "en-US,en;q=0.9" },
    });
    expect(registerPage.status).toBe(200);
    const registerHtml = await registerPage.text();
    expect(registerHtml).toContain('lang="ru"');
    expect(registerHtml).toContain("Создайте аккаунт");
    const csrf = htmlValue(registerHtml, "csrf");
    const csrfCookie = cookieHeader(registerPage);

    const registered = await SELF.fetch(`${BASE}/register`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: csrfCookie,
        origin: BASE,
        "cf-connecting-ip": ip,
      },
      body: new URLSearchParams({
        csrf,
        name: "Pending User",
        email,
        password: "password12345",
        password_confirm: "password12345",
        website: "",
        lang: "ru",
        oauth_query: "",
        next: "",
      }),
    });
    expect(registered.status).toBe(200);
    expect(await registered.text()).toContain("Заявка отправлена");

    const db = createDb(env.DB);
    const users = await db.select().from(authUser).where(eq(authUser.email, email));
    expect(users).toHaveLength(1);
    const userId = users[0]!.id;
    expect(users[0]!.banned).toBe(true);
    const approvals = await db
      .select()
      .from(userApproval)
      .where(eq(userApproval.userId, userId));
    expect(approvals[0]?.status).toBe("pending");

    // The direct Better Auth endpoint is a second door to the same account and
    // must refuse it while the approval is pending.
    const blocked = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": ip,
      },
      body: JSON.stringify({ email, password: "password12345" }),
    });
    expect([401, 403]).toContain(blocked.status);
    expect(blocked.headers.getSetCookie().join(";")).not.toContain("session_token");

    const page = await SELF.fetch(`${BASE}/admin/panel/users?q=pending%40example.com`, {
      headers: { cookie: adminCookie },
    });
    expect(page.status).toBe(200);
    const pageHtml = await page.text();
    expect(pageHtml).toContain(email);
    const approveCsrf = htmlValue(pageHtml, "csrf");
    const pageCookies = cookieHeader(page);
    const approved = await SELF.fetch(`${BASE}/admin/panel/users/${userId}/approve`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${pageCookies}`,
        origin: BASE,
      },
      body: new URLSearchParams({ csrf: approveCsrf, lang: "en" }),
      redirect: "manual",
    });
    expect(approved.status).toBe(302);
    expect(approved.headers.get("location")).toContain("notice=approved");

    const approvedRows = await db
      .select()
      .from(userApproval)
      .where(eq(userApproval.userId, userId));
    expect(approvedRows[0]?.status).toBe("approved");
    const unbanned = await db.select().from(authUser).where(eq(authUser.id, userId));
    expect(unbanned[0]?.banned).toBe(false);

    const login = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": ip,
      },
      body: JSON.stringify({ email, password: "password12345" }),
    });
    expect(login.status).toBe(200);
    expect(login.headers.getSetCookie().join(";")).toContain("session_token");
  });

  it("does not reveal an existing email on registration", async () => {
    const page = await SELF.fetch(`${BASE}/register`);
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const response = await SELF.fetch(`${BASE}/register`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(page),
        origin: BASE,
        "cf-connecting-ip": "198.51.100.12",
      },
      body: new URLSearchParams({
        csrf,
        name: "Duplicate",
        email: "pending@example.com",
        password: "password12345",
        password_confirm: "password12345",
        website: "",
        lang: "en",
      }),
    });
    expect(response.status).toBe(200);
    const body = await response.text();
    expect(body).not.toMatch(/already exists|уже существует/i);
    const db = createDb(env.DB);
    expect(await db.select().from(authUser).where(eq(authUser.email, "pending@example.com"))).toHaveLength(1);
  });

  it("requires an admin session and CSRF for admin UI and cookie JSON", async () => {
    const anonymous = await SELF.fetch(`${BASE}/admin/panel`, { redirect: "manual" });
    expect(anonymous.status).toBe(302);
    const anonymousLocation = anonymous.headers.get("location") ?? "";
    expect(new URL(anonymousLocation, BASE).searchParams.get("next")).toBe("/admin/panel");

    const normal = await SELF.fetch(`${BASE}/admin/panel`, {
      headers: { cookie: userBCookie },
    });
    expect(normal.status).toBe(403);

    const root = await SELF.fetch(`${BASE}/admin`, { redirect: "manual" });
    expect(root.status).toBe(302);
    expect(root.headers.get("location")).toBe("/admin/panel");

    const page = await SELF.fetch(`${BASE}/admin/panel/users`, {
      headers: { cookie: adminCookie },
    });
    expect(page.status).toBe(200);
    const pageHtml = await page.text();
    const csrf = htmlValue(pageHtml, "csrf");
    const pageCookies = cookieHeader(page);

    const db = createDb(env.DB);
    const adminRows = await db
      .select()
      .from(authUser)
      .where(eq(authUser.email, "admin@example.com"));
    const adminId = adminRows[0]!.id;

    const missingCsrf = await SELF.fetch(`${BASE}/admin/panel/users/${adminId}/role`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${pageCookies}`,
        origin: BASE,
      },
      body: new URLSearchParams({ role: "user", lang: "en" }),
      redirect: "manual",
    });
    expect(missingCsrf.status).toBe(400);

    const selfDemote = await SELF.fetch(`${BASE}/admin/panel/users/${adminId}/role`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${pageCookies}`,
        origin: BASE,
      },
      body: new URLSearchParams({ csrf, role: "user", lang: "en" }),
      redirect: "manual",
    });
    expect(selfDemote.status).toBe(302);
    expect(selfDemote.headers.get("location")).toContain("notice=actionFailed");
    const stillAdmin = await db.select().from(authUser).where(eq(authUser.id, adminId));
    expect(stillAdmin[0]?.role).toBe("admin");

    const noSession = await SELF.fetch(`${BASE}/admin/csrf`);
    expect(noSession.status).toBe(401);

    const noCsrfHeader = await SELF.fetch(`${BASE}/admin/users`, {
      method: "POST",
      headers: { "content-type": "application/json", cookie: adminCookie, origin: BASE },
      body: JSON.stringify({
        email: "csrf-required@example.com",
        password: "password12345",
        name: "CSRF Required",
      }),
    });
    expect(noCsrfHeader.status).toBe(403);

    const withCsrf = await adminMutation("/admin/users", {
      email: "csrf-required@example.com",
      password: "password12345",
      name: "CSRF Required",
    });
    expect(withCsrf.status).toBe(201);
  });

  it("soft-deletes and restores a workout from the admin panel with audit", async () => {
    const workoutId = "ffffffff-5555-4555-8555-ffffffffffff";
    const created = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: { id: workoutId, date: "2026-12-02", createdAt: 1, updatedAt: 1 },
            exercises: [
              {
                id: `${workoutId}-entry`,
                exerciseId: "ds-0025",
                position: 1,
                sets: [
                  {
                    id: `${workoutId}-set`,
                    position: 1,
                    weight: 70,
                    reps: 5,
                    createdAt: 1,
                    updatedAt: 1,
                  },
                ],
              },
            ],
          },
        ],
      }),
    });
    expect(created.status).toBe(200);

    const detail = await SELF.fetch(`${BASE}/admin/panel/workouts/${workoutId}`, {
      headers: { cookie: adminCookie },
    });
    expect(detail.status).toBe(200);
    const detailHtml = await detail.text();
    expect(detailHtml).toContain("ds-0025");
    const csrf = htmlValue(detailHtml, "csrf");
    const pageCookies = cookieHeader(detail);

    const deleted = await SELF.fetch(`${BASE}/admin/panel/workouts/${workoutId}/delete`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${pageCookies}`,
        origin: BASE,
      },
      body: new URLSearchParams({ csrf, lang: "en" }),
      redirect: "manual",
    });
    expect(deleted.status).toBe(302);
    const db = createDb(env.DB);
    let rows = await db.select().from(workouts).where(eq(workouts.id, workoutId));
    expect(typeof rows[0]?.deletedAt).toBe("number");

    const detailDeleted = await SELF.fetch(`${BASE}/admin/panel/workouts/${workoutId}`, {
      headers: { cookie: adminCookie },
    });
    expect(detailDeleted.status).toBe(200);
    const deletedHtml = await detailDeleted.text();
    const restoreCsrf = htmlValue(deletedHtml, "csrf");
    const restoreCookies = cookieHeader(detailDeleted);

    const restored = await SELF.fetch(`${BASE}/admin/panel/workouts/${workoutId}/restore`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${restoreCookies}`,
        origin: BASE,
      },
      body: new URLSearchParams({ csrf: restoreCsrf, lang: "en" }),
      redirect: "manual",
    });
    expect(restored.status).toBe(302);
    rows = await db.select().from(workouts).where(eq(workouts.id, workoutId));
    expect(rows[0]?.deletedAt).toBeNull();

    const audit = await db
      .select()
      .from(adminAudit)
      .where(and(eq(adminAudit.targetType, "workout"), eq(adminAudit.targetId, workoutId)));
    expect(audit.length).toBeGreaterThanOrEqual(2);

    // Keep this fixture out of the later sync assertions.
    await db.delete(sets).where(eq(sets.workoutId, workoutId));
    await db.delete(workoutExercises).where(eq(workoutExercises.workoutId, workoutId));
    await db.delete(workouts).where(eq(workouts.id, workoutId));
  });

  it("rate-limits repeated sign-in failures and resets after success", async () => {
    const ip = "198.51.100.77";
    const wrong = () =>
      SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          origin: BASE,
          "cf-connecting-ip": ip,
        },
        body: JSON.stringify({ email: "rate-limit@example.com", password: "not-the-password" }),
      });
    for (let attempt = 0; attempt < 5; attempt += 1) {
      const response = await wrong();
      expect(response.status).toBe(401);
    }
    const blocked = await wrong();
    expect(blocked.status).toBe(429);
    expect(Number(blocked.headers.get("retry-after"))).toBeGreaterThan(0);
    await expect(blocked.json()).resolves.toMatchObject({ error: "RATE_LIMITED" });

    const resetIp = "198.51.100.78";
    const failed = (email: string, password: string) =>
      SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
        method: "POST",
        headers: {
          "content-type": "application/json",
          origin: BASE,
          "cf-connecting-ip": resetIp,
        },
        body: JSON.stringify({ email, password }),
      });
    expect((await failed("a@example.com", "wrong-1")).status).toBe(401);
    expect((await failed("a@example.com", "wrong-2")).status).toBe(401);
    expect((await failed("a@example.com", "password12345")).status).toBe(200);
    const state = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM rate_limits WHERE key = ?",
    )
      .bind(`login:ip:${resetIp}`)
      .first<{ n: number }>();
    expect(Number(state?.n ?? 0)).toBe(0);
  });

  it("rate-limits repeated registration attempts", async () => {
    const ip = "198.51.100.79";
    const submit = async (index: number) => {
      const page = await SELF.fetch(`${BASE}/register`);
      const html = await page.text();
      const csrf = htmlValue(html, "csrf");
      return SELF.fetch(`${BASE}/register`, {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          cookie: cookieHeader(page),
          origin: BASE,
          "cf-connecting-ip": ip,
        },
        body: new URLSearchParams({
          csrf,
          name: "Bot",
          email: `bot-${index}@example.com`,
          password: "password12345",
          password_confirm: "password12345",
          website: "https://spam.example",
          lang: "en",
        }),
      });
    };
    for (let index = 0; index < 5; index += 1) {
      const response = await submit(index);
      expect(response.status).toBe(200);
    }
    const blocked = await submit(5);
    expect(blocked.status).toBe(429);
    expect(Number(blocked.headers.get("retry-after"))).toBeGreaterThan(0);
    const db = createDb(env.DB);
    expect(
      await db.select().from(authUser).where(like(authUser.email, "bot-%@example.com")),
    ).toHaveLength(0);
  });

  it("keeps lang through the signed OAuth query", async () => {
    const verifier = randomVerifier();
    const authorize = new URL(`${BASE}/api/auth/oauth2/authorize`);
    authorize.searchParams.set("client_id", "gymlog-spa");
    authorize.searchParams.set("redirect_uri", REDIRECT);
    authorize.searchParams.set("response_type", "code");
    authorize.searchParams.set("scope", "gymlog:read gymlog:write offline_access");
    authorize.searchParams.set("state", "locale-state");
    authorize.searchParams.set("code_challenge", await challengeFor(verifier));
    authorize.searchParams.set("code_challenge_method", "S256");
    authorize.searchParams.set("resource", `${BASE}/mcp`);
    authorize.searchParams.set("lang", "ru");
    // Force the consent screen even though an earlier OAuth test may already
    // have stored consent for this client and user.
    authorize.searchParams.set("prompt", "consent");

    const first = await SELF.fetch(authorize, { redirect: "manual" });
    expect(first.status).toBe(302);
    const signInLocation = first.headers.get("location") ?? "";
    expect(signInLocation).toContain("/sign-in?");
    expect(signInLocation).toContain("lang=ru");

    const page = await SELF.fetch(new URL(signInLocation, BASE), { redirect: "manual" });
    expect(page.status).toBe(200);
    const html = await page.text();
    expect(html).toContain('lang="ru"');
    expect(html).toContain("Дневник тренировок");
    expect(html).toContain("Тренируйся.");
    expect(html).not.toContain("Train.");
    const csrf = htmlValue(html, "csrf");
    const oauthQuery = htmlValue(html, "oauth_query");

    const posted = await SELF.fetch(`${BASE}/sign-in`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(page),
        origin: BASE,
        "cf-connecting-ip": "198.51.100.33",
      },
      body: new URLSearchParams({
        csrf,
        oauth_query: oauthQuery,
        email: "a@example.com",
        password: "password12345",
        next: "",
        lang: "ru",
      }),
      redirect: "manual",
    });
    expect(posted.status).toBe(302);
    const authorizeLocation = posted.headers.get("location") ?? "";
    expect(authorizeLocation).toContain("/api/auth/oauth2/authorize?");
    expect(new URL(authorizeLocation).searchParams.get("lang")).toBe("ru");

    const second = await SELF.fetch(authorizeLocation, {
      headers: { cookie: cookieHeader(posted) },
      redirect: "manual",
    });
    expect(second.status).toBe(302);
    const consentLocation = second.headers.get("location") ?? "";
    expect(consentLocation).toContain("/consent?");
    const consentParams = new URL(consentLocation, BASE).searchParams;
    expect(consentParams.get("lang")).toBe("ru");
    expect(consentParams.get("sig")).toBeTruthy();

    const consentPage = await SELF.fetch(new URL(consentLocation, BASE), {
      headers: { cookie: cookieHeader(posted) },
    });
    expect(consentPage.status).toBe(200);
    const consentHtml = await consentPage.text();
    expect(consentHtml).toContain('lang="ru"');

    // The switch param is unsigned and must be stripped before the signed
    // query is reused; the signed `lang=ru` remains intact.
    const switchedUrl = new URL(consentLocation, BASE);
    switchedUrl.searchParams.set("lang_override", "en");
    const switchedPage = await SELF.fetch(switchedUrl, {
      headers: { cookie: cookieHeader(posted) },
    });
    expect(switchedPage.status).toBe(200);
    const switchedHtml = await switchedPage.text();
    expect(switchedHtml).toContain('lang="en"');
    const consentCsrf = htmlValue(switchedHtml, "csrf");
    const consentQuery = htmlValue(switchedHtml, "oauth_query");
    const consentParamsForForm = new URLSearchParams(consentQuery);
    expect(consentParamsForForm.get("lang_override")).toBeNull();
    expect(consentParamsForForm.get("lang")).toBe("ru");
    expect(consentParamsForForm.get("sig")).toBeTruthy();

    const consented = await SELF.fetch(`${BASE}/consent`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${cookieHeader(posted)}; ${cookieHeader(switchedPage)}`,
        origin: BASE,
      },
      body: new URLSearchParams({
        csrf: consentCsrf,
        oauth_query: consentQuery,
        decision: "allow",
        lang: "en",
      }),
      redirect: "manual",
    });
    expect(consented.status).toBe(302);
    const callback = consented.headers.get("location") ?? "";
    expect(callback.startsWith(REDIRECT)).toBe(true);
    expect(new URL(callback).searchParams.get("code")).toBeTruthy();
    expect(new URL(callback).searchParams.get("state")).toBe("locale-state");
  });

  it("returns an admin to next=/admin/panel after form login", async () => {
    const page = await SELF.fetch(`${BASE}/sign-in?next=%2Fadmin%2Fpanel`);
    expect(page.status).toBe(200);
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const posted = await SELF.fetch(`${BASE}/sign-in`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(page),
        origin: BASE,
        "cf-connecting-ip": "198.51.100.34",
      },
      body: new URLSearchParams({
        csrf,
        oauth_query: "",
        next: "/admin/panel",
        email: "admin@example.com",
        password: "password12345",
        lang: "en",
      }),
      redirect: "manual",
    });
    expect(posted.status).toBe(302);
    expect(posted.headers.get("location")).toBe("/admin/panel");
  });

  it("bans and unbans a user from the admin panel with an opaque Origin", async () => {
    const email = "panel-ban@example.com";
    const created = await adminMutation("/admin/users", {
      email,
      password: "password12345",
      name: "Panel Ban",
    });
    expect(created.status).toBe(201);
    const userId = ((await created.json()) as { user: { id: string } }).user.id;

    const page = await SELF.fetch(`${BASE}/admin/panel/users`, {
      headers: { cookie: adminCookie },
    });
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const pageCookies = cookieHeader(page);
    const banned = await SELF.fetch(`${BASE}/admin/panel/users/${userId}/ban`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${pageCookies}`,
        origin: "null",
      },
      body: new URLSearchParams({ csrf, ban_reason: "integration test", lang: "en" }),
      redirect: "manual",
    });
    expect(banned.status).toBe(302);
    expect(banned.headers.get("location")).toContain("notice=banned");

    const db = createDb(env.DB);
    let rows = await db.select().from(authUser).where(eq(authUser.id, userId));
    expect(rows[0]?.banned).toBe(true);
    const denied = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.36",
      },
      body: JSON.stringify({ email, password: "password12345" }),
    });
    expect([401, 403]).toContain(denied.status);

    const unbanPage = await SELF.fetch(`${BASE}/admin/panel/users`, {
      headers: { cookie: adminCookie },
    });
    const unbanHtml = await unbanPage.text();
    const unbanCsrf = htmlValue(unbanHtml, "csrf");
    const unbanCookies = cookieHeader(unbanPage);
    const unbanned = await SELF.fetch(`${BASE}/admin/panel/users/${userId}/unban`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${unbanCookies}`,
        origin: "null",
      },
      body: new URLSearchParams({ csrf: unbanCsrf, lang: "en" }),
      redirect: "manual",
    });
    expect(unbanned.status).toBe(302);
    expect(unbanned.headers.get("location")).toContain("notice=unbanned");
    rows = await db.select().from(authUser).where(eq(authUser.id, userId));
    expect(rows[0]?.banned).toBe(false);

    const login = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.36",
      },
      body: JSON.stringify({ email, password: "password12345" }),
    });
    expect(login.status).toBe(200);
  });

  it("signs out with CSRF and invalidates the session", async () => {
    const page = await SELF.fetch(`${BASE}/sign-in`);
    const csrf = htmlValue(await page.text(), "csrf");
    const response = await SELF.fetch(`${BASE}/sign-out`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${userBCookie}; ${cookieHeader(page)}`,
        origin: BASE,
      },
      body: new URLSearchParams({ csrf, lang: "en" }),
      redirect: "manual",
    });
    expect(response.status).toBe(302);
    expect(response.headers.get("location")).toBe("/sign-in?lang=en");

    const after = await SELF.fetch(`${BASE}/admin/panel`, {
      headers: { cookie: userBCookie },
      redirect: "manual",
    });
    expect(after.status).toBe(302);
  });

  it("sets hardening headers and noindex on the admin", async () => {
    const signIn = await SELF.fetch(`${BASE}/sign-in`);
    expect(signIn.status).toBe(200);
    expect(signIn.headers.get("content-security-policy")).toContain("default-src 'none'");
    expect(signIn.headers.get("content-security-policy")).toContain("frame-ancestors 'none'");
    expect(signIn.headers.get("x-frame-options")).toBe("DENY");
    expect(signIn.headers.get("x-content-type-options")).toBe("nosniff");
    expect(signIn.headers.get("referrer-policy")).toBe("no-referrer");
    expect(signIn.headers.get("permissions-policy")).toContain("camera=()");
    expect(signIn.headers.get("cache-control")).toContain("no-store");
    expect(signIn.headers.get("strict-transport-security")).toContain("max-age=");

    const admin = await SELF.fetch(`${BASE}/admin/panel`, {
      headers: { cookie: adminCookie },
    });
    expect(admin.status).toBe(200);
    expect(admin.headers.get("x-robots-tag")).toContain("noindex");
    expect(await admin.text()).toContain('name="robots"');

    const login = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.35",
      },
      body: JSON.stringify({ email: "admin@example.com", password: "password12345" }),
    });
    expect(login.status).toBe(200);
    const sessionCookie = login.headers.getSetCookie().join("; ");
    expect(sessionCookie).toContain("HttpOnly");
    expect(sessionCookie).toMatch(/SameSite=Lax/i);
    expect(sessionCookie).toContain("Secure");

    const foreignPage = await SELF.fetch(`${BASE}/sign-in`);
    const foreignCsrf = htmlValue(await foreignPage.text(), "csrf");
    const foreign = await SELF.fetch(`${BASE}/sign-in`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(foreignPage),
        origin: "https://evil.example",
      },
      body: new URLSearchParams({
        csrf: foreignCsrf,
        oauth_query: "",
        email: "a@example.com",
        password: "password12345",
      }),
      redirect: "manual",
    });
    expect(foreign.status).toBe(403);

    const crossSitePage = await SELF.fetch(`${BASE}/sign-in`);
    const crossSiteCsrf = htmlValue(await crossSitePage.text(), "csrf");
    const crossSite = await SELF.fetch(`${BASE}/sign-in`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: cookieHeader(crossSitePage),
        origin: "null",
        "sec-fetch-site": "cross-site",
      },
      body: new URLSearchParams({
        csrf: crossSiteCsrf,
        oauth_query: "",
        email: "a@example.com",
        password: "password12345",
      }),
      redirect: "manual",
    });
    expect(crossSite.status).toBe(403);
  });
});

describe("account page", () => {
  it("redirects anonymous visitors and shows the signed-in profile", async () => {
    const anonymous = await SELF.fetch(`${BASE}/account`, { redirect: "manual" });
    expect(anonymous.status).toBe(302);
    expect(anonymous.headers.get("location")).toBe(
      "/sign-in?next=%2Faccount&lang=en",
    );
    const location = new URL(anonymous.headers.get("location") ?? "", BASE);
    expect(location.pathname).toBe("/sign-in");
    expect(location.searchParams.get("next")).toBe("/account");
    expect(location.searchParams.get("lang")).toBe("en");

    const page = await SELF.fetch(`${BASE}/account?lang=ru`, {
      headers: { cookie: userACookie },
    });
    expect(page.status).toBe(200);
    expect(page.headers.get("x-robots-tag")).toContain("noindex");
    const html = await page.text();
    expect(html).toContain('lang="ru"');
    expect(html).toContain("Аккаунт и безопасность");
    expect(html).toContain("a@example.com");
    expect(html).toContain("A");
    expect(html).toContain("Одобрение");
    expect(html).toContain('name="robots"');
    expect(html).toContain('name="current_password"');
    expect(html).toContain("Настройки → Сброс");
  });

  it("changes the password, revokes OAuth grants and rejects the old password", async () => {
    const email = "account-password@example.com";
    const oldPassword = "old-password-123";
    const newPassword = "new-password-456";
    const created = await adminMutation("/admin/users", {
      email,
      password: oldPassword,
      name: "Account Password",
    });
    expect(created.status).toBe(201);
    const userId = ((await created.json()) as { user: { id: string } }).user.id;

    const cookie = await signIn(email, oldPassword);
    const grant = await oauthToken(cookie, `${BASE}/mcp`);
    const db = createDb(env.DB);
    expect(
      await db.select().from(oauthRefreshToken).where(eq(oauthRefreshToken.userId, userId)),
    ).toHaveLength(1);

    const page = await SELF.fetch(`${BASE}/account`, { headers: { cookie } });
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const csrfCookie = cookieHeader(page);
    const submit = (body: Record<string, string>, ip: string) =>
      SELF.fetch(`${BASE}/account/password`, {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          cookie: `${cookie}; ${csrfCookie}`,
          origin: BASE,
          "cf-connecting-ip": ip,
        },
        body: new URLSearchParams(body),
        redirect: "manual",
      });

    const missingCsrf = await submit(
      {
        current_password: oldPassword,
        new_password: newPassword,
        new_password_confirm: newPassword,
        lang: "en",
      },
      "198.51.100.61",
    );
    expect(missingCsrf.status).toBe(400);

    const wrongCurrent = await submit(
      {
        csrf,
        current_password: "wrong-password",
        new_password: newPassword,
        new_password_confirm: newPassword,
        lang: "en",
      },
      "198.51.100.61",
    );
    expect(wrongCurrent.status).toBe(400);
    expect(await wrongCurrent.text()).toContain("Could not change the password");

    const changed = await submit(
      {
        csrf,
        current_password: oldPassword,
        new_password: newPassword,
        new_password_confirm: newPassword,
        lang: "en",
      },
      "198.51.100.61",
    );
    expect(changed.status).toBe(302);
    expect(changed.headers.get("location")).toBe(
      "/account?lang=en&notice=passwordChanged",
    );
    expect(changed.headers.getSetCookie().join(";")).toContain("session_token");
    const newCookie = cookieHeader(changed);

    expect(
      await db.select().from(oauthAccessToken).where(eq(oauthAccessToken.userId, userId)),
    ).toHaveLength(0);
    expect(
      await db.select().from(oauthRefreshToken).where(eq(oauthRefreshToken.userId, userId)),
    ).toHaveLength(0);
    expect(
      await db.select().from(oauthConsent).where(eq(oauthConsent.userId, userId)),
    ).toHaveLength(0);

    const refresh = await SELF.fetch(`${BASE}/api/auth/spa/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: grant.refresh_token, client_id: "gymlog-spa" }),
    });
    expect(refresh.status).toBeGreaterThanOrEqual(400);
    expect(refresh.status).toBeLessThan(500);

    const audit = await db
      .select()
      .from(adminAudit)
      .where(
        and(
          eq(adminAudit.action, "account.password_change"),
          eq(adminAudit.targetId, userId),
        ),
      );
    expect(audit).toHaveLength(1);
    expect(audit[0]?.detailJson).toBeNull();

    const oldLogin = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.62",
      },
      body: JSON.stringify({ email, password: oldPassword }),
    });
    expect(oldLogin.status).toBe(401);

    const newLogin = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.62",
      },
      body: JSON.stringify({ email, password: newPassword }),
    });
    expect(newLogin.status).toBe(200);
    expect(newLogin.headers.getSetCookie().join(";")).toContain("session_token");

    const after = await SELF.fetch(`${BASE}/account`, {
      headers: { cookie: newCookie },
    });
    expect(after.status).toBe(200);
  });

  it("refuses to delete the last active administrator without the checkbox", async () => {
    const page = await SELF.fetch(`${BASE}/account`, { headers: { cookie: adminCookie } });
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const posted = await SELF.fetch(`${BASE}/account/delete`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${cookieHeader(page)}`,
        origin: BASE,
        "cf-connecting-ip": "198.51.100.63",
      },
      body: new URLSearchParams({
        csrf,
        current_password: "password12345",
        confirm_email: "admin@example.com",
        lang: "en",
      }),
      redirect: "manual",
    });
    expect(posted.status).toBe(400);
    expect(await posted.text()).toContain("Confirm that you understand");
    const db = createDb(env.DB);
    const admins = await db
      .select()
      .from(authUser)
      .where(eq(authUser.email, "admin@example.com"));
    expect(admins).toHaveLength(1);
  });

  it("deletes the account and all owned data, sessions and OAuth grants", async () => {
    const email = "account-delete@example.com";
    const password = "delete-password-123";
    const created = await adminMutation("/admin/users", {
      email,
      password,
      name: "Account Delete",
    });
    expect(created.status).toBe(201);
    const userId = ((await created.json()) as { user: { id: string } }).user.id;
    const cookie = await signIn(email, password);
    await oauthToken(cookie, `${BASE}/mcp`);
    const workoutId = "eeeeeeee-4444-4444-8444-eeeeeeeeeeee";
    const customExerciseId = "custom-account-delete";
    await seedOwnedData(userId, workoutId, customExerciseId, email);

    const page = await SELF.fetch(`${BASE}/account`, { headers: { cookie } });
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const csrfCookie = cookieHeader(page);
    const submit = (body: Record<string, string>) =>
      SELF.fetch(`${BASE}/account/delete`, {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          cookie: `${cookie}; ${csrfCookie}`,
          origin: BASE,
          "cf-connecting-ip": "198.51.100.64",
        },
        body: new URLSearchParams(body),
        redirect: "manual",
      });

    const wrongPassword = await submit({
      csrf,
      current_password: "not-the-password",
      confirm_email: email,
      lang: "en",
    });
    expect(wrongPassword.status).toBe(400);
    const db = createDb(env.DB);
    expect(await db.select().from(authUser).where(eq(authUser.id, userId))).toHaveLength(1);

    const wrongEmail = await submit({
      csrf,
      current_password: password,
      confirm_email: "other@example.com",
      lang: "en",
    });
    expect(wrongEmail.status).toBe(400);
    expect(await db.select().from(authUser).where(eq(authUser.id, userId))).toHaveLength(1);

    const deleted = await submit({
      csrf,
      current_password: password,
      confirm_email: email,
      lang: "en",
    });
    expect(deleted.status).toBe(302);
    expect(deleted.headers.get("location")).toBe("/sign-in?deleted=1&lang=en");
    expect(deleted.headers.getSetCookie().join(";")).toContain("session_token");

    await expectOwnedDataDeleted(userId, workoutId, customExerciseId);

    const audit = await db
      .select()
      .from(adminAudit)
      .where(and(eq(adminAudit.action, "account.delete"), eq(adminAudit.targetId, userId)));
    expect(audit).toHaveLength(1);
    expect(audit[0]?.detailJson).toBeNull();
    expect(audit[0]?.detailJson ?? "").not.toContain(email);

    const allAudit = await db.select().from(adminAudit);
    expect(JSON.stringify(allAudit)).not.toContain(email);
    const anonymized = allAudit.filter(
      (row) =>
        row.id === `${workoutId}-registration-audit` ||
        row.id === `${workoutId}-actor-audit`,
    );
    expect(anonymized).toHaveLength(2);
    for (const row of anonymized) {
      expect(row.actorUserId).toBeNull();
      expect(row.targetId).toBeNull();
      expect(row.detailJson).toBeNull();
      expect(row.ipAddress).toBeNull();
    }

    const login = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.65",
      },
      body: JSON.stringify({ email, password }),
    });
    expect(login.status).toBe(401);

    const signInPage = await SELF.fetch(`${BASE}/sign-in?deleted=1&lang=en`);
    expect(signInPage.status).toBe(200);
    const signInHtml = await signInPage.text();
    expect(signInHtml).toContain("Your account and its server data have been deleted");
    expect(signInHtml).toContain("Settings → Reset");
  });
});

describe("admin permanent user deletion", () => {
  it("rejects a normal user and protects the admin's own account", async () => {
    const normal = await SELF.fetch(`${BASE}/admin/panel/users/x/delete`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: userACookie,
        origin: BASE,
      },
      body: new URLSearchParams({ confirm_email: "a@example.com", lang: "en" }),
      redirect: "manual",
    });
    expect(normal.status).toBe(403);

    const page = await SELF.fetch(`${BASE}/admin/panel/users?q=admin%40example.com`, {
      headers: { cookie: adminCookie },
    });
    const html = await page.text();
    const csrf = htmlValue(html, "csrf");
    const db = createDb(env.DB);
    const adminRows = await db
      .select()
      .from(authUser)
      .where(eq(authUser.email, "admin@example.com"));
    const adminId = adminRows[0]!.id;
    const selfDelete = await SELF.fetch(`${BASE}/admin/panel/users/${adminId}/delete`, {
      method: "POST",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        cookie: `${adminCookie}; ${cookieHeader(page)}`,
        origin: BASE,
      },
      body: new URLSearchParams({
        csrf,
        confirm_email: "admin@example.com",
        lang: "en",
      }),
      redirect: "manual",
    });
    expect(selfDelete.status).toBe(302);
    expect(selfDelete.headers.get("location")).toContain("notice=actionFailed");
    expect(await db.select().from(authUser).where(eq(authUser.id, adminId))).toHaveLength(1);
  });

  it("requires the exact email and deletes the user's data, sessions and OAuth grants", async () => {
    const email = "admin-delete@example.com";
    const password = "admin-delete-password-123";
    const created = await adminMutation("/admin/users", {
      email,
      password,
      name: "Admin Delete",
    });
    expect(created.status).toBe(201);
    const userId = ((await created.json()) as { user: { id: string } }).user.id;
    const userCookie = await signIn(email, password);
    await oauthToken(userCookie, `${BASE}/mcp`);
    const workoutId = "ffffffff-4444-4444-8444-ffffffffffff";
    const customExerciseId = "custom-admin-delete";
    await seedOwnedData(userId, workoutId, customExerciseId, email);

    const page = await SELF.fetch(`${BASE}/admin/panel/users?q=admin-delete%40example.com`, {
      headers: { cookie: adminCookie },
    });
    const html = await page.text();
    expect(html).toContain("Delete permanently");
    expect(html).toContain('name="confirm_email"');
    const csrf = htmlValue(html, "csrf");
    const csrfCookie = cookieHeader(page);
    const submit = (body: Record<string, string>) =>
      SELF.fetch(`${BASE}/admin/panel/users/${userId}/delete`, {
        method: "POST",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          cookie: `${adminCookie}; ${csrfCookie}`,
          origin: BASE,
        },
        body: new URLSearchParams(body),
        redirect: "manual",
      });

    const missingCsrf = await submit({
      confirm_email: email,
      lang: "en",
    });
    expect(missingCsrf.status).toBe(400);

    const wrongEmail = await submit({
      csrf,
      confirm_email: "wrong@example.com",
      lang: "en",
    });
    expect(wrongEmail.status).toBe(302);
    expect(wrongEmail.headers.get("location")).toContain("notice=deleteConfirm");
    const db = createDb(env.DB);
    expect(await db.select().from(authUser).where(eq(authUser.id, userId))).toHaveLength(1);

    const deleted = await submit({
      csrf,
      confirm_email: email,
      lang: "en",
    });
    expect(deleted.status).toBe(302);
    expect(deleted.headers.get("location")).toContain("notice=userDeleted");

    await expectOwnedDataDeleted(userId, workoutId, customExerciseId);

    const audit = await db
      .select()
      .from(adminAudit)
      .where(and(eq(adminAudit.action, "user.delete"), eq(adminAudit.targetId, userId)));
    expect(audit).toHaveLength(1);
    expect(audit[0]?.detailJson).toBeNull();

    const allAudit = await db.select().from(adminAudit);
    expect(JSON.stringify(allAudit)).not.toContain(email);
    const anonymized = allAudit.filter(
      (row) =>
        row.id === `${workoutId}-registration-audit` ||
        row.id === `${workoutId}-actor-audit`,
    );
    expect(anonymized).toHaveLength(2);
    for (const row of anonymized) {
      expect(row.actorUserId).toBeNull();
      expect(row.targetId).toBeNull();
      expect(row.detailJson).toBeNull();
      expect(row.ipAddress).toBeNull();
    }

    const login = await SELF.fetch(`${BASE}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        origin: BASE,
        "cf-connecting-ip": "198.51.100.66",
      },
      body: JSON.stringify({ email, password }),
    });
    expect(login.status).toBe(401);
  });
});

describe("MCP vocabulary and reads", () => {
  it("lists tools", async () => {
    const response = await mcpCall(userAToken, "tools/list", {});
    expect(response.status).toBe(200);
    const names = response.payload.result?.tools?.map((tool) => tool.name) ?? [];
    expect(names).toEqual(
      expect.arrayContaining([
        "get_exercise_facets",
        "search_exercises",
        "log_workout",
        "get_week_summary",
        "delete_workout",
        "undo_last_change",
      ]),
    );
  });

  it("returns the complete facet dictionary with counts", async () => {
    const facets = await tool(userAToken, "get_exercise_facets", {});
    expect(facets.muscle_groups).toHaveLength(11);
    expect(facets.equipment).toHaveLength(28);
    expect(facets.categories).toHaveLength(10);
    expect(facets.targets).toHaveLength(19);
    const quads = facets.muscle_groups.find((item: { id: string }) => item.id === "quads");
    expect(quads.exercise_count).toBeGreaterThan(0);
  });

  it("accepts both id and Russian label in search", async () => {
    const byId = await tool(userAToken, "search_exercises", {
      muscle_group: "quads",
      equipment: "barbell",
    });
    const byLabel = await tool(userAToken, "search_exercises", {
      muscle_group: "Квадрицепсы",
      equipment: "Штанга",
    });
    expect(byId.items.map((item: { id: string }) => item.id)).toEqual(
      byLabel.items.map((item: { id: string }) => item.id),
    );
    expect(byId.items.map((item: { id: string }) => item.id)).toContain("ds-0043");
  });

  it("returns a full exercise card and tolerates a typo", async () => {
    const card = await tool(userAToken, "get_exercise", { name: "Жим штанги лёжа" });
    expect(card.ok).toBe(true);
    expect(card.exercise.instructions_ru.length).toBeGreaterThan(0);
    expect(card.exercise.media_url).toContain("videos/0025");
    expect(card.exercise.aliases.length).toBeGreaterThan(0);

    const typo = await tool(userAToken, "get_exercise", { name: "Жим штанг лежа" });
    expect(typo.ok).toBe(true);
    expect(typo.exercise.id).toBe("ds-0025");
  });

  it("writes a workout and replays the same request_id", async () => {
    const first = await tool(userAToken, "log_workout", {
      request_id: "test-log-1",
      date: "2026-11-30",
      note: "first",
      exercises: [
        {
          exercise: "Жим штанги лёжа",
          sets: [
            { weight: 80, reps: 5 },
            { weight: 80, reps: 5 },
          ],
        },
      ],
    });
    expect(first.ok).toBe(true);
    expect(first.duplicate).toBe(false);
    loggedWorkoutId = first.workout.workout.id;
    const second = await tool(userAToken, "log_workout", {
      request_id: "test-log-1",
      date: "2026-11-30",
      note: "first",
      exercises: [{ exercise: "Жим штанги лёжа", sets: [{ weight: 80, reps: 5 }] }],
    });
    expect(second.duplicate).toBe(true);
    expect(second.workout.workout.id).toBe(loggedWorkoutId);
  });

  it("returns aggregates and ExerciseRef metadata in history", async () => {
    const summary = await tool(userAToken, "get_week_summary", {
      from: "2026-11-30",
      to: "2026-12-01",
    });
    expect(summary.workouts).toBe(1);
    expect(summary.sets).toBe(2);
    expect(summary.volume).toBe(800);
    expect(summary.by_muscle_group[0]).toMatchObject({ id: "chest", label_ru: "Грудь" });

    const history = await tool(userAToken, "get_exercise_history", {
      exercise: "Жим штанги лёжа",
    });
    expect(history.exercise.primary_muscle_group.label_ru).toBe("Грудь");
    expect(history.exercise.equipment.label_ru).toBe("Штанга");
    expect(history.sessions).toHaveLength(1);
    expect(history.stats.pr).toBe(80);

    const workout = await tool(userAToken, "get_workout", { id: loggedWorkoutId });
    expect(workout.workout.workout.id).toBe(loggedWorkoutId);
    expect(workout.workout.exercises[0].exercise.primary_muscle_group.label_ru).toBe("Грудь");
    expect(workout.workout.exercises[0].exercise.equipment.label_ru).toBe("Штанга");
    expect(workout.workout.exercises[0].volume).toBe(800);

    const list = await tool(userAToken, "list_workouts", { from: "2026-11-30", to: "2026-11-30" });
    expect(list.items).toHaveLength(1);
    expect(list.items[0].exercises[0].id).toBe("ds-0025");

    const card = await tool(userAToken, "get_exercise", { name: "Жим штанги лёжа" });
    expect(card.exercise.pr).toBe(80);
    expect(card.exercise.e1rm).toBeGreaterThan(90);
  });
});

describe("negative MCP cases", () => {
  it("asks for clarification instead of guessing on an ambiguous name", async () => {
    const result = await tool(userAToken, "log_workout", {
      request_id: "ambiguous-1",
      exercises: [{ exercise: "Жим", sets: [{ weight: 50, reps: 5 }] }],
    });
    expect(result.ok).toBe(false);
    expect(result.error.code).toBe("AMBIGUOUS_EXERCISE");
    expect(result.candidates.length).toBeGreaterThan(1);
    expect(result.candidates[0].primary_muscle_group.label_ru).toBeTruthy();
  });

  it("does not leak another user's workout", async () => {
    const result = await tool(userBMcpToken, "get_workout", { id: loggedWorkoutId });
    expect(result.ok).toBe(false);
    expect(result.error.code).toBe("WORKOUT_NOT_FOUND");
  });

  it("rejects an expired confirm token", async () => {
    const preview = await tool(userAToken, "delete_workout", {
      request_id: "delete-preview-1",
      workout_id: loggedWorkoutId,
    });
    expect(preview.requires_confirmation).toBe(true);
    await env.DB.prepare("UPDATE pending_actions SET expires_at = ? WHERE id = ?")
      .bind(Date.now() - 1000, preview.confirm_token)
      .run();
    const result = await tool(userAToken, "delete_workout", {
      request_id: "delete-expired-1",
      workout_id: loggedWorkoutId,
      confirm_token: preview.confirm_token,
    });
    expect(result.ok).toBe(false);
    expect(result.error.code).toBe("CONFIRM_EXPIRED");
  });
});

describe("destructive flow and undo", () => {
  it("deletes only after confirmation and undo restores the workout", async () => {
    const preview = await tool(userAToken, "delete_workout", {
      request_id: "delete-preview-2",
      workout_id: loggedWorkoutId,
    });
    const deleted = await tool(userAToken, "delete_workout", {
      request_id: "delete-exec-2",
      workout_id: loggedWorkoutId,
      confirm_token: preview.confirm_token,
    });
    expect(deleted.ok).toBe(true);
    const gone = await tool(userAToken, "get_workout", { id: loggedWorkoutId });
    expect(gone.ok).toBe(false);

    const undone = await tool(userAToken, "undo_last_change", { request_id: "undo-1" });
    expect(undone.ok).toBe(true);
    expect(undone.undone_tool).toBe("delete_workout");
    const restored = await tool(userAToken, "get_workout", { id: loggedWorkoutId });
    expect(restored.ok).toBe(true);
    expect(restored.workout.workout.id).toBe(loggedWorkoutId);
  });
});

describe("sync union", () => {
  it("unions workouts and notes, and applies set edits without duplicates", async () => {
    const workoutId = "11111111-1111-4111-8111-111111111111";
    const first = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: {
              id: workoutId,
              date: "2026-11-29",
              note: "first",
              createdAt: 1,
              updatedAt: 1,
            },
            exercises: [
              {
                id: "entry-1",
                exerciseId: "ds-0025",
                position: 1,
                sets: [
                  {
                    id: "set-1",
                    position: 1,
                    weight: 80,
                    reps: 5,
                    createdAt: 1,
                    updatedAt: 1,
                  },
                ],
              },
            ],
          },
        ],
      }),
    });
    expect(first.status).toBe(200);
    let state = (await first.json()) as any;
    expect(state.workouts).toHaveLength(1);
    expect(state.workouts[0].exercises[0].sets).toHaveLength(1);

    const second = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: {
              id: workoutId,
              date: "2026-11-29",
              note: "second",
              createdAt: 1,
              updatedAt: 2,
            },
            exercises: [
              {
                id: "entry-1",
                exerciseId: "ds-0025",
                position: 1,
                sets: [
                  {
                    id: "set-2",
                    position: 2,
                    weight: 85,
                    reps: 5,
                    createdAt: 2,
                    updatedAt: 2,
                  },
                  {
                    id: "set-1",
                    position: 1,
                    weight: 82.5,
                    reps: 5,
                    createdAt: 2,
                    updatedAt: 2,
                  },
                ],
              },
            ],
          },
        ],
      }),
    });
    expect(second.status).toBe(200);
    state = (await second.json()) as any;
    const sets = state.workouts[0].exercises[0].sets;
    expect(sets).toHaveLength(2);
    expect(sets.find((set: any) => set.id === "set-1").weight).toBe(82.5);
    expect(sets.some((set: any) => set.weight === 85 && set.id === "set-2")).toBe(true);
    expect(state.workouts[0].workout.note).toContain("---");

    const beforeRepeat = sets.length;
    const repeat = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: {
              id: workoutId,
              date: "2026-11-29",
              note: "second",
              createdAt: 1,
              updatedAt: 2,
            },
            exercises: [
              {
                id: "entry-1",
                exerciseId: "ds-0025",
                position: 1,
                sets: [
                  {
                    id: "set-2",
                    position: 2,
                    weight: 85,
                    reps: 5,
                    createdAt: 2,
                    updatedAt: 2,
                  },
                  {
                    id: "set-1",
                    position: 1,
                    weight: 82.5,
                    reps: 5,
                    createdAt: 2,
                    updatedAt: 2,
                  },
                ],
              },
            ],
          },
        ],
      }),
    });
    expect(repeat.status).toBe(200);
    const repeated = (await repeat.json()) as any;
    expect(repeated.workouts[0].exercises[0].sets).toHaveLength(beforeRepeat);

    const get = await api(userBToken, "/api/sync");
    expect(get.status).toBe(200);
    const fetched = (await get.json()) as any;
    expect(fetched.workouts[0].exercises[0].exercise.primary_muscle_group.label_ru).toBe("Грудь");
  });

  it("keeps both custom exercise versions when the name changes", async () => {
    const first = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [],
        customExercises: [
          {
            id: "custom-1",
            name: "My Press",
            nameRu: "Мой жим",
            category: "chest",
            equipment: "barbell",
            target: "pectorals",
            muscleGroup: "chest",
            secondaryMuscles: [],
            instructionStepsRu: ["step"],
            isActive: true,
            createdAt: 1,
            updatedAt: 1,
          },
        ],
      }),
    });
    expect(first.status).toBe(200);
    const second = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [],
        customExercises: [
          {
            id: "custom-1",
            name: "Other Press",
            nameRu: "Другой жим",
            category: "chest",
            equipment: "barbell",
            target: "pectorals",
            muscleGroup: "chest",
            secondaryMuscles: [],
            instructionStepsRu: ["step"],
            isActive: true,
            createdAt: 2,
            updatedAt: 2,
          },
        ],
      }),
    });
    expect(second.status).toBe(200);
    const state = (await second.json()) as any;
    const names = state.customExercises.map((item: any) => item.name).sort();
    expect(names).toEqual(["My Press", "Other Press"]);
  });

  it("does not expose one user's sync state to another", async () => {
    const tampered = `${userAToken.slice(0, -4)}AAAA`;
    const other = await api(tampered, "/api/sync");
    expect([401, 403]).toContain(other.status);
  });

  it("rejects a workout id owned by another user", async () => {
    const tokenA = (await oauthToken(userACookie, `${BASE}/api`)).access_token;
    const workoutId = "aaaaaaaa-2222-4222-8222-aaaaaaaaaaaa";
    const created = await api(tokenA, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: { id: workoutId, date: "2026-11-20", createdAt: 1, updatedAt: 1 },
            exercises: [
              {
                id: "a-entry",
                exerciseId: "ds-0025",
                sets: [{ id: "a-set", weight: 60, reps: 5, position: 1 }],
              },
            ],
          },
        ],
      }),
    });
    expect(created.status).toBe(200);

    const intruded = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: { id: workoutId, date: "2026-11-20", createdAt: 1, updatedAt: 1 },
            exercises: [
              {
                id: "b-entry",
                exerciseId: "ds-0025",
                sets: [{ id: "b-set", weight: 100, reps: 1, position: 1 }],
              },
            ],
          },
        ],
      }),
    });
    expect(intruded.status).toBe(409);

    const state = (await (await api(tokenA, "/api/sync")).json()) as any;
    const workout = state.workouts.find((item: any) => item.workout.id === workoutId);
    const setIds = workout.exercises.flatMap((entry: any) => entry.sets.map((set: any) => set.id));
    expect(setIds).toEqual(["a-set"]);
  });

  it("applies workout and set edits instead of reverting or duplicating", async () => {
    const workoutId = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb";
    const push = (date: string, startTime: string, weight: number) =>
      api(userBToken, "/api/sync", {
        method: "POST",
        body: JSON.stringify({
          workouts: [
            {
              workout: {
                id: workoutId,
                date,
                startTime,
                createdAt: 1,
                updatedAt: weight,
              },
              exercises: [
                {
                  id: "edit-entry",
                  exerciseId: "ds-0025",
                  sets: [{ id: "edit-set", weight, reps: 5, position: 1, updatedAt: weight }],
                },
              ],
            },
          ],
        }),
      });

    expect((await push("2026-11-21", "10:00", 60)).status).toBe(200);
    expect((await push("2026-11-22", "11:00", 65)).status).toBe(200);

    const state = (await (await api(userBToken, "/api/sync")).json()) as any;
    const workout = state.workouts.find((item: any) => item.workout.id === workoutId);
    expect(workout.workout.date).toBe("2026-11-22");
    expect(workout.workout.startTime).toBe("11:00");
    expect(workout.exercises[0].sets).toHaveLength(1);
    expect(workout.exercises[0].sets[0].weight).toBe(65);
  });

  it("persists edits to an owned custom exercise", async () => {
    const id = "custom-edit-1";
    const base = {
      id,
      name: "Edit Press",
      nameRu: "Правка жима",
      category: "chest",
      equipment: "barbell",
      target: "pectorals",
      muscleGroup: "chest",
      secondaryMuscles: [],
      createdAt: 1,
    };
    const first = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [],
        customExercises: [{ ...base, instructionStepsRu: ["старое"], isActive: true, updatedAt: 1 }],
      }),
    });
    expect(first.status).toBe(200);

    const second = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [],
        customExercises: [{ ...base, instructionStepsRu: ["новое"], isActive: false, updatedAt: 2 }],
      }),
    });
    expect(second.status).toBe(200);
    const state = (await second.json()) as any;
    const exercise = state.customExercises.find((item: any) => item.id === id);
    expect(exercise.instructionStepsRu).toEqual(["новое"]);
    expect(exercise.isActive).toBe(false);
  });

  it("hides custom exercises deleted in the SPA", async () => {
    const base = {
      category: "chest",
      equipment: "barbell",
      target: "pectorals",
      muscleGroup: "chest",
      secondaryMuscles: [],
      instructionStepsRu: [],
      isActive: true,
      createdAt: 1,
      updatedAt: 1,
    };
    const created = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [],
        customExercises: [
          { ...base, id: "custom-del-unused", name: "Unused Press", nameRu: "Лишний жим" },
          { ...base, id: "custom-del-used", name: "Used Press", nameRu: "Нужный жим" },
        ],
      }),
    });
    expect(created.status).toBe(200);

    const withWorkout = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: {
              id: "cccccccc-2222-4222-8222-cccccccccccc",
              date: "2026-11-25",
              createdAt: 1,
              updatedAt: 1,
            },
            exercises: [
              {
                id: "used-entry",
                exerciseId: "custom-del-used",
                sets: [{ id: "used-set", weight: 50, reps: 5, position: 1 }],
              },
            ],
          },
        ],
      }),
    });
    expect(withWorkout.status).toBe(200);

    const removed = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [],
        deletedExerciseIds: ["custom-del-unused", "custom-del-used"],
      }),
    });
    expect(removed.status).toBe(200);
    const state = (await removed.json()) as any;
    expect(state.customExercises.find((item: any) => item.id === "custom-del-unused")?.isActive).toBe(false);
    expect(state.customExercises.find((item: any) => item.id === "custom-del-used")?.isActive).toBe(false);
  });
});

describe("workout and set deletes through sync", () => {
  const deletedWorkoutId = "dddddddd-3333-4333-8333-dddddddddddd";

  function bundle(id: string, date: string, setIds: string[] = [`${id}-set`]) {
    return {
      workout: { id, date, createdAt: 10, updatedAt: 10 },
      exercises: [
        {
          id: `${id}-entry`,
          exerciseId: "ds-0025",
          position: 1,
          sets: setIds.map((setId, index) => ({
            id: setId,
            position: index + 1,
            weight: 70,
            reps: 5,
            createdAt: 10,
            updatedAt: 10,
          })),
        },
      ],
    };
  }

  function findWorkout(state: any, id: string) {
    return state.workouts.find((item: any) => item.workout.id === id);
  }

  it("soft-deletes a workout, hides it from MCP and blocks a stale client", async () => {
    const created = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [bundle(deletedWorkoutId, "2026-11-23")] }),
    });
    expect(created.status).toBe(200);
    expect((await tool(userBMcpToken, "get_workout", { id: deletedWorkoutId })).ok).toBe(true);

    const removed = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [], deletedWorkoutIds: [deletedWorkoutId] }),
    });
    expect(removed.status).toBe(200);
    const afterDelete = (await removed.json()) as any;
    const deleted = findWorkout(afterDelete, deletedWorkoutId);
    expect(typeof deleted.workout.deletedAt).toBe("number");

    const state = (await (await api(userBToken, "/api/sync")).json()) as any;
    const fromApi = findWorkout(state, deletedWorkoutId);
    expect(typeof fromApi.workout.deletedAt).toBe("number");
    expect((await tool(userBMcpToken, "get_workout", { id: deletedWorkoutId })).ok).toBe(false);
    const list = await tool(userBMcpToken, "list_workouts", { from: "2026-11-23", to: "2026-11-23" });
    expect(list.items.some((item: any) => item.id === deletedWorkoutId)).toBe(false);

    const db = createDb(env.DB);
    const workoutRows = await db.select().from(workouts).where(eq(workouts.id, deletedWorkoutId));
    expect(workoutRows).toHaveLength(1);
    expect(typeof workoutRows[0]!.deletedAt).toBe("number");
    expect(
      await db.select().from(workoutExercises).where(eq(workoutExercises.workoutId, deletedWorkoutId)),
    ).toHaveLength(1);

    // Repeating the delete keeps the original tombstone timestamp.
    const repeated = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [], deletedWorkoutIds: [deletedWorkoutId] }),
    });
    expect(repeated.status).toBe(200);
    const repeatedWorkout = findWorkout((await repeated.json()) as any, deletedWorkoutId);
    expect(repeatedWorkout.workout.deletedAt).toBe(deleted.workout.deletedAt);

    // A device that has not synced yet must not resurrect the workout or add
    // new rows to it.
    const stale = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [bundle(deletedWorkoutId, "2026-11-24")] }),
    });
    expect(stale.status).toBe(200);
    const staleState = (await stale.json()) as any;
    const staleWorkout = findWorkout(staleState, deletedWorkoutId);
    expect(typeof staleWorkout.workout.deletedAt).toBe("number");
    expect(staleWorkout.workout.date).toBe("2026-11-23");
    expect((await tool(userBMcpToken, "get_workout", { id: deletedWorkoutId })).ok).toBe(false);
    expect(await db.select().from(workouts).where(eq(workouts.id, deletedWorkoutId))).toHaveLength(1);
  });

  it("soft-deletes a set, keeps the rest and blocks a stale client", async () => {
    const workoutId = "eeeeeeee-4444-4444-8444-eeeeeeeeeeee";
    const deletedSetId = `${workoutId}-set-1`;
    const keptSetId = `${workoutId}-set-2`;
    const created = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [bundle(workoutId, "2026-11-22", [deletedSetId, keptSetId])],
      }),
    });
    expect(created.status).toBe(200);
    expect((await tool(userBMcpToken, "get_workout", { id: workoutId })).workout.exercises[0].sets).toHaveLength(2);

    const removed = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [], deletedSetIds: [deletedSetId] }),
    });
    expect(removed.status).toBe(200);
    const afterDelete = findWorkout((await removed.json()) as any, workoutId);
    const deletedSet = afterDelete.exercises[0].sets.find((set: any) => set.id === deletedSetId);
    const keptSet = afterDelete.exercises[0].sets.find((set: any) => set.id === keptSetId);
    expect(typeof deletedSet.deletedAt).toBe("number");
    expect(keptSet.deletedAt).toBeNull();

    const state = (await (await api(userBToken, "/api/sync")).json()) as any;
    const fromApi = findWorkout(state, workoutId);
    expect(
      fromApi.exercises[0].sets.find((set: any) => set.id === deletedSetId).deletedAt,
    ).toBe(deletedSet.deletedAt);
    const mcpWorkout = await tool(userBMcpToken, "get_workout", { id: workoutId });
    expect(mcpWorkout.workout.exercises[0].sets.map((set: any) => set.id)).toEqual([keptSetId]);

    const db = createDb(env.DB);
    const setRows = await db.select().from(sets).where(eq(sets.workoutId, workoutId));
    expect(typeof setRows.find((row) => row.id === deletedSetId)!.deletedAt).toBe("number");
    expect(setRows.find((row) => row.id === keptSetId)!.deletedAt).toBeNull();

    // Repeating the delete keeps the original tombstone timestamp.
    const repeated = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [], deletedSetIds: [deletedSetId] }),
    });
    expect(repeated.status).toBe(200);
    const repeatedSet = findWorkout((await repeated.json()) as any, workoutId).exercises[0].sets.find(
      (set: any) => set.id === deletedSetId,
    );
    expect(repeatedSet.deletedAt).toBe(deletedSet.deletedAt);

    // A stale device pushing the deleted set must not revive it or its weight.
    const stale = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({
        workouts: [
          {
            workout: { id: workoutId, date: "2026-11-22", createdAt: 10, updatedAt: 20 },
            exercises: [
              {
                id: `${workoutId}-entry`,
                exerciseId: "ds-0025",
                position: 1,
                sets: [
                  { id: deletedSetId, position: 1, weight: 99, reps: 5, createdAt: 10, updatedAt: 20 },
                  { id: keptSetId, position: 2, weight: 70, reps: 5, createdAt: 10, updatedAt: 10 },
                ],
              },
            ],
          },
        ],
      }),
    });
    expect(stale.status).toBe(200);
    const staleWorkout = findWorkout((await stale.json()) as any, workoutId);
    const staleDeletedSet = staleWorkout.exercises[0].sets.find((set: any) => set.id === deletedSetId);
    expect(typeof staleDeletedSet.deletedAt).toBe("number");
    expect(staleDeletedSet.weight).toBe(70);
    const staleMcp = await tool(userBMcpToken, "get_workout", { id: workoutId });
    expect(staleMcp.workout.exercises[0].sets.map((set: any) => set.id)).toEqual([keptSetId]);
  });

  it("rejects deleting another user's workout or set and keeps them", async () => {
    const created = await tool(userAToken, "log_workout", {
      request_id: "foreign-delete-create-1",
      date: "2026-11-19",
      exercises: [{ exercise: "ds-0025", sets: [{ weight: 50, reps: 5 }] }],
    });
    expect(created.ok).toBe(true);
    const foreignWorkoutId = created.workout.workout.id as string;
    const foreignSetId = created.workout.exercises[0].sets[0].id as string;

    const workoutAttempt = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [], deletedWorkoutIds: [foreignWorkoutId] }),
    });
    expect(workoutAttempt.status).toBe(409);

    const setAttempt = await api(userBToken, "/api/sync", {
      method: "POST",
      body: JSON.stringify({ workouts: [], deletedSetIds: [foreignSetId] }),
    });
    expect(setAttempt.status).toBe(409);

    const stillThere = await tool(userAToken, "get_workout", { id: foreignWorkoutId });
    expect(stillThere.ok).toBe(true);
    expect(stillThere.workout.workout.deletedAt).toBeNull();

    const db = createDb(env.DB);
    const workoutRows = await db.select().from(workouts).where(eq(workouts.id, foreignWorkoutId));
    expect(workoutRows).toHaveLength(1);
    expect(workoutRows[0]!.deletedAt).toBeNull();
    const setRows = await db.select().from(sets).where(eq(sets.id, foreignSetId));
    expect(setRows).toHaveLength(1);
    expect(setRows[0]!.deletedAt).toBeNull();
  });
});
