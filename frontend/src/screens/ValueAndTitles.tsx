import { useState } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Loading, Money, Section } from "../components/ui";
import { fmtDate, fyLabel } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { AssetClass, BasisName, ClassRevaluation } from "../types";

const pct = (v: string | null) => (v === null ? "no base" : `${Number(v)}%`);

/** The year's revaluations tested against 10% by class, and the title-deed position with both disclosure formats. */
export default function ValueAndTitles({ classes, onChanged }: { classes: AssetClass[]; onChanged: () => void }) {
  const { entityId, entity, fy, canWrite } = useSession();
  const [basis, setBasis] = useState<BasisName>(entity?.framework === "as" ? "schedule_ii" : "ind_as");
  const [version, setVersion] = useState(0);
  const reval = useAsync(() => (entityId ? api.revaluationReport(entityId, fy, basis) : Promise.resolve(null)), [entityId, fy, basis]);
  const deeds = useAsync(() => (entityId ? api.titleDeedReport(entityId, fy, basis) : Promise.resolve(null)), [entityId, fy, basis, version]);
  const [error, setError] = useState<Error | null>(null);

  async function mark(cls: AssetClass, value: boolean) {
    setError(null);
    try {
      await api.patchClass(cls.id, { is_immovable: value });
      setVersion((v) => v + 1);
      onChanged();
    } catch (e) {
      setError(e as Error);
    }
  }

  return (
    <div className="stack">
      <div className="filters">
        <span className="muted">Financial year <strong>{fyLabel(fy)}</strong> (change it in the top bar)</span>
        <select aria-label="Report basis" value={basis} onChange={(e) => setBasis(e.target.value as BasisName)}>
          <option value="ind_as">Ind AS basis</option>
          <option value="schedule_ii">Schedule II basis</option>
        </select>
      </div>
      <ErrorBanner error={reval.error ?? deeds.error ?? error} />

      <Section title="Revaluation: the 10% test by class (CARO 3(i)(d))">
        {!reval.data ? <Loading what="Testing the revaluations" /> : (
          <div className="stack">
            {!reval.data.revalued_during_year && <p>No revaluation is recorded in {reval.data.fy_label}.</p>}
            {reval.data.classes.map((c) => <ClassResult key={c.asset_class_id} result={c} />)}
            {reval.data.errors.length > 0 && <Banner tone="warn" title="Left out of the class totals">{reval.data.errors.join("; ")}</Banner>}
            <p className="hint">The change is compared with the class's opening and its closing net carrying value, because which one applies is not settled. The auditor chooses. To record a revaluation or impairment, open the asset and use "Record event".</p>
          </div>
        )}
      </Section>

      <Section title="Land and buildings: which classes are immovable property?">
        <div className="row wrap">
          {classes.map((c) => (
            <label key={c.id} className="check">
              <input type="checkbox" checked={c.is_immovable} disabled={!canWrite || c.is_land} onChange={(e) => mark(c, e.target.checked)} aria-label={`${c.code} is immovable property`} /> {c.code} {"–"} {c.name}
            </label>
          ))}
        </div>
        <p className="hint">Every asset in a ticked class must answer the title-deed question. Open the asset to answer it.</p>
      </Section>

      <Section title="Title deeds">
        {!deeds.data ? <Loading what="Checking the title deeds" /> : deeds.data.properties.length === 0 ? <p className="muted">No immovable property held at the end of this year.</p> : (
          <div className="stack">
            <p>{deeds.data.properties.length} immovable propert{deeds.data.properties.length === 1 ? "y" : "ies"}, as at {fmtDate(deeds.data.as_at)}.</p>
            {deeds.data.unanswered.length > 0
              ? <Banner tone="bad" title={`${deeds.data.unanswered.length} not answered`}>{deeds.data.unanswered.join(", ")}</Banner>
              : <Banner tone="ok">Every immovable property has answered the title-deed question.</Banner>}
            {deeds.data.properties.some((p) => p.value_note) && (
              <p className="hint">Recorded cost is shown for: {deeds.data.properties.filter((p) => p.value_note).map((p) => p.asset_code).join(", ")} (the books value could not be computed).</p>
            )}
            <h4>CARO 3(i)(c) rows ({deeds.data.caro_rows.length})</h4>
            {deeds.data.caro_rows.length === 0 ? <p className="muted">No answered property is held in another name.</p> : (
              <div className="table-wrap">
                <table aria-label="CARO title deed rows">
                  <thead><tr><th>Description of property</th><th className="r">Gross carrying value</th><th>Held in name of</th><th>Promoter, director, relative or employee</th><th>Period held</th><th>Reason (and dispute)</th></tr></thead>
                  <tbody>{deeds.data.caro_rows.map((r) => (
                    <tr key={r.asset_code}><td>{r.description}</td><td className="r"><Money value={r.gross_carrying_value} /></td><td>{r.held_in_name_of}</td><td>{r.related_party}</td><td>{r.period_held}</td><td>{r.reason}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            )}
            <h4>Schedule III rows ({deeds.data.schedule_iii_rows.length})</h4>
            {deeds.data.schedule_iii_rows.length > 0 && (
              <div className="table-wrap">
                <table aria-label="Schedule III title deed rows">
                  <thead><tr><th>Balance sheet line item</th><th>Description of property</th><th className="r">Gross carrying value</th><th>Held in the name of</th><th>Promoter, director, relative or employee</th><th>Held since</th><th>Reason</th></tr></thead>
                  <tbody>{deeds.data.schedule_iii_rows.map((r) => (
                    <tr key={r.asset_code}><td>{r.bs_line_item}</td><td>{r.description}</td><td className="r"><Money value={r.gross_carrying_value} /></td><td>{r.held_in_name_of}</td><td>{r.related_party}</td><td>{fmtDate(r.held_since)}</td><td>{r.reason}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </Section>
    </div>
  );
}

function ClassResult({ result: c }: { result: ClassRevaluation }) {
  const revalued = c.revalued.length > 0;
  return (
    <div className="stack inset" aria-label={`Class ${c.class_code}`} role="group">
      <div className="row wrap">
        <strong>{c.class_code} {"–"} {c.class_name}</strong>
        {!revalued ? <Badge tone="muted">Impairment only</Badge> : c.meets_threshold ? <Badge tone="bad">10% or more: report the amount</Badge> : <Badge tone="ok">Below 10%</Badge>}
        {c.only_gross_meets && <Badge tone="warn" title="Increases and decreases cancel out">Review: gross movement reaches 10%</Badge>}
      </div>
      <dl className="facts compact">
        {revalued && <div><dt>Net change</dt><dd><Money value={c.net_change} /> <span className="hint">(increases <Money value={c.increases} />, decreases <Money value={c.decreases} />)</span></dd></div>}
        <div><dt>Of opening value</dt><dd>{revalued ? pct(c.pct_of_opening) : "–"} of <Money value={c.opening_ncv} /> {c.meets_on_opening && <Badge tone="bad">meets 10%</Badge>}</dd></div>
        <div><dt>Of closing value</dt><dd>{revalued ? pct(c.pct_of_closing) : "–"} of <Money value={c.closing_ncv} /> {c.meets_on_closing && <Badge tone="bad">meets 10%</Badge>}</dd></div>
        {Number(c.impairment) > 0 && <div><dt>Impairment (not in the test)</dt><dd><Money value={c.impairment} /></dd></div>}
      </dl>
      {c.revalued.length > 0 && (
        <ul className="small">
          {c.revalued.map((a, i) => (
            <li key={`${a.asset_id}-${i}`}>{a.asset_code} on {fmtDate(a.occurred_on)}: change <Money value={a.change} />. {a.registered_valuer ? `Registered valuer ${a.valuer} (${a.valuer_registration})` : a.registered_valuer === false ? "NOT based on a registered valuer" : "Registered valuer: not stated (recorded before this was asked)"}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
