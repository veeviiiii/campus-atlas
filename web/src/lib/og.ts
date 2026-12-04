// The link-preview card (app/og.png/route.tsx): the picture WhatsApp, Instagram, Telegram and the rest show
// under a shared link. It is drawn once per build, so it follows the site: the numbers are the home page's,
// and from 20 November to 6 January (WINTER_LOOK, lib/season.ts) it wears the winter look. The daily deploy
// (README, Site analytics) keeps it at most a day behind. What it shows comes from lib/og-card.ts.

export const OG_SIZE = { width: 1200, height: 630 };

/** Raise this when the card's design changes: the picture's address changes with it (ogVersion). */
export const OG_DESIGN = 2;

export interface OgCard {
  winter: boolean;
  papers: number;
  questions: number;
  subjects: number;
}

/** A tag for the picture's address (/og.png?v=...). Apps keep a shared link's picture for weeks, by its
 *  address; a new address whenever the card changes (design, season, numbers) makes them fetch it again. */
export function ogVersion(card: OgCard, design: number = OG_DESIGN): string {
  return `${design}${card.winter ? "w" : ""}-${card.papers}-${card.questions}-${card.subjects}`;
}
