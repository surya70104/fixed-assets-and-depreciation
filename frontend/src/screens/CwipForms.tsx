import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money } from "../components/ui";
import { fmtDate, fyLabel } from "../format";
import { useAsync } from "../hooks";
import { amountAtLeast, cleanAmount, isValidAmount } from "../money";
import { useSession } from "../session";
import type { Asset, CwipEvent, CwipEventType, CwipKind, CwipProjectRow } from "../types";
import { todayIso } from "./ComponentThresholds";

export const EVENT_LABEL: Record<CwipEventType, string> = {
  spend: "Spending", suspend: "Suspend the project", resume: "Resume the project", estimate: "Revised completion estimate",
  capitalise: "Capitalise (completed)", write_off: "Write off (abandoned)",
};
const NEEDS_REASON: CwipEventType[] = ["suspend", "estimate", "write_off"];
const positive = (text: string) => isValidAmount(text) && !amountAtLeast("0", cleanAmount(text));

// ------------------------------------------------------------------------------------------------ new project ------
export function ProjectForm({ onDone }: { onDone: () => void }) {
  const { entityId, fy } = useSession();
  const [kind, setKind] = useState<CwipKind>("ppe");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [started, setStarted] = useState(`${fy}-04-01`);
  const [cost, setCost] = useState("");
  const [planned, setPlanned] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const datesOk = !!started && !!planned && planned >= started;
  const valid = code.trim() !== "" && name.trim() !== "" && datesOk && positive(cost);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid || entityId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api.createCwip({ entity_id: entityId, kind, code: code.trim(), name: name.trim(), started_on: started, original_plan_cost: cleanAmount(cost), planned_completion: planned });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack" aria-label="New CWIP project">
      <Field label="What is being built?">
        <select value={kind} onChange={(e) => setKind(e.target.value as CwipKind)} aria-label="Project kind">
          <option value="ppe">Capital work in progress (property, plant and equipment)</option>
          <option value="intangible">Intangible asset under development</option>
        </select>
      </Field>
      <div className="grid2">
        <Field label="Project code"><input value={code} onChange={(e) => setCode(e.target.value)} aria-label="Project code" placeholder="CWIP-01" /></Field>
        <Field label="Project name"><input value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" /></Field>
        <Field label="Started on"><input type="date" max={todayIso()} value={started} onChange={(e) => setStarted(e.target.value)} aria-label="Started on" /></Field>
        <Field label="Planned completion (original plan)" error={planned && !datesOk ? "Cannot be before the start" : undefined}><input type="date" value={planned} onChange={(e) => setPlanned(e.target.value)} aria-label="Planned completion" /></Field>
        <Field label="Planned cost (original plan, INR)" error={cost !== "" && !positive(cost) ? "Enter an amount above zero" : undefined}><input inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} aria-label="Planned cost" /></Field>
      </div>
      <p className="hint">The original plan can never be edited: overdue and over-cost are measured against it. Add the money spent afterwards, using the dates it was actually spent.</p>
      {error && <Banner tone="bad" title="Could not create the project">{error}</Banner>}
      <div className="row end"><button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Create project"}</button></div>
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ record an event --
export function CwipEventForm({ project, onDone }: { project: CwipProjectRow; onDone: () => void }) {
  const { entityId } = useSession();
  const assets = useAsync(() => (entityId ? api.assets(entityId) : Promise.resolve([] as Asset[])), [entityId]);
  const closed = project.state === "capitalised" || project.state === "written_off";
  const types: CwipEventType[] = ["spend", project.state === "suspended" ? "resume" : "suspend", "estimate", "capitalise", "write_off"];
  const [type, setType] = useState<CwipEventType>("spend");
  const [on, setOn] = useState(todayIso());
  const [amount, setAmount] = useState("");
  const [expected, setExpected] = useState("");
  const [expectedCost, setExpectedCost] = useState("");
  const [assetId, setAssetId] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const problems: string[] = [];
  if (!on) problems.push("Choose the date");
  if (type === "spend" && !positive(amount)) problems.push("Enter the amount spent");
  if (type === "estimate" && (!expected || expected <= on)) problems.push("Give an expected completion date after the date of the estimate");
  if (type === "estimate" && expectedCost && !isValidAmount(expectedCost)) problems.push("Expected cost must be an amount");
  if (NEEDS_REASON.includes(type) && note.trim().length < 10) problems.push("Give the reason (at least 10 characters)");
  const linkable = (assets.data ?? []).filter((a) => !a.is_component && a.asset_category === project.kind);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = { event_type: type, occurred_on: on, note: note.trim() || null };
    if (type === "spend") body.amount = cleanAmount(amount);
    if (type === "estimate") { body.expected_completion = expected; body.expected_cost = expectedCost ? cleanAmount(expectedCost) : null; }
    if (type === "capitalise") body.asset_id = assetId ? Number(assetId) : null;
    try {
      await api.recordCwipEvent(project.id, body);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (closed) return <Banner tone="info">This project is closed. To change something, open its history and correct the entry.</Banner>;
  return (
    <form onSubmit={submit} className="stack" aria-label="Record CWIP event">
      <p><strong>{project.code}</strong> {project.name}. Carried now: <Money value={project.balance} />.</p>
      <div className="grid2">
        <Field label="What happened?">
          <select value={type} onChange={(e) => setType(e.target.value as CwipEventType)} aria-label="What happened">
            {types.map((t) => <option key={t} value={t}>{EVENT_LABEL[t]}</option>)}
          </select>
        </Field>
        <Field label="Date"><input type="date" max={todayIso()} value={on} onChange={(e) => setOn(e.target.value)} aria-label="Event date" /></Field>
      </div>
      {type === "spend" && <Field label="Amount spent (INR)"><input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Amount spent" /></Field>}
      {type === "estimate" && (
        <div className="grid2">
          <Field label="Now expected to finish on"><input type="date" value={expected} onChange={(e) => setExpected(e.target.value)} aria-label="Expected completion" /></Field>
          <Field label="Expected total cost (INR, optional)"><input inputMode="decimal" value={expectedCost} onChange={(e) => setExpectedCost(e.target.value)} aria-label="Expected cost" /></Field>
        </div>
      )}
      {type === "capitalise" && (
        <>
          <Banner tone="info">The whole cost leaves work in progress. The app does not create the asset: register it on the Register, then link it here (or correct this entry later).</Banner>
          <Field label="Register asset it became">
            <select value={assetId} onChange={(e) => setAssetId(e.target.value)} aria-label="Register asset">
              <option value="">Not registered yet (a finding will say so)</option>
              {linkable.map((a) => <option key={a.id} value={a.id}>{a.code} {"–"} {a.description}</option>)}
            </select>
          </Field>
        </>
      )}
      <Field label={NEEDS_REASON.includes(type) ? "Reason" : "Note (optional)"}><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Reason or note" /></Field>
      <p className="hint">Entries are permanent. A mistake is corrected or voided from the history, and the old entry is kept.</p>
      {problems.length > 0 && (amount !== "" || note !== "" || expected !== "") && <ul className="hint problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      {error && <Banner tone="bad" title="The backend refused this entry">{error}</Banner>}
      <div className="row end"><button type="submit" className="primary" disabled={busy || problems.length > 0}>{busy ? "Saving..." : "Save entry"}</button></div>
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ history ----------
export function CwipHistory({ project, onChanged }: { project: CwipProjectRow; onChanged: () => void }) {
  const { canWrite, entityId, fy } = useSession();
  const events = useAsync(() => api.cwipEvents(project.id), [project.id]);
  const [editing, setEditing] = useState<CwipEvent | null>(null);

  if (events.error) return <ErrorBanner error={events.error} />;
  if (!events.data) return <Loading what="Loading the history" />;
  return (
    <div className="stack">
      <p className="muted">Original plan: <Money value={project.original_plan_cost} /> by {fmtDate(project.planned_completion)}. This history shows every entry, whatever year ({fyLabel(fy)}) is selected.</p>
      <div className="table-wrap">
        <table aria-label="Project history">
          <thead><tr><th>Date</th><th>What</th><th className="r">Amount</th><th>Details</th><th>Status</th><th /></tr></thead>
          <tbody>
            {events.data.length === 0 && <tr><td colSpan={6} className="muted empty">Nothing recorded yet.</td></tr>}
            {events.data.map((e) => (
              <tr key={e.id} className={e.is_effective ? "" : "superseded"}>
                <td>{fmtDate(e.occurred_on)}</td>
                <td>{EVENT_LABEL[e.event_type]}</td>
                <td className="r"><Money value={e.amount} /></td>
                <td className="small">{e.expected_completion ? `Expected ${fmtDate(e.expected_completion)}. ` : ""}{e.note}{e.correction_reason && <div className="muted">Correction: {e.correction_reason}</div>}</td>
                <td>{e.is_effective ? <Badge tone="ok">Effective</Badge> : <Badge tone="muted">{e.is_void ? "Voided" : "Replaced"}</Badge>}</td>
                <td>{canWrite && e.is_effective && <button type="button" className="link" onClick={() => setEditing(e)} aria-label={`Correct entry ${e.id}`}>Correct</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editing && entityId !== null && <CorrectEntry key={editing.id} project={project} event={editing} onCancel={() => setEditing(null)} onDone={() => { setEditing(null); events.reload(); onChanged(); }} />}
    </div>
  );
}

function CorrectEntry({ project, event: e, onDone, onCancel }: { project: CwipProjectRow; event: CwipEvent; onDone: () => void; onCancel: () => void }) {
  const { entityId } = useSession();
  const assets = useAsync(() => (entityId && e.event_type === "capitalise" ? api.assets(entityId) : Promise.resolve([] as Asset[])), [entityId, e.id]);
  const [on, setOn] = useState(e.occurred_on);
  const [amount, setAmount] = useState(e.amount ?? "");
  const [expected, setExpected] = useState(e.expected_completion ?? "");
  const [assetId, setAssetId] = useState(e.asset_id ? String(e.asset_id) : "");
  const [reason, setReason] = useState("");
  const [voiding, setVoiding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const changes: Record<string, unknown> = {};
  if (on !== e.occurred_on) changes.occurred_on = on;
  if (e.event_type === "spend" && amount !== e.amount && isValidAmount(amount)) changes.amount = cleanAmount(amount);
  if (e.event_type === "estimate" && expected !== (e.expected_completion ?? "")) changes.expected_completion = expected;
  if (e.event_type === "capitalise" && assetId !== (e.asset_id ? String(e.asset_id) : "")) changes.asset_id = assetId ? Number(assetId) : null;
  const ready = reason.trim().length >= 10 && (voiding || (Object.keys(changes).length > 0 && (e.event_type !== "spend" || positive(amount))));

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (!ready) return;
    setBusy(true);
    setError(null);
    try {
      await api.correctCwipEvent(e.id, voiding ? { correction_reason: reason.trim(), void: true } : { correction_reason: reason.trim(), ...changes });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack inset" aria-label="Correct entry">
      <strong>Correct: {EVENT_LABEL[e.event_type]} on {fmtDate(e.occurred_on)}</strong>
      <label className="check"><input type="checkbox" checked={voiding} onChange={(x) => setVoiding(x.target.checked)} /> Void this entry (it should never have been recorded)</label>
      {!voiding && (
        <div className="grid2">
          <Field label="Date"><input type="date" value={on} onChange={(x) => setOn(x.target.value)} aria-label="Corrected date" /></Field>
          {e.event_type === "spend" && <Field label="Amount (INR)"><input value={amount} onChange={(x) => setAmount(x.target.value)} aria-label="Corrected amount" /></Field>}
          {e.event_type === "estimate" && <Field label="Expected completion"><input type="date" value={expected} onChange={(x) => setExpected(x.target.value)} aria-label="Corrected expected completion" /></Field>}
          {e.event_type === "capitalise" && (
            <Field label="Register asset it became">
              <select value={assetId} onChange={(x) => setAssetId(x.target.value)} aria-label="Linked asset">
                <option value="">None</option>
                {(assets.data ?? []).filter((a) => !a.is_component && a.asset_category === project.kind).map((a) => <option key={a.id} value={a.id}>{a.code} {"–"} {a.description}</option>)}
              </select>
            </Field>
          )}
        </div>
      )}
      <Field label="Reason for the correction"><input value={reason} onChange={(x) => setReason(x.target.value)} aria-label="Correction reason" /></Field>
      {error && <Banner tone="bad" title="The backend refused this correction">{error}</Banner>}
      <div className="row end"><button type="button" onClick={onCancel}>Cancel</button><button type="submit" className="primary" disabled={!ready || busy}>{busy ? "Saving..." : voiding ? "Void entry" : "Save correction"}</button></div>
    </form>
  );
}
