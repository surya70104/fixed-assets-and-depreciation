import { useMemo, useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money } from "../components/ui";
import { fmtDate, fyLabel, humanise } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { DiscrepancyType, Materiality, Programme, TreatmentStatus, VerificationCandidate, VerificationItem } from "../types";
import { todayIso } from "./ComponentThresholds";

const LONG_CYCLE_MONTHS = 36;

/** Runs a save, keeping the "busy" and "refused" state of a form. */
function useSave(onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save(work: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await work();
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, save };
}

// ------------------------------------------------------------------------------------------------ new programme ----
export function ProgrammeForm({ onDone }: { onDone: (created: Programme) => void }) {
  const { entityId, fy } = useSession();
  const [name, setName] = useState(`Verification ${fyLabel(fy)}`);
  const [start, setStart] = useState(`${fy}-04-01`);
  const [months, setMonths] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const monthsValid = /^\d+$/.test(months) && Number(months) >= 1 && Number(months) <= 120;
  const valid = name.trim() !== "" && start !== "" && monthsValid;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid || entityId === null) return;
    setBusy(true);
    setError(null);
    try {
      onDone(await api.createProgramme({ entity_id: entityId, name: name.trim(), cycle_start: start, cycle_months: Number(months), note: note.trim() || null }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack" aria-label="New verification programme">
      <p className="muted">A programme is one cycle's plan: when it starts, how long it lasts, and which assets will be checked.</p>
      <Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} aria-label="Programme name" /></Field>
      <div className="grid2">
        <Field label="Cycle starts"><input type="date" value={start} onChange={(e) => setStart(e.target.value)} aria-label="Cycle starts" /></Field>
        <Field label="Cycle length (months)" hint="Set by the company; there is no default" error={months !== "" && !monthsValid ? "A whole number from 1 to 120" : undefined}>
          <input inputMode="numeric" value={months} onChange={(e) => setMonths(e.target.value)} placeholder="e.g. 12" aria-label="Cycle length in months" />
        </Field>
      </div>
      {monthsValid && Number(months) > LONG_CYCLE_MONTHS && (
        <Banner tone="warn">This cycle is longer than {LONG_CYCLE_MONTHS} months. Guidance expects verification at least once in three years where yearly checking is not practicable. You can still save it.</Banner>
      )}
      <Field label="Note (optional)"><input value={note} onChange={(e) => setNote(e.target.value)} aria-label="Programme note" /></Field>
      <p className="hint">A programme cannot be edited. While nothing has been recorded in it, you can delete it and create it again.</p>
      {error && <Banner tone="bad" title="Could not create the programme">{error}</Banner>}
      <div className="row end"><button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Create programme"}</button></div>
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ select assets ----
export function AddAssets({ programme, candidates, onDone }: { programme: Programme; candidates: VerificationCandidate[]; onDone: () => void }) {
  const [classCode, setClassCode] = useState("");
  const [location, setLocation] = useState("");
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [plannedBy, setPlannedBy] = useState("");
  const { busy, error, save } = useSave(onDone);
  const classes = useMemo(() => [...new Set(candidates.map((c) => c.class_code))].sort(), [candidates]);
  const locations = useMemo(() => [...new Set(candidates.map((c) => c.location ?? ""))].sort(), [candidates]);
  const shown = candidates.filter((c) => (!classCode || c.class_code === classCode) && (!location || (location === "__none__" ? !c.location : c.location === location)));
  const allShown = shown.length > 0 && shown.every((c) => chosen.has(c.asset_id));

  function toggle(ids: number[], on: boolean) {
    setChosen((current) => {
      const next = new Set(current);
      for (const id of ids) if (on) next.add(id); else next.delete(id);
      return next;
    });
  }

  return (
    <div className="stack">
      <p className="muted">Physical assets (PPE and right-of-use) not yet in <strong>{programme.name}</strong>. Parts are checked together with their asset.</p>
      {candidates.length === 0 ? <Banner tone="ok">Every physical asset of this cycle is already selected.</Banner> : (
        <>
          <div className="filters">
            <select aria-label="Pick by class" value={classCode} onChange={(e) => setClassCode(e.target.value)}>
              <option value="">All classes</option>
              {classes.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
            <select aria-label="Pick by location" value={location} onChange={(e) => setLocation(e.target.value)}>
              <option value="">All locations</option>
              {locations.map((l) => <option key={l || "none"} value={l || "__none__"}>{l || "(no location)"}</option>)}
            </select>
            <label className="check"><input type="checkbox" checked={allShown} onChange={(e) => toggle(shown.map((c) => c.asset_id), e.target.checked)} /> Select all shown</label>
          </div>
          <div className="table-wrap">
            <table aria-label="Assets to select">
              <thead><tr><th /><th>Asset</th><th>Class</th><th>Location</th><th className="r">Cost</th><th>Last found</th></tr></thead>
              <tbody>
                {shown.map((c) => (
                  <tr key={c.asset_id}>
                    <td><input type="checkbox" aria-label={`Select ${c.asset_code}`} checked={chosen.has(c.asset_id)} onChange={(e) => toggle([c.asset_id], e.target.checked)} /></td>
                    <td><strong>{c.asset_code}</strong> <span className="small muted">{c.description}</span></td>
                    <td>{c.class_code}</td>
                    <td>{c.location ?? "–"}</td>
                    <td className="r"><Money value={c.whole_cost} /></td>
                    <td>{c.last_verified_on ? fmtDate(c.last_verified_on) : <Badge tone="warn" title="No verification recorded in this app has found it">Never recorded</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Field label="Check by (optional)" hint={`A date inside the cycle: ${fmtDate(programme.cycle_start)} to ${fmtDate(programme.cycle_end)}`}>
            <input type="date" value={plannedBy} min={programme.cycle_start} max={programme.cycle_end} onChange={(e) => setPlannedBy(e.target.value)} aria-label="Check by date" />
          </Field>
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end">
            <button type="button" className="primary" disabled={chosen.size === 0 || busy}
              onClick={() => save(() => api.addVerificationAssets(programme.id, { asset_ids: [...chosen], planned_by: plannedBy || null }))}>
              {busy ? "Adding..." : `Add ${chosen.size} asset(s)`}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ record result ----
export function RecordResult({ item, onDone }: { item: VerificationItem; onDone: () => void }) {
  const correcting = item.records_count > 0;
  const [who, setWho] = useState("");
  const [on, setOn] = useState(todayIso());
  const [found, setFound] = useState(true);
  const [location, setLocation] = useState("");
  const [quantity, setQuantity] = useState("");
  const [type, setType] = useState<DiscrepancyType | "">("");
  const [note, setNote] = useState("");
  const [evidence, setEvidence] = useState("");
  const [source, setSource] = useState<"manual" | "scan">("manual");
  const [scanReference, setScanReference] = useState("");
  const [reason, setReason] = useState("");
  const { busy, error, save } = useSave(onDone);

  // What differs from the register must be recorded as a discrepancy (the backend enforces the same).
  const locationDiffers = found && location.trim() !== "" && location.trim().toLowerCase() !== (item.location ?? "").trim().toLowerCase();
  const quantityValid = quantity === "" || /^\d+(\.\d{1,3})?$/.test(quantity);
  const quantityDiffers = found && quantity !== "" && quantityValid && item.quantity !== null && Number(quantity) !== Number(item.quantity); // a count, not money
  const needsType = locationDiffers || quantityDiffers;
  const isDiscrepancy = !found || type !== "";
  const problems: string[] = [];
  if (!who.trim()) problems.push("Say who checked the asset");
  if (!on) problems.push("Choose the date it was checked");
  if (source === "scan" && !scanReference.trim()) problems.push("Give the scan reference");
  if (!quantityValid) problems.push("Quantity seen must be a number");
  if (needsType && type === "") problems.push("What was seen differs from the register: choose the kind of discrepancy");
  if (isDiscrepancy && note.trim().length < 10) problems.push("Describe the discrepancy (at least 10 characters)");
  if (correcting && reason.trim().length < 10) problems.push("Say why you are correcting the earlier record (at least 10 characters)");

  function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    void save(() => api.recordVerification(item.item_id, {
      verified_by: who.trim(), verified_on: on, found,
      observed_location: found ? location.trim() || null : null, observed_quantity: found ? quantity || null : null,
      discrepancy_type: found ? type || null : "missing", discrepancy_note: isDiscrepancy ? note.trim() : null,
      evidence: evidence.trim() || null, correction_reason: correcting ? reason.trim() : null,
      source, scan_reference: source === "scan" ? scanReference.trim() : null,
    }));
  }

  return (
    <form onSubmit={submit} className="stack" aria-label="Record verification">
      <p><strong>{item.asset_code}</strong> {item.description}. The register says: location <strong>{item.location ?? "none"}</strong>, quantity <strong>{item.quantity === null ? "not recorded" : Number(item.quantity)}</strong>.</p>
      <div className="grid2">
        <Field label="How was it checked?">
          <select value={source} onChange={(e) => setSource(e.target.value as "manual" | "scan")} aria-label="How it was checked">
            <option value="manual">Seen and typed in</option>
            <option value="scan">Scanned</option>
          </select>
        </Field>
        {source === "scan" && <Field label="Scan reference" hint="The file, batch or tag it came from"><input value={scanReference} onChange={(e) => setScanReference(e.target.value)} aria-label="Scan reference" /></Field>}
      </div>
      <div className="grid2">
        <Field label="Checked by" hint="The person who physically saw it"><input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Checked by" /></Field>
        <Field label="Checked on"><input type="date" value={on} max={todayIso()} onChange={(e) => setOn(e.target.value)} aria-label="Checked on" /></Field>
      </div>
      <Field label="Was it found?">
        <select value={found ? "yes" : "no"} onChange={(e) => { setFound(e.target.value === "yes"); setType(""); }} aria-label="Was it found">
          <option value="yes">Yes, found</option>
          <option value="no">No, not found</option>
        </select>
      </Field>
      {found && (
        <>
          <div className="grid2">
            <Field label="Location where seen (optional)"><input value={location} onChange={(e) => setLocation(e.target.value)} aria-label="Location seen" /></Field>
            <Field label="Quantity seen (optional)"><input inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} aria-label="Quantity seen" /></Field>
          </div>
          <Field label="Discrepancy" error={needsType && type === "" ? "What was seen differs from the register" : undefined}>
            <select value={type} onChange={(e) => setType(e.target.value as DiscrepancyType | "")} aria-label="Discrepancy">
              <option value="">None</option>
              <option value="location">Wrong location</option>
              <option value="quantity">Quantity differs</option>
              <option value="condition">Condition (damaged, idle, unusable)</option>
              <option value="other">Other</option>
            </select>
          </Field>
        </>
      )}
      {isDiscrepancy && <Field label="Describe the discrepancy"><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Discrepancy description" /></Field>}
      <Field label="Evidence (optional)" hint="e.g. photo or count sheet reference"><input value={evidence} onChange={(e) => setEvidence(e.target.value)} aria-label="Evidence" /></Field>
      {correcting && <Field label="Why are you correcting the earlier record?"><input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Correction reason" /></Field>}
      <p className="hint">Records are permanent. A mistake is corrected by a new record, and the old one is kept. This never changes the Register: if an asset is really gone, record its disposal there.</p>
      {who.trim() !== "" && problems.length > 0 && <ul className="hint problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      {error && <Banner tone="bad" title="The backend refused this record">{error}</Banner>}
      <div className="row end"><button type="submit" className="primary" disabled={busy || problems.length > 0}>{busy ? "Saving..." : correcting ? "Save correction" : "Save record"}</button></div>
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ treatment --------
export function TreatmentForm({ item, onDone }: { item: VerificationItem; onDone: () => void }) {
  const [materiality, setMateriality] = useState<Materiality>(item.treatment?.materiality ?? "not_decided");
  const [status, setStatus] = useState<TreatmentStatus>("in_progress");
  const [note, setNote] = useState("");
  const [adjusted, setAdjusted] = useState(item.treatment?.books_adjusted ?? false);
  const [on, setOn] = useState(todayIso());
  const { busy, error, save } = useSave(onDone);
  const undecided = status === "dealt_with" && materiality === "not_decided";
  const valid = note.trim().length >= 10 && !undecided && on !== "";

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!valid) return;
    void save(() => api.recordTreatment(item.item_id, { materiality, status, action_note: note.trim(), books_adjusted: adjusted, treated_on: on }));
  }

  return (
    <form onSubmit={submit} className="stack" aria-label="Record treatment">
      <Banner tone="warn" title={`${item.asset_code}: ${humanise(item.record?.discrepancy_type ?? "")} discrepancy`}>{item.record?.discrepancy_note}</Banner>
      <div className="grid2">
        <Field label="Is it material?" hint="Your judgement: consider cost, nature and importance" error={undecided ? "Decide this before marking it dealt with" : undefined}>
          <select value={materiality} onChange={(e) => setMateriality(e.target.value as Materiality)} aria-label="Materiality">
            <option value="not_decided">Not decided yet</option>
            <option value="material">Material</option>
            <option value="not_material">Not material</option>
          </select>
        </Field>
        <Field label="Where does it stand?">
          <select value={status} onChange={(e) => setStatus(e.target.value as TreatmentStatus)} aria-label="Treatment status">
            <option value="in_progress">Still being dealt with</option>
            <option value="dealt_with">Dealt with</option>
          </select>
        </Field>
      </div>
      <Field label="What was done?" hint="At least 10 characters"><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} aria-label="What was done" /></Field>
      <div className="grid2">
        <label className="check"><input type="checkbox" checked={adjusted} onChange={(e) => setAdjusted(e.target.checked)} /> The books of account were adjusted</label>
        <Field label="Date"><input type="date" value={on} max={todayIso()} onChange={(e) => setOn(e.target.value)} aria-label="Treatment date" /></Field>
      </div>
      <p className="hint">Entries are permanent; add a new one to update the position. Ticking the box records what you did elsewhere, it does not change any books.</p>
      {error && <Banner tone="bad">{error}</Banner>}
      <div className="row end"><button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Saving..." : "Save treatment"}</button></div>
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ history ----------
export function ItemHistory({ itemId }: { itemId: number }) {
  const history = useAsync(() => api.verificationHistory(itemId), [itemId]);
  if (history.error) return <ErrorBanner error={history.error} />;
  if (!history.data) return <Loading what="Loading the history" />;
  if (history.data.length === 0) return <p className="muted">Nothing has been recorded yet.</p>;
  return (
    <ol className="stack" aria-label="Verification history">
      {history.data.map(({ record: r, treatments }) => (
        <li key={r.id} className="finding-row">
          <strong>{fmtDate(r.verified_on)}</strong> by {r.verified_by}: {r.found ? "found" : "not found"}
          {r.discrepancy_type && <> · {humanise(r.discrepancy_type)}: {r.discrepancy_note}</>}
          {r.correction_reason && <div className="small muted">Correction: {r.correction_reason}</div>}
          {r.evidence && <div className="small muted">Evidence: {r.evidence}</div>}
          {r.scan_reference && <div className="small muted">Scanned: {r.scan_reference}</div>}
          {treatments.map((t) => (
            <div key={t.id} className="small">{fmtDate(t.treated_on)}: {humanise(t.status)}, {humanise(t.materiality)}{t.books_adjusted ? ", books adjusted" : ""} — {t.action_note}</div>
          ))}
        </li>
      ))}
    </ol>
  );
}
