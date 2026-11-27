import { useState } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Loading, Money, Section } from "../components/ui";
import { fmtDate, fyLabel } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { AgeingBasis, AssetCategory3, BasisName, Movement, PpeCategoryNote, ScheduleIII } from "../types";
import ComparativeForm from "./ComparativeForm";
import { Ageing, CompletionSchedule } from "./CwipScreen";

const BASIS_LABEL: Record<BasisName, string> = { ind_as: "Ind AS 16", schedule_ii: "Schedule II" };
const CATEGORY_TITLE: Record<AssetCategory3, string> = { ppe: "Property, plant and equipment", rou: "Right-of-use assets", intangible: "Intangible assets" };

interface Column { key: keyof Movement; label: string }
const gross: Column[] = [
  { key: "gross_opening", label: "Opening" }, { key: "additions", label: "Additions" }, { key: "gross_revaluation", label: "Revaluation (+/-)" },
  { key: "gross_disposals", label: "Disposals (-)" }, { key: "gross_closing", label: "Closing" },
];
const accumulated = (intangible: boolean): Column[] => [
  { key: "accumulated_opening", label: "Opening" }, { key: "charge", label: intangible ? "Amortisation for the year" : "Depreciation for the year" },
  { key: "impairment", label: "Impairment" }, { key: "accumulated_disposals", label: "On disposals (-)" },
  { key: "accumulated_revaluation", label: "Removed on revaluation (-)" }, { key: "accumulated_closing", label: "Closing" },
];

/** One block of the note (gross, or accumulated) for one year: a row for each class and a total. */
function Block({ label, note, year, columns, incomplete }: { label: string; note: PpeCategoryNote; year: "current" | "previous"; columns: Column[]; incomplete: Set<string> }) {
  const total = year === "current" ? note.total_current : note.total_previous;
  const totalIncomplete = note.classes.some((k) => incomplete.has(k.class_code));
  const cells = (m: Movement, partial: boolean) => columns.map((c, i) => (
    <td key={c.key} className={`r ${i === columns.length - 1 ? "strong" : ""}`}>
      {partial && m.assets === 0 ? <Badge tone="bad">Incomplete</Badge> : <Money value={String(m[c.key])} brackets />}
    </td>
  ));
  return (
    <div className="table-wrap">
      <table aria-label={label}>
        <thead><tr><th>Class</th>{columns.map((c) => <th key={c.key} className="r">{c.label}</th>)}</tr></thead>
        <tbody>
          {note.classes.map((k) => <tr key={k.asset_class_id}><td>{k.class_name}{incomplete.has(k.class_code) && <> <Badge tone="bad">Incomplete</Badge></>}</td>{cells(k[year], incomplete.has(k.class_code))}</tr>)}
          <tr className="total"><td>Total{totalIncomplete && <> <Badge tone="bad">Incomplete</Badge></>}</td>{cells(total, totalIncomplete)}</tr>
        </tbody>
      </table>
    </div>
  );
}

type Incomplete = Record<"current" | "previous", Set<string>>;

/** A net block figure. With nothing counted but something left out, there is no figure to show. */
function Net({ movement, partial }: { movement: Movement; partial: boolean }) {
  if (!partial) return <Money value={movement.net_closing} />;
  return <>{movement.assets > 0 && <><Money value={movement.net_closing} /> </>}<Badge tone="bad">Incomplete</Badge></>;
}

