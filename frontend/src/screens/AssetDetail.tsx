import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money, Section } from "../components/ui";
import { CATEGORY_LABEL, COMPONENT_LABEL, fmtDate, humanise } from "../format";
import { useAsync } from "../hooks";
import { cleanAmount, isValidAmount } from "../money";
import { useSession } from "../session";
import type { Asset, AssetEvent, Basis } from "../types";
import ComponentPanel from "./ComponentPanel";
import TitleDeedPanel from "./TitleDeedPanel";
import ValueEffects from "./ValueEffects";

const EVENT_TYPES = [
  { value: "improve", label: "Improvement (capitalised)" },
  { value: "dispose", label: "Disposal / sale" },
  { value: "revalue", label: "Revaluation" },
  { value: "impair", label: "Impairment" },
  { value: "transfer", label: "Transfer" },
  { value: "acquire", label: "Acquisition" },
  { value: "commission", label: "Put to use (commission)" },
  { value: "opening_balance", label: "Opening balance (cut-over)" },
];

const LIFE_SOURCE_LABEL: Record<string, string> = {
  schedule_ii_standard: "Schedule II standard life",
  custom: "Custom life",
  regulator_notified: "Regulator-notified life",
};

const DATE_FIELDS: { key: keyof Asset; label: string }[] = [
  { key: "acquired_on", label: "Acquired on" },
  { key: "available_for_use_on", label: "Available for use (books)" },
  { key: "put_to_use_on", label: "Put to use (tax 180-day test)" },
  { key: "disposed_on", label: "Disposed on" },
];

