// The winter look (snow and a Christmas tree on the home page, baubles, a hat on the logo): all of it hangs on
// html[data-season="winter"], and all its styles are in app/winter.css, so one switch turns it all on or
// off. The switch is WINTER_LOOK, read when the site is built (set it in Vercel's environment variables,
// then redeploy):
//   auto (or unset)  on from 20 November to 6 January by the visitor's own date, every year, no new build
//   on               on every day
//   off              never; the site looks as it does the rest of the year

export type WinterMode = "auto" | "on" | "off";

/** WINTER_LOOK as written in the environment; anything else (or nothing) is "auto". */
export function winterMode(value: string | undefined): WinterMode {
  const v = value?.trim().toLowerCase();
  return v === "on" || v === "off" ? v : "auto";
}

/** Is this date in the winter window? */
export function isWinter(d: Date): boolean {
  return inWindow(d.getMonth() + 1, d.getDate());
}

const inWindow = (month: number, day: number) => (month === 11 && day >= 20) || month === 12 || (month === 1 && day <= 6);

/** Winter on the day the site is built, for what is drawn once per build (the link-preview card,
 *  app/og.png). "auto" goes by the date in India (UTC+5:30), whatever the build machine's clock zone. */
export function winterAtBuild(mode: WinterMode, now: Date = new Date()): boolean {
  if (mode !== "auto") return mode === "on";
  const india = new Date(now.getTime() + 330 * 60_000);
  return inWindow(india.getUTCMonth() + 1, india.getUTCDate());
}

/** The same rule as an inline script for the top of <body>: it marks <html> before the first paint, so
 *  the page never flashes without the look. Kept equal to isWinter by web/tests/season.test.ts. */
export const SEASON_SCRIPT =
  'var d=new Date(),m=d.getMonth()+1,n=d.getDate();if((m===11&&n>=20)||m===12||(m===1&&n<=6))document.documentElement.setAttribute("data-season","winter")';

/** The script app/layout.tsx puts at the top of <body> for a mode: the date rule, "always", or none. */
export function seasonScript(mode: WinterMode): string | null {
  if (mode === "off") return null;
  return mode === "on" ? 'document.documentElement.setAttribute("data-season","winter")' : SEASON_SCRIPT;
}

/** Baubles on the winter Christmas tree: a few, so it stays a tree and not a chart. */
export const TREE_BAUBLES = 7;

/** The topics that hang on the winter Christmas tree as baubles: each subject's most asked one (rank 0),
 *  then the most asked of those across the site (ties keep the site's order), at most n. */
export function treeTopics<T extends { rank: number; weight: number }>(cities: T[], n = TREE_BAUBLES): T[] {
  return cities
    .filter((c) => c.rank === 0)
    .map((c, i) => ({ c, i }))
    .sort((a, b) => b.c.weight - a.c.weight || a.i - b.i)
    .slice(0, n)
    .map(({ c }) => c);
}