function CategoryNote({ note, current, previous, incomplete }: { note: PpeCategoryNote; current: string; previous: string; incomplete: Incomplete }) {
  const title = CATEGORY_TITLE[note.category];
  const accumulatedWord = note.category === "intangible" ? "amortisation" : "depreciation";
  return (
    <Section title={title}>
      <div className="stack">
        {([["current", current], ["previous", previous]] as const).map(([year, label]) => (
          <div key={year} className="stack">
            <strong>{label}{year === "previous" ? " (comparative)" : ""}</strong>
            <span className="muted">Gross block</span>
            <Block label={`${title} gross block ${label}`} note={note} year={year} columns={gross} incomplete={incomplete[year]} />
            <span className="muted">Accumulated {accumulatedWord} and impairment</span>
            <Block label={`${title} accumulated ${label}`} note={note} year={year} columns={accumulated(note.category === "intangible")} incomplete={incomplete[year]} />
          </div>
        ))}
        {note.classes.filter((k) => k.previous_source).map((k) => (
          <p key={k.asset_class_id} className="small"><Badge tone="warn">Typed in</Badge> {k.class_name}, {previous}: not worked out by the app. Taken from: {k.previous_source}</p>
        ))}
        <strong>Net block</strong>
        <div className="table-wrap">
          <table aria-label={`${title} net block`}>
            <thead><tr><th>Class</th><th className="r">End of {current}</th><th className="r">End of {previous}</th></tr></thead>
            <tbody>
              {note.classes.map((k) => <tr key={k.asset_class_id}><td>{k.class_name}</td><td className="r"><Net movement={k.current} partial={incomplete.current.has(k.class_code)} /></td><td className="r"><Net movement={k.previous} partial={incomplete.previous.has(k.class_code)} /></td></tr>)}
              <tr className="total"><td>Total</td>{(["current", "previous"] as const).map((year) => (
                <td key={year} className="r strong"><Net movement={year === "current" ? note.total_current : note.total_previous} partial={note.classes.some((k) => incomplete[year].has(k.class_code))} /></td>
              ))}</tr>
            </tbody>
          </table>
        </div>
      </div>
    </Section>
  );
}

