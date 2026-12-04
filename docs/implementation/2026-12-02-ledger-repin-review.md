# Ledger re-pin review — 2026-12-02

**Date:** 2026-12-02
**Evidence path:** `docs/implementation/2026-12-02-ledger-repin-review.md`
**Scope:** the six evidence ledgers re-pinned under
`docs/plans/2026-12-02-baseline-debt-work-order.md`, their six dated evidence
packs and editions, and the three `artifactSha256` pins per affected edition in
`app/src/components/studies/lib/edition-registry.ts`.

This record is the evidence path for all three re-dated attestations on each of
the six editions. The historical sign-off sections keep their original wording;
this 2026-12-02 section records the new pins and the owner's and reviewer's
verbatim statements.

## Canonical hash re-pins

Hashing rule: `sha256(json.dumps(obj, sort_keys=True, indent=2,
ensure_ascii=False) + "\n")`. Re-measured from the six regenerated ledgers on
2026-12-02; canonical and raw-byte hashes coincide at the new bytes.

| Series | Ledger | Old canonical sha256 | New canonical sha256 |
| --- | --- | --- | --- |
| rs03 temporal-evolution | `docs/implementation/artifacts/rs03-temporal-evolution-evidence.json` | `1f0aef749b9f26b6f2f4a5f09cd472956080a413a11397c2160fd45759f71012` | `3df5f283b22f8f931927d39f1a9fa3d17ae96f5cf1f098050978db8031ca80b7` |
| rs05 facility-premiums | `docs/implementation/artifacts/rs05-facility-premiums-evidence.json` | `8bdc5b8465907bbbe98851841b4080caa4fb246b8ed8e61503d59bcedf348970` | `5d0584f752f5d24ca95c55fab698e1590afc7f0641ab096c837e8af141997e55` |
| rs06 lease-decay | `docs/implementation/artifacts/rs06-lease-decay-evidence.json` | `496b63b5e1a4d7fc8d2399e70d81f063203fd6777ed73f7801ac1839db78560e` | `e5071e8bb69537c2574b902f3edfa4e8ad75cad1494271ce540dbdaf603dc18b` |
| rs07 mrt-impact | `docs/implementation/artifacts/rs07-mrt-impact-evidence.json` | `bfb2c51800a65c622a402c130728efc0cebe1e84d0e36e6713223a96b9099e40` | `6279fd81d2772bdafe9cbbea1d1f61399b36d52ae2d7ff9bf98279952959eb67` |
| rs08 school-quality | `docs/implementation/artifacts/rs08-school-quality-evidence.json` | `1a02b6fa089d7d0f0f4767c173d4f476c38639d2123537fa231e71aa2b387e1d` | `db9ee4066a50fab6fe202c7aece02573ca42b954f42356c31f3591a09df292bf` |
| rs12 spatial-hotspots | `docs/implementation/artifacts/rs12-spatial-hotspots-evidence.json` | `8103ac7579050a1f70aea713a4d23b673738684f550d5ef6769436baebc18567` | `d9a07e520e75c766e8fe82d89974168c2bd1f739d86b18c3404d77ac6fe29a11` |

Each new hash replaces the old hash in **all three** sign-offs (source,
scientific, publication) of its edition. `editionSha256`, the signer names and
roles, and all frozen edition prose are outside this re-pin.

## Leaf-level verification

The six ledger diffs were checked leaf by leaf. Only citation and scan
bookkeeping changed:

- **rs03, rs05:** shifted source-quote line numbers (`517 → 529`; `658 → 670`,
  `662 → 674`). The quoted text itself is unchanged.
- **rs06, rs07, rs08, rs12:** scan manifests and censuses — scanned/file/match
  counts, per-file byte and sha256 entries, and matched-token/path lists. The
  rs12 `methodRecovery.tokens` addition is the new Hamilton-cache file in this
  checkout, not a new scientific measurement.
- The six edition texts and six evidence packs change only ledger citations and
  recorded ledger hashes/byte counts. No coefficient, statistic, p-value,
  sample size, row count, cutoff, disposition or scientific claim changed.

Independent validation (`openai-codex/gpt-6-luna (xhigh)`, luna-validator agent
`f7147d09-49de-4b5`) returned **UPHELD**, with 0 forbidden leaf changes and 0
hash mismatches. Its verbatim attestation, recorded
2026-12-02 with evidence path
`docs/implementation/2026-12-02-ledger-repin-review.md`, is:

