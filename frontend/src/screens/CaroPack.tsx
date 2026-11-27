import { useState, type ReactNode } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money, Section, type Tone } from "../components/ui";
import { fmtDate, fyLabel, humanise } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { BasisName, CaroLimb, CaroPack as Pack, CaroStatus, LimbStatus } from "../types";
import BenamiSection from "./CaroBenami";

const STATUS: Record<LimbStatus, { label: string; tone: Tone }> = {
  information_missing: { label: "Information missing", tone: "bad" },
  points_to_review: { label: "Points to review", tone: "warn" },
  no_gaps_found: { label: "No gaps found", tone: "ok" },
};
const APPLIES: Record<CaroStatus, string> = { not_assessed: "Not decided", applicable: "CARO applies", exempt: "CARO does not apply" };
const VALUER: Record<string, string> = {
  all_registered: "All revaluations used a registered valuer", some_registered: "Only some revaluations used a registered valuer",
  none_registered: "No revaluation used a registered valuer", not_stated: "Not recorded for every revaluation",
};
const LIMBS = [
  { key: "proper_records", title: "(a) Proper records" },
  { key: "physical_verification", title: "(b) Physical verification" },
  { key: "title_deeds", title: "(c) Title deeds" },
  { key: "revaluation", title: "(d) Revaluation" },
  { key: "benami", title: "(e) Benami proceedings" },
] as const;
const BASIS_LABEL: Record<BasisName, string> = { ind_as: "Ind AS 16", schedule_ii: "Schedule II" };

/** One limb: what is missing, what needs review, then the facts behind them. */
function LimbCard({ title, question, limb, children }: { title: string; question: string; limb: CaroLimb; children: ReactNode }) {
  const s = STATUS[limb.status];
  return (
    <Section title={title} actions={<Badge tone={s.tone}>{s.label}</Badge>}>
      <p className="muted">{question}</p>
      {limb.missing.length > 0 && (
        <div><strong>Missing information</strong><ul aria-label={`${title} missing`}>{limb.missing.map((m) => <li key={m}>{m}</li>)}</ul></div>
      )}
      {limb.review.length > 0 && (
        <div><strong>To review</strong><ul aria-label={`${title} to review`}>{limb.review.map((m) => <li key={m}>{m}</li>)}</ul></div>
      )}
      {children}
    </Section>
  );
}

