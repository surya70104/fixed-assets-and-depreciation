// The only place that talks to the backend. Every call sends the X-User-Id header of the default user.
import type {
  Asset, AssetClass, AssetEvent, Basis, BasisName, Block, BlockCompute, BookRow, Entity, EntityBook, EntityRecompute, Finding,
  LedgerRole, Mapping, ReconRun, ReconRunSummary, RuleInfo, TrialBalance,
  ComponentAssessment, ComponentPolicy, ComponentState, ComponentStatus,
  Programme, Treatment, VerificationHistoryEntry, VerificationRecord, VerificationReport,
  AssetBook, RevaluationReport, TitleDeed, TitleDeedReport,
  CwipEvent, CwipReport,
  BasisReviewReport, BasisRevision,
  CaroBenamiEntry, CaroPack, CaroStatus,
  ScheduleIII,
  DeferredTaxBridge, DeferredTaxRate,
  ImpairmentIndicator, ScanRow,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** The app has no sign-in. Every request is made as this one default user, so the change history (who recorded what) keeps
 * working. This is NOT security: the workbench's login has to replace it before the app is shared (see docs/HANDOVER.md). */
export const DEFAULT_USER_ID = 1;

/** FastAPI sends either {"detail": "text"} or {"detail": [{loc, msg}, ...]} - turn both into one readable sentence. */
export function describeError(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: (string | number)[]; msg?: string }) => {
        const field = (d.loc ?? []).filter((p) => p !== "body" && p !== "query").join(".");
        return field ? `${field}: ${d.msg}` : String(d.msg);
      })
      .join("; ");
  }
  return `The server answered ${status}`;
}

