/**
 * Manifest-validation parity at the two boundaries that must agree (R04, F04–F06).
 *
 * Both halves read the SAME fixture corpus (`tests/fixtures/release-parity`):
 *
 * - the build side executes the real `scripts/validate-data.mjs` as a child
 *   process against the corpus directory (`--data-dir`), and
 * - the client side serves the corpus's own bytes to the real loaders
 *   (`loadReleaseCheck`, `loadVerifiedV2Manifest`, `loadObservedHistory`).
 *
 * So a case like "the recorded decoded hash is wrong" is proven to be rejected
 * by the gate a release build runs *and* by the code a browser runs, on
 * byte-identical input. Fixture bytes are real gzip and the recorded digests use
 * exporter semantics (`sha256` over the `.gz`, `contentSha256` over the decoded
 * payload), which is why the client check is given a gzip decoder here: Bun has
 * no `DecompressionStream`, while a browser uses its own.
 */

import { afterAll, describe, expect, it } from "bun:test";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { gunzipSync } from "node:zlib";

import {
  loadReleaseCheck,
  type ReleaseStatus,
} from "../../src/utils/release-manifest";
import {
  loadObservedHistory,
  loadVerifiedV2Manifest,
} from "../../src/utils/observed-pack-loader";
import {
  FIXTURE_BASE_URL,
  buildCorpus,
  readCorpusFiles,
  type ReleaseCaseId,
} from "../fixtures/release-parity/corpus";

const APP_ROOT = join(dirname(new URL(import.meta.url).pathname), "..", "..");
const VALIDATOR = join(APP_ROOT, "scripts", "validate-data.mjs");
const MUTATED_ASSET = "map_metrics.json.gz";

const workRoot = mkdtempSync(join(tmpdir(), "r04-manifest-parity-"));
afterAll(() => {
  rmSync(workRoot, { recursive: true, force: true });
});

interface Corpus {
  dir: string;
  files: Map<string, Uint8Array<ArrayBuffer>>;
}

const corpusCache = new Map<ReleaseCaseId, Promise<Corpus>>();

/** Build (once) the corpus directory for a case. */
function corpus(caseId: ReleaseCaseId): Promise<Corpus> {
  const cached = corpusCache.get(caseId);
  if (cached !== undefined) return cached;
  const built = (async () => {
    const dir = await buildCorpus(join(workRoot, caseId), caseId);
    return { dir, files: readCorpusFiles(dir) };
  })();
  corpusCache.set(caseId, built);
  return built;
}

interface ValidatorRun {
  status: number | null;
  output: string;
}

function runValidator(
  dir: string,
  args: string[] = [],
  env: Record<string, string | undefined> = {},
): ValidatorRun {
  const result = spawnSync(
    process.execPath,
    [VALIDATOR, "--data-dir", dir, ...args],
    {
      cwd: APP_ROOT,
      encoding: "utf8",
      env: { ...process.env, ...env },
    },
  );
  return {
    status: result.status,
    output: `${result.stdout ?? ""}${result.stderr ?? ""}`,
  };
}

/** Clear the CI markers a developer shell or a hosted runner may already carry. */
const LOCAL_ENV = {
  CI: "",
  GITHUB_ACTIONS: "",
  GITLAB_CI: "",
  CIRCLECI: "",
  BUILDKITE: "",
  TF_BUILD: "",
  JENKINS_URL: "",
};

function fixtureFetcher(
  files: Map<string, Uint8Array<ArrayBuffer>>,
): typeof fetch {
  return (async (input: RequestInfo | URL) => {
    const url = String(input);
    const bytes = files.get(url);
    if (bytes === undefined) return new Response("not found", { status: 404 });
    return new Response(bytes, { status: 200 });
  }) as unknown as typeof fetch;
}

/** Browser-equivalent gzip decoder (Bun has no `DecompressionStream`). */
async function decompress(
  bytes: Uint8Array<ArrayBuffer>,
): Promise<Uint8Array<ArrayBuffer> | null> {
  return new Uint8Array(gunzipSync(Buffer.from(bytes)));
}

/** Copy fixture bytes into a standalone ArrayBuffer for `LoadPackOptions`. */
function copyBuffer(bytes: Uint8Array<ArrayBuffer>): ArrayBuffer {
  return bytes.buffer.slice(
    bytes.byteOffset,
    bytes.byteOffset + bytes.byteLength,
  ) as ArrayBuffer;
}

/** Bun-native payload decoder standing in for the browser's gzip decode. */
async function decodePayload(bytes: ArrayBuffer): Promise<unknown> {
  return JSON.parse(gunzipSync(Buffer.from(bytes)).toString("utf8"));
}

