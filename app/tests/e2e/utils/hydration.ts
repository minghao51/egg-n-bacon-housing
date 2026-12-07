import type { Page } from "@playwright/test";

/**
 * Wait until the page's eagerly-hydrated islands have attached (dev-mode triage).
 *
 * Under `astro dev` the app is served as an unbundled module graph, so an island
 * hydrates noticeably later than it does from the built artifact. A test that
 * asserts on server-rendered markup and then immediately clicks, types or
 * presses a key can therefore act on a control that has no handlers yet: the
 * click is swallowed, the state never changes, and the assertion fails on
 * behaviour that is correct once hydration finishes (measured: the metric-guide
 * dialog does not open on Enter before hydration and opens normally after).
 *
 * Astro marks an island with the `ssr` attribute until it hydrates. Islands
 * declared `client:visible` are deliberately excluded: they hydrate only when
 * scrolled into view, so waiting on them would hang on pages such as `/catalog/`
 * that combine `client:load` and `client:visible`.
 *
 * This only removes the race — no assertion is relaxed, and it is a no-op where
 * hydration has already happened (the built artifact).
 */
export async function waitForIslandsHydrated(
  page: Page,
  timeout = 30_000,
): Promise<void> {
  await page.waitForFunction(
    () =>
      document.querySelectorAll('astro-island[ssr]:not([client="visible"])')
        .length === 0,
    null,
    { timeout },
  );
}
