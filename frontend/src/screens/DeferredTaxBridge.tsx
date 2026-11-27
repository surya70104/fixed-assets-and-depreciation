import { Fragment, useState } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Loading, Money, Section } from "../components/ui";
import { fmtDate, fyLabel } from "../format";
import { sumAmounts } from "../money";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { BasisName, DeferredTaxBridge as Bridge, DeferredTaxLine, DeferredTaxPosition } from "../types";
import DeferredTaxRateForm from "./DeferredTaxRateForm";

const BASIS_LABEL: Record<BasisName, string> = { ind_as: "Ind AS 16", schedule_ii: "Schedule II" };

/** A figure that is not fully known is never shown as a number or a zero. */
function Figure({ value, missing = "Incomplete" }: { value: string | null; missing?: string }) {
  return value === null ? <Badge tone="bad">{missing}</Badge> : <Money value={value} brackets />;
}

/** Positive deferred tax (books above tax) points to a liability; negative to an asset. */
function pointsTo(value: string | null): string {
  if (value === null) return "";
  if (Number(value) === 0) return "Nil";
  return value.startsWith("-") ? "Deferred tax asset" : "Deferred tax liability";
}
const unsigned = (value: string | null) => (value === null ? null : value.replace(/^-/, ""));

function Summary({ data }: { data: Bridge }) {
  const columns: [string, DeferredTaxPosition][] = [[`Start of year (1 Apr ${data.fy_start_year})`, data.opening], [`End of year (${fmtDate(data.year_end)})`, data.closing]];
  const missingTax = (p: DeferredTaxPosition) => (p.difference === null ? "Incomplete" : "No rate");
  return (
    <Section title="Summary: assets that are in tax blocks">
      <div className="table-wrap">
        <table aria-label="Deferred tax summary">
          <thead><tr><th></th>{columns.map(([label]) => <th key={label} className="r">{label}</th>)}</tr></thead>
          <tbody>
            <tr><td>Books net block</td>{columns.map(([k, p]) => <td key={k} className="r"><Figure value={p.book} /></td>)}</tr>
            <tr><td>Income-tax written down value</td>{columns.map(([k, p]) => <td key={k} className="r"><Figure value={p.tax} /></td>)}</tr>
            <tr><td>Difference (books less tax)</td>{columns.map(([k, p]) => <td key={k} className="r"><Figure value={p.difference} /></td>)}</tr>
            <tr><td>Rate</td>{columns.map(([k, p]) => <td key={k} className="r">{p.rate_pct === null ? <Badge tone="bad">No rate</Badge> : `${Number(p.rate_pct)}%`}</td>)}</tr>
            <tr><td>Liabilities before netting</td>{columns.map(([k, p]) => <td key={k} className="r"><Figure value={p.liabilities} missing={missingTax(p)} /></td>)}</tr>
            <tr><td>Assets before netting</td>{columns.map(([k, p]) => <td key={k} className="r"><Figure value={p.assets} missing={missingTax(p)} /></td>)}</tr>
            <tr className="total"><td>Net deferred tax</td>{columns.map(([k, p]) => (
              <td key={k} className="r strong"><Figure value={unsigned(p.deferred_tax)} missing={missingTax(p)} /><div className="small">{pointsTo(p.deferred_tax)}</div></td>
            ))}</tr>
          </tbody>
        </table>
      </div>
      <p className="hint">The start-of-year position uses this year's opening figures, so it is also last year's closing position. Netting the two sides is itself a judgement.</p>
    </Section>
  );
}

