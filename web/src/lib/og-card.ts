import { homeSummary } from "./home";
import type { OgCard } from "./og";
import { loadPacks } from "./packs";
import { winterAtBuild, winterMode } from "./season";

/** What the link-preview card (lib/og.ts) shows on the day the site is built: the home page's numbers and
 *  the season. Mock packs never reach it. */
export function ogCard(now: Date = new Date()): OgCard {
  const { totals } = homeSummary(loadPacks().filter((e) => !e.pack.mock));
  return {
    winter: winterAtBuild(winterMode(process.env.WINTER_LOOK), now),
    papers: totals.papers,
    questions: totals.questions,
    subjects: totals.subjects,
  };
}