function LeftOut({ data }: { data: ScheduleIII }) {
  const items = data.ppe_note.left_out;
  if (items.length === 0) return null;
  return (
    <Section title={`Assets left out of the totals (${items.length})`}>
      <Banner tone="bad" title="The totals below are incomplete">These assets were held, but their figures could not be included. Fix each one before using the note.</Banner>
      <div className="table-wrap">
        <table aria-label="Assets left out">
          <thead><tr><th>Year</th><th>Asset</th><th>Class</th><th className="r">Recorded cost</th><th>Why it is left out</th></tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={`${i.year}-${i.asset_id}`}>
                <td>{i.year === "current" ? data.fy_label : data.previous_fy_label}</td>
                <td><strong>{i.asset_code}</strong><div className="small muted">{i.description}</div></td><td>{i.class_code}</td>
                <td className="r"><Money value={i.recorded_cost} /></td><td>{i.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

function TitleDeeds({ deeds }: { deeds: ScheduleIII["title_deeds"] }) {
  return (
    <Section title="Title deeds of immovable property not held in the company's name">
      {deeds.rows.length === 0 ? (
        <p className="muted">{deeds.immovable_classes === 0 ? "No asset class is marked as land or buildings, so nothing can be concluded."
          : deeds.unanswered.length > 0 ? "No row yet, but some properties are unanswered." : "No property is recorded as held outside the company's name."}</p>
      ) : (
        <div className="table-wrap">
          <table aria-label="Schedule III title deed table">
            <thead><tr><th>Relevant balance sheet line item</th><th>Description of property</th><th className="r">Gross carrying value</th><th>Title deeds held in the name of</th><th>Promoter, director, relative or employee</th><th>Held since</th><th>Reason for not being held in the company's name</th></tr></thead>
            <tbody>{deeds.rows.map((r) => (
              <tr key={r.asset_code}>
                <td>{r.bs_line_item}</td><td>{r.description}<div className="small muted">{r.asset_code}</div></td><td className="r"><Money value={r.gross_carrying_value} /></td>
                <td>{r.held_in_name_of}</td><td>{r.related_party}</td><td>{fmtDate(r.held_since)}</td><td>{r.reason}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {deeds.unanswered.length > 0 && <p><Badge tone="bad">Unanswered</Badge> {deeds.unanswered.join(", ")}</p>}
      {deeds.disputes.length > 0 && <div><strong>Titles in dispute</strong><ul aria-label="Titles in dispute">{deeds.disputes.map((d) => <li key={d}>{d}</li>)}</ul></div>}
      <p className="hint">Entered once on the asset; CARO 3(i)(c) uses the same answers. Answers are shown as recorded today, as at {fmtDate(deeds.as_at)}.</p>
    </Section>
  );
}

/** Screen 6: the Schedule III fixed-asset note. */
export default function ScheduleIIINote() {
  const { entityId, fy } = useSession();
  const [chosen, setChosen] = useState<BasisName | null>(null);
  const [ageing, setAgeing] = useState<AgeingBasis>("spend_date");
  const report = useAsync(() => (entityId ? api.scheduleIII(entityId, fy, chosen) : Promise.resolve(null)), [entityId, fy, chosen]);
  const data = report.data && report.data.entity_id === entityId && report.data.fy_start_year === fy && (!chosen || report.data.basis === chosen) ? report.data : null;

  if (entityId === null) return <p className="muted">Choose a company first.</p>;
  if (report.error) return <ErrorBanner error={report.error} />;
  if (!data) return <Loading what="Preparing the Schedule III note" />;
  const missingIn = (year: "current" | "previous") => new Set(data.ppe_note.left_out.filter((i) => i.year === year).map((i) => i.class_code));
  const incomplete: Incomplete = { current: missingIn("current"), previous: missingIn("previous") };
  const hasCwip = data.cwip.projects.length > 0 || data.cwip_previous.projects.length > 0;
  return (
    <div className="stack">
      <Section title={`Schedule III fixed-asset note, ${fyLabel(fy)}`}>
        <p className="print-only">Basis: {BASIS_LABEL[data.basis]}.</p>
        <p>A draft prepared from the register, with {data.previous_fy_label} as the comparative. <strong>It is not signed off</strong>; amounts are in rupees.</p>
        <div className="row wrap">
          <span className="muted">{data.year_has_ended ? `Year ended ${fmtDate(data.year_end)}.` : `The year is still running: figures as at ${fmtDate(data.as_at)}. Depreciation is shown for the whole year unless an asset was disposed of.`}</span>
          <div className="seg" role="group" aria-label="Books basis">
            {(Object.keys(BASIS_LABEL) as BasisName[]).map((b) => (
              <button key={b} type="button" className={data.basis === b ? "on" : ""} aria-pressed={data.basis === b} onClick={() => setChosen(b)}>{BASIS_LABEL[b]}</button>
            ))}
          </div>
          <button type="button" onClick={report.reload}>Refresh</button>
        </div>
      </Section>
      <Section title={`Before using this note (${data.open_points.length})`} actions={<Badge tone={data.open_points.length ? "warn" : "ok"}>{data.open_points.length ? "Open points" : "No open points found"}</Badge>}>
        {data.open_points.length === 0 ? <p className="muted">The app's checks found nothing open. A person still has to review the note.</p>
          : <ul aria-label="Open points">{data.open_points.map((p) => <li key={p}>{p}</li>)}</ul>}
      </Section>
      <LeftOut data={data} />
      {data.ppe_note.categories.length === 0 && <p className="muted">No asset has figures to show for these two years.</p>}
      {data.ppe_note.categories.map((c) => <CategoryNote key={c.category} note={c} current={data.fy_label} previous={data.previous_fy_label} incomplete={incomplete} />)}

      {!hasCwip ? (
        <Section title="Capital work in progress and intangibles under development"><p className="muted">No project is recorded for either year.</p></Section>
      ) : (
        <>
          <Ageing report={data.cwip} basis={ageing} setBasis={setAgeing} title={`CWIP ageing, as at ${fmtDate(data.cwip.as_at)}`} />
          <Ageing report={data.cwip_previous} basis={ageing} title={`CWIP ageing, comparative as at ${fmtDate(data.cwip_previous.as_at)}`} />
          <CompletionSchedule report={data.cwip} title={`Completion schedule as at ${fmtDate(data.cwip.as_at)}`} />
          {data.cwip_previous.completion_schedule.length > 0 && <CompletionSchedule report={data.cwip_previous} title={`Completion schedule, comparative as at ${fmtDate(data.cwip_previous.as_at)}`} />}
        </>
      )}
      <TitleDeeds deeds={data.title_deeds} />
      <ComparativeForm data={data} entityId={entityId} basis={data.basis} onSaved={report.reload} />
    </div>
  );
}
