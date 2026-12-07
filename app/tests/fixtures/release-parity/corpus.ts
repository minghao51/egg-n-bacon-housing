/**
 * Shared manifest-parity fixture corpus (R04, F04–F06).
 *
 * One corpus, two boundaries. Each case writes a complete app-data tree to a
 * temporary directory — a `manifest.json`, the seven legacy dashboard payloads
 * as real gzip files, an optional `dashboard-release.json`, and for the v2 cases
 * a `dashboard-release-v2.json` plus its `observed/<generation>/` pack — so that:
 *
 * - `tests/unit/manifest-parity.test.ts` can execute the **real**
 *   `scripts/validate-data.mjs` against it (`--data-dir`), and
 * - the same bytes can be served to the **real** client loaders
 *   (`loadReleaseCheck`, `loadVerifiedV2Manifest`, `loadObservedHistory`).
 *
 * That is the point of the corpus: the build gate and the browser gate are
 * compared on identical bytes, not on two hand-written lists of asset names
 * that happen to agree. Hashes are derived here with the exporter's semantics
 * (`sha256` over the `.gz` file bytes, `contentSha256` over the decoded UTF-8
 * payload text), and the generation ids come from the shipped implementations
 * (`computeReleaseGeneration`, `computeV2Generation`) so a corpus that drifted
 * from either contract would fail the valid case loudly.
 *
 * Nothing here reads or writes the repository's published data.
 */

import { createHash } from "node:crypto";
import {
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, relative } from "node:path";
import { gzipSync } from "node:zlib";

import { computeReleaseGeneration } from "../../../src/utils/release-manifest";
import {
  computeV2Generation,
  type V2ManifestIdentity,
} from "../../../src/utils/observed-pack-loader";
/** Base URL the client cases resolve every fixture URL under. */
export const FIXTURE_BASE_URL = "https://fixture.test/";

/** The seven assets `dashboard-release.json` owns, in exporter order. */
export const DASHBOARD_PATHS = [
  "dashboard_overview.json.gz",
  "dashboard_trends.json.gz",
  "dashboard_segments.json.gz",
  "dashboard_leaderboard.json.gz",
  "map_metrics.json.gz",
  "hotspots.json.gz",
  "amenity_summary.json.gz",
] as const;

export type DashboardPath = (typeof DASHBOARD_PATHS)[number];

/** One legacy dashboard payload, small but shape-correct for `manifest.json`. */
const LEGACY_PAYLOADS: Record<DashboardPath, unknown> = {
  "dashboard_overview.json.gz": {
    metadata: { generated_at: "2026-12-04T00:00:00Z" },
    stats: { whole: { median_price: 500000 } },
    distributions: {},
  },
  "dashboard_trends.json.gz": [{ month: "2026-10", median_price: 500000 }],
  "dashboard_segments.json.gz": { whole: { TAMPINES: { volume: 3 } } },
  "dashboard_leaderboard.json.gz": [{ planning_area: "TAMPINES" }],
  "map_metrics.json.gz": { whole: { TAMPINES: { volume: 3 } } },
  "hotspots.json.gz": { hotspots: [{ planning_area: "TAMPINES" }] },
  "amenity_summary.json.gz": [{ planning_area: "TAMPINES", mrt: 2 }],
};

const SHAPES: Record<DashboardPath, "object" | "array"> = {
  "dashboard_overview.json.gz": "object",
  "dashboard_trends.json.gz": "array",
  "dashboard_segments.json.gz": "object",
  "dashboard_leaderboard.json.gz": "array",
  "map_metrics.json.gz": "object",
  "hotspots.json.gz": "object",
  "amenity_summary.json.gz": "array",
};

const REQUIRED_KEYS: Partial<Record<DashboardPath, string[]>> = {
  "dashboard_overview.json.gz": ["metadata", "stats", "distributions"],
  "dashboard_segments.json.gz": ["whole"],
  "map_metrics.json.gz": ["whole"],
};

export type ReleaseCaseId =
  | "valid"
  | "bad-compressed-hash"
  | "wrong-size"
  | "bad-decoded-hash"
  | "wrong-generation"
  | "unsupported-schema"
  | "missing-sidecar"
  | "v2-valid"
  | "v2-wrong-generation"
  | "v2-history-property-mismatch"
  | "v2-history-cutoff-mismatch";

