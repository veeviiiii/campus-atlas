/* eslint-disable @next/next/no-img-element -- next/og draws plain <img>; there is no next/image in a picture */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { ImageResponse } from "next/og";
import type { CSSProperties } from "react";
import sharp from "sharp"; // comes with Next (as for scripts/make-icons.mjs)

import { CARD as C } from "@/lib/colors";
import { OG_SIZE, type OgCard } from "@/lib/og";
import { ogCard } from "@/lib/og-card";

// /og.png: the picture shown under a shared Campus Atlas link (WhatsApp, Instagram, Telegram, LinkedIn...).
// It is the home page's hero laid out for 1200 x 630: the logo, "your semester is a WORLD, go explore it.",
// the planet and the home page's numbers; from 20 November to 6 January (lib/season.ts) the winter look's
// Christmas tree, snow caps, hat and falling snow. Drawn once per build with next/og; layout.tsx points
// every page at it, with a version in the address (lib/og.ts) so apps fetch it again when it changes. A
// route ending in .png rather than the opengraph-image convention, whose static file has no extension.
//
// The planet and the tree are pictures taken from the built site by scripts/og-art.py: run it again when
// either changes. The fonts are TTF copies of the site's (fonts/README.md). Everything with words sits wholly
// inside the centre square (x 285 to 915) or wholly outside it, since a small preview shows only that square.
export const dynamic = "force-static";

const { width: W, height: H } = OG_SIZE;
const APP = join(process.cwd(), "src", "app");
const read = (p: string) => readFileSync(join(APP, p));
const dataUri = (type: string, data: Buffer | string) => `data:${type};base64,${Buffer.from(data).toString("base64")}`;

const FONTS = [
  { name: "Space Grotesk", data: read("fonts/space-grotesk-500.ttf"), weight: 500 as const },
  { name: "Space Grotesk", data: read("fonts/space-grotesk-700.ttf"), weight: 700 as const },
  { name: "Plex Mono", data: read("fonts/ibm-plex-mono-400.ttf"), weight: 400 as const },
  { name: "Plex Mono", data: read("fonts/ibm-plex-mono-500.ttf"), weight: 500 as const },
];

// ---- layout ---------------------------------------------------------------------------------------------
const EDGE = 52; // the logo's and the numbers' left edge
const COL = 300; // the words' left edge, just inside the centre square
const F = 102; // the headline's size (the site's h1 is 120 px on a wide screen)
const TOP = 150; // the eyebrow; the words then sit around the card's middle
const HEAD_TOP = TOP + 48; // the headline, under the eyebrow (26 px tall) and a gap
const CAPS = 0.06 * F; // room for the snow caps above WORLD in winter
// Where each line of words ends on the right (measured on the drawn card), to keep the snow off them.
const RIGHT = { eyebrow: 716, small: 716, world: 734, go: 898 };
// The pictures, drawn one pixel per pixel (SIZES in scripts/og-art.py): size and centre.
const ART = {
  normal: { file: "art-normal.jpg", size: 410, cx: 965, cy: 295 },
  winter: { file: "art-winter.jpg", size: 460, cx: 1030, cy: 318 },
};

// ---- pieces ---------------------------------------------------------------------------------------------

/** The logo (components/Chrome.tsx), 1.3 times the site's size; in winter its hat and the snow under it, as
 *  winter.css places them. One SVG picture, so the hat's turn is drawn exactly. */
