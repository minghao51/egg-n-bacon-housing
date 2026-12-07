import { afterAll, describe, expect, test } from "bun:test";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import {
  mkdirSync,
  mkdtempSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import {
  contentTypeFor,
  fileResponse,
  normalizeBase,
  relativePathFor,
  resolveStaticFile,
} from "../../scripts/lib/static-serving.mjs";
import { createHandler, parseArgs } from "../../scripts/serve-dist.mjs";
import { rawGzipMiddleware } from "../../scripts/vite-raw-bytes.mjs";

/**
 * R03 (F03) — the artifact-transport contract.
 *
 * Three servers hand out the built artifact: the dist server (root and Pages
 * bases), the `.gz` middleware used by `astro dev`, and the deployed host. They
 * must agree that a `.json.gz` payload arrives as the bytes on disk — no
 * `Content-Encoding`, exact length — and that a request path cannot escape the
 * served root. These tests pin that agreement without a browser, so a
 * regression fails in unit tests rather than only in an E2E run.
 */

const PACK_BYTES = Buffer.from([
  0x1f, 0x8b, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x02, 0x03, 0x4b, 0x4c,
  0x4a, 0x06, 0x00, 0x9a, 0x0b, 0x25, 0x11, 0x07, 0x00, 0x00, 0x00,
]);

const workspaces: string[] = [];
const servers: Server[] = [];

function workspace(): string {
  const dir = mkdtempSync(path.join(tmpdir(), "r03-serving-"));
  workspaces.push(dir);
  return dir;
}

function fixture(): string {
  const root = workspace();
  mkdirSync(path.join(root, "data", "observed", "gen"), { recursive: true });
  mkdirSync(path.join(root, "explore"), { recursive: true });
  writeFileSync(
    path.join(root, "data", "observed", "gen", "periods.json.gz"),
    PACK_BYTES,
  );
  writeFileSync(path.join(root, "index.html"), "<h1>home</h1>");
  writeFileSync(path.join(root, "explore", "index.html"), "<h1>explore</h1>");
  writeFileSync(path.join(root, "about.html"), "<h1>about</h1>");
  writeFileSync(path.join(root, "app.css"), "body { color: black; }");
  // A sibling of the served root: `resolve` must not treat it as inside.
  writeFileSync(path.join(root, "..", "outside.txt"), "secret");
  return root;
}

async function serve(
  handler: (request: import("node:http").IncomingMessage, response: import("node:http").ServerResponse) => void,
): Promise<string> {
  const server = createServer(handler);
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  return `http://127.0.0.1:${port}`;
}

afterAll(() => {
  for (const server of servers.splice(0)) server.close();
  for (const dir of workspaces.splice(0)) {
    rmSync(dir, { recursive: true, force: true });
  }
});

describe("base path normalisation", () => {
  test("root and prefix bases normalise without a trailing slash", () => {
    expect(normalizeBase("/")).toBe("");
    expect(normalizeBase("")).toBe("");
    expect(normalizeBase(undefined)).toBe("");
    expect(normalizeBase("/egg-n-bacon-housing")).toBe("/egg-n-bacon-housing");
    expect(normalizeBase("/egg-n-bacon-housing/")).toBe(
      "/egg-n-bacon-housing",
    );
    expect(normalizeBase("egg-n-bacon-housing")).toBe(
      "/egg-n-bacon-housing",
    );
  });

  test("a prefix is matched on a path boundary", () => {
    expect(relativePathFor("/", "")).toBe("/");
    expect(relativePathFor("/explore/", "")).toBe("/explore/");
    expect(relativePathFor("/egg-n-bacon-housing", "/egg-n-bacon-housing")).toBe(
      "/",
    );
    expect(
      relativePathFor(
        "/egg-n-bacon-housing/explore/",
        "/egg-n-bacon-housing",
      ),
    ).toBe("/explore/");
    // A sibling mount that merely shares the string prefix is outside.
    expect(
      relativePathFor(
        "/egg-n-bacon-housing-other/explore/",
        "/egg-n-bacon-housing",
      ),
    ).toBeNull();
    expect(relativePathFor("/explore/", "/egg-n-bacon-housing")).toBeNull();
  });
});

describe("file resolution stays inside the served root", () => {
  test("directory, extensionless and extension URLs resolve", () => {
    const root = fixture();
    expect(resolveStaticFile(root, "/")).toBe(path.join(root, "index.html"));
    expect(resolveStaticFile(root, "/explore/")).toBe(
      path.join(root, "explore", "index.html"),
    );
    expect(resolveStaticFile(root, "/explore")).toBe(
      path.join(root, "explore", "index.html"),
    );
    expect(resolveStaticFile(root, "/about")).toBe(
      path.join(root, "about.html"),
    );
    expect(resolveStaticFile(root, "/data/observed/gen/periods.json.gz")).toBe(
      path.join(root, "data", "observed", "gen", "periods.json.gz"),
    );
  });

  test("traversal, NUL bytes and a sibling root are refused", () => {
    const root = fixture();
    expect(resolveStaticFile(root, "/../outside.txt")).toBeNull();
    expect(resolveStaticFile(root, "/data/../../outside.txt")).toBeNull();
    expect(resolveStaticFile(root, "/data/\0/periods.json.gz")).toBeNull();
    // A `dist` sibling called `dist-secret` is not inside `dist`.
    const sibling = path.join(path.dirname(root), "dist-secret");
    mkdirSync(sibling, { recursive: true });
    writeFileSync(path.join(sibling, "leak.json.gz"), PACK_BYTES);
    expect(resolveStaticFile(root, "/../dist-secret/leak.json.gz")).toBeNull();
    rmSync(sibling, { recursive: true, force: true });
    expect(resolveStaticFile(root, "/missing.json.gz")).toBeNull();
  });

  test("gz responses are opaque bytes, never transport-encoded", () => {
    const root = fixture();
    const file = path.join(root, "data", "observed", "gen", "periods.json.gz");
    const head = fileResponse(file);
    expect(head.headers["Content-Type"]).toBe("application/gzip");
    expect(head.headers["Content-Length"]).toBe(String(PACK_BYTES.byteLength));
    expect(Object.keys(head.headers)).not.toContain("Content-Encoding");
    expect(contentTypeFor(file)).toBe("application/gzip");
    expect(contentTypeFor(path.join(root, "app.css"))).toBe(
      "text/css; charset=utf-8",
    );
  });
});

describe("dist server", () => {
  test("serves the root build, raw gz bytes, and 404s a traversal", async () => {
    const root = fixture();
    const origin = await serve(createHandler({ root, base: "/" }));

    const page = await fetch(`${origin}/explore/`);
    expect(page.status).toBe(200);
    expect(page.headers.get("content-type")).toContain("text/html");
    expect(await page.text()).toContain("explore");

    const pack = await fetch(`${origin}/data/observed/gen/periods.json.gz`);
    expect(pack.status).toBe(200);
    expect(pack.headers.get("content-type")).toBe("application/gzip");
    expect(pack.headers.get("content-encoding")).toBeNull();
    expect(pack.headers.get("content-length")).toBe(
      String(PACK_BYTES.byteLength),
    );
    expect(Buffer.from(await pack.arrayBuffer()).equals(PACK_BYTES)).toBe(true);

    for (const attack of [
      "/%2e%2e/outside.txt",
      "/data/..%2f..%2foutside.txt",
      "/data/%00/periods.json.gz",
    ]) {
      const response = await fetch(`${origin}${attack}`);
      expect(`${attack} -> ${response.status}`).toBe(`${attack} -> 404`);
    }
  });

  test("mounts a prefixed build and refuses paths outside it", async () => {
    const root = fixture();
    const origin = await serve(
      createHandler({ root, base: "/egg-n-bacon-housing/" }),
    );

    const redirect = await fetch(`${origin}/`, { redirect: "manual" });
    expect(redirect.status).toBe(302);
    expect(redirect.headers.get("location")).toBe("/egg-n-bacon-housing/");

    const page = await fetch(`${origin}/egg-n-bacon-housing/explore/`);
    expect(page.status).toBe(200);

    const pack = await fetch(
      `${origin}/egg-n-bacon-housing/data/observed/gen/periods.json.gz`,
    );
    expect(pack.status).toBe(200);
    expect(pack.headers.get("content-encoding")).toBeNull();
    expect(pack.headers.get("content-type")).toBe("application/gzip");

    const outside = await fetch(`${origin}/explore/`);
    expect(outside.status).toBe(404);
  });

  test("flags override the documented defaults", () => {
    const options = parseArgs([
      "--base",
      "/egg-n-bacon-housing",
      "--port=4402",
      "--",
      "--host",
      "127.0.0.1",
    ]) as { base?: string; port?: number; host?: string };
    expect(options.base).toBe("/egg-n-bacon-housing");
    expect(options.port).toBe(4402);
    expect(options.host).toBe("127.0.0.1");
  });
});

describe("dev/preview gz middleware", () => {
  test("answers .gz as stored and passes everything else through", async () => {
    const root = fixture();
    const middleware = rawGzipMiddleware(root, "/");
    let fellThrough = 0;
    const origin = await serve((request, response) => {
      middleware(request, response, () => {
        fellThrough += 1;
        response.writeHead(404, { "Content-Type": "text/plain" });
        response.end("fallthrough");
      });
    });

    const pack = await fetch(`${origin}/data/observed/gen/periods.json.gz`);
    expect(pack.status).toBe(200);
    expect(pack.headers.get("content-type")).toBe("application/gzip");
    expect(pack.headers.get("content-encoding")).toBeNull();
    expect(Buffer.from(await pack.arrayBuffer()).equals(PACK_BYTES)).toBe(true);

    // HMR, pages and modules must reach Vite untouched.
    expect((await fetch(`${origin}/explore/`)).status).toBe(404);
    expect((await fetch(`${origin}/app.css`)).status).toBe(404);
    expect(fellThrough).toBe(2);

    // A missing .gz falls through so Vite's own 404 (and its logging) stays.
    expect((await fetch(`${origin}/data/missing.json.gz`)).status).toBe(404);
    expect(fellThrough).toBe(3);

    // A .gz path outside the mount is refused here, not served elsewhere.
    const outside = await fetch(`${origin}/%2e%2e/outside.txt`);
    expect(outside.status).toBe(404);
  });
});
