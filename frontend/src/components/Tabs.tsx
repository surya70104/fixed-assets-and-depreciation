export type TabKey = "register" | "blocks" | "reconciliation" | "verification" | "cwip" | "outputs";

export const TABS: { key: TabKey; label: string; pass: 1 | 2; number: number; built?: boolean }[] = [
  { key: "register", label: "Register", pass: 1, number: 1 },
  { key: "blocks", label: "Blocks", pass: 1, number: 2 },
  { key: "reconciliation", label: "Reconciliation", pass: 1, number: 3 },
  { key: "verification", label: "Verification", pass: 2, number: 4, built: true },
  { key: "cwip", label: "CWIP", pass: 2, number: 5, built: true },
  { key: "outputs", label: "Outputs", pass: 2, number: 6 },
];

export default function Tabs({ active, onChange }: { active: TabKey; onChange: (key: TabKey) => void }) {
  return (
    <nav className="tabs" aria-label="Screens">
      {TABS.map((t) => (
        <button
          key={t.key}
          type="button"
          className={`tab ${active === t.key ? "active" : ""} ${t.pass === 2 && !t.built ? "pass2" : ""}`}
          aria-current={active === t.key ? "page" : undefined}
          onClick={() => onChange(t.key)}
        >
          <span className="tab-no">{t.number}</span>
          {t.label}
          {t.pass === 2 && !t.built && <span className="pass-tag" title="Built in Pass 2">Pass 2</span>}
        </button>
      ))}
    </nav>
  );
}
