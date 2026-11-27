import { useState } from "react";
import { api } from "../api";
import { Badge, Banner, Drawer, ErrorBanner, Loading, Money, Section, type Tone } from "../components/ui";
import { fmtDate, fyLabel } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";
import type { AgeingBasis, CwipBuckets, CwipProjectRow, CwipReport } from "../types";
import { CwipEventForm, CwipHistory, ProjectForm } from "./CwipForms";

const BUCKETS: { key: keyof CwipBuckets; label: string }[] = [
  { key: "under_1", label: "Less than 1 year" }, { key: "years_1_2", label: "1-2 years" }, { key: "years_2_3", label: "2-3 years" },
  { key: "over_3", label: "More than 3 years" },
];
const KIND_LABEL = { ppe: "Capital work in progress", intangible: "Intangible assets under development" } as const;
const BASIS_LABEL: Record<AgeingBasis, string> = { spend_date: "from the date each amount was spent", project_start: "from the project's start date" };
const ROW_LABEL = { in_progress: "Projects in progress", suspended: "Projects temporarily suspended", total: "Total" } as const;
const STATE: Record<CwipProjectRow["state"], { text: string; tone: Tone }> = {
  in_progress: { text: "In progress", tone: "info" }, suspended: { text: "Suspended", tone: "warn" },
  capitalised: { text: "Capitalised", tone: "ok" }, written_off: { text: "Written off", tone: "muted" },
};

type DrawerState = null | { kind: "new" } | { kind: "event" | "history"; id: number };

export default function CwipScreen() {
  const { entityId, fy, canWrite } = useSession();
  const report = useAsync(() => (entityId ? api.cwipReport(entityId, fy) : Promise.resolve(null)), [entityId, fy]);
  const [basis, setBasis] = useState<AgeingBasis>("spend_date");
  const [drawer, setDrawer] = useState<DrawerState>(null);
  const [actionError, setActionError] = useState<Error | null>(null);
  const data = report.data && report.data.fy_start_year === fy ? report.data : null; // never one year's figures under another's heading
  const chosen = drawer && "id" in drawer ? data?.projects.find((p) => p.id === drawer.id) : undefined;
  const close = () => setDrawer(null);

  async function act(work: () => Promise<unknown>) {
    setActionError(null);
    try {
      await work();
      report.reload();
    } catch (e) {
      setActionError(e as Error);
    }
  }

  const rows = (states: CwipProjectRow["state"][]) => (data?.projects ?? []).filter((p) => states.includes(p.state));
  const table = (title: string, list: CwipProjectRow[], empty: string) => (
    <Section title={`${title} (${list.length})`}>
      {list.length === 0 ? <p className="muted">{empty}</p> : (
        <ProjectTable label={title} rows={list} canWrite={canWrite} open={setDrawer} onDelete={(id) => act(() => api.deleteCwip(id))} />
      )}
    </Section>
  );

  return (
    <div className="stack">
      <div className="toolbar">
        <p className="muted">{data ? <>As at <strong>{fmtDate(data.as_at)}</strong> ({fyLabel(fy)}; today while the year is still running)</> : "Capital work in progress"}</p>
        <div className="row">
          <button type="button" disabled={!canWrite || !entityId} onClick={() => entityId && act(() => api.recheckCwip(entityId, fy))}>Re-check findings</button>
          <button type="button" className="primary" disabled={!canWrite || !entityId} onClick={() => setDrawer({ kind: "new" })}>+ New project</button>
        </div>
      </div>
      <ErrorBanner error={report.error ?? actionError} />
      {!canWrite && <Banner tone="info">You are signed in as a viewer: you can look at everything but not change it.</Banner>}
      {!data ? (report.error ? null : <Loading what="Loading work in progress" />) : (
        <>
          <div className="row wrap" aria-label="Balances" role="group">
            <span>Capital work in progress: <strong><Money value={data.balance_ppe} /></strong></span>
            <span>Intangibles under development: <strong><Money value={data.balance_intangible} /></strong></span>
            <span>Total: <strong><Money value={data.balance_total} /></strong></span>
            <span className="hint">Reconciliation compares this total with the CWIP ledger at year end.</span>
          </div>
          {data.not_estimated.length > 0 && (
            <Banner tone="bad" title="Completion date needed">{data.not_estimated.join(", ")}: overdue or over cost, with no expected completion date after {fmtDate(data.as_at)}. Record a revised completion estimate.</Banner>
          )}
          <Ageing report={data} basis={basis} setBasis={setBasis} />
          <CompletionSchedule report={data} />
          {table("Projects in progress", rows(["in_progress"]), "No project in progress.")}
          {table("Suspended projects", rows(["suspended"]), "No suspended project.")}
          {table("Closed projects", rows(["capitalised", "written_off"]), "No project has been capitalised or written off by this date.")}
        </>
      )}

      {drawer?.kind === "new" && <Drawer title="New project" onClose={close}><ProjectForm onDone={() => { close(); report.reload(); }} /></Drawer>}
      {drawer?.kind === "event" && chosen && <Drawer title="Record an entry" onClose={close}><CwipEventForm project={chosen} onDone={() => { close(); report.reload(); }} /></Drawer>}
      {drawer?.kind === "history" && chosen && <Drawer title={`History: ${chosen.code}`} onClose={close} wide><CwipHistory project={chosen} onChanged={report.reload} /></Drawer>}
    </div>
  );
}

