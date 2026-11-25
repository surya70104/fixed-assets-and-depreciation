import { useMemo, useState } from "react";
import { api } from "../api";
import { Badge, Banner, Drawer, ErrorBanner, Loading, Money } from "../components/ui";
import { CATEGORY_LABEL, COMPONENT_LABEL } from "../format";
import { useAsync } from "../hooks";
import { sumAmounts } from "../money";
import { useSession } from "../session";
import type { Asset, AssetClass, BookRow } from "../types";
import AssetDetail from "./AssetDetail";
import AssetForm from "./AssetForm";
import ClassForm from "./ClassForm";

type DrawerState = null | { kind: "class" } | { kind: "asset" } | { kind: "detail"; assetId: number };

interface Cells {
  sch?: BookRow;
  ind?: BookRow;
}

export default function RegisterScreen() {
  const { entityId, fy, canWrite } = useSession();
  const classes = useAsync(() => (entityId ? api.classes(entityId) : Promise.resolve([] as AssetClass[])), [entityId]);
  const assets = useAsync(() => (entityId ? api.assets(entityId) : Promise.resolve([] as Asset[])), [entityId]);
  const book = useAsync(() => (entityId ? api.bookDepreciation(entityId, fy) : Promise.resolve(null)), [entityId, fy]);

  const [classFilter, setClassFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [locationFilter, setLocationFilter] = useState("");
  const [search, setSearch] = useState("");
  const [grouped, setGrouped] = useState(true);
  const [drawer, setDrawer] = useState<DrawerState>(null);

  const classById = useMemo(() => new Map((classes.data ?? []).map((c) => [c.id, c])), [classes.data]);
  const cells = useMemo(() => {
    const map = new Map<number, Cells>();
    for (const row of book.data?.rows ?? []) {
      const entry = map.get(row.asset_id) ?? {};
      if (row.basis === "schedule_ii") entry.sch = row;
      else if (row.basis === "ind_as") entry.ind = row;
      else if (row.error) entry.sch = row; // an asset that could not be computed is shown on the first basis
      map.set(row.asset_id, entry);
    }
    return map;
  }, [book.data]);

  const locations = useMemo(() => [...new Set((assets.data ?? []).map((a) => a.location ?? ""))].sort(), [assets.data]);
  const visible = useMemo(() => (assets.data ?? []).filter((a) => {
    if (classFilter && String(a.asset_class_id) !== classFilter) return false;
    if (categoryFilter && a.asset_category !== categoryFilter) return false;
    if (locationFilter === "__none__" ? a.location : locationFilter && a.location !== locationFilter) return false;
    if (search && !`${a.code} ${a.description}`.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  }), [assets.data, classFilter, categoryFilter, locationFilter, search]);

  const groups = useMemo(() => {
    if (!grouped) return [{ key: "all", title: "", assets: visible }];
    const byClass = new Map<number, Asset[]>();
    for (const a of visible) byClass.set(a.asset_class_id, [...(byClass.get(a.asset_class_id) ?? []), a]);
    return [...byClass.entries()]
      .sort(([x], [y]) => (classById.get(x)?.code ?? "").localeCompare(classById.get(y)?.code ?? ""))
      .map(([id, list]) => ({ key: String(id), title: `${classById.get(id)?.code ?? "?"} – ${classById.get(id)?.name ?? ""}`, assets: list }));
  }, [visible, grouped, classById]);

  const reloadAll = () => { assets.reload(); book.reload(); classes.reload(); };
  const loading = classes.loading && !classes.data;
  const errors = [classes.error, assets.error, book.error].filter(Boolean) as Error[];

  return (
    <div className="stack">
      <div className="toolbar">
        <div className="filters" role="group" aria-label="Filters">
          <select aria-label="Filter by asset class" value={classFilter} onChange={(e) => setClassFilter(e.target.value)}>
            <option value="">All classes</option>
            {(classes.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.code} {"–"} {c.name}</option>)}
          </select>
          <select aria-label="Filter by category" value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)}>
            <option value="">All categories</option>
            <option value="ppe">PPE</option>
            <option value="intangible">Intangible</option>
            <option value="rou">ROU</option>
          </select>
          <select aria-label="Filter by location" value={locationFilter} onChange={(e) => setLocationFilter(e.target.value)}>
            <option value="">All locations</option>
            {locations.map((l) => <option key={l || "none"} value={l === "" ? "__none__" : l}>{l || "(no location)"}</option>)}
          </select>
          <input aria-label="Search assets" placeholder="Search code or description" value={search} onChange={(e) => setSearch(e.target.value)} />
          <label className="check"><input type="checkbox" checked={grouped} onChange={(e) => setGrouped(e.target.checked)} /> Group by class</label>
        </div>
        <div className="row">
          <button type="button" onClick={() => setDrawer({ kind: "class" })} disabled={!canWrite || !entityId} title={canWrite ? undefined : "Your role is read only"}>+ Asset class</button>
          <button type="button" className="primary" onClick={() => setDrawer({ kind: "asset" })} disabled={!canWrite || !entityId || (classes.data ?? []).length === 0}
            title={canWrite ? ((classes.data ?? []).length === 0 ? "Create an asset class first" : undefined) : "Your role is read only"}>+ Register asset</button>
        </div>
      </div>

      {errors.map((e, i) => <ErrorBanner key={i} error={e} />)}
      {!canWrite && <Banner tone="info">You are signed in as a viewer: you can look at everything but not change it.</Banner>}
      {!entityId && <Banner tone="info" title="No entity yet">Create an entity (for example with the demo seed command) and it will appear in the top bar.</Banner>}
      {loading ? <Loading what="Loading the register" /> : (
        <>
          {book.data && book.data.assets_with_errors > 0 && (
            <Banner tone="warn" title={`${book.data.assets_with_errors} asset(s) could not be depreciated`}>
              Their cells show "error". Open the asset to see why (usually a basis with no useful life).
            </Banner>
          )}
          <div className="table-wrap">
            <table className="register" aria-label="Asset register">
              <thead>
                <tr>
                  <th rowSpan={2}>Asset</th><th rowSpan={2}>Category</th><th rowSpan={2}>Location</th><th rowSpan={2} className="r">Cost</th>
                  <th colSpan={2} className="c group-sch">Schedule II</th><th colSpan={2} className="c group-ind">Ind AS</th>
                  <th rowSpan={2}>Tax block class</th><th rowSpan={2}>Component</th><th rowSpan={2} className="c">Findings</th>
                </tr>
                <tr><th className="r">Charge {book.data?.rows[0]?.line?.fy_label ?? ""}</th><th className="r">Closing WDV</th><th className="r">Charge</th><th className="r">Closing WDV</th></tr>
              </thead>
              <tbody>
                {visible.length === 0 && <tr><td colSpan={11} className="muted empty">{(assets.data ?? []).length === 0 ? "No assets yet. Register one, or run the demo seed command." : "No assets match these filters."}</td></tr>}
                {groups.map((g) => (
                  <GroupRows key={g.key} title={g.title} assets={g.assets} cells={cells} onOpen={(id) => setDrawer({ kind: "detail", assetId: id })} />
                ))}
              </tbody>
            </table>
          </div>
          <p className="hint">
            Charge and closing WDV are the books depreciation for {book.data?.fy_label ?? "the selected year"}, worked out from each asset's events. The tax column is only the link to the
            asset's block: the income-tax written down value lives on the Blocks screen, never on the asset.
          </p>
        </>
      )}

      {drawer?.kind === "class" && (
        <Drawer title="New asset class" onClose={() => setDrawer(null)}><ClassForm onDone={() => { setDrawer(null); reloadAll(); }} /></Drawer>
      )}
      {drawer?.kind === "asset" && (
        <Drawer title="Register an asset" onClose={() => setDrawer(null)} wide>
          <AssetForm classes={classes.data ?? []} onChanged={reloadAll} onClose={() => setDrawer(null)} />
        </Drawer>
      )}
      {drawer?.kind === "detail" && (
        <Drawer title="Asset detail" onClose={() => setDrawer(null)} wide>
          <AssetDetail assetId={drawer.assetId} onChanged={reloadAll} />
        </Drawer>
      )}
    </div>
  );
}

