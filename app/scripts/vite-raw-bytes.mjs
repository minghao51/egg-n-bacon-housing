/**
 * Serve the published `.gz` artifacts as the opaque bytes they are (R03/F03).
 *
 * `astro dev` and `astro preview` both hand static files to Vite's bundled
 * static middleware, which labels every `.gz` response `Content-Encoding: gzip`
 * and `Content-Type: application/json`. A browser then inflates the file before
 * the app sees it: `data/observed/<generation>/periods.json.gz` arrives as 2,465
 * decoded bytes hashing to `58e4b4…` instead of the pinned 560 bytes hashing to
 * `fac817…`, so `loadObservedPack()` fails closed and the default `/explore`
 * window can never verify. The deployed host does not re-label the file, so
 * this is a local-transport defect, not a hash-basis question: the bytes must
 * arrive as stored.
 *
 * The middleware below answers only `GET`/`HEAD` requests whose path ends in
 * `.gz`, from the served root (`public/` in dev, `build.outDir` in preview), and
 * only through the same containment rules the artifact server uses
 * (`./lib/static-serving.mjs`). Everything else — every page, every JS module,
 * every stylesheet, and therefore HMR — is passed straight through to Vite, so
 * the normal development command keeps its normal behaviour and only the
 * artifact transport changes.
 *
 * Registered from `astro.config.mjs` so it applies without a second command.
 */

import { createReadStream } from "node:fs";
import path from "node:path";

import { fileResponse, relativePathFor, resolveStaticFile } from "./lib/static-serving.mjs";

/**
 * Build the middleware for one served root and base.
 *
 * A `.gz` path that has no file falls through to Vite so the usual 404 (and its
 * logging) is unchanged; a `.gz` path outside the base is refused here rather
 * than served from a sibling mount.
 */
export function rawGzipMiddleware(root, base) {
  const rootDir = path.resolve(root);
  return function rawGzip(request, response, next) {
    if (request.method !== "GET" && request.method !== "HEAD") return next();

    let pathname;
    try {
      // Split the query off by hand: the request target is a path, and asking a
      // URL parser for it would need an invented origin.
      pathname = decodeURIComponent((request.url ?? "/").split("?")[0]);
    } catch {
      response.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Bad request");
      return;
    }

    if (!pathname.endsWith(".gz")) return next();

    const requestPath = relativePathFor(pathname, base);
    if (requestPath === null) {
      response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      response.end(`Not found: ${pathname}`);
      return;
    }

    const file = resolveStaticFile(rootDir, requestPath);
    if (file === null) return next();

    const head = fileResponse(file);
    response.writeHead(head.status, head.headers);
    if (request.method === "HEAD") {
      response.end();
      return;
    }
    createReadStream(file).pipe(response);
  };
}

/** The Astro/Vite plugin. */
export function rawGzipPlugin() {
  return {
    name: "egg-n-bacon:raw-gzip-bytes",
    configureServer(server) {
      server.middlewares.use(
        rawGzipMiddleware(server.config.publicDir, server.config.base),
      );
    },
    configurePreviewServer(server) {
      const outDir = path.resolve(
        server.config.root,
        server.config.build.outDir || "dist",
      );
      server.middlewares.use(rawGzipMiddleware(outDir, server.config.base));
    },
  };
}
