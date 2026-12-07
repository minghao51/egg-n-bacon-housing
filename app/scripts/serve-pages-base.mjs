/**
 * Pages-base compatibility entry point (R03/F03).
 *
 * GitHub Pages serves the `ASTRO_PAGES=true` build under
 * `/egg-n-bacon-housing/`, and `astro preview` cannot mount that layout. This
 * file used to own the static mount; the server now lives in
 * `scripts/serve-dist.mjs`, which serves `dist/` at the root **or** under a
 * prefix with the same containment and no-transport-decoding rules. This
 * wrapper keeps the original command working for existing runbooks:
 *
 *   node scripts/serve-pages-base.mjs        # port 4402, /egg-n-bacon-housing/
 *   bun run serve:pages
 *
 * Pass `--base`, `--port`, `--host` or `--root` through as usual; the Pages
 * base is only the default.
 */

import { main } from "./serve-dist.mjs";

main(process.argv.slice(2), {
  defaultBase: "/egg-n-bacon-housing",
  defaultPort: 4402,
}).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
