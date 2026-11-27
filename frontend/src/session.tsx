import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "./api";
import type { Entity } from "./types";

const FIRST_YEAR = 2025;

/** The financial year (April to March) a date falls in: 2026 means 2026-27. */
export function currentFinancialYear(today: Date = new Date()): number {
  return today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
}
export function financialYears(today: Date = new Date()): number[] {
  const last = Math.max(currentFinancialYear(today), FIRST_YEAR + 1);
  return Array.from({ length: last - FIRST_YEAR + 1 }, (_, i) => FIRST_YEAR + i);
}

interface SessionValue {
  loadError: string | null; // the companies could not be loaded: usually the backend is not running
  entities: Entity[];
  entity: Entity | null;
  entityId: number | null;
  setEntityId: (id: number) => void;
  reloadEntities: () => void;
  fy: number;
  setFy: (year: number) => void;
}

const SessionContext = createContext<SessionValue | null>(null);

function remember(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage may be blocked: the app still works, it just forgets next time */
  }
}
function recall(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [fy, setFyState] = useState<number>(() => Number(recall("oak.fy")) || currentFinancialYear());
  const [entityId, setEntityIdState] = useState<number | null>(() => Number(recall("oak.entityId")) || null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);

  const loadEntities = useCallback(() => {
    api.entities().then(
      (list) => {
        setLoadError(null);
        setEntities(list);
        setEntityIdState((current) => (current && list.some((e) => e.id === current) ? current : (list[0]?.id ?? null)));
      },
      (e: Error) => {
        setEntities([]);
        setLoadError(e.message);
      },
    );
  }, []);
  useEffect(loadEntities, [loadEntities]);

  const value = useMemo<SessionValue>(() => ({
    loadError,
    entities,
    entity: entities.find((e) => e.id === entityId) ?? null,
    entityId,
    setEntityId: (id) => {
      remember("oak.entityId", String(id));
      setEntityIdState(id);
    },
    reloadEntities: loadEntities,
    fy,
    setFy: (year) => {
      remember("oak.fy", String(year));
      setFyState(year);
    },
  }), [loadError, entities, entityId, fy, loadEntities]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>");
  return value;
}