function GroupRows({ title, assets, cells, onOpen }: { title: string; assets: Asset[]; cells: Map<number, Cells>; onOpen: (id: number) => void }) {
  const lineOf = (id: number, which: "sch" | "ind") => cells.get(id)?.[which]?.line ?? null;
  return (
    <>
      {title && (
        <tr className="group-row">
          <td colSpan={3}><strong>{title}</strong> <span className="muted">{assets.length} asset{assets.length === 1 ? "" : "s"}</span></td>
          <td className="r"><Money value={sumAmounts(assets.map((a) => a.cost))} /></td>
          <td className="r"><Money value={sumAmounts(assets.map((a) => lineOf(a.id, "sch")?.charge))} /></td>
          <td className="r"><Money value={sumAmounts(assets.map((a) => lineOf(a.id, "sch")?.closing_wdv))} /></td>
          <td className="r"><Money value={sumAmounts(assets.map((a) => lineOf(a.id, "ind")?.charge))} /></td>
          <td className="r"><Money value={sumAmounts(assets.map((a) => lineOf(a.id, "ind")?.closing_wdv))} /></td>
          <td colSpan={3} />
        </tr>
      )}
      {assets.map((a) => {
        const c = cells.get(a.id) ?? {};
        const error = c.sch?.error ?? c.ind?.error ?? null;
        return (
          <tr key={a.id} className={a.disposed_on ? "disposed" : ""}>
            <td>
              <button type="button" className="link strong" onClick={() => onOpen(a.id)} aria-label={`Open ${a.code}`}>{a.code}</button>
              <div className="small muted">{a.description}</div>
            </td>
            <td><Badge tone="info">{CATEGORY_LABEL[a.asset_category]}</Badge></td>
            <td>{a.location ?? "–"}</td>
            <td className="r"><Money value={a.cost} /></td>
            {error ? <td colSpan={4} className="c"><Badge tone="bad" title={error}>error</Badge> <span className="small muted">{error}</span></td> : (
              <>
                <td className="r"><Money value={c.sch?.line?.charge} /></td><td className="r"><Money value={c.sch?.line?.closing_wdv} /></td>
                <td className="r"><Money value={c.ind?.line?.charge} /></td><td className="r"><Money value={c.ind?.line?.closing_wdv} /></td>
              </>
            )}
            <td>{a.block_class_code ? <Badge tone="muted" title="The asset's link to its income-tax block. The tax value lives on the block, not here.">{a.block_class_code}</Badge> : <span className="muted">{"–"}</span>}</td>
            <td><Badge tone={a.component_state === "not_assessed" ? "warn" : "ok"}>{COMPONENT_LABEL[a.component_state]}</Badge></td>
            <td className="c">{a.open_findings > 0 ? <Badge tone="bad" title="Open findings">{a.open_findings}</Badge> : <span className="muted">0</span>}</td>
          </tr>
        );
      })}
    </>
  );
}
