/**
 * Bounded static-file resolution shared by the local artifact servers (R03).
 *
 * Three servers hand out the built artifact: `scripts/serve-pages-base.mjs`
 * (a Node mount of `dist/`), the raw-bytes middleware in
 * `scripts/vite-raw-bytes.mjs` (used by `astro dev` and `astro preview`) and the
 * production static host itself. They must agree on two things, which is why
 * the rules live here rather than being copied:
 *
 * 1. **Containment.** A request path resolves to a file inside the served root
 *    or to nothing. `path.relative` is used as a path *boundary* check, so a
 *    sibling directory such as `dist-secret` cannot pass as `dist`, and a
 *    decoded `../` cannot climb out.
 * 2. **No transport decoding.** A `.gz` byte range is delivered as the opaque
 *    bytes on disk: `application/gzip` and no `Content-Encoding`. The client
 *    hashes the bytes it receives (`src/utils/observed-pack-loader.ts`), so a
 *    server that labels the file `Content-Encoding: gzip` makes the browser
 *    inflate it and the pinned size/sha256 can never match.
 *
 * This module holds no request state and starts nothing; the servers own their
 * sockets and the tests own their fixtures.
 */

import { existsSync, statSync } from "node:fs";
import path from "node:path";

/** Content types for the artifact kinds the app ships. */
export const MIME_TYPES = new Map([
  [".html", "text/html; charset=utf-8"],
  [".js", "text/javascript; charset=utf-8"],
  [".mjs", "text/javascript; charset=utf-8"],
  [".css", "text/css; charset=utf-8"],
  [".json", "application/json; charset=utf-8"],
  [".jsonl", "application/json; charset=utf-8"],
  [".geojson", "application/geo+json; charset=utf-8"],
  [".svg", "image/svg+xml"],
  [".png", "image/png"],
  [".jpg", "image/jpeg"],
  [".jpeg", "image/jpeg"],
  [".webp", "image/webp"],
  [".ico", "image/x-icon"],
  [".woff2", "font/woff2"],
  [".woff", "font/woff"],
  [".gz", "application/gzip"],
  [".webm", "video/webm"],
  [".txt", "text/plain; charset=utf-8"],
]);

/**
 * Normalise a base path. `""` means the site is mounted at the origin root;
 * otherwise the result starts with `/` and has no trailing slash
 * (`"/egg-n-bacon-housing"`).
 */
export function normalizeBase(base) {
  if (!base || base === "/") return "";
  const withLeading = base.startsWith("/") ? base : `/${base}`;
  const trimmed = withLeading.replace(/\/+$/, "");
  return trimmed === "" ? "" : trimmed;
}

/**
 * The part of `pathname` below `base`, or `null` when the path is outside the
 * base prefix.
 *
 * The prefix comparison is on the path boundary: `/egg-n-bacon-housing-other/`
 * is not under `/egg-n-bacon-housing`.
 */
export function relativePathFor(pathname, base) {
  const prefix = normalizeBase(base);
  const requested = pathname || "/";
  if (prefix === "") return requested;
  if (requested === prefix) return "/";
  if (!requested.startsWith(`${prefix}/`)) return null;
  return requested.slice(prefix.length);
}

/**
 * Resolve a decoded, base-relative request path to a file inside `root`.
 *
 * Directory URLs try `index.html`, extensionless URLs try `.html`, and every
 * candidate is re-checked against the root boundary after resolution. Returns
 * `null` for a traversal attempt, an embedded NUL byte, or a missing file.
 */
export function resolveStaticFile(root, requestPath) {
  const rootDir = path.resolve(root);
  if (requestPath.includes("\0")) return null;

  const candidates =
    requestPath === "" || requestPath.endsWith("/")
      ? [`${requestPath}index.html`]
      : [requestPath, `${requestPath}/index.html`, `${requestPath}.html`];

  for (const candidate of candidates) {
    const full = path.resolve(rootDir, `.${candidate}`);
    const relative = path.relative(rootDir, full);
    // A path boundary, not a string prefix: a sibling such as `dist-secret`
    // must not pass the containment check.
    if (relative === "" || relative.startsWith("..") || path.isAbsolute(relative))
      continue;
    if (existsSync(full) && statSync(full).isFile()) return full;
  }
  return null;
}

/** Content type for a resolved file path. */
export function contentTypeFor(filePath) {
  return MIME_TYPES.get(path.extname(filePath).toLowerCase()) ?? "application/octet-stream";
}

/**
 * The response head for one resolved file.
 *
 * `.gz` deliberately carries no `Content-Encoding`: the bytes are the artifact,
 * and the browser is expected to hash them as received. `Cache-Control` is
 * `no-store` so a local/staging server never hands out a stale pack between
 * builds.
 */
export function fileResponse(filePath) {
  const stats = statSync(filePath);
  return {
    status: 200,
    headers: {
      "Content-Type": contentTypeFor(filePath),
      "Content-Length": String(stats.size),
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
    file: filePath,
  };
}

/**
 * Resolve `requestPath` under `root` and describe the response, or return a 404
 * descriptor when the path escapes the root or matches no file.
 */
export function staticResponse(root, requestPath) {
  const file = resolveStaticFile(root, requestPath);
  if (file === null) return { status: 404, headers: {}, file: null };
  return fileResponse(file);
}