function Logo({ winter }: { winter: boolean }) {
  const s = 1.3;
  const hat = winter
    ? `<g transform="translate(-2 -10) rotate(-14 15.4 16.2)">
         <path d="M20 15C18 7 13 2 7 3C4 4 3 7 2 11C4 9 6 8 7 9C9 10 10 13 10 15z" fill="${C.santa}"/>
         <rect x="7" y="13" width="14" height="4" rx="2" fill="${C.snow}"/>
         <circle cx="2.5" cy="12" r="2.4" fill="${C.snow}"/>
       </g>
       <path transform="translate(-5 24)" d="M0 9C1 6 4 4 8 5c2-3 7-4 10-1 3-2 8-2 11 0 4-1 8 1 9 3 1 1 2 2 2 2z" fill="${C.snow}"/>`
    : "";
  // The view reaches past the globe (0 to 30) to hold the hat (up and left) and the snow (down).
  const box = { x: -7, y: -12, w: 44, h: 46 };
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${box.w * s}" height="${box.h * s}" viewBox="${box.x} ${box.y} ${box.w} ${box.h}">
    <path d="M3 15h24M15 3c-6 6-6 18 0 24" stroke="${C.lav}" stroke-width="2" fill="none"/>
    <circle cx="15" cy="15" r="12" fill="none" stroke="${C.primary}" stroke-width="3"/>
    <rect x="21" y="5" width="5" height="5" fill="${C.accent}"/>
    ${hat}
  </svg>`;
  return (
    <div style={{ position: "absolute", left: EDGE, top: 50, display: "flex", alignItems: "center", gap: 10 * s }}>
      <div style={{ display: "flex", position: "relative", width: 30 * s, height: 30 * s }}>
        <img alt="" src={dataUri("image/svg+xml", svg)} width={box.w * s} height={box.h * s} style={{ position: "absolute", left: box.x * s, top: box.y * s }} />
      </div>
      <div style={{ display: "flex", fontFamily: "Space Grotesk", fontWeight: 700, fontSize: 20 * s, lineHeight: 1, letterSpacing: -0.03 * 20 * s }}>
        campus atlas
      </div>
    </div>
  );
}

/** "✦ Past papers of DAVV, Indore" over the headline, as on the site. The star is drawn: Plex Mono has none. */
function Eyebrow() {
  const star = `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24"><path fill="${C.cyan}" d="M12 1.5c.9 5.6 4.9 9.6 10.5 10.5-5.6.9-9.6 4.9-10.5 10.5C11.1 16.9 7.1 12.9 1.5 12 7.1 11.1 11.1 7.1 12 1.5z"/></svg>`;
  return (
    <div style={{ position: "absolute", left: COL + 2, top: TOP, display: "flex", alignItems: "center", gap: 10 }}>
      <img alt="" src={dataUri("image/svg+xml", star)} width={18} height={18} />
      <div style={{ display: "flex", fontFamily: "Plex Mono", fontWeight: 500, fontSize: 20, lineHeight: 1.3, letterSpacing: 2.4, color: C.cyan }}>
        PAST PAPERS OF DAVV, INDORE
      </div>
    </div>
  );
}

/** The WORLD tiles as globals.css draws them (.w1 to .w5), sizes in em of the headline. */
const TILES: CSSProperties[] = [
  { background: C.warning, color: C.foreground, borderRadius: "50% 50% 40% 60%", boxShadow: `inset ${0.06 * F}px ${0.06 * F}px ${0.1 * F}px ${C.w1Shine}` },
  { background: C.primary, color: C.foreground, borderRadius: 0.12 * F, boxShadow: `${0.05 * F}px ${0.05 * F}px 0 ${C.w2Shadow}` },
  { background: C.amber, color: C.w3Ink, borderRadius: 0.05 * F },
  { background: C.pink, color: C.w4Ink, borderRadius: "50%" },
  { background: C.accent, color: C.onAccent, borderRadius: `${0.5 * F}px ${0.1 * F}px ${0.5 * F}px ${0.1 * F}px` },
];

/** One WORLD tile; in winter a cap of snow and a drip, as winter.css puts them (a little tilt each way). */
function Tile({ letter, n, winter }: { letter: string; n: number; winter: boolean }) {
  const even = n % 2 === 1; // :nth-child(even), the O and the L
  const w4 = n === 3; // the round L wears its cap narrower and lower
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        position: "relative",
        minWidth: 0.8 * F,
        height: 0.95 * F,
        padding: `0 ${0.05 * F}px`,
        fontWeight: 700,
        fontSize: F,
        lineHeight: 1,
        letterSpacing: -0.04 * F,
        ...TILES[n],
      }}
    >
      <div style={{ display: "flex" }}>{letter}</div>
      {winter && (
        <div
          style={{
            position: "absolute",
            left: (w4 ? 0.12 : 0.02) * F,
            right: (w4 ? 0.12 : 0.02) * F,
            top: (w4 ? -0.05 : -0.07) * F,
            height: 0.16 * F,
            background: C.snow,
            borderRadius: `${0.12 * F}px ${0.12 * F}px ${0.07 * F}px ${0.07 * F}px`,
            boxShadow: `0 ${0.02 * F}px 0 ${C.capShadow}`,
            transform: `rotate(${even ? 4 : -3}deg)`,
          }}
        />
      )}
      {winter && (
        <div
          style={{
            position: "absolute",
            top: (w4 ? 0.07 : 0.05) * F,
            left: even ? "62%" : "32%",
            width: 0.07 * F,
            height: 0.09 * F,
            background: C.snow,
            borderRadius: `0 0 ${0.05 * F}px ${0.05 * F}px`,
          }}
        />
      )}
    </div>
  );
}

/** The hero's h1 (components/Site.tsx): the small lavender line, WORLD, "go explore it.". */
function Headline({ winter }: { winter: boolean }) {
  const small = 0.5 * F;
  return (
    <div style={{ position: "absolute", left: COL, top: HEAD_TOP, display: "flex", flexDirection: "column", alignItems: "flex-start", fontFamily: "Space Grotesk" }}>
      <div style={{ display: "flex", fontWeight: 500, fontSize: small, lineHeight: 0.95, letterSpacing: -0.04 * small, color: C.lav, marginBottom: 0.15 * small }}>
        your semester is a
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 0.02 * F, margin: `${0.06 * F + (winter ? CAPS : 0)}px 0 ${0.06 * F}px` }}>
        {["W", "O", "R", "L", "D"].map((letter, n) => (
          <Tile key={letter} letter={letter} n={n} winter={winter} />
        ))}
      </div>
      <div style={{ display: "flex", fontWeight: 700, fontSize: F, lineHeight: 0.95, letterSpacing: -0.04 * F }}>go explore it.</div>
    </div>
  );
}

