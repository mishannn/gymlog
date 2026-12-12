/**
 * Better Auth tables for PostgreSQL.
 *
 * Mirrors the official Better Auth schema description. Drizzle is the source
 * of truth: `npm run db:generate` produces the SQL migrations for every table
 * in `src/db`, including these. Update this file after changing Better Auth
 * plugins and regenerate the migration.
 */
import { boolean, index, integer, jsonb, pgTable, text, timestamp, uniqueIndex } from "drizzle-orm/pg-core";

const date = (name: string) => timestamp(name, { withTimezone: true, mode: "date" });
const bool = (name: string) => boolean(name);
const json = <T>(name: string) => jsonb(name).$type<T>();

export const user = pgTable("user", {
  id: text("id").primaryKey(),
  name: text("name").notNull(),
  email: text("email").notNull().unique(),
  emailVerified: bool("emailVerified").notNull().default(false),
  image: text("image"),
  createdAt: date("createdAt").notNull(),
  updatedAt: date("updatedAt").notNull(),
  role: text("role"),
  banned: bool("banned").default(false),
  banReason: text("banReason"),
  banExpires: date("banExpires"),
});

export const session = pgTable(
  "session",
  {
    id: text("id").primaryKey(),
    expiresAt: date("expiresAt").notNull(),
    token: text("token").notNull().unique(),
    createdAt: date("createdAt").notNull(),
    updatedAt: date("updatedAt").notNull(),
    ipAddress: text("ipAddress"),
    userAgent: text("userAgent"),
    userId: text("userId")
      .notNull()
      .references(() => user.id, { onDelete: "cascade" }),
    impersonatedBy: text("impersonatedBy"),
  },
  (table) => [index("session_userId_idx").on(table.userId)],
);

export const account = pgTable(
  "account",
  {
    id: text("id").primaryKey(),
    accountId: text("accountId").notNull(),
    providerId: text("providerId").notNull(),
    userId: text("userId")
      .notNull()
      .references(() => user.id, { onDelete: "cascade" }),
    accessToken: text("accessToken"),
    refreshToken: text("refreshToken"),
    idToken: text("idToken"),
    accessTokenExpiresAt: date("accessTokenExpiresAt"),
    refreshTokenExpiresAt: date("refreshTokenExpiresAt"),
    scope: text("scope"),
    password: text("password"),
    createdAt: date("createdAt").notNull(),
    updatedAt: date("updatedAt").notNull(),
  },
  (table) => [index("account_userId_idx").on(table.userId)],
);

export const verification = pgTable(
  "verification",
  {
    id: text("id").primaryKey(),
    identifier: text("identifier").notNull(),
    value: text("value").notNull(),
    expiresAt: date("expiresAt").notNull(),
    createdAt: date("createdAt").notNull(),
    updatedAt: date("updatedAt").notNull(),
  },
  (table) => [index("verification_identifier_idx").on(table.identifier)],
);

export const jwks = pgTable("jwks", {
  id: text("id").primaryKey(),
  publicKey: text("publicKey").notNull(),
  privateKey: text("privateKey").notNull(),
  createdAt: date("createdAt").notNull(),
  expiresAt: date("expiresAt"),
  alg: text("alg"),
  crv: text("crv"),
});

export const oauthClient = pgTable(
  "oauthClient",
  {
    id: text("id").primaryKey(),
    clientId: text("clientId").notNull().unique(),
    clientSecret: text("clientSecret"),
    clientDiscoveryId: text("clientDiscoveryId"),
    disabled: bool("disabled").default(false),
    skipConsent: bool("skipConsent"),
    enableEndSession: bool("enableEndSession"),
    subjectType: text("subjectType"),
    scopes: json<string[]>("scopes"),
    clientCredentialsScopes: json<string[]>("clientCredentialsScopes"),
    userId: text("userId").references(() => user.id, { onDelete: "set null" }),
    createdAt: date("createdAt"),
    updatedAt: date("updatedAt"),
    name: text("name"),
    uri: text("uri"),
    icon: text("icon"),
    contacts: json<string[]>("contacts"),
    tos: text("tos"),
    policy: text("policy"),
    softwareId: text("softwareId"),
    softwareVersion: text("softwareVersion"),
    softwareStatement: text("softwareStatement"),
    redirectUris: json<string[]>("redirectUris").notNull(),
    postLogoutRedirectUris: json<string[]>("postLogoutRedirectUris"),
    backchannelLogoutUri: text("backchannelLogoutUri"),
    backchannelLogoutSessionRequired: bool("backchannelLogoutSessionRequired"),
    tokenEndpointAuthMethod: text("tokenEndpointAuthMethod"),
    applicationType: text("applicationType"),
    jwks: json<Record<string, unknown>>("jwks"),
    jwksUri: text("jwksUri"),
    grantTypes: json<string[]>("grantTypes"),
    responseTypes: json<string[]>("responseTypes"),
    requirePKCE: bool("requirePKCE"),
    dpopBoundAccessTokens: bool("dpopBoundAccessTokens"),
    referenceId: text("referenceId"),
    metadata: json<Record<string, unknown>>("metadata"),
  },
  (table) => [index("oauthClient_userId_idx").on(table.userId)],
);

