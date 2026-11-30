import type { ClientMetadataResourceFetch } from "@better-auth/oauth-provider";

/**
 * Transport used by the CIMD plugin to fetch client metadata documents.
 *
 * Workers cannot pin a DNS answer the way the Node transport does. We still
 * enforce the security properties we can: HTTPS only, no credentials, no
 * fragments, no redirects, and a public hostname (IP literals and obvious
 * local names are refused). The CIMD plugin performs the remaining metadata
 * validation, and `isMetadataDocumentUrlAllowed` can be tightened further.
 */
export const fetchClientMetadataResource: ClientMetadataResourceFetch = async (input, init) => {
  const raw =
    typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
  const url = new URL(raw);
  if (url.protocol !== "https:") {
    throw new Error("CIMD metadata document must use https");
  }
  if (url.username || url.password) {
    throw new Error("CIMD metadata document must not contain credentials");
  }
  if (url.hash) {
    throw new Error("CIMD metadata document must not contain a fragment");
  }
  if (isPrivateHostname(url.hostname)) {
    throw new Error("CIMD metadata document must use a public hostname");
  }
  // Workerd rejects `redirect: "error"` ("won't be implemented at the edge"),
  // so redirects are refused explicitly instead: `manual` returns the 3xx
  // response untouched and we treat it as a failure.
  const response = await fetch(url, { ...init, redirect: "manual" });
  if (response.status >= 300 && response.status < 400) {
    throw new Error("CIMD metadata document must not redirect");
  }
  return response;
};

export function isPrivateHostname(hostname: string) {
  const host = hostname.toLowerCase();
  if (host === "localhost" || host.endsWith(".localhost") || host.endsWith(".local")) return true;
  if (host === "[::1]" || host === "0.0.0.0") return true;
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(host)) {
    const [a = 0, b = 0] = host.split(".").map(Number);
    if (
      a === 10 ||
      a === 127 ||
      (a === 169 && b === 254) ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168)
    ) {
      return true;
    }
  }
  return false;
}