export const LEGACY_CASES: ReleaseCaseId[] = [
  "valid",
  "bad-compressed-hash",
  "wrong-size",
  "bad-decoded-hash",
  "wrong-generation",
  "unsupported-schema",
  "missing-sidecar",
];

export const V2_CASES: ReleaseCaseId[] = [
  "v2-valid",
  "v2-wrong-generation",
  "v2-history-property-mismatch",
  "v2-history-cutoff-mismatch",
];

/** Cases that carry a published v2 pack (and therefore a v2 manifest). */
const HAS_V2 = new Set<ReleaseCaseId>([
  "v2-valid",
  "v2-wrong-generation",
  "v2-history-property-mismatch",
  "v2-history-cutoff-mismatch",
]);

/** Asset whose recorded/on-disk values each legacy case mutates. */
const MUTATED_ASSET: DashboardPath = "map_metrics.json.gz";

const CUTOFF_MONTH = "2026-10";
const MONTHS = ["2026-09", CUTOFF_MONTH];
const PROPERTY_TYPES = ["all", "hdb", "ec", "condo"] as const;
type FixturePropertyType = (typeof PROPERTY_TYPES)[number];

export function sha256(bytes: Uint8Array | string): string {
  return createHash("sha256").update(bytes).digest("hex");
}

function gzipText(text: string): Uint8Array {
  // The recorded digests are taken from whatever bytes this call produces, so
  // the header stamp cannot make a fixture disagree with itself.
  return new Uint8Array(gzipSync(Buffer.from(text, "utf8")));
}

function writeFileTree(dir: string, path: string, bytes: Uint8Array | string) {
  const target = join(dir, path);
  mkdirSync(dirname(target), { recursive: true });
  writeFileSync(target, bytes);
}

function writeJson(dir: string, path: string, value: unknown) {
  writeFileTree(dir, path, `${JSON.stringify(value, null, 2)}\n`);
}

function manifestJson() {
  return {
    schemaVersion: "1.0.0",
    provenance: "tests/fixtures/release-parity (synthetic, not published)",
    assets: DASHBOARD_PATHS.map((path) => ({
      path,
      logicalSource: `fixture/${path}`,
      schemaVersion: 1,
      provenance: "tests/fixtures/release-parity (synthetic, not published)",
      shape: SHAPES[path],
      ...(REQUIRED_KEYS[path] === undefined
        ? {}
        : { requiredKeys: REQUIRED_KEYS[path] }),
    })),
  };
}

/** A `dashboard-release.json` body whose generation the caller computes. */
function releaseBody(
  assets: Array<{
    path: DashboardPath;
    sha256: string;
    contentSha256: string;
    bytes: number;
  }>,
) {
  return {
    schemaVersion: "1.0.0",
    generation: "",
    generatedAt: "2026-12-04T00:00:00Z",
    observationRange: {
      startMonth: "1990-01",
      endMonth: CUTOFF_MONTH,
      completeYear: 2025,
    },
    periodDefinitions: {
      whole: { label: "all history (no period filter)", filter: "all" },
    },
    inclusionRules: {
      globalAggregates: "keeps every transaction row",
      areaSurfaces: "drops transactions in non-residential areas",
      excludedAreas: [],
      excludedTransactions: null,
    },
    provenance: { sources: [] },
    assets: assets.map((asset) => ({
      path: asset.path,
      sha256: asset.sha256,
      contentSha256: asset.contentSha256,
      bytes: asset.bytes,
      shape: SHAPES[asset.path],
      metricScopes: ["median_price"],
    })),
  } as Record<string, unknown>;
}

function periodPayload() {
  const id = `month_${CUTOFF_MONTH.replace("-", "_")}`;
  return {
    schemaVersion: "2.1.0",
    methodVersion: "observed-aggregates-2",
    cutoffMonth: CUTOFF_MONTH,
    periods: [
      {
        id,
        kind: "month",
        startMonth: CUTOFF_MONTH,
        endMonth: CUTOFF_MONTH,
        months: [CUTOFF_MONTH],
        label: CUTOFF_MONTH,
        comparatorId: null,
      },
    ],
    propertyTypes: [...PROPERTY_TYPES],
    metrics: ["transactionCount", "medianPrice", "medianPsf"],
  };
}