function MovementCard({ data }: { data: Bridge }) {
  const m = data.movement;
  return (
    <Section title="Movement in the year">
      {!m ? <p><Badge tone="bad">Not available</Badge> It needs a complete start and end of year, and a rate for both {data.previous_fy_label} and {data.fy_label}.</p> : (
        <div className="table-wrap">
          <table aria-label="Deferred tax movement">
            <tbody>
              <tr><td>From the change in the difference, at this year's rate</td><td className="r"><Money value={m.from_difference} brackets /></td></tr>
              <tr><td>From the change in the rate, on the opening difference</td><td className="r"><Money value={m.from_rate} brackets /></td></tr>
              <tr className="total"><td>Total movement</td><td className="r strong"><Money value={m.amount} brackets /></td></tr>
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">A positive movement raises the net liability (or lowers the net asset); brackets do the opposite. The app does not decide where it is recorded in the accounts.</p>
    </Section>
  );
}

function Details({ line }: { line: DeferredTaxLine }) {
  const t = line.tax;
  return (
    <div className="stack inset">
      {t && (
        <div className="table-wrap">
          <table aria-label={`${line.block_class_code} tax block`}>
            <thead><tr><th className="r">Opening WDV</th><th className="r">Added (full rate)</th><th className="r">Added (half rate)</th><th className="r">Sales</th><th className="r">Depreciation at {Number(t.rate_pct)}%</th><th className="r">Closing WDV</th></tr></thead>
            <tbody><tr>{[t.opening_wdv, t.additions_full, t.additions_half, t.deductions, t.depreciation, t.closing_wdv].map((v, i) => <td key={i} className="r"><Money value={v} /></td>)}</tr></tbody>
          </table>
        </div>
      )}
      {t && <p className="small">Added by: {t.additions_by.join(", ") || "none"}. Sold: {t.sales_by.join(", ") || "none"}. Opening WDV is held for the block as a whole; no asset has its own tax value.</p>}
      {line.classes.length > 0 && (
        <div className="table-wrap">
          <table aria-label={`${line.block_class_code} books by class`}>
            <thead><tr><th>Books class</th><th className="r">Net block at start</th><th className="r">Net block at end</th></tr></thead>
            <tbody>{line.classes.map((c) => <tr key={c.class_code}><td>{c.class_name}</td><td className="r"><Money value={c.book_opening} /></td><td className="r"><Money value={c.book_closing} /></td></tr>)}</tbody>
          </table>
        </div>
      )}
      <div className="table-wrap">
        <table aria-label={`${line.block_class_code} assets`}>
          <thead><tr><th>Asset</th><th>Books class</th><th className="r">Books value at start</th><th className="r">Books value at end</th><th>Note</th></tr></thead>
          <tbody>{line.assets.map((a) => (
            <tr key={a.asset_id}><td><strong>{a.asset_code}</strong><div className="small muted">{a.description}</div></td><td>{a.class_code}</td>
              <td className="r"><Figure value={a.book_opening} missing="Missing" /></td><td className="r"><Figure value={a.book_closing} missing="Missing" /></td><td className="small">{a.note}</td></tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  );
}

/** The specification asks for the books net block by class. A class can sit in more than one tax block. */
function ByClass({ data }: { data: Bridge }) {
  const classes = new Map<string, { name: string; closing: string[]; blocks: string[]; partial: boolean }>();
  for (const line of data.lines) {
    for (const c of line.classes) {
      const row = classes.get(c.class_code) ?? { name: c.class_name, closing: [], blocks: [], partial: false };
      row.closing.push(c.book_closing);
      row.blocks.push(line.block_class_code);
      classes.set(c.class_code, row);
    }
    for (const a of line.assets.filter((x) => x.book_closing === null)) {
      const row = classes.get(a.class_code) ?? { name: a.class_code, closing: [], blocks: [line.block_class_code], partial: false };
      row.partial = true;
      classes.set(a.class_code, row);
    }
  }
  if (classes.size === 0) return null;
  return (
    <Section title="Books net block by class, at the end of the year">
      <div className="table-wrap">
        <table aria-label="Books net block by class">
          <thead><tr><th>Books class</th><th>In tax block(s)</th><th className="r">Books net block</th></tr></thead>
          <tbody>{[...classes.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([code, row]) => (
            <tr key={code}><td>{row.name}</td><td className="small">{row.blocks.join(", ")}</td>
              <td className="r">{row.partial ? <Badge tone="bad">Incomplete</Badge> : <Money value={sumAmounts(row.closing)} />}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <p className="hint">Tax has no value for a class, only for a block, so the comparison is made in the table by block.</p>
    </Section>
  );
}

function ByBlock({ data }: { data: Bridge }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section title="By tax block, at the end of the year">
      {data.lines.length === 0 ? <p className="muted">No asset points at an income-tax block.</p> : (
        <div className="table-wrap">
          <table aria-label="Deferred tax by block">
            <thead><tr><th>Tax block</th><th>Books classes in it</th><th className="r">Books net block</th><th className="r">Tax WDV</th><th className="r">Difference</th><th className="r">Deferred tax</th><th></th></tr></thead>
            <tbody>
              {data.lines.map((x) => (
                <Fragment key={x.block_class_code}>
                  <tr>
                    <td><strong>{x.block_class_code}</strong>{x.problems.map((p) => <div key={p} className="small"><Badge tone="bad">Problem</Badge> {p}</div>)}</td>
                    <td className="small">{x.classes.map((c) => c.class_name).join(", ") || "–"}</td>
                    <td className="r"><Figure value={x.book_closing} /></td>
                    <td className="r"><Figure value={x.tax ? x.tax.closing_wdv : null} missing="Not usable" /></td>
                    <td className="r"><Figure value={x.closing_difference} /></td>
                    <td className="r"><Figure value={unsigned(x.deferred_tax)} missing={x.closing_difference === null ? "Incomplete" : "No rate"} /><div className="small">{pointsTo(x.deferred_tax)}</div></td>
                    <td><button type="button" className="link" aria-expanded={open === x.block_class_code} aria-label={`Details of ${x.block_class_code}`}
                      onClick={() => setOpen(open === x.block_class_code ? null : x.block_class_code)}>{open === x.block_class_code ? "Hide" : "Details"}</button></td>
                  </tr>
                  {open === x.block_class_code && <tr><td colSpan={7}><Details line={x} /></td></tr>}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function Outside({ title, label, rows, note }: { title: string; label: string; rows: Bridge["not_compared"]; note: string }) {
  if (rows.length === 0) return null;
  return (
    <Section title={`${title} (${rows.length})`}>
      <p className="muted">{note}</p>
      <div className="table-wrap">
        <table aria-label={label}>
          <thead><tr><th>Asset</th><th>Books class</th><th className="r">Books value at end</th><th>Why</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.asset_id}><td><strong>{r.asset_code}</strong><div className="small muted">{r.description}</div></td><td>{r.class_code}</td>
              <td className="r"><Figure value={r.book_value} missing="Missing" /></td><td>{r.reason}</td></tr>
          ))}</tbody>
        </table>
      </div>
    </Section>
  );
}

/** Screen 6: the deferred tax bridge. */
export default function DeferredTaxBridge() {
  const { entityId, fy, canWrite } = useSession();
  const [chosen, setChosen] = useState<BasisName | null>(null);
  const [recording, setRecording] = useState(false);
  const report = useAsync(() => (entityId ? api.deferredTax(entityId, fy, chosen) : Promise.resolve(null)), [entityId, fy, chosen]);
  const data = report.data && report.data.entity_id === entityId && report.data.fy_start_year === fy && (!chosen || report.data.basis === chosen) ? report.data : null;

  if (entityId === null) return <p className="muted">Choose a company first.</p>;
  if (report.error) return <ErrorBanner error={report.error} />;
  if (!data) return <Loading what="Preparing the deferred tax bridge" />;
  return (
    <div className="stack">
      <Section title={`Deferred tax bridge, ${fyLabel(fy)}`}>
        <p className="print-only">Basis: {BASIS_LABEL[data.basis]}.</p>
        <p>Compares the books value of assets with their income-tax value, block by block. <strong>It is a working, not the final tax figure.</strong></p>
        <p className="hint">Books higher than tax points to a deferred tax liability; tax higher than books points to a deferred tax asset.</p>
        <div className="row wrap">
          <span className="muted">{data.year_has_ended ? `Year ended ${fmtDate(data.year_end)}.` : "The year is still running: end-of-year figures are for the whole year, on the records so far."}</span>
          <div className="seg" role="group" aria-label="Books basis">
            {(Object.keys(BASIS_LABEL) as BasisName[]).map((b) => (
              <button key={b} type="button" className={data.basis === b ? "on" : ""} aria-pressed={data.basis === b} onClick={() => setChosen(b)}>{BASIS_LABEL[b]}</button>
            ))}
          </div>
          <button type="button" onClick={report.reload}>Refresh</button>
        </div>
      </Section>

      <Section title="Tax rate" actions={canWrite && !recording ? <button type="button" onClick={() => setRecording(true)}>Record a rate</button> : undefined}>
        <dl className="facts compact">
          {([[data.fy_label, data.rate], [data.previous_fy_label, data.previous_rate]] as const).map(([label, r]) => (
            <div key={label}><dt>{label}</dt><dd>{r ? `${Number(r.rate_pct)}% – ${r.reason}` : "Not recorded"}</dd></div>
          ))}
        </dl>
        {recording && canWrite && (
          <DeferredTaxRateForm entityId={entityId} years={[{ year: fy, label: data.fy_label }, { year: fy - 1, label: data.previous_fy_label }]}
            onCancel={() => setRecording(false)} onDone={() => { setRecording(false); report.reload(); }} />
        )}
      </Section>

      <Section title={`Before using this bridge (${data.open_points.length})`} actions={<Badge tone={data.open_points.length ? "warn" : "ok"}>{data.open_points.length ? "Open points" : "No open points found"}</Badge>}>
        {data.open_points.length === 0 ? <p className="muted">The app's checks found nothing open. A person still has to review the bridge.</p>
          : <ul aria-label="Open points">{data.open_points.map((p) => <li key={p}>{p}</li>)}</ul>}
      </Section>

      {data.closing.difference === null && data.lines.length > 0 && <Banner tone="bad" title="The totals are incomplete">At least one tax block is missing a figure, so no total is shown. Fix the problems in the table by block.</Banner>}
      <Summary data={data} />
      <MovementCard data={data} />
      <ByBlock data={data} />
      <ByClass data={data} />
      <Outside title="Assets with no tax block" label="Assets with no tax block" rows={data.not_compared}
        note="These are outside the totals. No tax value has been assumed for them." />
      <Outside title="Not yet put to use" label="Assets not yet put to use" rows={data.not_in_use}
        note="These are left out of both sides, because they are not yet in a tax block." />
    </div>
  );
}
