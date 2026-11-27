import { useState } from "react";
import { api } from "../api";
import { Banner, Field } from "../components/ui";
import { fmtDate } from "../format";
import type { CaroPack } from "../types";
import { todayIso } from "./ComponentThresholds";

type YesNo = "" | "yes" | "no";

/** CARO 3(i)(e) cannot be computed: a person records what the company represents, and which document says so. */
export default function CaroBenami({ limb, canWrite, entityId, fy, onSaved }: {
  limb: NonNullable<CaroPack["benami"]>; canWrite: boolean; entityId: number; fy: number; onSaved: () => void;
}) {
  const latest = limb.latest;
  const [open, setOpen] = useState(false);
  const [has, setHas] = useState<YesNo>("");
  const [details, setDetails] = useState("");
  const [disclosed, setDisclosed] = useState<YesNo>("");
  const [reference, setReference] = useState("");
  const [by, setBy] = useState("");
  const [on, setOn] = useState(todayIso());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = has !== "" && reference.trim() !== "" && by.trim() !== "" && on !== ""
    && (has === "no" || (details.trim().length >= 10 && disclosed !== ""));

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.recordBenami({
        entity_id: entityId, fy_start_year: fy, has_proceedings: has === "yes",
        proceedings_details: has === "yes" ? details.trim() : null,
        disclosed_in_financial_statements: has === "yes" ? disclosed === "yes" : null,
        representation_reference: reference.trim(), represented_by: by.trim(), represented_on: on,
      });
      setOpen(false);
      setHas(""); setDetails(""); setDisclosed(""); setReference(""); setBy("");
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {latest && (
        <dl className="facts compact">
          <div><dt>Proceedings initiated or pending</dt><dd>{latest.has_proceedings ? "Yes" : "No"}</dd></div>
          {latest.has_proceedings && <div><dt>Details</dt><dd>{latest.proceedings_details}</dd></div>}
          {latest.has_proceedings && <div><dt>Disclosed in the financial statements</dt><dd>{latest.disclosed_in_financial_statements ? "Yes" : "No"}</dd></div>}
          <div><dt>Representation</dt><dd>{latest.representation_reference}, by {latest.represented_by} on {fmtDate(latest.represented_on)}</dd></div>
          {limb.history_count > 1 && <div><dt>Earlier entries kept</dt><dd>{limb.history_count - 1}</dd></div>}
        </dl>
      )}
      <p className="hint">This answer cannot be worked out from the register. It rests on the company's written representation. Record which document says so; the app does not store the file itself.</p>
      {canWrite && !open && <div className="row"><button type="button" onClick={() => setOpen(true)}>{latest ? "Record a new representation" : "Record the representation"}</button></div>}
      {canWrite && open && (
        <div className="stack inset" role="group" aria-label="Benami representation">
          <Field label="Are any proceedings initiated or pending against the company?">
            <select value={has} onChange={(e) => setHas(e.target.value as YesNo)} aria-label="Proceedings initiated or pending">
              <option value="">Choose...</option><option value="no">No</option><option value="yes">Yes</option>
            </select>
          </Field>
          {has === "yes" && (
            <>
              <Field label="Details of the proceedings (at least 10 characters)"><textarea rows={2} value={details} onChange={(e) => setDetails(e.target.value)} aria-label="Details of the proceedings" /></Field>
              <Field label="Are they disclosed in the financial statements?">
                <select value={disclosed} onChange={(e) => setDisclosed(e.target.value as YesNo)} aria-label="Disclosed in the financial statements">
                  <option value="">Choose...</option><option value="yes">Yes</option><option value="no">No</option>
                </select>
              </Field>
            </>
          )}
          <Field label="Representation reference (letter or document)"><input value={reference} onChange={(e) => setReference(e.target.value)} aria-label="Representation reference" /></Field>
          <div className="grid2">
            <Field label="Given by (for the company)"><input value={by} onChange={(e) => setBy(e.target.value)} aria-label="Given by" /></Field>
            <Field label="Dated"><input type="date" max={todayIso()} value={on} onChange={(e) => setOn(e.target.value)} aria-label="Representation date" /></Field>
          </div>
          <p className="hint">Saved entries cannot be edited. To correct one, record a new representation: the latest one counts.</p>
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end">
            <button type="button" onClick={() => setOpen(false)}>Cancel</button>
            <button type="button" className="primary" disabled={!ready || busy} onClick={save}>{busy ? "Saving..." : "Save representation"}</button>
          </div>
        </div>
      )}
    </>
  );
}
