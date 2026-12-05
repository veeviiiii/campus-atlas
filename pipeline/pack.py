"""Harness steps 7-10 and 12: group, find repeats, score, and write the college pack JSON."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pipeline.atomic import move_into_place, temp_name
from pipeline.corrections import Corrections, apply as apply_corrections, audit_summary, load as load_corrections, unknown_pages
from pipeline.manifest import exam_kind, exam_order, is_undated, load_manifest, page_infos, sessions, work_dir
from pipeline.match import group_subject
from pipeline.providers import CALLS, ROOT, get_provider, light_provider
from pipeline.repeats import find_repeats

MIDS = {"mst1", "mst2", "mst3"}


def export_pages(src: Path, dest: Path, stems: set[str], max_side: int = 1400) -> None:
    """Copy the oriented page photos as small JPEGs so every question can link to its original page.
    Only the manifest's pages (`stems`): a page now skipped, or of a file no longer listed, may still have
    a photo in the work folder from an earlier run, and must not be published again."""
    from PIL import Image

    dest.mkdir(parents=True, exist_ok=True)
    for png in sorted(src.glob("*.png")):
        if png.stem not in stems:
            continue
        im = Image.open(png).convert("RGB")
        im.thumbnail((max_side, max_side))
        im.save(dest / f"{png.stem}.jpg", quality=78, optimize=True)


def confidence(q: dict) -> float:
    """How much the harness could verify about this question (documented in the README)."""
    c = 0.9
    if q.get("contamination_checked"):
        c -= 0.1  # sat at the bottom edge / looked cut off; kept after the visual check
    if q.get("extract_retried"):
        c -= 0.1  # the first extraction failed validation
    return round(c, 2)


def printed_question_key(q: dict) -> tuple:
    """Parts split from one printed question share its marks: count them once per topic."""
    m = re.search(r"\d+", q.get("label") or "")
    return (q["exam"], q["page_ref"], m.group() if m else q["id"], q.get("marks"))


def topic_marks(qs: list[dict]) -> float:
    seen = {printed_question_key(q): q.get("marks") or 0 for q in qs}
    total = sum(seen.values())
    return int(total) if float(total).is_integer() else round(total, 1)


def came_back(exams: set[str], order: dict[str, int]) -> bool:
    """An End Sem asked it after an earlier paper had: that year's mid-sems, or any earlier year.
    A paper with no year printed has no place in time, so it counts only where the order cannot
    matter: two End Sems are two sittings, so whichever came second asked it again."""
    if sum(exam_kind(e) == "end" for e in exams) >= 2:
        return True
    dated = [e for e in exams if not is_undated(e)]
    if not dated:
        return False
    first = min(order[e] for e in dated)
    return any(exam_kind(e) == "end" and order[e] > first for e in dated)


def blind_spot(exams: set[str]) -> bool:
    """Asked in an End Sem but never in a mid-sem, in any year."""
    kinds = {exam_kind(e) for e in exams}
    return "end" in kinds and not kinds & MIDS


def load_subject(m: dict, sid: str) -> tuple[dict, dict, list[dict]]:
    """The subject's extracted file, its manifest entry and its questions (all years)."""
    ex = json.loads((work_dir(m) / "extracted" / f"{sid}.json").read_text(encoding="utf-8"))
    subj = next(s for s in m["subjects"] if s["id"] == sid)
    return ex, subj, [q for p in ex["papers"] for q in p["questions"]]


def group_all(m: dict, sids: list[str], workers: int) -> dict[str, tuple]:
    """Steps 7-8 for every subject at once (`workers` at a time): each is one long model call, often
    minutes of thinking, and one subject's grouping never depends on another's."""

    def group(sid: str) -> tuple:
        _, subj, questions = load_subject(m, sid)
        print(f"  {sid}: grouping {len(questions)} questions", flush=True)
        return group_subject(subj["name"], questions, sessions(m, {q["exam"] for q in questions}))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(zip(sids, pool.map(group, sids)))


