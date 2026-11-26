import { useState, type FormEvent } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Section } from "../components/ui";
import { fmtDate, humanise } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { Asset, TitleDeed } from "../types";
import { todayIso } from "./ComponentThresholds";

/** The title-deed card of an immovable property (land or building): the current answer, its history and the form. */
export default function TitleDeedPanel({ asset, onChanged }: { asset: Asset; onChanged: () => void }) {
  const { canWrite } = useSession();
  const history = useAsync(() => api.titleDeedHistory(asset.id), [asset.id]);
  const [editing, setEditing] = useState(false);
  const current = history.data?.at(-1) ?? null;

  return (
    <Section title="Title deed (immovable property)" actions={canWrite && !editing && history.data &&
      <button type="button" onClick={() => setEditing(true)}>{current ? "Update answer" : "Answer"}</button>}>
      <ErrorBanner error={history.error} />
      {!history.data ? (history.loading ? <Loading what="Loading the title deed" /> : null) : !current ? (
        <Banner tone="bad" title="Not answered">Is the title deed of this property held in the company's name? Every immovable property must answer this.</Banner>
      ) : <Answer deed={current} />}
      {editing && <TitleDeedForm asset={asset} previous={current} onCancel={() => setEditing(false)} onDone={() => { setEditing(false); history.reload(); onChanged(); }} />}
      {(history.data?.length ?? 0) > 1 && <p className="hint">{history.data!.length} answers recorded. Earlier ones are kept; the latest counts.</p>}
    </Section>
  );
}

function Answer({ deed }: { deed: TitleDeed }) {
  if (deed.is_lessee_property) {
    return <p><Badge tone="info">Leased by the company</Badge> {deed.property_description}. Lease: {deed.lease_reference}. Outside the title-deed disclosure.</p>;
  }
  if (deed.held_in_company_name) {
    return <p><Badge tone="ok">In the company's name</Badge> {deed.property_description}. Title held by {deed.title_holder}.</p>;
  }
  return (
    <div className="stack">
      <Banner tone="bad" title="Not in the company's name: it will be disclosed">
        {deed.property_description}. Held by <strong>{deed.title_holder}</strong> ({deed.related_party === "none" ? "not a related party" : humanise(deed.related_party ?? "")}). Held since {fmtDate(deed.held_since)}. Reason: {deed.reason}
        {deed.in_dispute && <> · <strong>In dispute:</strong> {deed.dispute_note}</>}
      </Banner>
    </div>
  );
}

function TitleDeedForm({ asset, previous, onDone, onCancel }: { asset: Asset; previous: TitleDeed | null; onDone: () => void; onCancel: () => void }) {
  const [description, setDescription] = useState(previous?.property_description ?? asset.description);
  const [kind, setKind] = useState<"" | "yes" | "no" | "lessee">(!previous ? "" : previous.is_lessee_property ? "lessee" : previous.held_in_company_name ? "yes" : "no");
  const [holder, setHolder] = useState(previous?.title_holder ?? "");
  const [lease, setLease] = useState(previous?.lease_reference ?? "");
  const [related, setRelated] = useState(previous?.related_party ?? "");
  const [since, setSince] = useState(previous?.held_since ?? "");
  const [reason, setReason] = useState(previous?.reason ?? "");
  const [lineItem, setLineItem] = useState(previous?.bs_line_item ?? "");
  const [dispute, setDispute] = useState(previous?.in_dispute ?? false);
  const [disputeNote, setDisputeNote] = useState(previous?.dispute_note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const problems: string[] = [];
  if (!description.trim()) problems.push("Describe the property");
  if (kind === "") problems.push("Answer the title-deed question");
  if (kind === "lessee" && !lease.trim()) problems.push("Give the lease agreement reference");
  if ((kind === "yes" || kind === "no") && !holder.trim()) problems.push("Say in whose name the title deed is held");
  if (kind === "no") {
    if (!related) problems.push("Say whether the holder is a promoter, director, relative or employee");
    if (!since) problems.push("Give the date the property has been held since");
    if (!lineItem.trim()) problems.push("Give the balance sheet line item");
    if (reason.trim().length < 10) problems.push("Give the reason (at least 10 characters)");
  }
  if (dispute && disputeNote.trim().length < 10) problems.push("Describe the dispute (at least 10 characters)");

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (problems.length) return;
    setBusy(true);
    setError(null);
    const own = kind === "yes" || kind === "no";
    const failing = kind === "no";
    try {
      await api.recordTitleDeed(asset.id, {
        property_description: description.trim(), is_lessee_property: kind === "lessee", lease_reference: kind === "lessee" ? lease.trim() : null,
        held_in_company_name: own ? kind === "yes" : null, title_holder: own ? holder.trim() : null, related_party: failing ? related : null,
        held_since: failing ? since : null, reason: failing ? reason.trim() : null, bs_line_item: failing ? lineItem.trim() : null,
        in_dispute: dispute, dispute_note: dispute ? disputeNote.trim() : null,
      });
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack inset" aria-label="Title deed answer">
      <Field label="Property description"><input value={description} onChange={(e) => setDescription(e.target.value)} aria-label="Property description" /></Field>
      <Field label="Is the title deed held in the company's name?">
        <select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} aria-label="Title deed question">
          <option value="">Choose...</option>
          <option value="yes">Yes, in the company's name</option>
          <option value="no">No</option>
          <option value="lessee">The company is the lessee (lease duly executed)</option>
        </select>
      </Field>
      {kind === "lessee" && <Field label="Lease agreement reference"><input value={lease} onChange={(e) => setLease(e.target.value)} aria-label="Lease reference" /></Field>}
      {(kind === "yes" || kind === "no") && <Field label="Title deed held in the name of"><input value={holder} onChange={(e) => setHolder(e.target.value)} aria-label="Title holder" /></Field>}
      {kind === "no" && (
        <>
          <div className="grid3">
            <Field label="Is the holder a related party?">
              <select value={related} onChange={(e) => setRelated(e.target.value)} aria-label="Related party">
                <option value="">Choose...</option>
                <option value="none">No</option>
                <option value="promoter">Promoter</option>
                <option value="director">Director</option>
                <option value="relative">Relative of promoter or director</option>
                <option value="employee">Employee</option>
              </select>
            </Field>
            <Field label="Property held since"><input type="date" max={todayIso()} value={since} onChange={(e) => setSince(e.target.value)} aria-label="Held since" /></Field>
            <Field label="Balance sheet line item"><input value={lineItem} onChange={(e) => setLineItem(e.target.value)} placeholder="Property, plant and equipment" aria-label="Balance sheet line item" /></Field>
          </div>
          <Field label="Reason it is not in the company's name"><textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Title reason" /></Field>
        </>
      )}
      <label className="check"><input type="checkbox" checked={dispute} onChange={(e) => setDispute(e.target.checked)} /> The title is in dispute</label>
      {dispute && <Field label="About the dispute"><input value={disputeNote} onChange={(e) => setDisputeNote(e.target.value)} aria-label="Dispute note" /></Field>}
      <p className="hint">Entered once: it feeds both CARO 3(i)(c) and the Schedule III disclosure. Answers are permanent; to change one, record a new answer.</p>
      {kind !== "" && problems.length > 0 && <ul className="hint problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      {error && <Banner tone="bad" title="The backend refused this answer">{error}</Banner>}
      <div className="row end"><button type="button" onClick={onCancel}>Cancel</button><button type="submit" className="primary" disabled={busy || problems.length > 0}>{busy ? "Saving..." : "Save answer"}</button></div>
    </form>
  );
}