> On 2026-12-02, I verified that the six ledger diffs contain only permitted citation, scan-manifest and bookkeeping changes; the six evidence packs and six editions change only ledger citations and recorded ledger hashes/byte counts. No coefficient, statistic, p-value, sample size, row count, cutoff, disposition or scientific claim changed in these diffs. The six canonical ledger hashes match the supplied values, and edition-registry.ts and sign-off records were not touched. This verifies the stated diffs and hashes, not the underlying scientific validity of the claims.

The independent validation ran after the ledgers, packs and editions were
regenerated and before the registry and sign-off records were updated; its
statement about those files being untouched is accurate for the state it
reviewed. The four 2026-11-20 editions' scientific signer identities on the
2026-12-02 date were corrected to `openai-codex/gpt-6-luna (xhigh)` after
review; rs03/rs05 already used that identity. No statement, hash, date or
evidence path was changed by that correction.

## Owner decisions

Source authority (`howt`), recorded 2026-12-02 with evidence path
`docs/implementation/2026-12-02-ledger-repin-review.md`:

> Owner decision 2026-12-02: authorised the baseline-debt work order, including source fixes and evidence-ledger re-pins; no published-data refresh was authorised.

Publication authority (`howt`), recorded 2026-12-02 with evidence path
`docs/implementation/2026-12-02-ledger-repin-review.md`:

> Owner decision 2026-12-02: publication of the six re-pinned editions is limited to ledger citation and hash bookkeeping; no data refresh or scientific claim change was authorised.

## Attestation index for the six editions

| Role | Signatory in registry | Statement | Date | Evidence path |
| --- | --- | --- | --- | --- |
| source | `howt` | Owner source decision, quoted verbatim above | 2026-12-02 | `docs/implementation/2026-12-02-ledger-repin-review.md` |
| scientific | `openai-codex/gpt-6-luna (xhigh)` (luna-validator agent `f7147d09-49de-4b5`) | Independent scientific attestation, quoted verbatim above | 2026-12-02 | `docs/implementation/2026-12-02-ledger-repin-review.md` |
| publication | `howt` | Owner publication decision, quoted verbatim above | 2026-12-02 | `docs/implementation/2026-12-02-ledger-repin-review.md` |

## Boundary of this approval

This approval covers the six canonical ledger re-pins and the citation/hash
bookkeeping in the six packs and editions. It does not re-attest the underlying
scientific validity of the claims, does not authorise a published-data refresh,
and does not change the frozen edition text pins (`editionSha256`).

## Edition text pins — 2026-12-02 (recorded after the boundary note above)

The six `editionSha256` values were subsequently moved onto the Phase 2a bytes.
The text diffs changed only ledger citations and recorded byte counts; luna-validator
independently confirmed that no prose claim changed. These are text-hash updates,
not a new scientific attestation.

| Edition | Old text sha256 | New text sha256 |
| --- | --- | --- |
| `temporal-evolution-2026-11-15` | `d95beefc8386291ffa60c94db6c0d9a5b9f9b289e52cf9c6a74c5517d4b02b8d` | `91d636b8abc8e49fff706d753b810667f7bff703c8e9e65d75e75c87e0e63ada` |
| `facility-premiums-2026-11-17` | `8027e19e6d4cc8fd2402b7dd1691d1e5ab7eaf4baae547605914380fbe38f6ea` | `03d99905fd52efb604c54f3f2ea0e53153adec1e055165cf7f3ea1305d21b7d1` |
| `lease-decay-2026-11-20` | `c772a1643a1f968b07f06598c07787adc1032488a1862cded9ed723f1b368918` | `01762dcbd7242c44dcc5999138d875664d0ff602696f0e5af5b44279947f6f6f` |
| `mrt-impact-2026-11-20` | `40a5004c51fa0670f4e4cc2c7d9cc178996632aad2446a7cf9bcc25af5a93a05` | `5a54ad3e59f9ea5d18b9d69aa32f0edc78a521a44404d8e3531723238b00f00a` |
| `school-quality-2026-11-20` | `5306546ca5ba30230823c5b8cac24bf1867381fcb032f43032ca49a0e322ad9d` | `e279c1c8b7d76ff409118e641b343c15ce36910ec95c4e0dc8bc0f35354d4606` |
| `spatial-hotspots-2026-11-20` | `81236f9abc1214424e6ef7a0ad1c0bed98300c0b6291ab167958a38f6cdea072` | `c826fb6d18328437cc5d0c04dd3c73cacda55b1c19eeae645af52ab5c5139dc9` |