export const oauthResource = pgTable("oauthResource", {
  id: text("id").primaryKey(),
  identifier: text("identifier").notNull().unique(),
  name: text("name").notNull(),
  accessTokenTtl: integer("accessTokenTtl"),
  refreshTokenTtl: integer("refreshTokenTtl"),
  signingAlgorithm: text("signingAlgorithm"),
  signingKeyId: text("signingKeyId"),
  allowedScopes: json<string[]>("allowedScopes"),
  customClaims: json<Record<string, unknown>>("customClaims"),
  dpopBoundAccessTokensRequired: bool("dpopBoundAccessTokensRequired"),
  disabled: bool("disabled").default(false),
  createdAt: date("createdAt"),
  updatedAt: date("updatedAt"),
  policyVersion: integer("policyVersion"),
  metadata: json<Record<string, unknown>>("metadata"),
});

export const oauthClientResource = pgTable(
  "oauthClientResource",
  {
    id: text("id").primaryKey(),
    clientId: text("clientId")
      .notNull()
      .references(() => oauthClient.clientId, { onDelete: "cascade" }),
    resourceId: text("resourceId")
      .notNull()
      .references(() => oauthResource.identifier, { onDelete: "cascade" }),
    metadata: json<Record<string, unknown>>("metadata"),
    createdAt: date("createdAt"),
  },
  (table) => [
    uniqueIndex("oauthClientResource_clientId_resourceId_uidx").on(table.clientId, table.resourceId),
  ],
);

export const oauthRefreshToken = pgTable("oauthRefreshToken", {
  id: text("id").primaryKey(),
  token: text("token").notNull().unique(),
  clientId: text("clientId")
    .notNull()
    .references(() => oauthClient.clientId, { onDelete: "cascade" }),
  sessionId: text("sessionId").references(() => session.id, { onDelete: "set null" }),
  userId: text("userId")
    .notNull()
    .references(() => user.id, { onDelete: "cascade" }),
  referenceId: text("referenceId"),
  authorizationCodeId: text("authorizationCodeId"),
  resources: json<string[]>("resources"),
  requestedUserInfoClaims: json<string[]>("requestedUserInfoClaims"),
  expiresAt: date("expiresAt"),
  createdAt: date("createdAt"),
  revoked: date("revoked"),
  rotatedAt: date("rotatedAt"),
  rotationReplayResponse: text("rotationReplayResponse"),
  rotationReplayExpiresAt: date("rotationReplayExpiresAt"),
  authTime: date("authTime"),
  confirmation: json<Record<string, unknown>>("confirmation"),
  scopes: json<string[]>("scopes").notNull(),
});

export const oauthAccessToken = pgTable("oauthAccessToken", {
  id: text("id").primaryKey(),
  token: text("token").unique(),
  clientId: text("clientId")
    .notNull()
    .references(() => oauthClient.clientId, { onDelete: "cascade" }),
  sessionId: text("sessionId").references(() => session.id, { onDelete: "set null" }),
  userId: text("userId").references(() => user.id, { onDelete: "cascade" }),
  referenceId: text("referenceId"),
  authorizationCodeId: text("authorizationCodeId"),
  resources: json<string[]>("resources"),
  requestedUserInfoClaims: json<string[]>("requestedUserInfoClaims"),
  refreshId: text("refreshId").references(() => oauthRefreshToken.id, { onDelete: "set null" }),
  expiresAt: date("expiresAt"),
  createdAt: date("createdAt"),
  revoked: date("revoked"),
  confirmation: json<Record<string, unknown>>("confirmation"),
  scopes: json<string[]>("scopes").notNull(),
});

export const oauthConsent = pgTable(
  "oauthConsent",
  {
    id: text("id").primaryKey(),
    clientId: text("clientId")
      .notNull()
      .references(() => oauthClient.clientId, { onDelete: "cascade" }),
    userId: text("userId").references(() => user.id, { onDelete: "cascade" }),
    referenceId: text("referenceId"),
    resources: json<string[]>("resources"),
    requestedUserInfoClaims: json<string[]>("requestedUserInfoClaims"),
    scopes: json<string[]>("scopes").notNull(),
    createdAt: date("createdAt"),
    updatedAt: date("updatedAt"),
  },
  (table) => [
    index("oauthConsent_clientId_idx").on(table.clientId),
    index("oauthConsent_userId_idx").on(table.userId),
  ],
);

export const oauthClientAssertion = pgTable("oauthClientAssertion", {
  id: text("id").primaryKey(),
  expiresAt: date("expiresAt").notNull(),
});
