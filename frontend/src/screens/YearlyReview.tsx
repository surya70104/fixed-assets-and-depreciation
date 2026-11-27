import { useState } from "react";
import { api } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money } from "../components/ui";
import { fmtDate, fyLabel, humanise } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import { todayIso } from "./ComponentThresholds";

/** The yearly review of useful life, residual value and method: the Ind AS basis, or for an AS company the Schedule II books basis. */
export default function YearlyReview({ onChanged }: { onChanged: () => void }) {
  const { entityId, fy } = useSession();
  const report = useAsync(() => (entityId ? api.basisReviews(entityId, fy) : Promise.resolve(null)), [entityId, fy]);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [who, setWho] = useState("");
  const [on, setOn] = useState(todayIso());
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const data = report.data && report.data.fy_start_year === fy ? report.data : null;
  const pending = (data?.rows ?? []).filter((r) => r.reviewed_on === null);
  const ids = pending.filter((r) => chosen.has(r.asset_id)).map((r) => r.asset_id);
  const ready = ids.length > 0 && who.trim() !== "" && on !== "" && note.trim().length >= 10;

  function toggle(list: number[], value: boolean) {
    setChosen((current) => {
      const next = new Set(current);
      for (const id of list) if (value) next.add(id); else next.delete(id);
      return next;
    });
  }

  async function act(work: () => Promise<unknown>, after: () => void) {
    setBusy(true);
    setError(null);
    try {
      await work();
      after();
      report.reload();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (report.error) return <ErrorBanner error={report.error} />;
  if (!data) return <Loading what="Loading the yearly review" />;
  return (
    <div className="stack">
      <p className="muted">
        Ind AS 16, and AS 10 for an AS company, ask for useful life, residual value and method to be reviewed at least at each year end. This list is for {fyLabel(fy)} (change the year in the top bar). The app records the review; it does not do it.
      </p>
      <div className="row wrap">
        <Badge tone={data.pending === 0 ? "ok" : data.year_has_ended ? "bad" : "warn"}>{data.pending} of {data.due} still to review</Badge>
        <span className="muted">{data.year_has_ended ? "The year has ended." : `The year ends on ${fmtDate(data.year_end)}.`}</span>
        {entityId !== null && <button type="button" disabled={busy} onClick={() => act(() => api.recheckBasisReviews(entityId, fy), () => {})}>Re-check findings</button>}
      </div>
      {data.due === 0 ? <p>No asset with {data.basis === "schedule_ii" ? "a Schedule II" : "an Ind AS"} basis is due for review in this year.</p> : (
        <div className="table-wrap">
          <table aria-label="Yearly review">
            <thead><tr><th>{pending.length > 0 && <input type="checkbox" aria-label="Select all to review" checked={ids.length === pending.length} onChange={(e) => toggle(pending.map((r) => r.asset_id), e.target.checked)} />}</th>
              <th>Asset</th><th>Method</th><th>Total life</th><th className="r">Residual</th><th>Changed this year</th><th>Review</th></tr></thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.asset_id}>
                  <td>{r.reviewed_on === null && <input type="checkbox" aria-label={`Select ${r.asset_code}`} checked={chosen.has(r.asset_id)} onChange={(e) => toggle([r.asset_id], e.target.checked)} />}</td>
                  <td><strong>{r.asset_code}</strong><div className="small muted">{r.description}</div></td>
                  <td>{humanise(r.method)}</td>
                  <td>{r.useful_life_years ? `${Number(r.useful_life_years)} years` : "–"}</td>
                  <td className="r"><Money value={r.residual} /></td>
                  <td>{r.changed_in_year ? <Badge tone="info">Yes</Badge> : "No"}</td>
                  <td>{r.reviewed_on ? <><Badge tone="ok">Reviewed</Badge> <span className="small">{fmtDate(r.reviewed_on)} by {r.reviewed_by}. {r.note}</span></> : <Badge tone="warn">Not recorded</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pending.length > 0 && entityId !== null && (
        <div className="stack inset" role="group" aria-label="Record review">
          <strong>Record the review for the selected assets</strong>
          <p className="hint">If the review changes a life, residual value or method, first open that asset, edit its {data.basis === "schedule_ii" ? "Schedule II" : "Ind AS"} basis and choose "change in estimate". Then record the review here.</p>
          <div className="grid2">
            <Field label="Reviewed by"><input value={who} onChange={(e) => setWho(e.target.value)} aria-label="Reviewed by" /></Field>
            <Field label="Reviewed on"><input type="date" max={todayIso()} value={on} onChange={(e) => setOn(e.target.value)} aria-label="Reviewed on" /></Field>
          </div>
          <Field label="What was considered and concluded"><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Review note" /></Field>
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end">
            <button type="button" className="primary" disabled={!ready || busy}
              onClick={() => act(() => api.recordBasisReview({ entity_id: entityId, fy_start_year: fy, asset_ids: ids, reviewed_on: on, reviewed_by: who.trim(), note: note.trim() }), () => { setChosen(new Set()); setNote(""); })}>
              {busy ? "Saving..." : `Record review for ${ids.length} asset(s)`}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