function fetchBytesFrom(files: Map<string, Uint8Array<ArrayBuffer>>) {
  return async (url: string): Promise<ArrayBuffer | null> => {
    const bytes = files.get(url);
    return bytes === undefined ? null : copyBuffer(bytes);
  };
}

const LEGACY_MANIFEST_URL = `${FIXTURE_BASE_URL}data/dashboard-release.json`;
const LEGACY_ASSET_URLS: Record<string, string> = Object.fromEntries(
  [
    "dashboard_overview.json.gz",
    "dashboard_trends.json.gz",
    "dashboard_segments.json.gz",
    "dashboard_leaderboard.json.gz",
    MUTATED_ASSET,
    "hotspots.json.gz",
    "amenity_summary.json.gz",
  ].map((path) => [path, `${FIXTURE_BASE_URL}data/${path}`]),
);

async function checkRelease(caseId: ReleaseCaseId) {
  const { files } = await corpus(caseId);
  return loadReleaseCheck({
    manifestUrl: LEGACY_MANIFEST_URL,
    assetUrls: LEGACY_ASSET_URLS,
    fetcher: fixtureFetcher(files),
    decompress,
  });
}

interface LegacyExpectation {
  caseId: ReleaseCaseId;
  /** What `bun run validate-data` must do with the same tree. */
  validator: { status: number; output: RegExp };
  /** What the browser loader must report. */
  client: ReleaseStatus;
  /** Why the boundaries agree for this case. */
  because: string;
}

const LEGACY_EXPECTATIONS: LegacyExpectation[] = [
  {
    caseId: "valid",
    validator: { status: 0, output: /Verified dashboard release/ },
    client: "verified",
    because: "a complete single-generation release verifies at both boundaries",
  },
  {
    caseId: "bad-compressed-hash",
    validator: { status: 1, output: /hash [0-9a-f]{64} != recorded/ },
    client: "mismatch",
    because: "the served .gz bytes are not the ones the manifest recorded",
  },
  {
    caseId: "wrong-size",
    validator: { status: 1, output: /bytes, recorded \d+/ },
    client: "mismatch",
    because: "a recorded byte count that disagrees with the file is a mixed release",
  },
  {
    caseId: "bad-decoded-hash",
    validator: { status: 1, output: /decoded hash [0-9a-f]{64} != recorded/ },
    client: "mismatch",
    because: "F04: the decoded contentSha256 the browser enforces is now a build failure",
  },
  {
    caseId: "wrong-generation",
    validator: {
      status: 1,
      output: /generation [0-9a-f]{64} does not match its content/,
    },
    client: "mismatch",
    because: "the identity is recomputed from the manifest content, not trusted",
  },
  {
    caseId: "unsupported-schema",
    validator: { status: 1, output: /schemaVersion 2\.0\.0 != 1\.0\.0/ },
    client: "unverified",
    because: "an unknown schema version is refused rather than read half-way",
  },
  {
    caseId: "missing-sidecar",
    validator: { status: 1, output: /dashboard-release\.json is missing: a production build requires/ },
    client: "absent",
    because:
      "F05: a production build fails without the sidecar; the browser reports `absent` and can never claim a verified generation",
  },
];

describe("legacy release parity", () => {
  for (const expectation of LEGACY_EXPECTATIONS) {
    it(`${expectation.client === "verified" ? "accepts" : "rejects"} ${expectation.caseId} at both boundaries`, async () => {
      const { dir } = await corpus(expectation.caseId);
      const run = runValidator(dir);
      expect(run.status).toBe(expectation.validator.status);
      expect(run.output).toMatch(expectation.validator.output);

      const check = await checkRelease(expectation.caseId);
      expect(check.status).toBe(expectation.client);
      if (check.status !== "verified") {
        // A rejected release exposes no payload and no digest evidence, so no
        // screen can render an unverified number under a release claim.
        expect(check.payloads).toEqual({});
        expect(check.evidence).toEqual({});
      } else {
        expect(Object.keys(check.payloads)).toHaveLength(7);
      }
    });
  }

  it("accepts the valid case with byte-for-byte agreement on all seven assets", async () => {
    const check = await checkRelease("valid");
    expect(check.status).toBe("verified");
    expect(check.mismatches).toEqual([]);
    for (const path of Object.keys(LEGACY_ASSET_URLS)) {
      expect(check.evidence[path]).toBeDefined();
      expect(check.payloads[path]).toBeDefined();
    }
  });
});

