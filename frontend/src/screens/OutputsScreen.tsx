import { useState } from "react";
import { Banner } from "../components/ui";
import CaroPack from "./CaroPack";
import ScheduleIIINote from "./ScheduleIIINote";

const OUTPUTS = [{ key: "schedule_iii", label: "Schedule III note" }, { key: "caro", label: "CARO 3(i) pack" }] as const;

/** Screen 6. The deferred tax bridge is added in a later stage. */
export default function OutputsScreen() {
  const [output, setOutput] = useState<(typeof OUTPUTS)[number]["key"]>("schedule_iii");
  return (
    <div className="stack">
      <Banner tone="info" title="Outputs: the Schedule III note and the CARO 3(i) pack">The deferred tax bridge is not built yet.</Banner>
      <div className="seg" role="group" aria-label="Choose an output">
        {OUTPUTS.map((o) => (
          <button key={o.key} type="button" className={output === o.key ? "on" : ""} aria-pressed={output === o.key} onClick={() => setOutput(o.key)}>{o.label}</button>
        ))}
      </div>
      {output === "schedule_iii" ? <ScheduleIIINote /> : <CaroPack />}
    </div>
  );
}
