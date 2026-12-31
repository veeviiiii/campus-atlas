"""What the pipeline should run next. No model calls, nothing is changed.

    python -m pipeline.todo          # every semester in data/raw and what it needs, then the one to run
    python -m pipeline.todo --json   # the same, for the daily task

A semester is one of:
  new      its manifest is ready and there is no pack yet
  changed  its manifest, corrections or a PDF is newer than its pack
  waiting  some pages wait for ARBITER_MODEL_ID, whose free quota or service was out when they were read
  fix      a person has to act first: problems in the manifest, a PDF it does not list, or questions that
           another run would leave unsettled in the same way
  done     nothing to do (always so for a manifest that pins its models: checked by hand)

Next is a new or changed one, then the one waiting whose pack is oldest, so they take turns.
"""

import argparse
import contextlib
import io
import json
from pathlib import Path

import yaml

from pipeline import intake

ORDER = ("new", "changed", "waiting")  # what a run can do something about
# The arbiter was out, not wrong: another day's run can settle the page.
COME_BACK = ("used up", "model call failed")


def problems(manifest: Path) -> list[str]:
    """What `intake check` says about a manifest."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ok = intake.check(manifest)
    return [] if ok else [x[4:] for x in out.getvalue().splitlines() if x.startswith("  - ")] or ["intake check failed"]


def state(manifest: Path, root: Path) -> dict:
    m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    course, sem, college = m["course"]["id"], m["course"]["semester"], m["college"]["id"]
    s = {"manifest": manifest.relative_to(root).as_posix(), "name": f"{m['course'].get('name', course)}, Semester {sem}",
         "state": "done", "why": "nothing to do", "pages_waiting": 0, "problems": []}
    pack = root / "packs" / college / f"{course}-sem{sem}.json"
    if m.get("models") and pack.exists():
        return s | {"why": "checked by hand"}

    listed = {f["file"] for f in m.get("files") or []}
    unlisted = sorted(p.name for p in manifest.parent.glob("*.pdf") if p.name not in listed)
    found = problems(manifest) + [f"{x}: in the folder but not in the manifest" for x in unlisted]
    if found:
        return s | {"state": "fix", "why": f"{len(found)} problem(s) in the manifest", "problems": found}
    if not pack.exists():
        return s | {"state": "new", "why": "never run"}

    built = pack.stat().st_mtime
    inputs = [manifest, manifest.parent / "corrections.yaml", *(manifest.parent / x for x in listed)]
    newer = [p.name for p in inputs if p.exists() and p.stat().st_mtime > built]
    if newer:
        return s | {"state": "changed", "why": f"changed since the last run: {', '.join(newer)}"}

    open_pages: dict[str, bool] = {}  # page -> can another run settle it?
    for u in json.loads(pack.read_text(encoding="utf-8")).get("unsure") or []:
        if u.get("step") == "second-read":
            again = any(x in str(u.get("error")) for x in COME_BACK)
            open_pages[u["page_ref"]] = open_pages.get(u["page_ref"], False) or again
    waiting = sum(open_pages.values())
    if waiting:
        return s | {"state": "waiting", "pages_waiting": waiting, "why": f"{waiting} page(s) wait for the last model"}
    if open_pages:
        return s | {"state": "fix", "why": "questions no run can settle: compare them with the photos",
                    "problems": [f"{p}: the models read it differently" for p in sorted(open_pages)]}
    return s


def todo(root: Path = intake.ROOT) -> dict:
    """Every semester's state, and the one to run next (None when no run would change anything)."""
    all_, age = [], {}
    for manifest in sorted((root / "data" / "raw").glob("*/*/sem*/manifest.yaml")):
        try:
            s = state(manifest, root)
        except Exception as e:  # a manifest that cannot be read must not hide the others
            s = {"manifest": manifest.relative_to(root).as_posix(), "name": manifest.parent.as_posix(), "state": "fix",
                 "why": "the manifest cannot be read", "pages_waiting": 0, "problems": [f"{type(e).__name__}: {e}"]}
        all_.append(s)
        if s["state"] == "waiting":
            college, course, sem = manifest.relative_to(root / "data" / "raw").parts[:3]
            age[s["manifest"]] = (root / "packs" / college / f"{course}-{sem}.json").stat().st_mtime
    can = sorted((s for s in all_ if s["state"] in ORDER), key=lambda s: (ORDER.index(s["state"]), age.get(s["manifest"], 0), s["manifest"]))
    return {"next": can[0] if can else None, "then": can[1:], "fix": [s for s in all_ if s["state"] == "fix"], "all": all_}


def main() -> None:
    ap = argparse.ArgumentParser(description="What the pipeline should run next (no model calls).")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    t = todo()
    if args.json:
        print(json.dumps(t, indent=1))  # ASCII, for any console
        return
    for s in t["all"]:
        print(f"{s['state']:8} {s['name']} [{s['manifest']}]: {s['why']}".encode("ascii", "replace").decode())
    print(f"\nNext: {t['next']['manifest']}" if t["next"] else "\nNothing to run: add papers with the intake desk, or fix what is listed above.")


if __name__ == "__main__":
    main()