/** The home page's numbers, in a column left of the words. */
function Stats({ card }: { card: OgCard }) {
  const rows: [number, string, string][] = [
    [card.papers, "past papers", C.accent],
    [card.questions, "questions", C.cyan],
    [card.subjects, "subjects", C.lav],
  ];
  return (
    <div style={{ position: "absolute", left: EDGE + 4, top: 0, height: H, display: "flex", flexDirection: "column", justifyContent: "center", gap: 16 }}>
      {rows.map(([value, label, color]) => (
        <div key={label} style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ display: "flex", fontFamily: "Space Grotesk", fontWeight: 700, fontSize: 64, lineHeight: 1, letterSpacing: -0.03 * 64, color }}>
            {value.toLocaleString("en-IN")}
          </div>
          <div style={{ display: "flex", marginTop: 8, fontFamily: "Plex Mono", fontWeight: 400, fontSize: 20, lineHeight: 1.2, letterSpacing: 1.6, textTransform: "uppercase", color: C.muted }}>
            {label}
          </div>
        </div>
      ))}
    </div>
  );
}

/** Falling snow, stopped: a scatter from a fixed seed (the same card on every build), never on the words. */
function Snow() {
  const world = HEAD_TOP + 0.5 * F * 1.1 + 0.06 * F; // where the tiles' caps begin
  const go = world + CAPS + 0.95 * F + 0.06 * F; // where "go explore it." begins
  const keepOut: [number, number, number, number][] = [
    [EDGE - 16, 26, 300, 110], // the logo with its hat
    [EDGE - 12, 140, 250, 490], // the numbers
    [COL - 14, TOP - 12, RIGHT.eyebrow + 14, TOP + 38],
    [COL - 14, HEAD_TOP - 10, RIGHT.small + 14, HEAD_TOP + 0.5 * F + 6],
    [COL - 14, world - 14, RIGHT.world + 14, world + CAPS + 0.95 * F + 12],
    [COL - 14, go - 6, RIGHT.go + 14, go + 1.2 * F],
  ];
  let seed = 20261120; // mulberry32: integer maths, so the same scatter on every machine
  const random = () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const flakes: { x: number; y: number; r: number; o: number }[] = [];
  for (let tries = 0; flakes.length < 64 && tries < 4000; tries++) {
    const x = 12 + random() * (W - 24);
    const y = 8 + random() * (H - 16);
    const r = 1.6 + random() * 2.6;
    if (keepOut.some(([x0, y0, x1, y1]) => x > x0 - r && x < x1 + r && y > y0 - r && y < y1 + r)) continue;
    if (flakes.some((f) => Math.hypot(f.x - x, f.y - y) < 46)) continue;
    flakes.push({ x, y, r, o: 0.35 + random() * 0.5 });
  }
  // One layer over the card: next/og takes one element from a component, not a list.
  return (
    <div style={{ position: "absolute", left: 0, top: 0, width: W, height: H, display: "flex" }}>
      {flakes.map((f, i) => (
        <div
          key={i}
          style={{ position: "absolute", left: f.x - f.r, top: f.y - f.r, width: 2 * f.r, height: 2 * f.r, borderRadius: f.r, background: C.snow, opacity: f.o }}
        />
      ))}
    </div>
  );
}

function Card({ card }: { card: OgCard }) {
  const art = ART[card.winter ? "winter" : "normal"];
  return (
    <div style={{ width: W, height: H, display: "flex", position: "relative", background: C.background, color: C.foreground }}>
      <img
        alt=""
        src={dataUri("image/jpeg", read(`og.png/${art.file}`))}
        width={art.size}
        height={art.size}
        style={{ position: "absolute", left: art.cx - art.size / 2, top: art.cy - art.size / 2 }}
      />
      {card.winter && <Snow />}
      <Logo winter={card.winter} />
      <Eyebrow />
      <Headline winter={card.winter} />
      <Stats card={card} />
    </div>
  );
}

export async function GET() {
  const drawn = new ImageResponse(<Card card={ogCard()} />, { ...OG_SIZE, fonts: FONTS });
  // As a palette PNG it is a third of the size and looks the same; WhatsApp shows no picture for a large one
  // (reported above about 300 KB).
  const png = await sharp(Buffer.from(await drawn.arrayBuffer()))
    .png({ palette: true, quality: 90, dither: 1, compressionLevel: 9, effort: 10 })
    .toBuffer();
  return new Response(new Uint8Array(png), { headers: { "Content-Type": "image/png" } });
}