function Applicability({ pack, canWrite, onSaved }: { pack: Pack; canWrite: boolean; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState<CaroStatus>(pack.caro_status);
  const [why, setWhy] = useState(pack.caro_basis ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = value === "not_assessed" || why.trim().length >= 10;

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.setCaroStatus(pack.entity_id, { caro_status: value, caro_basis: value === "not_assessed" ? null : why.trim() });
      setEditing(false);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section title="Does CARO apply to this company?" actions={canWrite && !editing ? <button type="button" onClick={() => { setValue(pack.caro_status); setWhy(pack.caro_basis ?? ""); setEditing(true); }}>Change</button> : undefined}>
      <p><Badge tone={pack.caro_status === "not_assessed" ? "warn" : "info"}>{APPLIES[pack.caro_status]}</Badge> {pack.caro_basis}</p>
      {!editing && pack.caro_status === "not_assessed" && <p className="hint">The pack below is shown while this is undecided.</p>}
      {editing && (
        <div className="stack inset" role="group" aria-label="CARO applicability">
          <p className="hint">A person decides this; the app does not. Some companies are exempt, for example banking and insurance companies, section 8 companies, one person companies, small companies and some small private companies. Check the current limits with a CA.</p>
          <Field label="Decision">
            <select value={value} onChange={(e) => setValue(e.target.value as CaroStatus)} aria-label="CARO decision">
              {(Object.keys(APPLIES) as CaroStatus[]).map((k) => <option key={k} value={k}>{APPLIES[k]}</option>)}
            </select>
          </Field>
          {value !== "not_assessed" && <Field label="Why (at least 10 characters)"><textarea rows={2} value={why} onChange={(e) => setWhy(e.target.value)} aria-label="Reason for the decision" /></Field>}
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end">
            <button type="button" onClick={() => setEditing(false)}>Cancel</button>
            <button type="button" className="primary" disabled={!ready || busy} onClick={save}>Save decision</button>
          </div>
        </div>
      )}
    </Section>
  );
}

function ProperRecords({ limb }: { limb: NonNullable<Pack["proper_records"]> }) {
  const recon = limb.reconciliation;
  return (
    <LimbCard title={LIMBS[0].title} question="Are there proper records, with full particulars including quantity and location, of tangible and of intangible assets?" limb={limb}>
      <dl className="facts compact">
        <div><dt>Property, plant and equipment (with right-of-use)</dt><dd>{limb.ppe_assets} asset(s), {limb.ppe_with_gaps} with gaps</dd></div>
        <div><dt>Intangible assets</dt><dd>{limb.intangible_assets} asset(s), {limb.intangible_with_gaps} with gaps</dd></div>
        <div><dt>Latest reconciliation to the Trial Balance</dt><dd>{recon ? `${recon.status === "clean" ? "Clean" : `${recon.differences_count} open difference(s)`} (run ${fmtDate(recon.created_at)})` : "Not run"}</dd></div>
      </dl>
      {limb.gaps.length > 0 && (
        <div className="table-wrap"><table aria-label="Assets missing particulars">
          <thead><tr><th>Asset</th><th>What is missing</th></tr></thead>
          <tbody>{limb.gaps.map((g) => (
            <tr key={g.asset_id}><td><strong>{g.asset_code}</strong><div className="small muted">{g.description}</div></td><td>{g.missing.join("; ")}</td></tr>
          ))}</tbody>
        </table></div>
      )}
      <p className="hint">Quantity is saved as 1 when nobody enters it, so the app cannot tell whether a quantity was checked. Location is shown as the register has it today.</p>
    </LimbCard>
  );
}

function Verification({ limb }: { limb: NonNullable<Pack["physical_verification"]> }) {
  return (
    <LimbCard title={LIMBS[1].title} question="Were the assets physically verified at reasonable intervals, and were material discrepancies properly dealt with in the books?" limb={limb}>
      {limb.programmes.length > 0 && (
        <div className="table-wrap"><table aria-label="Verification programmes">
          <thead><tr><th>Programme</th><th>Cycle</th><th className="r">PPE assets</th><th className="r">Verified in cycle</th><th className="r">Discrepancies</th><th className="r">Material</th></tr></thead>
          <tbody>{limb.programmes.map((p) => (
            <tr key={p.programme_id}>
              <td>{p.name}</td><td>{fmtDate(p.cycle_start)} to {fmtDate(p.cycle_end)} ({p.cycle_months} months)</td>
              <td className="r">{p.ppe.in_register}</td><td className="r">{p.ppe.verified_in_cycle}</td><td className="r">{p.ppe.discrepancies}</td><td className="r">{p.ppe.material}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      {limb.discrepancies.length > 0 && (
        <div className="table-wrap"><table aria-label="Discrepancies found">
          <thead><tr><th>Asset</th><th>Found</th><th>Materiality</th><th>What was done</th></tr></thead>
          <tbody>{limb.discrepancies.map((d) => (
            <tr key={`${d.programme}-${d.asset_code}`}>
              <td><strong>{d.asset_code}</strong><div className="small muted">{d.programme}</div></td>
              <td>{humanise(d.kind)} on {fmtDate(d.verified_on)}: {d.found_note}</td>
              <td>{humanise(d.materiality)}</td>
              <td>{d.action_note ?? "Nothing recorded"} {d.dealt_with ? <Badge tone="ok">Dealt with</Badge> : <Badge tone="warn">Open</Badge>}{d.books_adjusted && <> <Badge tone="info">Books adjusted</Badge></>}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      <p className="hint">Whether the interval is reasonable and what counts as material are judgements for people.</p>
    </LimbCard>
  );
}

function Titles({ limb }: { limb: NonNullable<Pack["title_deeds"]> }) {
  return (
    <LimbCard title={LIMBS[2].title} question="Are the title deeds of all immovable property (other than property leased under a duly executed lease) held in the company's name?" limb={limb}>
      <dl className="facts compact">
        <div><dt>Immovable properties held</dt><dd>{limb.properties}</dd></div>
        <div><dt>Held in the company's name</dt><dd>{limb.held_in_company_name}</dd></div>
        <div><dt>Not held in its name</dt><dd>{limb.rows.length}</dd></div>
        <div><dt>Leased (left out)</dt><dd>{limb.leased}</dd></div>
        <div><dt>Unanswered</dt><dd>{limb.unanswered.length}</dd></div>
      </dl>
      {limb.rows.length > 0 && (
        <div className="table-wrap"><table aria-label="CARO title deed table">
          <thead><tr><th>Description of property</th><th className="r">Gross carrying value</th><th>Held in name of</th><th>Promoter, director, relative or employee</th><th>Period held</th><th>Reason for not being in the company's name</th></tr></thead>
          <tbody>{limb.rows.map((r) => (
            <tr key={r.asset_code}>
              <td>{r.description}<div className="small muted">{r.asset_code}</div></td><td className="r"><Money value={r.gross_carrying_value} /></td>
              <td>{r.held_in_name_of}</td><td>{r.related_party}</td><td>{r.period_held}</td><td>{r.reason}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      <p className="hint">These are the same answers the Schedule III disclosure uses. They are entered once, on the asset.</p>
    </LimbCard>
  );
}

function Revaluation({ limb }: { limb: NonNullable<Pack["revaluation"]> }) {
  const pct = (v: string | null) => (v === null ? "–" : `${v}%`);
  return (
    <LimbCard title={LIMBS[3].title} question="Was any property, plant and equipment, right-of-use asset or intangible asset revalued during the year? Was a registered valuer used? What is the change if it is 10% or more of a class's net carrying value?" limb={limb}>
      <p><strong>{limb.revalued_during_year ? "Revalued during the year." : "No revaluation is recorded in the year."}</strong> {limb.valuer_basis ? `${VALUER[limb.valuer_basis]}.` : ""}</p>
      {limb.report.classes.some((c) => c.revalued.length > 0) && (
        <div className="table-wrap"><table aria-label="Revaluation by class">
          <thead><tr><th>Class</th><th className="r">Net change</th><th className="r">Of opening value</th><th className="r">Of closing value</th><th>10% test</th><th>Revalued assets and valuer</th></tr></thead>
          <tbody>{limb.report.classes.filter((c) => c.revalued.length > 0).map((c) => (
            <tr key={c.asset_class_id}>
              <td>{c.class_code}<div className="small muted">{c.class_name}</div></td><td className="r"><Money value={c.net_change} brackets /></td>
              <td className="r">{pct(c.pct_of_opening)}</td><td className="r">{pct(c.pct_of_closing)}</td>
              <td>{c.meets_threshold ? <Badge tone="warn">10% or more: state the amount</Badge> : <Badge tone="muted">Below 10%</Badge>}</td>
              <td>{c.revalued.map((a) => (
                <div key={`${a.asset_id}-${a.occurred_on}`} className="small">{a.asset_code}, {fmtDate(a.occurred_on)}: {a.registered_valuer === null ? "registered valuer not stated" : a.registered_valuer ? "registered valuer" : "not a registered valuer"}{a.valuer ? ` (${a.valuer}${a.valuer_registration ? `, ${a.valuer_registration}` : ""})` : ""}</div>
              ))}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
      <p className="hint">Both the opening and the closing value are shown because which one the test uses is not settled. A CA should choose. Impairment is not revaluation.</p>
    </LimbCard>
  );
}

/** Screen 6, first part: the facts behind the five questions of CARO 2020 clause 3(i). */
export default function CaroPack() {
  const { entityId, fy, canWrite } = useSession();
  const [chosen, setChosen] = useState<BasisName | null>(null);
  const report = useAsync(() => (entityId ? api.caroPack(entityId, fy, chosen) : Promise.resolve(null)), [entityId, fy, chosen]);
  // never show one company's or year's figures under another while the new ones load
  const pack = report.data && report.data.entity_id === entityId && report.data.fy_start_year === fy && (!chosen || report.data.basis === chosen) ? report.data : null;

  if (entityId === null) return <p className="muted">Choose a company first.</p>;
  if (report.error) return <ErrorBanner error={report.error} />;
  if (!pack) return <Loading what="Preparing the CARO pack" />;
  return (
    <div className="stack">
      <Section title={`CARO 2020, clause 3(i) pack, ${fyLabel(fy)}`}>
        <p className="print-only">Basis: {BASIS_LABEL[pack.basis]}.</p>
        <p>The facts behind the five questions about fixed assets. <strong>This is not the audit report</strong>, and the app does not decide the answers. "No gaps found" means only that the checks here found nothing.</p>
        <div className="row wrap">
          <span className="muted">{pack.year_has_ended ? `Year ended ${fmtDate(pack.year_end)}.` : `The year is still running: figures as at ${fmtDate(pack.as_at)}.`}</span>
          <div className="seg" role="group" aria-label="Books basis">
            {(Object.keys(BASIS_LABEL) as BasisName[]).map((b) => (
              <button key={b} type="button" className={pack.basis === b ? "on" : ""} aria-pressed={pack.basis === b} onClick={() => setChosen(b)}>{BASIS_LABEL[b]}</button>
            ))}
          </div>
          <button type="button" onClick={report.reload}>Refresh</button>
        </div>
      </Section>
      <Applicability pack={pack} canWrite={canWrite} onSaved={report.reload} />
      {pack.blocked_reason ? <Banner tone="info" title="No CARO pack for this company">{pack.blocked_reason}</Banner> : (
        <>
          <Section title="Summary">
            <div className="table-wrap"><table aria-label="CARO summary">
              <thead><tr><th>Question</th><th>Status</th><th className="r">Missing</th><th className="r">To review</th></tr></thead>
              <tbody>{LIMBS.map(({ key, title }) => {
                const limb = pack[key];
                if (!limb) return null;
                return (
                  <tr key={key}><td>{title}</td><td><Badge tone={STATUS[limb.status].tone}>{STATUS[limb.status].label}</Badge></td><td className="r">{limb.missing.length}</td><td className="r">{limb.review.length}</td></tr>
                );
              })}</tbody>
            </table></div>
          </Section>
          {pack.proper_records && <ProperRecords limb={pack.proper_records} />}
          {pack.physical_verification && <Verification limb={pack.physical_verification} />}
          {pack.title_deeds && <Titles limb={pack.title_deeds} />}
          {pack.revaluation && <Revaluation limb={pack.revaluation} />}
          {pack.benami && (
            <LimbCard title={LIMBS[4].title} question="Is any proceeding under the benami property law initiated or pending against the company? If so, is it disclosed in the financial statements?" limb={pack.benami}>
              <BenamiSection key={`${entityId}-${fy}`} limb={pack.benami} canWrite={canWrite} entityId={entityId} fy={fy} onSaved={report.reload} />
            </LimbCard>
          )}
        </>
      )}
    </div>
  );
}
