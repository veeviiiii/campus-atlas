// College pack schema (CLAUDE.md section 7). The website reads only these files.

export interface RepeatLink {
  id: string;
  type: "exact" | "near" | "same-topic" | string;
}

export interface Question {
  id: string;
  exam: string;
  text: string;
  marks: number | null;
  has_table: boolean;
  table_markdown?: string | null;
  sub_parts?: string[] | null;
  is_or_choice?: boolean | null;
  page_ref: string;
  repeat_of: RepeatLink[];
  confidence?: number;
  corrected?: boolean; // a human correction changed it (corrections.yaml next to the manifest)
  // The class section its paper was set for, "A", "B", ... (schema 1.5+): only on a sitting that had one
  // paper per section. Both papers share the exam id; ids are <subject>-<exam>-q<N> for Section A and
  // <subject>-<exam>-b-q<N> for Section B. Never the "Section A" part headings inside one paper.
  class_section?: string;
}

export interface Quiz {
  q: string;
  options: string[];
  answer: number;
  why: string;
}

export interface Topic {
  id: string;
  name: string;
  exams_count: number;
  is_repeat: boolean;
  total_marks: number;
  questions: Question[];
  quiz: Quiz[];
}

export interface Unit {
  id: string;
  name: string;
  from_syllabus: boolean;
  blind_spot: boolean;
  topics: Topic[];
  fog_topics: string[];
}

export interface Subject {
  id: string;
  name: string;
  aliases: string[];
  codes_seen: string[];
  units: Unit[];
  off_syllabus: Question[];
}

export interface College {
  id: string;
  name: string;
  city: string;
  lat: number;
  lng: number;
}

export interface Pack {
  schema_version: string;
  mock?: boolean;
  mock_note?: string;
  college: College;
  course: { id: string; name: string; semester: number };
  sources: {
    // session: "2025-26" (schema 1.1+). A paper with no year printed: id "end-undated" ("end-undated-2"
    // for a second one of the same subject), date and session null (schema 1.2+). A paper that prints no
    // date but whose session is known: date null, session set, id "mst1-2023-24" (schema 1.4+); it goes
    // with its year, so test session (sessionOf), never date, for "no year printed". A paper set in another
    // semester of the course (the syllabus moved its subject here): set_in_semester, and an id such as
    // "mst2-2025-26-sem5" (schema 1.3+). An exam is one sitting, also when it had a paper per class
    // section (questions[].class_section, schema 1.5+).
    exams: { id: string; name: string; date: string | null; session?: string | null; set_in_semester?: number | null }[];
    syllabus: { batch: string; note: string } | null;
    units_from?: string;
  };
  subjects: Subject[];
  unsure: unknown[];
  stats: { papers: number; questions: number; repeats: number; same_topic_links?: number; dropped_bleed_through: number };
  harness?: {
    model?: string;
    fallback_model?: string | null;
    /** Asked first for the quick checks (page orientation, header, bleed-through); null: `model` did them. */
    light_model?: string | null;
    /** Asked when both Gemini models refused (BACKUP_MODEL_ID, on another service); absent when none was set. */
    backup_model?: string;
    /** Each page read by two models; where they differed, a third voted and an arbiter read what was still open. Absent when pages were read once. */
    second_reading?: {
      readers: string[];
      tiebreaker?: string[];
      arbiter: string[];
      pages: number;
      agreed: number;
      voted?: number;
      settled: number;
      unsettled: number;
      read_once: number;
      questions_voted?: number;
      marks_from_one_reader: number;
    };
    embedding_model?: string;
    eval?: { found: number; expected: number; misses: number[]; source: string };
    /** A second reader's check of every question against its page photo. `proposed`: fixes still waiting for a person. */
    reading_audit?: { reader: string; pages: number; questions_checked: number; corrected: number; dropped: number; missed: number; proposed: number };
  };
}

/** A pack plus a stable key, as handed to the client. */
export interface PackEntry {
  key: string; // e.g. "davv-sdsf/mtech-aids-dual-sem1"
  pack: Pack;
}

// Course catalogue (catalog/<university>.json): every programme, with or without papers yet.

export interface Field {
  id: string;
  name: string; // "Engineering & Technology"
  short: string; // "Engineering", for chips
}

export interface CatalogCourse {
  id: string; // matches pack.course.id
  name: string;
  school: string;
  school_short?: string;
  college: string; // matches pack.college.id
  field: string;
  years: number;
  honours_year?: boolean; // the last year is the optional Honours/Research year (NEP 2020)
}

export interface Catalog {
  university: string;
  source: string;
  notes: string[];
  fields: Field[];
  courses: CatalogCourse[];
}

/** One semester of a course; `key` is set when a pack (papers) exists for it. */
export interface SemesterSlot {
  semester: number;
  key?: string;
  papers?: number;
  mock?: boolean;
}

/** A course as the home page and the course page show it: catalogue facts plus which semesters have papers. */
export interface CourseCard {
  id: string;
  name: string;
  school: string;
  schoolShort?: string;
  field: string;
  years: number | null; // null: not in the catalogue (a pack for a course the brochure doesn't list)
  honoursYear: boolean;
  semesters: SemesterSlot[]; // every semester of the course, or just the ones with papers when years is null
  subjects: string[]; // subject names from its packs, for search
}
