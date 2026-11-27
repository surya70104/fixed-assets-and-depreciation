export type TabKey = "register" | "blocks" | "reconciliation" | "verification" | "cwip" | "outputs";

export const TABS: { key: TabKey; label: string; number: number }[] = [
  { key: "register", label: "Register", number: 1 },
  { key: "blocks", label: "Blocks", number: 2 },
  { key: "reconciliation", label: "Reconciliation", number: 3 },
  { key: "verification", label: "Verification", number: 4 },
  { key: "cwip", label: "CWIP", number: 5 },
  { key: "outputs", label: "Outputs", number: 6 },
];

export default function Tabs({ active, onChange }: { active: TabKey; onChange: (key: TabKey) => void }) {
  return (
    <nav className="tabs" aria-label="Screens">
      {TABS.map((t) => (
        <button
          key={t.key}
          type="button"
          className={`tab ${active === t.key ? "active" : ""}`}
          aria-current={active === t.key ? "page" : undefined}
          onClick={() => onChange(t.key)}
        >
          <span className="tab-no">{t.number}</span>
          {t.label}
        </button>
      ))}
    </nav>
  );
}
