import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { Badge, Banner, ErrorBanner, Field, Loading, Money, Section, type Tone } from "../components/ui";
import { CHECK_LABEL, LEDGER_ROLE_LABEL, LINE_ITEM_LABEL, RECON_FINDING_TYPES, fmtDate, fyLabel, humanise } from "../format";
import { useAsync } from "../hooks";
import { cleanAmount, isValidAmount } from "../money";
import { useSession } from "../session";
import type { AssetClass, BasisName, Finding, LedgerRole, Mapping, ReconLine, TbLine } from "../types";

const ROLES = Object.keys(LEDGER_ROLE_LABEL) as LedgerRole[];
const NEEDS_CLASS: LedgerRole[] = ["gross_block", "accumulated_depreciation"];

const STATUS_TONE: Record<ReconLine["status"], Tone> = {
  matched: "ok", difference: "bad", flagged: "warn", unmapped: "bad", not_checked: "muted", explained: "info",
};

export default function ReconciliationScreen() {
  const { entityId, fy, canWrite } = useSession();
  const [basis, setBasis] = useState<BasisName>("schedule_ii");
  const tb = useAsync(() => (entityId ? api.trialBalance(entityId, fy) : Promise.resolve(null)), [entityId, fy]);
  const classes = useAsync(() => (entityId ? api.classes(entityId) : Promise.resolve([] as AssetClass[])), [entityId]);
  const mappings = useAsync(() => (entityId ? api.mappings(entityId) : Promise.resolve([] as Mapping[])), [entityId]);
  const lastRun = useAsync(async () => {
    if (!entityId) return null;
    const runs = await api.reconRuns(entityId, fy, basis);
    return runs[0] ? api.reconRun(runs[0].id) : null;
  }, [entityId, fy, basis]);
  const findings = useAsync(() => (entityId ? api.findings(entityId) : Promise.resolve([] as Finding[])), [entityId]);

  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<Error | null>(null);

  const tbError = tb.error as ApiError | undefined;
  const locked = !!tb.data;
  const run = lastRun.data;

  async function runNow() {
    if (!entityId) return;
    setRunning(true);
    setRunError(null);
    try {
      await api.runReconciliation({ entity_id: entityId, fy_start_year: fy, basis });
      lastRun.reload();
      findings.reload();
    } catch (e) {
      setRunError(e as Error);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="stack">
      <TrialBalanceStatus tb={tb.data ?? null} error={tbError} loading={tb.loading && !tb.data && !tb.error} fy={fy} />
      <ThresholdSetting />

      <Section title="Ledger mapping" actions={<span className="hint">Link each Trial Balance account to a role and an asset class</span>}>
        {tb.data ? (
          <MappingTable lines={tb.data.lines} mappings={mappings.data ?? []} classes={classes.data ?? []} canEdit={canWrite} onChanged={() => { mappings.reload(); tb.reload(); }} />
        ) : (
          <p className="muted">{tb.loading ? "Loading the Trial Balance..." : "The locked Trial Balance is needed to map its accounts."}</p>
        )}
        {(mappings.data ?? []).filter((m) => !tb.data?.lines.some((l) => l.account_code === m.account_code)).length > 0 && (
          <p className="hint">Some saved mappings point to accounts that are not in this Trial Balance.</p>
        )}
      </Section>

      <Section title="Reconciliation" actions={
        <div className="row">
          <select aria-label="Basis" value={basis} onChange={(e) => setBasis(e.target.value as BasisName)}>
            <option value="schedule_ii">Schedule II basis</option>
            <option value="ind_as">Ind AS basis</option>
          </select>
          <button type="button" className="primary" onClick={runNow} disabled={!canWrite || !locked || running || (mappings.data ?? []).length === 0}
            title={!canWrite ? "Your role is read only" : !locked ? "Needs a locked Trial Balance" : (mappings.data ?? []).length === 0 ? "Map the accounts first" : undefined}>
            {running ? "Running..." : "Run reconciliation"}
          </button>
        </div>
      }>
        <ErrorBanner error={runError} />
        {lastRun.loading && !run ? <Loading what="Loading the last run" /> : !run ? (
          <p className="muted">No reconciliation has been run for {fyLabel(fy)} on this basis yet.</p>
        ) : <RunResult run={run} />}
      </Section>

      <Section title="Findings">
        {findings.error && <ErrorBanner error={findings.error} />}
        <FindingsList findings={findings.data ?? []} loading={findings.loading && !findings.data} canWrite={canWrite} onChanged={() => { findings.reload(); lastRun.reload(); }} />
      </Section>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ the TB -----------
function TrialBalanceStatus({ tb, error, loading, fy }: { tb: import("../types").TrialBalance | null; error: ApiError | undefined; loading: boolean; fy: number }) {
  if (loading) return <Loading what="Checking the Trial Balance" />;
  if (error?.status === 409) {
    return (
      <Banner tone="bad" title="Lock guard: the Trial Balance is not locked">
        {error.message} Reconciliation is blocked until the Partner signs off and the Trial Balance is locked.
      </Banner>
    );
  }
  if (error?.status === 404) return <Banner tone="warn" title={`No Trial Balance for ${fyLabel(fy)}`}>{error.message}</Banner>;
  if (error) return <ErrorBanner error={error} />;
  if (!tb) return null;
  return (
    <Banner tone="ok" title="Locked Trial Balance connected">
      <div className="row wrap">
        <span>Source: <strong>{tb.source === "financial_statements" ? "Financial Spine (read-only)" : "fixture file"}</strong></span>
        <span>Snapshot: <code>{tb.snapshot_ref}</code></span>
        <span>Year ending {fmtDate(tb.period_end)}</span>
        <span>Locked {fmtDate(tb.locked_at)}</span>
        <span title={tb.content_hash}>Fingerprint <code>{tb.content_hash.slice(0, 10)}</code></span>
        <Badge tone={tb.is_balanced ? "ok" : "warn"}>{tb.is_balanced ? "balanced" : "does not balance"}</Badge>
      </div>
    </Banner>
  );
}

function ThresholdSetting() {
  const { entity, canWrite, reloadEntities } = useSession();
  const [value, setValue] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  if (!entity) return null;
  const current = value ?? entity.capitalisation_threshold ?? "";
  const valid = current === "" || isValidAmount(current);

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!entity) return;
    setError(null);
    setSaved(false);
    try {
      await api.patchEntity(entity.id, { capitalisation_threshold: current === "" ? null : cleanAmount(current) });
      reloadEntities();
      setSaved(true);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <form onSubmit={save} className="row threshold" aria-label="Capitalisation threshold">
      <Field label="Capitalisation threshold (INR)" hint="Additions below this are flagged as possible revenue expenditure" error={valid ? undefined : "Enter an amount"}>
        <input inputMode="decimal" value={current} onChange={(e) => { setValue(e.target.value); setSaved(false); }} disabled={!canWrite} placeholder="e.g. 10000.00" />
      </Field>
      <button type="submit" disabled={!canWrite || !valid || value === null}>Save</button>
      {saved && <Badge tone="ok">Saved</Badge>}
      {error && <span className="field-error">{error}</span>}
    </form>
  );
}

// ------------------------------------------------------------------------------------------------ mapping ---------
function MappingTable({ lines, mappings, classes, canEdit, onChanged }: { lines: TbLine[]; mappings: Mapping[]; classes: AssetClass[]; canEdit: boolean; onChanged: () => void }) {
  const byCode = new Map(mappings.map((m) => [m.account_code, m]));
  return (
    <div className="table-wrap">
      <table aria-label="Ledger mapping">
        <thead><tr><th>Account</th><th>Name</th><th>Group</th><th className="r">Closing balance</th><th>Role</th><th>Asset class</th><th /></tr></thead>
        <tbody>
          {lines.map((l) => <MappingRow key={l.account_code} line={l} mapping={byCode.get(l.account_code)} classes={classes} canEdit={canEdit} onChanged={onChanged} />)}
        </tbody>
      </table>
    </div>
  );
}

function MappingRow({ line, mapping, classes, canEdit, onChanged }: { line: TbLine; mapping: Mapping | undefined; classes: AssetClass[]; canEdit: boolean; onChanged: () => void }) {
  const { entityId } = useSession();
  const [role, setRole] = useState<LedgerRole | "">(mapping?.role ?? "");
  const [classId, setClassId] = useState<string>(mapping?.asset_class_id ? String(mapping.asset_class_id) : "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const needsClass = role !== "" && NEEDS_CLASS.includes(role);
  const dirty = role !== (mapping?.role ?? "") || classId !== (mapping?.asset_class_id ? String(mapping.asset_class_id) : "");
  const valid = role !== "" && (!needsClass || classId !== "");

  async function save() {
    if (role === "" || !valid || entityId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api.putMapping({ entity_id: entityId, account_code: line.account_code, role, asset_class_id: classId ? Number(classId) : null, account_name: line.account_name });
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!mapping) return;
    setBusy(true);
    setError(null);
    try {
      await api.deleteMapping(mapping.id);
      setRole("");
      setClassId("");
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <tr className={mapping ? "mapped" : ""}>
      <td><code>{line.account_code}</code></td>
      <td>{line.account_name}</td>
      <td className="small muted">{line.group_name}</td>
      <td className="r"><Money value={line.closing_balance} brackets /></td>
      <td>
        <select aria-label={`Role of ${line.account_code}`} value={role} disabled={!canEdit} onChange={(e) => setRole(e.target.value as LedgerRole | "")}>
          <option value="">{"—"} not mapped {"—"}</option>
          {ROLES.map((r) => <option key={r} value={r}>{LEDGER_ROLE_LABEL[r]}</option>)}
        </select>
      </td>
      <td>
        <select aria-label={`Class of ${line.account_code}`} value={classId} disabled={!canEdit || role === ""} onChange={(e) => setClassId(e.target.value)}>
          <option value="">{needsClass ? "Choose a class..." : "Whole entity"}</option>
          {classes.map((c) => <option key={c.id} value={c.id}>{c.code}</option>)}
        </select>
      </td>
      <td className="nowrap">
        {canEdit && <button type="button" onClick={save} disabled={busy || !dirty || !valid} aria-label={`Save mapping of ${line.account_code}`}>Save</button>}
        {canEdit && mapping && <button type="button" className="link" onClick={remove} disabled={busy} aria-label={`Remove mapping of ${line.account_code}`}>Remove</button>}
        {error && <div className="field-error small">{error}</div>}
      </td>
    </tr>
  );
}

// ------------------------------------------------------------------------------------------------ the run ---------
function RunResult({ run }: { run: import("../types").ReconRun }) {
  const tieOut = (l: ReconLine) => l.status !== "flagged" && l.line_item in LINE_ITEM_LABEL;
  const flags = run.by_class.flatMap((g) => g.lines.filter((l) => l.status === "flagged").map((l) => ({ ...l, classCode: g.class_code })));
  const notChecked = run.by_class.flatMap((g) => g.lines.filter((l) => l.status === "not_checked"));
  return (
    <div className="stack">
      <div className="row wrap">
        <Badge tone={run.open_findings_now === 0 ? "ok" : "bad"}>{run.open_findings_now === 0 ? "Nothing open" : `${run.open_findings_now} open finding(s)`}</Badge>
        <span className="muted">Run #{run.id} on {fmtDate(run.created_at)} {"·"} {run.basis === "schedule_ii" ? "Schedule II" : "Ind AS"} basis {"·"} against <code>{run.tb_snapshot_ref}</code></span>
      </div>

      <div className="table-wrap">
        <table className="tieout" aria-label="Register versus locked Trial Balance">
          <thead><tr><th>Class / line</th><th className="r">Register</th><th className="r">Locked Trial Balance</th><th className="r">Difference</th><th>Result</th></tr></thead>
          <tbody>
            {run.by_class.map((g) => {
              const lines = g.lines.filter(tieOut);
              if (lines.length === 0) return null;
              return (
                <TieOutGroup key={g.class_code} title={g.asset_class_id === null ? "Whole entity" : g.class_code} lines={lines} />
              );
            })}
          </tbody>
        </table>
      </div>

      {flags.length > 0 && (
        <div className="table-wrap">
          <table aria-label="Items to review">
            <thead><tr><th>Check</th><th>Item</th><th>What was found</th><th>Finding</th></tr></thead>
            <tbody>
              {flags.map((l) => (
                <tr key={l.id}>
                  <td><Badge tone="warn">{CHECK_LABEL[l.check_code] ?? humanise(l.check_code)}</Badge></td>
                  <td><strong>{l.subject_label}</strong></td>
                  <td>{l.message}</td>
                  <td>{l.finding_status === "open" ? <Badge tone="bad">open</Badge> : <Badge tone="info">{l.finding_resolution_kind ?? l.finding_status}</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {notChecked.length > 0 && <ul className="hint">{notChecked.map((l) => <li key={l.id}><strong>{CHECK_LABEL[l.check_code] ?? l.check_code}</strong>: {l.message}</li>)}</ul>}
    </div>
  );
}

function TieOutGroup({ title, lines }: { title: string; lines: ReconLine[] }) {
  return (
    <>
      <tr className="group-row"><td colSpan={5}><strong>{title}</strong></td></tr>
      {lines.map((l) => (
        <tr key={l.id} className={l.status === "difference" || l.status === "unmapped" ? "bad-row" : ""}>
          <td>{LINE_ITEM_LABEL[l.line_item] ?? humanise(l.line_item)}</td>
          <td className="r"><Money value={l.register_amount} /></td>
          <td className="r"><Money value={l.ledger_amount} /></td>
          <td className="r"><Money value={l.difference} brackets /></td>
          <td>
            <Badge tone={STATUS_TONE[l.status]}>{humanise(l.status)}</Badge>
            {l.message && <div className="small named">{l.message}</div>}
          </td>
        </tr>
      ))}
    </>
  );
}

// ------------------------------------------------------------------------------------------------ findings --------
function FindingsList({ findings, loading, canWrite, onChanged }: { findings: Finding[]; loading: boolean; canWrite: boolean; onChanged: () => void }) {
  const [status, setStatus] = useState<"" | "open" | "resolved">("");
  const shown = findings.filter((f) => !status || f.status === status);
  const open = findings.filter((f) => f.status === "open");
  if (loading) return <Loading what="Loading findings" />;
  return (
    <div className="stack">
      <div className="row wrap">
        <Badge tone={open.length ? "bad" : "ok"}>{open.length} open</Badge>
        <Badge tone="muted">{findings.length - open.length} resolved</Badge>
        <select aria-label="Filter findings" value={status} onChange={(e) => setStatus(e.target.value as "" | "open" | "resolved")}>
          <option value="">All findings</option>
          <option value="open">Open</option>
          <option value="resolved">Resolved</option>
        </select>
      </div>
      {shown.length === 0 && <p className="muted">No findings{status ? ` that are ${status}` : ""}.</p>}
      {shown.map((f) => <FindingItem key={f.id} finding={f} canWrite={canWrite} onChanged={onChanged} />)}
    </div>
  );
}

function FindingItem({ finding: f, canWrite, onChanged }: { finding: Finding; canWrite: boolean; onChanged: () => void }) {
  const [explaining, setExplaining] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const explainable = f.status === "open" && RECON_FINDING_TYPES.has(f.finding_type);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (note.trim().length < 10) return;
    setBusy(true);
    setError(null);
    try {
      await api.resolveFinding(f.id, note.trim());
      setExplaining(false);
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className={`finding ${f.status}`} aria-label={`Finding ${f.id}`}>
      <div className="row wrap">
        <Badge tone={f.severity === "defect" ? "bad" : "warn"}>{f.severity}</Badge>
        <Badge tone="muted">{humanise(f.finding_type)}</Badge>
        {f.status === "open" ? <Badge tone="bad">open</Badge> : <Badge tone={f.resolution_kind === "explained" ? "info" : "ok"}>{f.resolution_kind === "explained" ? "explained" : "fixed"}</Badge>}
        <span className="muted small">#{f.id}</span>
      </div>
      <p>{f.message}</p>
      {f.status === "resolved" && f.resolution_note && <p className="small"><strong>{f.resolution_kind === "explained" ? "Explanation" : "Closed"}:</strong> {f.resolution_note}</p>}
      {explainable && canWrite && !explaining && <button type="button" onClick={() => setExplaining(true)} aria-label={`Explain finding ${f.id}`}>Explain</button>}
      {f.status === "open" && !explainable && <p className="hint">This one is closed by fixing its cause (for example adding the missing justification), not by explaining it.</p>}
      {explaining && (
        <form onSubmit={submit} className="stack inset" aria-label={`Explain finding ${f.id}`}>
          <Field label="Why does this difference exist?" hint="At least a sentence. It is kept with your name and the date, and holds only while the numbers stay the same." error={note.length > 0 && note.trim().length < 10 ? "Write a little more" : undefined}>
            <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} aria-label="Explanation" />
          </Field>
          {error && <Banner tone="bad">{error}</Banner>}
          <div className="row end">
            <button type="button" onClick={() => setExplaining(false)}>Cancel</button>
            <button type="submit" className="primary" disabled={busy || note.trim().length < 10}>{busy ? "Saving..." : "Resolve with this explanation"}</button>
          </div>
        </form>
      )}
    </article>
  );
}
