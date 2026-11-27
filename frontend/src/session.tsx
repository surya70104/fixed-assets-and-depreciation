import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUserId as setApiUser } from "./api";
import type { Entity, Me } from "./types";

export const ROLE_OPTIONS = [
  { id: 1, role: "preparer", label: "Preparer (id 1)" },
  { id: 2, role: "reviewer", label: "Reviewer (id 2)" },
  { id: 3, role: "read_only", label: "Viewer (id 3)" },
] as const;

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
  userId: number;
  setUserId: (id: number) => void;
  me: Me | null;
  meError: string | null;
  canWrite: boolean;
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
  const [userId, setUserIdState] = useState<number>(() => Number(recall("oak.userId")) || 1);
  const [fy, setFyState] = useState<number>(() => Number(recall("oak.fy")) || currentFinancialYear());
  const [entityId, setEntityIdState] = useState<number | null>(() => Number(recall("oak.entityId")) || null);
  const [me, setMe] = useState<Me | null>(null);
  const [meError, setMeError] = useState<string | null>(null);
  const [entities, setEntities] = useState<Entity[]>([]);

  setApiUser(userId); // set synchronously so child effects in this render already send the right header

  useEffect(() => {
    setMe(null);
    setMeError(null);
    api.me().then(setMe, (e: Error) => setMeError(e.message));
  }, [userId]);

  const loadEntities = useCallback(() => {
    api.entities().then(
      (list) => {
        setEntities(list);
        setEntityIdState((current) => (current && list.some((e) => e.id === current) ? current : (list[0]?.id ?? null)));
      },
      () => setEntities([]),
    );
  }, []);
  useEffect(loadEntities, [loadEntities, userId]);

  const value = useMemo<SessionValue>(() => ({
    userId,
    setUserId: (id) => {
      remember("oak.userId", String(id));
      setApiUser(id);
      setUserIdState(id);
    },
    me,
    meError,
    canWrite: me !== null && me.role !== "read_only",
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
  }), [userId, me, meError, entities, entityId, fy, loadEntities]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>");
  return value;
}
