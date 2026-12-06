import { fmtMarks, marksSummary, type MarksTable } from "@/lib/marks";
import { examWhen, withSection } from "@/lib/papers";

interface Props {
  table: MarksTable;
  examName: Record<string, string>; // exam id -> "MST-2" ("MST-2 2024-25" when the pack has several years)
}

/** A subject's marks by unit and paper (an exam, or one section's paper of it). Each cell is shaded by its
 *  share of that paper's marks. */
export default function UnitMarks({ table, examName }: Props) {
  const { papers, rows, totals, unknown } = table;
  const grand = totals.reduce((a, b) => a + b, 0);
  const key = (i: number) => (papers[i].section ? `${papers[i].exam.id}:${papers[i].section}` : papers[i].exam.id);
  const name = (i: number) => withSection(examName[papers[i].exam.id], papers[i].section);
  return (
    <>
      {marksSummary(table).map((s) => (
        <p key={s} className="marks-insight">
          {s}
        </p>
      ))}
      <div className="marks-wrap">
        <table className="marks">
          <thead>
            <tr>
              <th scope="col">Unit</th>
              {papers.map((p, i) => (
                <th key={key(i)} scope="col">
                  {examName[p.exam.id]}
                  {/* on its own line, so a narrow column still tells the section papers apart (the date hides on a phone) */}
                  {p.section && (
                    <>
                      <br />
                      Section {p.section}
                    </>
                  )}
                  <span>{examWhen(p.exam)}</span>
                </th>
              ))}
              <th scope="col">Total</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ unit, marks, total }) => (
              <tr key={unit.id}>
                <th scope="row">
                  {unit.name}
                  {unit.blind_spot && <span className="badge blind">Not in mid-sems</span>}
                </th>
                {marks.map((m, i) => {
                  const share = totals[i] ? m / totals[i] : 0;
                  return (
                    <td
                      key={key(i)}
                      className={m ? "" : "none"}
                      style={m ? { background: `color-mix(in srgb, var(--cyan) ${Math.round(6 + 50 * share)}%, transparent)` } : undefined}
                      title={m ? `${fmtMarks(m)} of ${fmtMarks(totals[i])} marks in ${name(i)} (${Math.round(share * 100)}%)` : "Not asked"}
                    >
                      {m ? fmtMarks(m) : "–"}
                    </td>
                  );
                })}
                <td className="total">{fmtMarks(total)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">All units</th>
              {totals.map((m, i) => (
                <td key={key(i)}>{fmtMarks(m)}</td>
              ))}
              <td className="total">{fmtMarks(grand)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="note">
        Marks of every question printed on the paper, added up by unit. Either-or choices both count, so an exam&apos;s column can add
        up to more than its maximum marks.{unknown > 0 && ` ${unknown} question${unknown === 1 ? " was" : "s were"} printed without marks and ${unknown === 1 ? "is" : "are"} not counted.`}{" "}
        {rows.some((r) => !r.unit.from_syllabus) && "Units are grouped from the questions themselves, so they may not match the units in your syllabus."}
      </p>
    </>
  );
}
