import { useMemo, useState } from "react";
import { api } from "../api";
import { Banner, Field } from "../components/ui";
import type { Programme } from "../types";
import { OPTIONAL_COLUMNS, parseScanCsv, REQUIRED_COLUMNS } from "./scanCsv";

/** Import scanned verification results for a programme: all rows are recorded, or none. */
export default function ScanImport({ programme, onDone }: { programme: Programme; onDone: () => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ recorded: number; discrepancies: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const parsed = useMemo(() => parseScanCsv(text), [text]);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      setResult(await api.importScans(programme.id, parsed.rows));
      setText("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (result) {
    return (
      <div className="stack">
        <Banner tone="ok" title={`${result.recorded} scanned result(s) recorded`}>
          {result.discrepancies > 0 ? `Discrepancies recorded: ${result.discrepancies}. For each, decide whether it is material and record what was done.` : "None differs from the register."}
        </Banner>
        <div className="row end"><button type="button" className="primary" onClick={onDone}>Done</button></div>
      </div>
    );
  }
  return (
    <div className="stack">
      <p>Choose a CSV file, or paste its text. The first line names the columns: <code>{REQUIRED_COLUMNS.join(",")}</code>. Optional: <code>{OPTIONAL_COLUMNS.join(",")}</code>.</p>
      <p className="hint">The app reads the text your scanner or count sheet produces. It does not read barcodes or pictures itself. Where a row differs from the register, a discrepancy is recorded; whether it matters is left for you. Assets that already have a record are refused.</p>
      <Field label="CSV file">
        <input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void file.text().then(setText);
        }} />
      </Field>
      <Field label="Scanned results (CSV text)"><textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} aria-label="Scanned results" /></Field>
      {parsed.problems.length > 0 && <ul className="hint problems">{parsed.problems.slice(0, 10).map((p) => <li key={p}>{p}</li>)}</ul>}
      {parsed.rows.length > 0 && <p>{parsed.rows.length} row(s) read. Records are permanent.</p>}
      {error && <Banner tone="bad" title="The backend refused the import">{error}</Banner>}
      <div className="row end"><button type="button" className="primary" disabled={!parsed.rows.length || busy} onClick={send}>{busy ? "Importing..." : `Import ${parsed.rows.length} row(s)`}</button></div>
    </div>
  );
}
