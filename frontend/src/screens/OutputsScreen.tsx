import { useState } from "react";
import CaroPack from "./CaroPack";
import DeferredTaxBridge from "./DeferredTaxBridge";
import ScheduleIIINote from "./ScheduleIIINote";

const OUTPUTS = [{ key: "schedule_iii", label: "Schedule III note" }, { key: "caro", label: "CARO 3(i) pack" }, { key: "deferred_tax", label: "Deferred tax bridge" }] as const;

/** Screen 6: the three outputs. */
export default function OutputsScreen() {
  const [output, setOutput] = useState<(typeof OUTPUTS)[number]["key"]>("schedule_iii");
  return (
    <div className="stack">
      <div className="seg" role="group" aria-label="Choose an output">
        {OUTPUTS.map((o) => (
          <button key={o.key} type="button" className={output === o.key ? "on" : ""} aria-pressed={output === o.key} onClick={() => setOutput(o.key)}>{o.label}</button>
        ))}
      </div>
      {output === "schedule_iii" && <ScheduleIIINote />}
      {output === "caro" && <CaroPack />}
      {output === "deferred_tax" && <DeferredTaxBridge />}
    </div>
  );
}