describe("v2 pack parity", () => {
  it("accepts the valid pack at both boundaries and loads only the requested history", async () => {
    const { dir, files } = await corpus("v2-valid");
    const run = runValidator(dir);
    expect(run.status).toBe(0);
    expect(run.output).toMatch(/Verified v2 observed pack/);

    const requested: string[] = [];
    const inner = fetchBytesFrom(files);
    const fetchBytes = async (url: string): Promise<ArrayBuffer | null> => {
      requested.push(url);
      return inner(url);
    };
    const published = await loadVerifiedV2Manifest({
      baseUrl: FIXTURE_BASE_URL,
      fetchBytes,
    });
    expect(published.state).toBe("ready");
    if (published.state !== "ready") return;
    // Identity verification fetches the manifest only.
    expect(requested).toHaveLength(1);

    const loaded = await loadObservedHistory(published.manifest, "hdb", {
      baseUrl: FIXTURE_BASE_URL,
      fetchBytes,
      decode: decodePayload,
    });
    expect(loaded.state).toBe("ready");
    if (loaded.state !== "ready") return;
    expect(loaded.history.cutoffMonth).toBe("2026-10");
    expect(loaded.history.seriesById.has("PUNGGOL")).toBe(true);
    // Monthly history stays lazy: exactly one of the four payloads was fetched.
    expect(requested.filter((url) => url.includes("area-monthly-"))).toHaveLength(
      1,
    );
    expect(requested.some((url) => url.includes("area-monthly-hdb"))).toBe(true);
    expect(requested.some((url) => url.includes("area-monthly-all"))).toBe(
      false,
    );
  });

  it("rejects a tampered generation identity at both boundaries", async () => {
    const { dir } = await corpus("v2-wrong-generation");
    const run = runValidator(dir);
    expect(run.status).toBe(1);
    expect(run.output).toMatch(/does not match its identity/);

    const { files } = await corpus("v2-wrong-generation");
    const published = await loadVerifiedV2Manifest({
      baseUrl: FIXTURE_BASE_URL,
      fetchBytes: fetchBytesFrom(files),
    });
    expect(published.state).toBe("invalid");
    if (published.state !== "invalid") return;
    expect(published.errors.join("; ")).toMatch(/generation mismatch/);
  });

  for (const [caseId, expected] of [
    ["v2-history-property-mismatch", /declares .* expected hdb/],
    ["v2-history-cutoff-mismatch", /cutoff disagrees with the manifest/],
  ] as Array<[ReleaseCaseId, RegExp]>) {
    it(`rejects ${caseId} at both boundaries`, async () => {
      const { dir, files } = await corpus(caseId);
      const run = runValidator(dir);
      expect(run.status).toBe(1);

      const fetchBytes = fetchBytesFrom(files);
      const published = await loadVerifiedV2Manifest({
        baseUrl: FIXTURE_BASE_URL,
        fetchBytes,
      });
      // The manifest identity itself is intact; the payload is what lies.
      expect(published.state).toBe("ready");
      if (published.state !== "ready") return;
      const loaded = await loadObservedHistory(published.manifest, "hdb", {
        baseUrl: FIXTURE_BASE_URL,
        fetchBytes,
        decode: decodePayload,
      });
      expect(loaded.state).toBe("invalid");
      if (loaded.state !== "invalid") return;
      expect(loaded.errors.join("; ")).toMatch(expected);
    });
  }

  it("lets the validator report the same history-scope defects", async () => {
    for (const [caseId, expected] of [
      ["v2-history-property-mismatch", /declares propertyType/],
      ["v2-history-cutoff-mismatch", /cutoffMonth disagrees with the manifest/],
    ] as Array<[ReleaseCaseId, RegExp]>) {
      const { dir } = await corpus(caseId);
      const run = runValidator(dir);
      expect(run.status).toBe(1);
      expect(run.output).toMatch(expected);
    }
  });
});

describe("missing-sidecar compatibility mode", () => {
  it("is explicit, warns, and still validates the rest of the tree", async () => {
    const { dir } = await corpus("missing-sidecar");
    const run = runValidator(dir, ["--allow-missing-release"], LOCAL_ENV);
    expect(run.status).toBe(0);
    expect(run.output).toMatch(/proceeding only because --allow-missing-release/);
    expect(run.output).toMatch(/Validated \d+ app data assets/);
  });

  it("cannot be enabled in CI or deploy", async () => {
    const { dir } = await corpus("missing-sidecar");
    const run = runValidator(dir, ["--allow-missing-release"], {
      ...LOCAL_ENV,
      CI: "true",
    });
    expect(run.status).toBe(1);
    expect(run.output).toMatch(/refused when CI is set/);
  });

  it("fails a production build without the flag", async () => {
    const { dir } = await corpus("missing-sidecar");
    const run = runValidator(dir, [], LOCAL_ENV);
    expect(run.status).toBe(1);
    expect(run.output).toMatch(/dashboard-release\.json is missing/);
    expect(run.output).not.toMatch(/proceeding only because/);
  });
});
