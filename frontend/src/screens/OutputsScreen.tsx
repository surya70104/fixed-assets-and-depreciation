import { useState } from "react";
import { fmtDate, fyLabel } from "../format";
import { useSession } from "../session";
import { todayIso } from "./ComponentThresholds";
import CaroPack from "./CaroPack";
import DeferredTaxBridge from "./DeferredTaxBridge";
import ScheduleIIINote from "./ScheduleIIINote";

const OUTPUTS = [{ key: "schedule_iii", label: "Schedule III note" }, { key: "caro", label: "CARO 3(i) pack" }, { key: "deferred_tax", label: "Deferred tax bridge" }] as const;

/** Screen 6: the three outputs. */
export default function OutputsScreen() {
  const [output, setOutput] = useState<(typeof OUTPUTS)[number]["key"]>("schedule_iii");
  const { entity, fy } = useSession();
  return (
    <div className="stack">
      <div className="print-only" data-testid="print-heading">
        <h2>{entity?.name}</h2>
        <p>{OUTPUTS.find((o) => o.key === output)?.label}, financial year {fyLabel(fy)}. Draft from the app's records, printed on {fmtDate(todayIso())}. Not signed off.</p>
      </div>
      <div className="toolbar no-print">
      <div className="seg" role="group" aria-label="Choose an output">
        {OUTPUTS.map((o) => (
          <button key={o.key} type="button" className={output === o.key ? "on" : ""} aria-pressed={output === o.key} onClick={() => setOutput(o.key)}>{o.label}</button>
        ))}
      </div>
      <button type="button" onClick={() => window.print()}>Print or save as PDF</button>
      </div>
      {output === "schedule_iii" && <ScheduleIIINote />}
      {output === "caro" && <CaroPack />}
      {output === "deferred_tax" && <DeferredTaxBridge />}
    </div>
  );
}