function qs(params?: Record<string, string | number | boolean | undefined | null>): string {
  if (!params) return "";
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join("&")}` : "";
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", "X-User-Id": String(DEFAULT_USER_ID) },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the backend. Is it running on port 8000?");
  }
  if (response.status === 204) return undefined as T;
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    /* an empty or non-JSON body */
  }
  if (!response.ok) throw new ApiError(response.status, describeError(payload, response.status));
  return payload as T;
}

/** A file from the backend. A plain link would not carry the user header, so the file is fetched and handed over. */
async function download(path: string): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(path, { headers: { "X-User-Id": String(DEFAULT_USER_ID) } });
  } catch {
    throw new ApiError(0, "Cannot reach the backend. Is it running on port 8000?");
  }
  if (!response.ok) throw new ApiError(response.status, describeError(await response.json().catch(() => null), response.status));
  return response.blob();
}

const get = <T>(path: string, params?: Record<string, string | number | boolean | undefined | null>) => request<T>("GET", path + qs(params));

export const api = {
  entities: () => get<Entity[]>("/api/entities"),
  patchEntity: (id: number, body: { capitalisation_threshold?: string | null; spine_ref?: string | null }) =>
    request<Entity>("PATCH", `/api/entities/${id}`, body),

  rules: (setCode: string, on: string) => get<RuleInfo[]>(`/api/rule-sets/${setCode}/rules`, { on }),

  classes: (entityId: number) => get<AssetClass[]>("/api/asset-classes", { entity_id: entityId }),
  createClass: (body: Record<string, unknown>) => request<AssetClass>("POST", "/api/asset-classes", body),

  assets: (entityId: number) => get<Asset[]>("/api/assets", { entity_id: entityId }),
  asset: (id: number) => get<Asset>(`/api/assets/${id}`),
  registerAsset: (body: Record<string, unknown>) => request<Asset>("POST", "/api/assets", body),
  putBasis: (assetId: number, basis: BasisName, body: Record<string, unknown>) =>
    request<Basis>("PUT", `/api/assets/${assetId}/bases/${basis}`, body),
  setParticulars: (assetId: number, body: { quantity: string | null; location: string | null }) =>
    request<Asset>("PATCH", `/api/assets/${assetId}/particulars`, body),
  splitAsset: (assetId: number, body: Record<string, unknown>) => request<{ asset: Asset; parts: Asset[] }>("POST", `/api/assets/${assetId}/split`, body),
  indicators: (assetId: number) => get<ImpairmentIndicator[]>(`/api/assets/${assetId}/impairment-indicators`),
  recordIndicator: (assetId: number, body: Record<string, unknown>) =>
    request<ImpairmentIndicator>("POST", `/api/assets/${assetId}/impairment-indicators`, body),
  importScans: (programmeId: number, rows: ScanRow[]) =>
    request<{ recorded: number; discrepancies: number }>("POST", `/api/verification/programmes/${programmeId}/scan-results`, { rows }),
  recordComparative: (body: Record<string, unknown>) => request<unknown>("POST", "/api/comparatives", body),
  benamiDocument: (benamiId: number) => download(`/api/caro-benami/${benamiId}/document`),
  events: (assetId: number) => get<AssetEvent[]>(`/api/assets/${assetId}/events`),
  postEvent: (assetId: number, body: Record<string, unknown>) => request<AssetEvent>("POST", `/api/assets/${assetId}/events`, body),
  correctEvent: (eventId: number, body: Record<string, unknown>) => request<AssetEvent>("POST", `/api/events/${eventId}/correct`, body),

  componentStatus: (entityId: number) => get<ComponentStatus>("/api/component-status", { entity_id: entityId }),
  refreshComponents: (entityId: number) => request<ComponentStatus>("POST", `/api/component-status/refresh${qs({ entity_id: entityId })}`),
  componentPolicies: (entityId: number) => get<ComponentPolicy[]>("/api/component-policies", { entity_id: entityId }),
  setComponentPolicy: (body: Record<string, unknown>) => request<ComponentPolicy>("POST", "/api/component-policies", body),
  assessComponents: (assetId: number, body: { state: ComponentState; basis: string | null }) =>
    request<ComponentAssessment>("POST", `/api/assets/${assetId}/component-assessment`, body),
  componentHistory: (assetId: number) => get<ComponentAssessment[]>(`/api/assets/${assetId}/component-assessments`),

  programmes: (entityId: number) => get<Programme[]>("/api/verification/programmes", { entity_id: entityId }),
  createProgramme: (body: Record<string, unknown>) => request<Programme>("POST", "/api/verification/programmes", body),
  deleteProgramme: (id: number) => request<void>("DELETE", `/api/verification/programmes/${id}`),
  verificationReport: (id: number) => get<VerificationReport>(`/api/verification/programmes/${id}`),
  recheckProgramme: (id: number) => request<VerificationReport>("POST", `/api/verification/programmes/${id}/recheck`),
  addVerificationAssets: (id: number, body: { asset_ids: number[]; planned_by: string | null }) =>
    request<{ added: number }>("POST", `/api/verification/programmes/${id}/items`, body),
  removeVerificationItem: (itemId: number) => request<void>("DELETE", `/api/verification/items/${itemId}`),
  recordVerification: (itemId: number, body: Record<string, unknown>) =>
    request<VerificationRecord>("POST", `/api/verification/items/${itemId}/verifications`, body),
  recordTreatment: (itemId: number, body: Record<string, unknown>) =>
    request<Treatment>("POST", `/api/verification/items/${itemId}/treatments`, body),
  verificationHistory: (itemId: number) => get<VerificationHistoryEntry[]>(`/api/verification/items/${itemId}/history`),

  assetBook: (assetId: number, fy: number) => get<AssetBook>(`/api/assets/${assetId}/book-depreciation`, { fy_start_year: fy }),
  revaluationReport: (entityId: number, fy: number, basis: BasisName) =>
    get<RevaluationReport>("/api/revaluation-report", { entity_id: entityId, fy_start_year: fy, basis }),
  titleDeedReport: (entityId: number, fy: number, basis: BasisName) =>
    get<TitleDeedReport>("/api/title-deeds", { entity_id: entityId, fy_start_year: fy, basis }),
  titleDeedHistory: (assetId: number) => get<TitleDeed[]>(`/api/assets/${assetId}/title-deeds`),
  recordTitleDeed: (assetId: number, body: Record<string, unknown>) => request<TitleDeed>("POST", `/api/assets/${assetId}/title-deed`, body),
  patchClass: (id: number, body: { is_immovable: boolean }) => request<AssetClass>("PATCH", `/api/asset-classes/${id}`, body),

  cwipReport: (entityId: number, fy: number) => get<CwipReport>("/api/cwip", { entity_id: entityId, fy_start_year: fy }),
  createCwip: (body: Record<string, unknown>) => request<unknown>("POST", "/api/cwip", body),
  deleteCwip: (id: number) => request<void>("DELETE", `/api/cwip/${id}`),
  recheckCwip: (entityId: number, fy: number) => request<CwipReport>("POST", `/api/cwip/recheck${qs({ entity_id: entityId, fy_start_year: fy })}`),
  cwipEvents: (id: number) => get<CwipEvent[]>(`/api/cwip/${id}/events`),
  recordCwipEvent: (id: number, body: Record<string, unknown>) => request<CwipEvent>("POST", `/api/cwip/${id}/events`, body),
  correctCwipEvent: (eventId: number, body: Record<string, unknown>) => request<CwipEvent>("POST", `/api/cwip-events/${eventId}/correct`, body),

  basisRevisions: (assetId: number) => get<BasisRevision[]>(`/api/assets/${assetId}/basis-revisions`),
  basisReviews: (entityId: number, fy: number) => get<BasisReviewReport>("/api/basis-reviews", { entity_id: entityId, fy_start_year: fy }),
  recordBasisReview: (body: Record<string, unknown>) => request<BasisReviewReport>("POST", "/api/basis-reviews", body),
  recheckBasisReviews: (entityId: number, fy: number) =>
    request<BasisReviewReport>("POST", `/api/basis-reviews/recheck${qs({ entity_id: entityId, fy_start_year: fy })}`),

  deferredTax: (entityId: number, fy: number, basis: BasisName | null) =>
    get<DeferredTaxBridge>("/api/deferred-tax", { entity_id: entityId, fy_start_year: fy, basis }),
  recordDeferredTaxRate: (body: { entity_id: number; fy_start_year: number; rate_pct: string; reason: string }) =>
    request<DeferredTaxRate>("POST", "/api/deferred-tax-rates", body),
  scheduleIII: (entityId: number, fy: number, basis: BasisName | null) =>
    get<ScheduleIII>("/api/schedule-iii", { entity_id: entityId, fy_start_year: fy, basis }),
  caroPack: (entityId: number, fy: number, basis: BasisName | null) =>
    get<CaroPack>("/api/caro-pack", { entity_id: entityId, fy_start_year: fy, basis }),
  setCaroStatus: (entityId: number, body: { caro_status: CaroStatus; caro_basis: string | null }) =>
    request<Entity>("PUT", `/api/entities/${entityId}/caro-status`, body),
  recordBenami: (body: Record<string, unknown>) => request<CaroBenamiEntry>("POST", "/api/caro-benami", body),

  bookDepreciation: (entityId: number, fy: number) =>
    get<EntityBook & { rows: BookRow[] }>("/api/book-depreciation", { entity_id: entityId, fy_start_year: fy }),

  blocks: (entityId: number, taxYear: number) => get<Block[]>("/api/blocks", { entity_id: entityId, tax_year_start: taxYear }),
  createBlock: (body: Record<string, unknown>) => request<Block>("POST", "/api/blocks", body),
  computeBlock: (id: number) => request<BlockCompute>("POST", `/api/blocks/${id}/compute`),
  drilldown: (id: number) => get<BlockCompute>(`/api/blocks/${id}/drilldown`),
  recomputeYear: (entityId: number, taxYear: number) =>
    request<EntityRecompute>("POST", `/api/blocks/recompute${qs({ entity_id: entityId, tax_year_start: taxYear })}`),

  findings: (entityId: number, params?: { status?: string; finding_type?: string }) =>
    get<Finding[]>("/api/findings", { entity_id: entityId, ...params }),
  resolveFinding: (id: number, note: string) => request<Finding>("POST", `/api/findings/${id}/resolve`, { note }),

  trialBalance: (entityId: number, fy: number) => get<TrialBalance>("/api/spine/trial-balance", { entity_id: entityId, fy_start_year: fy }),
  mappings: (entityId: number) => get<Mapping[]>("/api/ledger-mappings", { entity_id: entityId }),
  putMapping: (body: { entity_id: number; account_code: string; role: LedgerRole; asset_class_id: number | null; account_name?: string }) =>
    request<Mapping>("PUT", "/api/ledger-mappings", body),
  deleteMapping: (id: number) => request<void>("DELETE", `/api/ledger-mappings/${id}`),
  runReconciliation: (body: { entity_id: number; fy_start_year: number; basis: BasisName }) =>
    request<ReconRun>("POST", "/api/reconciliations/run", body),
  reconRuns: (entityId: number, fy: number, basis: BasisName) =>
    get<ReconRunSummary[]>("/api/reconciliations", { entity_id: entityId, fy_start_year: fy, basis }),
  reconRun: (id: number) => get<ReconRun>(`/api/reconciliations/${id}`),
};
