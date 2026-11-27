import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, Field, Money } from "../components/ui";
import { fmtDate, humanise } from "../format";
import { amountAtLeast, cleanAmount, isValidAmount } from "../money";
import type { Asset, Basis, BasisRevision } from "../types";
import { todayIso } from "./ComponentThresholds";

const LIFE_SOURCE_LABEL: Record<string, string> = {
  schedule_ii_standard: "Schedule II standard life",
  custom: "Custom life",
  regulator_notified: "Regulator-notified life",
};
const METHOD_LABEL: Record<string, string> = { straight_line: "Straight line", written_down: "Written down value" };
const sameAmount = (a: string, b: string) => amountAtLeast(a, b) && amountAtLeast(b, a);

/** One books basis of an asset. Changing how an asset in use is depreciated must say whether it is a change in estimate
 *  (applies from a date, earlier years stay) or the correction of a mistake (earlier years are recalculated). */
export default function BasisRow({ asset, basis, revisions, onSaved }: {
  asset: Asset; basis: Basis; revisions: BasisRevision[]; onSaved: () => void;
}) {
  const title = basis.basis === "schedule_ii" ? "Schedule II" : "Ind AS 16";
  const [editing, setEditing] = useState(false);
  const [method, setMethod] = useState(basis.method);
  const [life, setLife] = useState(basis.useful_life_years ? String(Number(basis.useful_life_years)) : "");
  const [residual, setResidual] = useState(basis.residual);
  const [lifeJust, setLifeJust] = useState(basis.life_justification ?? "");
  const [residualJust, setResidualJust] = useState(basis.residual_justification ?? "");
  const [kind, setKind] = useState<"" | "estimate" | "correction">("");
  const [from, setFrom] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (basis.method === "not_depreciated") {
    return <div className="basis-row"><div className="row wrap"><strong>{title}</strong><span>Not depreciated (freehold land)</span></div></div>;
  }

  const inUse = !!(asset.available_for_use_on || asset.put_to_use_on || basis.start_on);
  // years are not money, so Number is only used to compare them
  const figuresChanged = method !== basis.method || Number(life) !== Number(basis.useful_life_years)
    || (isValidAmount(residual) && !sameAmount(cleanAmount(residual), basis.residual));
  const needsKind = inUse && figuresChanged;
  const problems: string[] = [];
  if (!isValidAmount(residual)) problems.push("Residual value must be an amount");
  if (needsKind) {
    if (kind === "") problems.push("Say whether this is a change in estimate or the correction of a mistake");
    if (kind === "estimate" && !from) problems.push("Give the date the new estimate applies from");
    if (reason.trim().length < 10) problems.push("Give the reason (at least 10 characters)");
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    setBusy(true);
    setError(null);
    try {
      await api.putBasis(asset.id, basis.basis, {
        basis: basis.basis, method, useful_life_years: life.trim() || null, residual: cleanAmount(residual),
        life_justification: lifeJust.trim() || null, residual_justification: residualJust.trim() || null, start_on: basis.start_on,
        ...(needsKind ? { change_type: kind, effective_from: kind === "estimate" ? from : null, change_reason: reason.trim() } : {}),
      });
      setEditing(false);
      setKind("");
      setFrom("");
      setReason("");
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="basis-row">
      <div className="row wrap">
        <strong>{title}</strong>
        <span>{humanise(basis.method)}</span>
        <span>{basis.useful_life_years ? `${Number(basis.useful_life_years)} years` : "no life"}</span>
        <span>residual <Money value={basis.residual} /></span>
        <Badge tone={basis.life_source === "schedule_ii_standard" ? "ok" : "info"} title="Where the life comes from">{LIFE_SOURCE_LABEL[basis.life_source] ?? humanise(basis.life_source)}</Badge>
        {!editing && <button type="button" className="link" onClick={() => setEditing(true)} aria-label={`Edit ${basis.basis} basis`}>Edit</button>}
      </div>
      {(basis.life_justification || basis.residual_justification) && (
        <p className="small muted">{basis.life_justification && <>Life: {basis.life_justification}. </>}{basis.residual_justification && <>Residual: {basis.residual_justification}.</>}</p>
      )}
      {revisions.length > 0 && (
        <ul className="small muted" aria-label={`${title} changes`}>
          {revisions.map((r) => (
            <li key={r.id}>
              {r.kind === "estimate" ? <>From {fmtDate(r.effective_from)} (change in estimate)</> : r.kind === "split" ? <>From {fmtDate(r.effective_from)} (parts split out)</> : "Correction of a mistake"}:{" "}
              {METHOD_LABEL[r.previous_method]}, {Number(r.previous_useful_life_years)} years, residual <Money value={r.previous_residual} /> {"→"}{" "}
              {METHOD_LABEL[r.method]}, {Number(r.useful_life_years)} years, residual <Money value={r.residual} />. {r.reason}
            </li>
          ))}
        </ul>
      )}
      {editing && (
        <form onSubmit={save} className="stack inset" aria-label="Edit basis">
          <div className="grid3">
            <Field label="Method">
              <select value={method} onChange={(e) => setMethod(e.target.value as Basis["method"])} aria-label="Method">
                <option value="straight_line">Straight line</option>
                <option value="written_down">Written down value</option>
              </select>
            </Field>
            <Field label="Useful life, total years" hint="Counted from when depreciation began, not the years remaining"><input value={life} onChange={(e) => setLife(e.target.value)} aria-label="Useful life (years)" /></Field>
            <Field label="Residual value (INR)" error={isValidAmount(residual) ? undefined : "Enter an amount"}><input value={residual} onChange={(e) => setResidual(e.target.value)} aria-label="Residual value (INR)" /></Field>
          </div>
          <Field label="Life justification"><textarea rows={2} value={lifeJust} onChange={(e) => setLifeJust(e.target.value)} aria-label="Life justification" /></Field>
          <Field label="Residual justification"><textarea rows={2} value={residualJust} onChange={(e) => setResidualJust(e.target.value)} aria-label="Residual justification" /></Field>
          {needsKind && (
            <div className="stack inset">
              <Field label="What kind of change is this?">
                <select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} aria-label="Kind of change">
                  <option value="">Choose...</option>
                  <option value="estimate">Change in estimate: from a date, earlier years stay as they are</option>
                  <option value="correction">Correction of a mistake: earlier years are recalculated</option>
                </select>
              </Field>
              {kind === "estimate" && <Field label="Applies from"><input type="date" max={todayIso()} value={from} onChange={(e) => setFrom(e.target.value)} aria-label="Applies from" /></Field>}
              {kind === "correction" && <Banner tone="warn">This recalculates the years the wrong value covered, including years already reported. Use it only for a real mistake. Ask whether the accounts for those years need restating.</Banner>}
              {kind === "estimate" && <p className="hint">Do not date it into a year whose accounts have already been signed off.</p>}
              <Field label="Reason for the change"><input value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Reason for the change" /></Field>
            </div>
          )}
          {needsKind && kind !== "" && problems.length > 0 && <ul className="hint problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
          {error && <Banner tone="bad" title="The backend refused this change">{error}</Banner>}
          <div className="row end"><button type="button" onClick={() => setEditing(false)}>Cancel</button><button type="submit" className="primary" disabled={busy || problems.length > 0}>Save basis</button></div>
        </form>
      )}
    </div>
  );
}
