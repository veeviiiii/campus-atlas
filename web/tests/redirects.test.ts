import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

// web/vercel.json sends addresses that moved (a subject the syllabus moved to another semester) to where
// the subject is now. Check them against the packs the site is built from.
const PACKS = path.join(process.cwd(), "..", "packs");
const config = JSON.parse(fs.readFileSync(path.join(process.cwd(), "vercel.json"), "utf-8")) as {
  redirects: { source: string; destination: string; permanent: boolean }[];
};

function subjectPage(address: string): boolean {
  const m = /^\/c\/([^/]+)\/([^/]+)\/([^/]+)\/?$/.exec(address);
  if (!m) return false;
  const file = path.join(PACKS, m[1], `${m[2]}.json`);
  if (!fs.existsSync(file)) return false;
  const pack = JSON.parse(fs.readFileSync(file, "utf-8")) as { subjects: { id: string }[] };
  return pack.subjects.some((s) => s.id === m[3]);
}

test("a redirect leaves an address the site no longer has, for a subject page it has", () => {
  assert.ok(config.redirects.length > 0);
  for (const r of config.redirects) {
    assert.equal(subjectPage(r.source), false, `${r.source} is still a page: the redirect would hide it`);
    assert.equal(subjectPage(r.destination), true, `${r.destination} is not a subject page`);
    assert.ok(r.destination.endsWith("/"), "the site's addresses end in a slash (trailingSlash)");
    assert.equal(r.permanent, true);
  }
});