def build_subject(m: dict, sid: str, workers: int, corr: Corrections | None = None, grouped: tuple | None = None) -> tuple[dict, list[dict], dict]:
    """One subject of the pack. `grouped` is its group_subject answer when group_all already asked for it."""
    ex, subj, questions = load_subject(m, sid)
    unsure = [{**u, "subject": sid} for u in ex.get("unsure", [])]
    order = exam_order(m)
    print(f"  {sid}: {len(questions)} questions", flush=True)

    by_id = {q["id"]: q for q in questions}

    # steps 7-8: units and topics (bottom-up; no syllabus available for this batch), all years together
    grouping, missing, gerr = grouped or group_subject(subj["name"], questions, sessions(m, {q["exam"] for q in questions}))
    for qid in missing:
        q = by_id[qid]
        unsure.append({"subject": sid, "page_ref": q["page_ref"], "step": "group", "error": gerr or "not placed in any topic", "raw": q["text"]})

    # step 9: repeats (embeddings + LLM judge; the topic grouping is a second candidate signal)
    same_topic = {(a, b) for u in (grouping.units if grouping else []) for t in u.topics for a in t.question_ids for b in t.question_ids if a != b}
    links, judged, rep_unsure = find_repeats(subj["name"], questions, order, workers, same_topic)
    unsure += [{**u, "subject": sid} for u in rep_unsure]
    for q in questions:
        q["repeat_of"] = []
    for link in links:
        by_id[link["from"]]["repeat_of"].append({"id": link["to"], "type": link["type"], "similarity": link["similarity"]})

    # Human corrections (corrections.yaml). Applied here, after grouping and repeats were worked out on
    # the text as the model read it, so a fix never reshuffles the topics; marks fixes reach topic_marks.
    pages = {ref for p in ex["papers"] for ref in p["page_refs"]}
    audited = set(corr.audited_pages) if corr else set()
    audited_questions = sum(1 for q in questions if q["page_ref"] in audited)
    dropped_ids, applied, problems = apply_corrections(questions, [c for c in (corr.corrections if corr else []) if c.page in pages])
    unsure += [{**x, "subject": sid} for x in problems]
    for q in questions:
        q["repeat_of"] = [r for r in q["repeat_of"] if r["id"] not in dropped_ids]

    def out_q(q: dict) -> dict:
        keep = ("id", "exam", "text", "marks", "has_table", "table_markdown", "sub_parts", "is_or_choice", "page_ref", "repeat_of")
        return {**{k: q.get(k) for k in keep}, "confidence": confidence(q), **({"corrected": True} if q.get("corrected") else {})}

    units = []
    for k, u in enumerate(grouping.units if grouping else [], start=1):
        topics = []
        for j, t in enumerate(u.topics, start=1):
            qs = sorted((by_id[i] for i in t.question_ids if i not in dropped_ids), key=lambda q: (order[q["exam"]], q["id"]))
            if not qs:  # every question of the topic was dropped by a correction; the other ids keep their numbers
                continue
            exams = {q["exam"] for q in qs}
            topics.append({
                "id": f"{sid}-u{k}-t{j}",
                "name": t.name,
                "exams_count": len(exams),
                "is_repeat": came_back(exams, order),
                "total_marks": topic_marks(qs),
                "questions": [out_q(q) for q in qs],
                "quiz": [],
            })
        if not topics:
            continue
        topics.sort(key=lambda t: (not t["is_repeat"], -t["exams_count"], -t["total_marks"]))
        exams_in_unit = {q["exam"] for t in topics for q in t["questions"]}
        units.append({
            "id": f"{sid}-u{k}",
            "name": u.name,
            "from_syllabus": False,
            "blind_spot": blind_spot(exams_in_unit),
            "topics": topics,
            "fog_topics": [],
        })

    subject = {
        "id": sid,
        "name": subj["name"],
        "aliases": subj.get("aliases", []),
        "codes_seen": ex.get("codes_seen", []),
        "units": units,
        "off_syllabus": [],  # needs a syllabus to decide what is "off" it
    }
    harness = {
        "dropped_bleed_through": [{**d, "subject": sid} for d in ex.get("dropped", [])],
        "disagreements": [{**d, "subject": sid} for d in ex.get("disagreements", [])],
        "repeat_judgements": judged,
        "papers_with_questions": sum(1 for p in ex["papers"] if p["questions"]),
        "corrections": [{**a, "subject": sid} for a in applied],
        "audited_questions": audited_questions,
        "pages": pages,
    }
    return subject, unsure, harness