export default function AssetDetail({ assetId, onChanged }: { assetId: number; onChanged: () => void }) {
  const { canWrite, entityId } = useSession();
  const asset = useAsync(() => api.asset(assetId), [assetId]);
  const events = useAsync(() => api.events(assetId), [assetId]);
  const open = useAsync(() => (entityId ? api.findings(entityId, { status: "open" }) : Promise.resolve([])), [entityId, assetId]);
  const classes = useAsync(() => (entityId ? api.classes(entityId) : Promise.resolve([])), [entityId]);
  const [recording, setRecording] = useState(false);
  const [revision, setRevision] = useState(0); // an event can change the component answer without changing the asset row
  const [correcting, setCorrecting] = useState<AssetEvent | null>(null);
  const [rederived, setRederived] = useState<{ before: Asset; after: Asset; reason: string } | null>(null);

  function refresh() {
    setRevision((n) => n + 1);
    asset.reload();
    events.reload();
    open.reload();
    onChanged();
  }

  async function afterCorrection(before: Asset, reason: string) {
    const after = await api.asset(assetId);
    setRederived({ before, after, reason });
    setCorrecting(null);
    refresh();
  }

  const a = asset.data;
  if (asset.error) return <ErrorBanner error={asset.error} />;
  if (!a) return <Loading what="Loading the asset" />;
  const land = !!classes.data?.find((c) => c.id === a.asset_class_id)?.is_land;
  const baseIds = new Set(a.bases.map((b) => b.id));
  const mine = (open.data ?? []).filter((f) => (f.subject_table === "asset_basis" && baseIds.has(f.subject_id)) || (f.subject_table === "asset" && f.subject_id === a.id));

  return (
    <div className="stack">
      <div className="row wrap">
        <Badge tone="info">{CATEGORY_LABEL[a.asset_category]}</Badge>
        {land ? <Badge tone="info">Freehold land: not depreciated</Badge> : <Badge tone={a.component_state === "not_assessed" ? "warn" : "ok"} title="Component accounting state">{COMPONENT_LABEL[a.component_state]}</Badge>}
        {a.disposed_on && <Badge tone="muted">Disposed {fmtDate(a.disposed_on)}</Badge>}
        <span className="muted">{a.description}{a.location ? ` · ${a.location}` : ""}</span>
      </div>

      <dl className="facts">
        <div><dt>{a.component_state === "componentised" ? "Cost of the main part" : "Cost"}</dt><dd><Money value={a.cost} /></dd></div>
        <div><dt>Tax block class</dt><dd>{a.block_class_code ?? "–"} <span className="hint">(a link only: the asset holds no tax value)</span></dd></div>
        <div><dt>Shift</dt><dd>{a.shift_type}</dd></div>
        <div><dt>Additional depreciation</dt><dd>{a.is_additional_dep_eligible ? "Eligible" : "Not eligible"}</dd></div>
        {DATE_FIELDS.map((d) => <div key={d.key}><dt>{d.label}</dt><dd>{fmtDate(a[d.key] as string | null)}</dd></div>)}
        <div><dt>Version</dt><dd>{a.version}</dd></div>
      </dl>
      <p className="hint">The dates above are worked out from the effective events below. Correct an event and they follow.</p>

      {mine.length > 0 && (
        <Section title={`Open findings (${mine.length})`}>
          {mine.map((f) => (
            <div key={f.id} className="finding-row"><Badge tone={f.severity === "defect" ? "bad" : "warn"}>{f.severity}</Badge> {f.message}</div>
          ))}
        </Section>
      )}

      {!land && <ComponentPanel key={revision} asset={a} onChanged={refresh} />}

      {!a.is_component && classes.data?.find((c) => c.id === a.asset_class_id)?.is_immovable && <TitleDeedPanel asset={a} onChanged={refresh} />}

      <Section title="Books bases">
        {a.bases.length === 0 ? <p className="muted">No basis recorded.</p> : a.bases.map((b) => <BasisRow key={b.id} asset={a} basis={b} canEdit={canWrite} onSaved={refresh} />)}
      </Section>

      {rederived && (
        <Banner tone="ok" title="Dates re-derived from the corrected event">
          <p>{rederived.reason}</p>
          <ul>
            {DATE_FIELDS.filter((d) => rederived.before[d.key] !== rederived.after[d.key]).map((d) => (
              <li key={d.key}><strong>{d.label}</strong>: {fmtDate(rederived.before[d.key] as string | null)} {"→"} <strong>{fmtDate(rederived.after[d.key] as string | null)}</strong></li>
            ))}
            {rederived.before.cost !== rederived.after.cost && <li><strong>Cost</strong>: <Money value={rederived.before.cost} /> {"→"} <Money value={rederived.after.cost} /></li>}
          </ul>
          <p className="hint">Recompute the tax block on the Blocks screen to see the asset move between the full-rate and half-rate pools if the 180-day boundary was crossed.</p>
        </Banner>
      )}

      {(events.data ?? []).some((e) => e.is_effective && (e.event_type === "revalue" || e.event_type === "impair")) && (
        <ValueEffects key={`values-${revision}`} assetId={a.id} />
      )}

      <Section
        title="Event stream (append-only)"
        actions={canWrite && !recording && <button type="button" onClick={() => setRecording(true)}>Record event</button>}
      >
        <p className="hint">Events are never edited or deleted. A mistake is fixed by a correction, which supersedes the old event and keeps it in the history.</p>
        {recording && <RecordEvent assetId={a.id} onDone={() => { setRecording(false); refresh(); }} onCancel={() => setRecording(false)} />}
        {correcting && <CorrectEvent event={correcting} onCancel={() => setCorrecting(null)} onDone={(reason) => afterCorrection(a, reason)} />}
        {events.error && <ErrorBanner error={events.error} />}
        {events.loading && !events.data ? <Loading what="Loading events" /> : (
          <div className="table-wrap">
            <table aria-label="Events">
              <thead><tr><th>#</th><th>Event</th><th>Date</th><th>Basis</th><th className="r">Amount</th><th className="r">Consideration</th><th>Status</th><th>Note</th><th /></tr></thead>
              <tbody>
                {(events.data ?? []).map((e) => (
                  <tr key={e.id} className={e.is_effective ? "" : "superseded"}>
                    <td>{e.id}</td>
                    <td>{humanise(e.event_type)}</td>
                    <td>{fmtDate(e.occurred_on)}</td>
                    <td>{e.basis ? humanise(e.basis) : "–"}</td>
                    <td className="r"><Money value={e.amount} /></td>
                    <td className="r"><Money value={e.consideration} /></td>
                    <td>{e.is_effective ? <Badge tone="ok">Effective</Badge> : <Badge tone="muted" title="Replaced by a correction">Superseded by #{e.superseded_by_event_id}</Badge>}</td>
                    <td className="small">{e.supersedes_event_id ? `Corrects #${e.supersedes_event_id}: ${e.correction_reason ?? ""}` : e.tax_adjustment_reason ?? ""}</td>
                    <td>{canWrite && e.is_effective && <button type="button" className="link" onClick={() => setCorrecting(e)} aria-label={`Correct event ${e.id}`}>Correct</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ bases ----------
function BasisRow({ asset, basis, canEdit, onSaved }: { asset: Asset; basis: Basis; canEdit: boolean; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [life, setLife] = useState(basis.useful_life_years ? String(Number(basis.useful_life_years)) : "");
  const [residual, setResidual] = useState(basis.residual);
  const [lifeJust, setLifeJust] = useState(basis.life_justification ?? "");
  const [residualJust, setResidualJust] = useState(basis.residual_justification ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.putBasis(asset.id, basis.basis, {
        basis: basis.basis, method: basis.method, useful_life_years: life.trim() || null, residual: cleanAmount(residual),
        life_justification: lifeJust.trim() || null, residual_justification: residualJust.trim() || null, start_on: basis.start_on,
      });
      setEditing(false);
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (basis.method === "not_depreciated") {
    return (
      <div className="basis-row">
        <div className="row wrap"><strong>{basis.basis === "schedule_ii" ? "Schedule II" : "Ind AS 16"}</strong><span>Not depreciated (freehold land)</span></div>
      </div>
    );
  }

  return (
    <div className="basis-row">
      <div className="row wrap">
        <strong>{basis.basis === "schedule_ii" ? "Schedule II" : "Ind AS 16"}</strong>
        <span>{humanise(basis.method)}</span>
        <span>{basis.useful_life_years ? `${Number(basis.useful_life_years)} years` : "no life"}</span>
        <span>residual <Money value={basis.residual} /></span>
        <Badge tone={basis.life_source === "schedule_ii_standard" ? "ok" : "info"} title="Where the life comes from">{LIFE_SOURCE_LABEL[basis.life_source] ?? humanise(basis.life_source)}</Badge>
        {canEdit && !editing && <button type="button" className="link" onClick={() => setEditing(true)} aria-label={`Edit ${basis.basis} basis`}>Edit</button>}
      </div>
      {(basis.life_justification || basis.residual_justification) && (
        <p className="small muted">{basis.life_justification && <>Life: {basis.life_justification}. </>}{basis.residual_justification && <>Residual: {basis.residual_justification}.</>}</p>
      )}
      {editing && (
        <form onSubmit={save} className="stack inset" aria-label="Edit basis">
          <div className="grid2">
            <Field label="Useful life (years)"><input value={life} onChange={(e) => setLife(e.target.value)} /></Field>
            <Field label="Residual value (INR)" error={isValidAmount(residual) ? undefined : "Enter an amount"}><input value={residual} onChange={(e) => setResidual(e.target.value)} /></Field>
          </div>
          <Field label="Life justification"><textarea rows={2} value={lifeJust} onChange={(e) => setLifeJust(e.target.value)} /></Field>
          <Field label="Residual justification"><textarea rows={2} value={residualJust} onChange={(e) => setResidualJust(e.target.value)} /></Field>
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end"><button type="button" onClick={() => setEditing(false)}>Cancel</button><button type="submit" className="primary" disabled={busy || !isValidAmount(residual)}>Save basis</button></div>
        </form>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ record -----------
function RecordEvent({ assetId, onDone, onCancel }: { assetId: number; onDone: () => void; onCancel: () => void }) {
  const [type, setType] = useState("improve");
  const [date, setDate] = useState("");
  const [amount, setAmount] = useState("");
  const [consideration, setConsideration] = useState("");
  const [taxAdj, setTaxAdj] = useState("");
  const [taxReason, setTaxReason] = useState("");
  const [basis, setBasis] = useState("schedule_ii");
  const [accumulated, setAccumulated] = useState("");
  const [valuer, setValuer] = useState("");
  const [valuerReg, setValuerReg] = useState("");
  const [registered, setRegistered] = useState("");
  const [evidence, setEvidence] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const usesAmount = ["improve", "revalue", "impair", "acquire", "opening_balance"].includes(type);
  const usesConsideration = ["dispose", "transfer"].includes(type);
  const usesTax = ["improve", "acquire"].includes(type);
  const problems: string[] = [];
  if (!date) problems.push("Choose the date it happened");
  if (usesAmount && amount && !isValidAmount(amount)) problems.push("Amount must have at most two decimals");
  if (usesAmount && type !== "commission" && !amount) problems.push("Enter the amount");
  if (usesConsideration && consideration && !isValidAmount(consideration)) problems.push("Consideration must have at most two decimals");
  if (type === "opening_balance" && !isValidAmount(accumulated)) problems.push("Enter the accumulated depreciation brought forward");
  if (usesTax && taxAdj && !isValidAmount(taxAdj, { allowNegative: true })) problems.push("Tax adjustment must be an amount");
  if (usesTax && taxAdj && !taxReason.trim()) problems.push("A tax cost adjustment needs a reason (e.g. GST input credit claimed)");

  if (type === "revalue" && registered === "") problems.push("Say whether a registered valuer was used");
  if (type === "revalue" && registered === "yes" && (!valuer.trim() || !valuerReg.trim())) problems.push("Give the registered valuer's name and registration number");
  if (type === "impair" && evidence.trim().length < 10) problems.push("Describe the impairment indicator or evidence (at least 10 characters)");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = { event_type: type, occurred_on: date };
    if (usesAmount && amount) body.amount = cleanAmount(amount);
    if (usesConsideration && consideration) body.consideration = cleanAmount(consideration);
    if (usesTax && taxAdj) { body.tax_adjustment = cleanAmount(taxAdj); body.tax_adjustment_reason = taxReason.trim(); }
    if (type === "opening_balance") { body.basis = basis; body.accumulated_depreciation = cleanAmount(accumulated); }
    if (type === "revalue") { body.is_registered_valuer = registered === "yes"; body.valuer = valuer.trim() || null; body.valuer_registration = valuerReg.trim() || null; }
    if (type === "impair") body.evidence = evidence.trim();
    try {
      await api.postEvent(assetId, body);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack inset" aria-label="Record event">
      <div className="grid3">
        <Field label="Event"><select value={type} onChange={(e) => setType(e.target.value)} aria-label="Event type">{EVENT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</select></Field>
        <Field label="Date"><input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Event date" /></Field>
        {usesAmount && <Field label={type === "revalue" ? "New (revalued) carrying amount (INR)" : type === "impair" ? "Impairment loss (INR)" : "Amount (INR)"}><input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Event amount" /></Field>}
        {usesConsideration && <Field label="Consideration received (INR)" hint="Leave empty if none recorded yet"><input inputMode="decimal" value={consideration} onChange={(e) => setConsideration(e.target.value)} aria-label="Consideration" /></Field>}
      </div>
      {type === "opening_balance" && (
        <div className="grid2">
          <Field label="Basis"><select value={basis} onChange={(e) => setBasis(e.target.value)}><option value="schedule_ii">Schedule II</option><option value="ind_as">Ind AS</option></select></Field>
          <Field label="Accumulated depreciation (INR)"><input inputMode="decimal" value={accumulated} onChange={(e) => setAccumulated(e.target.value)} /></Field>
        </div>
      )}
      {usesTax && (
        <div className="grid2">
          <Field label="Tax cost adjustment (INR)" hint="Negative if GST credit reduces the tax cost"><input value={taxAdj} onChange={(e) => setTaxAdj(e.target.value)} /></Field>
          <Field label="Reason for the adjustment"><input value={taxReason} onChange={(e) => setTaxReason(e.target.value)} /></Field>
        </div>
      )}
      {type === "revalue" && (
        <p className="hint">Enter what the asset is now worth in the books, not the increase. Do not record here: first-time Ind AS fair valuation, remeasurements, or a right-of-use change from a lease modification. An intangible needs an active market to be revalued.</p>
      )}
      {type === "impair" && (
        <>
          <p className="hint">Enter the loss your assessment found. The app does not estimate it.</p>
          <Field label="Indicator and evidence"><textarea rows={2} value={evidence} onChange={(e) => setEvidence(e.target.value)} aria-label="Impairment evidence" /></Field>
        </>
      )}
      {type === "revalue" && (
        <div className="grid3">
          <Field label="Based on a registered valuer?">
            <select value={registered} onChange={(e) => setRegistered(e.target.value)} aria-label="Registered valuer used">
              <option value="">Choose...</option>
              <option value="yes">Yes, a registered valuer</option>
              <option value="no">No</option>
            </select>
          </Field>
          <Field label="Valuer's name"><input value={valuer} onChange={(e) => setValuer(e.target.value)} /></Field>
          <Field label="Valuer registration no."><input value={valuerReg} onChange={(e) => setValuerReg(e.target.value)} /></Field>
        </div>
      )}
      {problems.length > 0 && date !== "" && <ul className="hint problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      {error && <Banner tone="bad" title="The backend refused this event">{error}</Banner>}
      <div className="row end"><button type="button" onClick={onCancel}>Cancel</button><button type="submit" className="primary" disabled={busy || problems.length > 0}>{busy ? "Saving..." : "Record event"}</button></div>
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ correct ----------
function CorrectEvent({ event, onDone, onCancel }: { event: AssetEvent; onDone: (reason: string) => void; onCancel: () => void }) {
  const [date, setDate] = useState(event.occurred_on);
  const [amount, setAmount] = useState(event.amount);
  const [consideration, setConsideration] = useState(event.consideration ?? "");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const showAmount = ["improve", "revalue", "impair", "acquire", "opening_balance"].includes(event.event_type);
  const showConsideration = ["dispose", "transfer"].includes(event.event_type);
  const problems: string[] = [];
  if (!date) problems.push("Choose the corrected date");
  if (reason.trim().length < 3) problems.push("Give a reason for the correction");
  if (showAmount && !isValidAmount(amount)) problems.push("Amount must have at most two decimals");
  if (showConsideration && consideration && !isValidAmount(consideration)) problems.push("Consideration must have at most two decimals");
  const changed = date !== event.occurred_on || (showAmount && amount !== event.amount) || (showConsideration && consideration !== (event.consideration ?? ""));

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length || !changed) return;
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = { correction_reason: reason.trim() };
    if (date !== event.occurred_on) body.occurred_on = date;
    if (showAmount && amount !== event.amount) body.amount = cleanAmount(amount);
    if (showConsideration && consideration !== (event.consideration ?? "") && consideration) body.consideration = cleanAmount(consideration);
    try {
      await api.correctEvent(event.id, body);
      onDone(`Event #${event.id} (${humanise(event.event_type)}) was corrected: ${reason.trim()}`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack inset" aria-label={`Correct event ${event.id}`}>
      <strong>Correct event #{event.id}: {humanise(event.event_type)}</strong>
      <div className="grid3">
        <Field label="Date"><input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Corrected date" /></Field>
        {showAmount && <Field label="Amount (INR)"><input value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Corrected amount" /></Field>}
        {showConsideration && <Field label="Consideration (INR)"><input value={consideration} onChange={(e) => setConsideration(e.target.value)} aria-label="Corrected consideration" /></Field>}
      </div>
      <Field label="Reason for the correction"><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Client confirmed the machine was commissioned in December" aria-label="Correction reason" /></Field>
      {error && <Banner tone="bad" title="The backend refused this correction">{error}</Banner>}
      <div className="row end"><button type="button" onClick={onCancel}>Cancel</button><button type="submit" className="primary" disabled={busy || problems.length > 0 || !changed}>{busy ? "Saving..." : "Post correction"}</button></div>
    </form>
  );
}