export function Ageing({ report, basis, setBasis, title = "Ageing (Schedule III)" }: { report: CwipReport; basis: AgeingBasis; setBasis?: (b: AgeingBasis) => void; title?: string }) {
  return (
    <Section title={title} actions={setBasis && (
      <select aria-label="Ageing basis" value={basis} onChange={(e) => setBasis(e.target.value as AgeingBasis)}>
        <option value="spend_date">Age from each spending date</option>
        <option value="project_start">Age from project start date</option>
      </select>
    )}>
      <div className="stack">
        {setBasis && (
          <Banner tone="warn" title="Which date starts the ageing is not confirmed">
            These tables age amounts {BASIS_LABEL[basis]}. Switch above to see the other way. Ask a Chartered Accountant which one the company should use before relying on either.
          </Banner>
        )}
        {report.ageing.filter((t) => t.basis === basis).map((t) => (
          <div key={t.kind} className="table-wrap">
            <table aria-label={`${setBasis ? "Ageing" : "Comparative ageing"}: ${KIND_LABEL[t.kind]}`}>
              <thead><tr><th>{KIND_LABEL[t.kind]}</th>{BUCKETS.map((b) => <th key={b.key} className="r">{b.label}</th>)}<th className="r">Total</th></tr></thead>
              <tbody>
                {t.rows.map((r) => (
                  <tr key={r.status} className={r.status === "total" ? "total" : ""}>
                    <td>{ROW_LABEL[r.status]}</td>
                    {BUCKETS.map((b) => <td key={b.key} className="r"><Money value={r.amounts[b.key]} /></td>)}
                    <td className="r strong"><Money value={r.amounts.total} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </Section>
  );
}

export function CompletionSchedule({ report, title = "Completion schedule: overdue or over the original cost" }: { report: CwipReport; title?: string }) {
  return (
    <Section title={title}>
      {report.completion_schedule.length === 0 ? <p className="muted">No open project is overdue or over its original cost.</p> : (
        <div className="table-wrap">
          <table aria-label={title.startsWith("Completion schedule, comparative") ? "Comparative completion schedule" : "Completion schedule"}>
            <thead><tr><th>Project</th><th>Why</th><th>Original plan</th><th>Now expected</th>{BUCKETS.map((b) => <th key={b.key} className="r">To be completed in: {b.label.toLowerCase()}</th>)}</tr></thead>
            <tbody>
              {report.completion_schedule.map((r) => (
                <tr key={r.code} className={r.bucket ? "" : "bad-row"}>
                  <td><strong>{r.code}</strong><div className="small muted">{r.name} · {r.kind === "ppe" ? "CWIP" : "Intangible"}{r.status === "suspended" ? " · suspended" : ""}</div></td>
                  <td>{r.overdue && <Badge tone="bad">Overdue</Badge>} {r.over_cost && <Badge tone="warn">Over cost</Badge>}</td>
                  <td className="small"><Money value={r.original_plan_cost} /> by {fmtDate(r.planned_completion)}</td>
                  <td>{r.bucket ? fmtDate(r.expected_completion) : <Badge tone="bad">No date given</Badge>}</td>
                  {BUCKETS.map((b) => <td key={b.key} className="r"><Money value={r.amounts[b.key]} /></td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">The amount shown is the cost carried on the report date, placed in the period in which completion is now expected.</p>
    </Section>
  );
}

function ProjectTable({ label, rows, canWrite, open, onDelete }: { label: string; rows: CwipProjectRow[]; canWrite: boolean; open: (d: DrawerState) => void; onDelete: (id: number) => void }) {
  return (
    <div className="table-wrap">
      <table aria-label={label}>
        <thead><tr><th>Project</th><th>Started</th><th>Original plan</th><th className="r">Spent to date</th><th className="r">Carried as WIP</th><th>Position</th><th /></tr></thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.id}>
              <td><strong>{p.code}</strong><div className="small muted">{p.name} · {p.kind === "ppe" ? "CWIP" : "Intangible"}</div></td>
              <td>{fmtDate(p.started_on)}</td>
              <td className="small"><Money value={p.original_plan_cost} /> by {fmtDate(p.planned_completion)}</td>
              <td className="r"><Money value={p.cost_to_date} /></td>
              <td className="r"><Money value={p.balance} /></td>
              <td>
                <Badge tone={STATE[p.state].tone}>{STATE[p.state].text}</Badge> {p.overdue && <Badge tone="bad">Overdue</Badge>} {p.over_cost && <Badge tone="warn">Over cost</Badge>}
                {p.closed_on && <div className="small muted">on {fmtDate(p.closed_on)}</div>}
                {p.state === "capitalised" && <div className="small">{p.linked_asset_code ? <>Became {p.linked_asset_code} (<Money value={p.linked_asset_cost} />)</> : <Badge tone="bad">Not linked to a register asset</Badge>}</div>}
              </td>
              <td className="nowrap">
                {canWrite && (p.state === "in_progress" || p.state === "suspended") && <button type="button" onClick={() => open({ kind: "event", id: p.id })} aria-label={`Record entry for ${p.code}`}>Record</button>}
                <button type="button" className="link" onClick={() => open({ kind: "history", id: p.id })} aria-label={`History of ${p.code}`}>History</button>
                {canWrite && p.events_count === 0 && <button type="button" className="link" onClick={() => onDelete(p.id)} aria-label={`Delete ${p.code}`}>Delete</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