function summaryPayload() {
  return {
    schemaVersion: "2.1.0",
    methodVersion: "observed-aggregates-2",
    cutoffMonth: CUTOFF_MONTH,
    cutoffSource: "declared",
    monthsPresent: [CUTOFF_MONTH],
    observations: [
      {
        geographyId: "SG",
        propertyType: "all",
        periodId: `month_${CUTOFF_MONTH.replace("-", "_")}`,
        status: "available",
        disposition: "publish",
        coverage: { months: [CUTOFF_MONTH], requestedMonths: 1 },
        metrics: {
          transactionCount: {
            value: 4719,
            unit: "transactions",
            observations: 4719,
          },
          medianPrice: { value: 1280000, unit: "SGD", observations: 4719 },
          medianPsf: {
            value: 1306,
            unit: "SGD_per_sqft",
            observations: 4719,
          },
        },
      },
    ],
  };
}

function monthlyPayload(
  propertyType: FixturePropertyType,
  options: { declaredType?: string; cutoffMonth?: string } = {},
) {
  const cutoffMonth = options.cutoffMonth ?? CUTOFF_MONTH;
  return {
    schemaVersion: "2.1.0",
    methodVersion: "observed-aggregates-2",
    cutoffMonth,
    propertyType: options.declaredType ?? propertyType,
    disposition: "publish",
    cellFields: [
      "transactionCount",
      "medianPrice",
      "priceObservations",
      "medianPsf",
      "psfObservations",
    ],
    geographies: { national: "SG", unassigned: ["UNASSIGNED"], areaCount: 1 },
    months: [...MONTHS],
    coverage: {
      firstMonth: MONTHS[0],
      lastMonth: MONTHS[MONTHS.length - 1],
      monthCount: MONTHS.length,
      rule: "covered months only",
    },
    series: [
      {
        geographyId: "SG",
        noSalesMonths: 0,
        cells: [
          [12, 500000, 12, 500.5, 12],
          [9, 501000, 9, 501.5, 9],
        ],
      },
      {
        geographyId: "PUNGGOL",
        noSalesMonths: 1,
        cells: [
          [0, null, 0, null, 0],
          [3, 480000, 3, 480.5, 3],
        ],
      },
      {
        geographyId: "UNASSIGNED",
        noSalesMonths: 1,
        cells: [
          [2, 400000, 2, 400.5, 2],
          [0, null, 0, null, 0],
        ],
      },
    ],
  };
}

function monthlyRole(propertyType: FixturePropertyType): string {
  return `area-monthly-${propertyType}`;
}

/**
 * Write one corpus case into `dir` (replacing anything already there).
 *
 * Returns the directory so a test can hand it to the build validator or walk it
 * as served bytes.
 */
export async function buildCorpus(
  dir: string,
  caseId: ReleaseCaseId,
): Promise<string> {
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });

  // --- legacy payloads, hashed exactly as the exporter hashes them ---------
  const texts = new Map<DashboardPath, string>(
    DASHBOARD_PATHS.map((path) => [path, JSON.stringify(LEGACY_PAYLOADS[path])]),
  );
  const served = new Map<DashboardPath, string>(texts);
  if (caseId === "bad-compressed-hash") {
    // Same manifest, different bytes on disk: the recorded compressed digest
    // and the recorded decoded digest both describe the payload above, so this
    // cannot be excused as a transport-decoded response.
    served.set(
      MUTATED_ASSET,
      JSON.stringify({ whole: { TAMPINES: { volume: 999 } } }),
    );
  }

  const recorded = DASHBOARD_PATHS.map((path) => {
    const baseText = texts.get(path) as string;
    const servedText = served.get(path) as string;
    const baseBytes = gzipText(baseText);
    const recordedBytes = gzipText(servedText);
    return {
      path,
      sha256: sha256(baseBytes),
      contentSha256: sha256(Buffer.from(baseText, "utf8")),
      bytes: baseBytes.byteLength,
      servedBytes: recordedBytes,
    };
  });

  for (const entry of recorded) {
    writeFileTree(dir, entry.path, entry.servedBytes);
  }
  writeJson(dir, "manifest.json", manifestJson());

  // --- recorded-field mutations (generation recomputed afterwards) --------
  const entries = recorded.map((entry) => ({
    path: entry.path,
    sha256: entry.sha256,
    contentSha256: entry.contentSha256,
    bytes: entry.bytes,
  }));
  const mutated = entries.find((entry) => entry.path === MUTATED_ASSET);
  if (mutated === undefined) throw new Error("corpus is missing its target asset");
  if (caseId === "wrong-size") mutated.bytes += 1;
  if (caseId === "bad-decoded-hash") mutated.contentSha256 = "0".repeat(64);

  if (caseId !== "missing-sidecar") {
    const body = releaseBody(entries);
    if (caseId === "unsupported-schema") body.schemaVersion = "2.0.0";
    body.generation = await computeReleaseGeneration(body);
    if (caseId === "wrong-generation") body.generation = "0".repeat(64);
    writeJson(dir, "dashboard-release.json", body);
  }

  if (HAS_V2.has(caseId)) await writeV2Pack(dir, caseId);

  return dir;
}

