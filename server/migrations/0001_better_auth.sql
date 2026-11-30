-- Better Auth tables for D1.
-- Generated from Better Auth's official schema description by
-- scripts/generate-auth.ts; do not edit by hand.

CREATE TABLE `user` (
  `id` text PRIMARY KEY NOT NULL,
  `name` text NOT NULL,
  `email` text NOT NULL,
  `emailVerified` integer NOT NULL DEFAULT 0,
  `image` text,
  `createdAt` integer NOT NULL,
  `updatedAt` integer NOT NULL,
  `role` text,
  `banned` integer DEFAULT 0,
  `banReason` text,
  `banExpires` integer
);
CREATE UNIQUE INDEX `user_email_unique` ON `user` (`email`);

CREATE TABLE `session` (
  `id` text PRIMARY KEY NOT NULL,
  `expiresAt` integer NOT NULL,
  `token` text NOT NULL,
  `createdAt` integer NOT NULL,
  `updatedAt` integer NOT NULL,
  `ipAddress` text,
  `userAgent` text,
  `userId` text NOT NULL REFERENCES `user` (`id`) ON DELETE CASCADE,
  `impersonatedBy` text
);
CREATE UNIQUE INDEX `session_token_unique` ON `session` (`token`);

CREATE TABLE `account` (
  `id` text PRIMARY KEY NOT NULL,
  `accountId` text NOT NULL,
  `providerId` text NOT NULL,
  `userId` text NOT NULL REFERENCES `user` (`id`) ON DELETE CASCADE,
  `accessToken` text,
  `refreshToken` text,
  `idToken` text,
  `accessTokenExpiresAt` integer,
  `refreshTokenExpiresAt` integer,
  `scope` text,
  `password` text,
  `createdAt` integer NOT NULL,
  `updatedAt` integer NOT NULL
);

CREATE TABLE `verification` (
  `id` text PRIMARY KEY NOT NULL,
  `identifier` text NOT NULL,
  `value` text NOT NULL,
  `expiresAt` integer NOT NULL,
  `createdAt` integer NOT NULL,
  `updatedAt` integer NOT NULL
);

CREATE TABLE `jwks` (
  `id` text PRIMARY KEY NOT NULL,
  `publicKey` text NOT NULL,
  `privateKey` text NOT NULL,
  `createdAt` integer NOT NULL,
  `expiresAt` integer,
  `alg` text,
  `crv` text
);

CREATE TABLE `oauthClient` (
  `id` text PRIMARY KEY NOT NULL,
  `clientId` text NOT NULL,
  `clientSecret` text,
  `clientDiscoveryId` text,
  `disabled` integer DEFAULT 0,
  `skipConsent` integer,
  `enableEndSession` integer,
  `subjectType` text,
  `scopes` text,
  `clientCredentialsScopes` text,
  `userId` text REFERENCES `user` (`id`),
  `createdAt` integer,
  `updatedAt` integer,
  `name` text,
  `uri` text,
  `icon` text,
  `contacts` text,
  `tos` text,
  `policy` text,
  `softwareId` text,
  `softwareVersion` text,
  `softwareStatement` text,
  `redirectUris` text NOT NULL,
  `postLogoutRedirectUris` text,
  `backchannelLogoutUri` text,
  `backchannelLogoutSessionRequired` integer,
  `tokenEndpointAuthMethod` text,
  `applicationType` text,
  `jwks` text,
  `jwksUri` text,
  `grantTypes` text,
  `responseTypes` text,
  `requirePKCE` integer,
  `dpopBoundAccessTokens` integer DEFAULT 0,
  `referenceId` text,
  `metadata` text
);
CREATE UNIQUE INDEX `oauthClient_clientId_unique` ON `oauthClient` (`clientId`);

CREATE TABLE `oauthResource` (
  `id` text PRIMARY KEY NOT NULL,
  `identifier` text NOT NULL,
  `name` text NOT NULL,
  `accessTokenTtl` integer,
  `refreshTokenTtl` integer,
  `signingAlgorithm` text,
  `signingKeyId` text,
  `allowedScopes` text,
  `customClaims` text,
  `dpopBoundAccessTokensRequired` integer DEFAULT 0,
  `disabled` integer DEFAULT 0,
  `createdAt` integer,
  `updatedAt` integer,
  `policyVersion` integer,
  `metadata` text
);
CREATE UNIQUE INDEX `oauthResource_identifier_unique` ON `oauthResource` (`identifier`);

CREATE TABLE `oauthClientResource` (
  `id` text PRIMARY KEY NOT NULL,
  `clientId` text NOT NULL REFERENCES `oauthClient` (`clientId`) ON DELETE CASCADE,
  `resourceId` text NOT NULL REFERENCES `oauthResource` (`identifier`) ON DELETE CASCADE,
  `metadata` text,
  `createdAt` integer
);
CREATE UNIQUE INDEX `oauthClientResource_clientId_resourceId_idx` ON `oauthClientResource` (`clientId`, `resourceId`);

CREATE TABLE `oauthRefreshToken` (
  `id` text PRIMARY KEY NOT NULL,
  `token` text NOT NULL,
  `clientId` text NOT NULL REFERENCES `oauthClient` (`clientId`),
  `sessionId` text REFERENCES `session` (`id`) ON DELETE SET NULL,
  `userId` text NOT NULL REFERENCES `user` (`id`),
  `referenceId` text,
  `authorizationCodeId` text,
  `resources` text,
  `requestedUserInfoClaims` text,
  `expiresAt` integer,
  `createdAt` integer,
  `revoked` integer,
  `rotatedAt` integer,
  `rotationReplayResponse` text,
  `rotationReplayExpiresAt` integer,
  `authTime` integer,
  `confirmation` text,
  `scopes` text NOT NULL
);
CREATE UNIQUE INDEX `oauthRefreshToken_token_unique` ON `oauthRefreshToken` (`token`);

CREATE TABLE `oauthAccessToken` (
  `id` text PRIMARY KEY NOT NULL,
  `token` text,
  `clientId` text NOT NULL REFERENCES `oauthClient` (`clientId`),
  `sessionId` text REFERENCES `session` (`id`) ON DELETE SET NULL,
  `userId` text REFERENCES `user` (`id`),
  `referenceId` text,
  `authorizationCodeId` text,
  `resources` text,
  `requestedUserInfoClaims` text,
  `refreshId` text REFERENCES `oauthRefreshToken` (`id`),
  `expiresAt` integer,
  `createdAt` integer,
  `revoked` integer,
  `confirmation` text,
  `scopes` text NOT NULL
);
CREATE UNIQUE INDEX `oauthAccessToken_token_unique` ON `oauthAccessToken` (`token`);

CREATE TABLE `oauthConsent` (
  `id` text PRIMARY KEY NOT NULL,
  `clientId` text NOT NULL REFERENCES `oauthClient` (`clientId`),
  `userId` text REFERENCES `user` (`id`),
  `referenceId` text,
  `resources` text,
  `requestedUserInfoClaims` text,
  `scopes` text NOT NULL,
  `createdAt` integer,
  `updatedAt` integer
);

CREATE TABLE `oauthClientAssertion` (
  `id` text PRIMARY KEY NOT NULL,
  `expiresAt` integer NOT NULL
);
