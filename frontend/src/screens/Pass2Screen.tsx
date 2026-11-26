import { Banner } from "../components/ui";
import type { TabKey } from "../components/Tabs";

const PLANS: Partial<Record<TabKey, { title: string; what: string[] }>> = {
  cwip: {
    title: "CWIP",
    what: ["Capital work in progress projects with their ageing buckets (under 1, 1-2, 2-3 and over 3 years).",
      "Suspended projects shown separately.", "The completion schedule for projects that are overdue or over their original cost."],
  },
  outputs: {
    title: "Outputs",
    what: ["The Schedule III PPE note and the CWIP and intangibles ageing.", "The title-deed disclosure and the CARO 3(i) pack.",
      "The deferred tax bridge: book net block against tax written down value, by class."],
  },
};

export default function Pass2Screen({ tab }: { tab: TabKey }) {
  const plan = PLANS[tab];
  return (
    <div className="stack">
      <Banner tone="info" title={`${plan?.title ?? "This screen"} is built in Pass 2`}>
        The register, tax blocks, reconciliation and physical verification are built. This screen arrives in a later Pass 2 stage.
      </Banner>
      {plan && (
        <section className="card">
          <h3>What it will do</h3>
          <ul>{plan.what.map((line) => <li key={line}>{line}</li>)}</ul>
        </section>
      )}
    </div>
  );
}