def build_pack(manifest_path: Path, workers: int = 4) -> Path:
    m = load_manifest(manifest_path)
    subjects, unsure, dropped, disagreements, judged, papers = [], [], [], [], [], 0
    corr = load_corrections(m["_dir"])  # human fixes to what the model read; None when there is no file
    applied, audited_questions, pages = [], 0, set()
    if corr:
        unsure += [{"subject": "", "page_ref": "", "step": "corrections", "error": x, "raw": ""} for x in unknown_pages(corr, m)]
    sids = []
    for s in m["subjects"]:
        if not (work_dir(m) / "extracted" / f"{s['id']}.json").exists():
            print(f"  {s['id']}: no extracted file, skipped", flush=True)
            continue
        sids.append(s["id"])
    groups = group_all(m, sids, workers)
    for sid in sids:
        subject, u, h = build_subject(m, sid, workers, corr, groups[sid])
        subjects.append(subject)
        unsure += u
        dropped += h["dropped_bleed_through"]
        disagreements += h["disagreements"]
        judged += h["repeat_judgements"]
        papers += h["papers_with_questions"]
        applied += h["corrections"]
        audited_questions += h["audited_questions"]
        pages |= h["pages"]

    all_q = [q for s in subjects for u in s["units"] for t in u["topics"] for q in t["questions"]]
    # End Sem questions that came back from an earlier paper in the pack (repeat links always point back in time)
    placed = {q["id"] for q in all_q}
    back = [(q, r) for q in all_q for r in q["repeat_of"] if exam_kind(q["exam"]) == "end" and r["id"] in placed]
    p = get_provider()
    pack = {
        "schema_version": "1.4",
        "college": m["college"],
        "course": m["course"],
        "sources": {
            "exams": m["exams"],
            "syllabus": None,
            "units_from": "questions (no syllabus was available; units and topics are derived bottom-up)",
        },
        "subjects": subjects,
        "unsure": unsure,
        "stats": {
            "papers": papers,
            "questions": len(all_q),
            # questions that came back in an End Sem (word for word or nearly) from an earlier paper
            "repeats": len({q["id"] for q, r in back if r["type"] in ("exact", "near")}),  # once each, however many earlier papers had it
            "same_topic_links": sum(1 for q, r in back if r["type"] == "same-topic"),
            "dropped_bleed_through": len(dropped),
        },
        "harness": {
            "model": p.model,
            "fallback_model": p.fallback or None,
            # the quick checks (page orientation, header, bleed-through) ask this model first, MODEL_ID behind it
            "light_model": None if light_provider() is p else light_provider().model,
            "embedding_model": "all-MiniLM-L6-v2",
            "dropped_bleed_through": dropped,
            "manifest_disagreements": disagreements,
            "repeat_judgements": judged,
        },
    }
    if corr:
        pack["harness"]["corrections"] = applied  # every human fix applied, with its reason
        audit = audit_summary(corr, audited_questions, pages, applied)
        if audit:
            pack["harness"]["reading_audit"] = audit
    out = ROOT / "packs" / m["college"]["id"] / f"{m['course']['id']}-sem{m['course']['semester']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():  # keep quizzes already written (step 11) for topics that still exist
        old = json.loads(out.read_text(encoding="utf-8"))
        quizzes = {(s["id"], t["name"]): t["quiz"] for s in old["subjects"] for u in s["units"] for t in u["topics"] if t.get("quiz")}
        for s in subjects:
            for u in s["units"]:
                for t in u["topics"]:
                    t["quiz"] = quizzes.get((s["id"], t["name"]), [])
        # ...and the quiz failures, for topics that still have no quiz
        no_quiz = {(s["id"], t["name"]) for s in subjects for u in s["units"] for t in u["topics"] if not t["quiz"]}
        pack["unsure"] += [x for x in old.get("unsure", []) if x.get("step") == "quiz" and (x["subject"], x["raw"]) in no_quiz]
        if old.get("harness", {}).get("eval"):  # last eval result, until eval runs again
            pack["harness"]["eval"] = old["harness"]["eval"]
    part = temp_name(out)  # whole or not at all: the next run reads this pack back (quizzes, eval)
    part.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    move_into_place(part, out)
    export_pages(work_dir(m) / "oriented", out.parent / "pages", {p.stem for p in page_infos(m)})
    print(f"pack: {out}  | {pack['stats']} | calls {CALLS.summary()}", flush=True)
    return out


def pack_path(manifest_path: Path) -> Path:
    m = load_manifest(manifest_path)
    return ROOT / "packs" / m["college"]["id"] / f"{m['course']['id']}-sem{m['course']['semester']}.json"
