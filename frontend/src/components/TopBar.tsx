import { financialYears, ROLE_OPTIONS, useSession } from "../session";
import { fyLabel } from "../format";

export default function TopBar() {
  const { userId, setUserId, me, meError, entities, entityId, setEntityId, fy, setFy } = useSession();
  return (
    <header className="topbar">
      <div className="brand">
        <strong>OAK Audit</strong>
        <span>Fixed Assets &amp; Depreciation</span>
      </div>
      <div className="controls">
        <label>
          <span>Role</span>
          <select aria-label="Role" value={userId} onChange={(e) => setUserId(Number(e.target.value))}>
            {ROLE_OPTIONS.map((r) => <option key={r.id} value={r.id}>{r.label}</option>)}
          </select>
        </label>
        <label>
          <span>Entity</span>
          <select aria-label="Entity" value={entityId ?? ""} onChange={(e) => setEntityId(Number(e.target.value))} disabled={entities.length === 0}>
            {entities.length === 0 && <option value="">No entities</option>}
            {entities.map((e) => <option key={e.id} value={e.id}>{e.code} {"–"} {e.name}</option>)}
          </select>
        </label>
        <label>
          <span>Financial year</span>
          <select aria-label="Financial year" value={fy} onChange={(e) => setFy(Number(e.target.value))}>
            {financialYears().map((y) => <option key={y} value={y}>{fyLabel(y)}</option>)}
          </select>
        </label>
        <div className={`who ${meError ? "bad" : ""}`} aria-live="polite">
          {meError ? meError : me ? `${me.name} · ${me.role === "read_only" ? "read only" : me.role}` : "Signing in..."}
        </div>
      </div>
    </header>
  );
}