async function writeV2Pack(dir: string, caseId: ReleaseCaseId) {
  const monthlyText = new Map<FixturePropertyType, string>(
    PROPERTY_TYPES.map((propertyType) => [
      propertyType,
      JSON.stringify(
        monthlyPayload(
          propertyType,
          caseId === "v2-history-property-mismatch" && propertyType === "hdb"
            ? { declaredType: "all" }
            : caseId === "v2-history-cutoff-mismatch" &&
                propertyType === "hdb"
              ? { cutoffMonth: "2026-09" }
              : {},
        ),
      ),
    ]),
  );

  const texts: Record<string, string> = {
    periods: JSON.stringify(periodPayload()),
    summary: JSON.stringify(summaryPayload()),
  };
  for (const propertyType of PROPERTY_TYPES) {
    texts[monthlyRole(propertyType)] = monthlyText.get(
      propertyType,
    ) as string;
  }

  const bytesByRole = new Map<string, Uint8Array>(
    Object.entries(texts).map(([role, text]) => [role, gzipText(text)]),
  );
  const roles: Record<string, string> = {};
  for (const [role, bytes] of bytesByRole) roles[role] = sha256(bytes);

  const identity: V2ManifestIdentity = {
    schemaVersion: "2.1.0",
    methodVersion: "observed-aggregates-2",
    cutoffMonth: CUTOFF_MONTH,
    inputs: { unified_dataset: "a".repeat(64) },
    roles,
  };
  // The exporter writes the generation into every asset path, so the identity
  // (which excludes paths) is hashed first and only then used to place files.
  // This is the shipped client implementation, cross-checked by the validator's
  // independent canonical-JSON hash and by the Python golden vector in
  // `observed-pack-loader.test.ts`.
  const generation = await computeV2Generation(identity);
  const manifest = {
    schemaVersion: "2.1.0",
    methodVersion: "observed-aggregates-2",
    generation,
    cutoffMonth: CUTOFF_MONTH,
    cutoffSource: "declared",
    identity,
    assets: Object.keys(texts).map((role) => ({
      role,
      path: `observed/${generation}/${role}.json.gz`,
      bytes: (bytesByRole.get(role) as Uint8Array).byteLength,
      sha256: roles[role] as string,
    })),
  };
  if (caseId === "v2-wrong-generation") manifest.generation = "0".repeat(64);

  for (const [role, bytes] of bytesByRole) {
    writeFileTree(
      dir,
      `observed/${generation}/${role}.json.gz`,
      bytes,
    );
  }
  writeJson(dir, "dashboard-release-v2.json", manifest);
}

/** Served-byte map: fixture URL → exact file bytes, for client loaders. */
export function readCorpusFiles(dir: string): Map<string, Uint8Array<ArrayBuffer>> {
  const files = new Map<string, Uint8Array<ArrayBuffer>>();
  const walk = (current: string) => {
    for (const entry of readdirSync(current)) {
      const path = join(current, entry);
      if (statSync(path).isDirectory()) {
        walk(path);
        continue;
      }
      const url = `${FIXTURE_BASE_URL}data/${relative(dir, path).split("\\").join("/")}`;
      files.set(url, new Uint8Array(readFileSync(path)));
    }
  };
  walk(dir);
  return files;
}
