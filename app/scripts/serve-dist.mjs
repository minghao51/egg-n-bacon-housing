/**
 * Bounded static server for the built artifact (R03/F03).
 *
 * Two things have to be true of whatever serves `dist/` locally, and this file
 * is the one place that guarantees both, at either mount point:
 *
 * 1. **The bytes are opaque.** `.json.gz` payloads are sent as
 *    `application/gzip` with **no** `Content-Encoding` (see
 *    `lib/static-serving.mjs`). `astro preview` cannot do this: it delegates to
 *    Vite's static middleware, which labels every `.gz` "gzip", so the browser
 *    inflates the file before `src/utils/observed-pack-loader.ts` hashes it and
 *    the pinned size/sha256 can never match. The production host serves the
 *    same files undecoded, which is why this server — not Vite's — is the
 *    artifact preview. `bun run preview` and `bun run serve:pages` both use it.
 *
 * 2. **Nothing escapes the mount.** Paths outside the base prefix 404, a
 *    decoded `../` cannot climb out of `dist/`, and a sibling directory such as
 *    `dist-secret` cannot pass as `dist` (the check is on a path boundary, not a
 *    string prefix). The same containment code backs the dev-mode `.gz`
 *    middleware, so both previews agree with the deployed host.
 *
 * Usage:
 *
 *   node scripts/serve-dist.mjs                     # dist/ at /, port 4321
 *   node scripts/serve-dist.mjs --base /egg-n-bacon-housing --port 4402
 *   bun run preview                                 # root production preview
 *   bun run serve:pages                             # the Pages base path
 *
 * Flags: `--base <path>`, `--port <n>`, `--host <address>`, `--root <dir>`.
 * `STATIC_PORT` / `PLAYWRIGHT_PAGES_PORT` (port) and `STATIC_ROOT` (root) are
 * honoured when a flag is absent, and unknown arguments are ignored so a
 * `--`-separated extra argument is not a crash.
 */

import { createReadStream } from "node:fs";
import { createServer } from "node:http";
import path from "node:path";

import {
  fileResponse,
  normalizeBase,
  relativePathFor,
  resolveStaticFile,
} from "./lib/static-serving.mjs";

/** Parse the flags this server understands; everything else is ignored. */
export function parseArgs(argv) {
  const options = {};
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (argument === "--") continue;
    const [flag, inlineValue] = argument.split("=", 2);
    const takeValue = () => {
      if (inlineValue !== undefined) return inlineValue;
      index += 1;
      return argv[index];
    };
    if (flag === "--base") options.base = takeValue();
    else if (flag === "--port") options.port = Number(takeValue());
    else if (flag === "--host") options.host = takeValue();
    else if (flag === "--root") options.root = takeValue();
  }
  return options;
}

/**
 * The request handler, exported so tests can drive it without a CLI.
 *
 * `root` is resolved once; `base` is normalised once. Every request is either a
 * file inside `root` under `base`, a redirect from the bare base to `base/`, or
 * a 404. No directory listing, no SPA fallback, no `Content-Encoding`.
 */
export function createHandler({ root, base }) {
  const rootDir = path.resolve(root);
  const basePrefix = normalizeBase(base);

  return function handle(request, response) {
    const notFound = (message) => {
      response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      response.end(message);
    };

    if (request.method !== "GET" && request.method !== "HEAD") {
      response.writeHead(405, {
        "Content-Type": "text/plain; charset=utf-8",
        Allow: "GET, HEAD",
      });
      response.end("Method not allowed");
      return;
    }

    let pathname;
    try {
      pathname = decodeURIComponent((request.url ?? "/").split("?")[0]);
    } catch {
      response.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Bad request");
      return;
    }

    if (basePrefix !== "") {
      if (pathname === "/" || pathname === basePrefix) {
        response.writeHead(302, { Location: `${basePrefix}/` });
        response.end();
        return;
      }
      if (!pathname.startsWith(`${basePrefix}/`)) {
        notFound(
          `Not found: ${pathname}. This build is only served under ${basePrefix}/.`,
        );
        return;
      }
    }

    const requestPath = relativePathFor(pathname, basePrefix);
    const file =
      requestPath === null ? null : resolveStaticFile(rootDir, requestPath);
    if (file === null) {
      notFound(`Not found: ${pathname}`);
      return;
    }

    const head = fileResponse(file);
    response.writeHead(head.status, head.headers);
    if (request.method === "HEAD") {
      response.end();
      return;
    }
    createReadStream(file).pipe(response);
  };
}

/**
 * Start the server and return it. The caller owns the process; the CLI below
 * closes over it only to log the address that was actually bound.
 */
export function startServer({ root, base, port, host = "127.0.0.1" }) {
  const server = createServer(createHandler({ root, base }));
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      const address = server.address();
      const boundPort =
        address && typeof address === "object" ? address.port : port;
      resolve({
        server,
        port: boundPort,
        url: `http://${host}:${boundPort}${normalizeBase(base)}/`,
      });
    });
  });
}

/** CLI entry point. `defaultBase`/`defaultPort` let the Pages wrapper keep its
 * old mount and port without changing the documented command. */
export async function main(
  argv,
  { defaultBase = "/", defaultPort = 4321 } = {},
) {
  const options = parseArgs(argv);
  const root = path.resolve(options.root ?? process.env.STATIC_ROOT ?? "dist");
  const base = options.base ?? defaultBase;
  const port = Number(
    options.port ??
      process.env.STATIC_PORT ??
      process.env.PLAYWRIGHT_PAGES_PORT ??
      defaultPort,
  );
  const { url, server } = await startServer({
    root,
    base,
    port,
    host: options.host ?? "127.0.0.1",
  });
  console.log(`[dist] serving ${root} at ${url}`);
  return server;
}

const invokedDirectly =
  process.argv[1] !== undefined &&
  path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname);

if (invokedDirectly) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
}
