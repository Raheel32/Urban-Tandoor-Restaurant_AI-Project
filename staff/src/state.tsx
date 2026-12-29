// What every screen shares: who is logged in, the branch, messages, loading a screen's data and pressing a button.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { ApiError, call, query, type Row } from "./api";
import { printPage } from "./device";

export interface Me {
  user: { username: string | null; name: string; role: string; role_label: string; all_branches: boolean };
  branches: { id: string; name: string }[];
  permissions: string[]; idle_minutes: number; tablet_idle_minutes: number; tips: number[]; sound: boolean; auto_accept: boolean;
}
export interface Message { id: number; tone: "ok" | "bad" | "info"; text: string }
interface Shared {
  me: Me; branch: { id: string; name: string }; version: number; bump: () => void;
  say: (text: string, tone?: Message["tone"]) => void; go: (path: string) => void; frame: Row | null;
}
export const Shared = createContext<Shared>(null as unknown as Shared);
export const useShared = () => useContext(Shared);
export const Messages = createContext<Message[]>([]);
/** The place at the top right of the page where a screen puts its buttons (see Page in ui.tsx). */
export const HeadSlot = createContext<HTMLElement | null>(null);

export function useMay() {
  const { me } = useShared();
  return (...permissions: string[]) => permissions.some((p) => me.permissions.includes(p));
}

/** Loads a screen's data. `every` = seconds until it is asked for again (only while the page is visible). */
export function useScreen<T = Row>(name: string, params: Row = {}, every = 0) {
  const { branch, version } = useShared();
  const [state, set] = useState<{ data: T | null; error: string | null; key: string }>({ data: null, error: null, key: "" });
  const address = `/dash/${branch.id}/screen/${name}${query(params)}`;
  const turn = useRef(0);
  const load = useCallback(async () => {
    const mine = ++turn.current;
    try {
      const data = await call<T>(address);
      if (mine === turn.current) set({ data, error: null, key: address });
    } catch (e) {
      if (mine === turn.current) set((s) => ({ ...s, error: (e as Error).message, key: address }));   // the old numbers stay on screen
    }
  }, [address]);
  useEffect(() => { void load(); }, [load, version]);
  useEffect(() => {
    if (!every) return;
    const again = () => { if (!document.hidden) void load(); };
    const t = setInterval(again, every * 1000);
    document.addEventListener("visibilitychange", again);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", again); };
  }, [load, every]);
  return { data: state.data, error: state.error, busy: state.key !== address, reload: load };
}

/** For buttons: const { act, busy } = useAct();  act("order.status", {...}) shows the answer, prints, and refreshes the screen. */
export function useAct() {
  const { branch, bump, say } = useShared();
  const [busy, setBusy] = useState<string | null>(null);
  const running = useRef(false);
  const act = useCallback(async (name: string, body: Row = {}, id = name): Promise<Row | null> => {
    if (running.current) return null;                      // a second tap while the first is still on its way does nothing
    running.current = true;
    setBusy(id);
    try {
      const r = await call<Row>(`/dash/${branch.id}/do/${name}`, body);
      if (r.message) say(r.message, "ok");
      if (r.print) printPage(r.print.html);
      bump();
      return r;
    } catch (e) {
      say((e as Error).message, "bad");
      if (e instanceof ApiError && [404, 409].includes(e.status)) bump();     // somebody else was faster: show how it is now
      return null;
    } finally {
      running.current = false;
      setBusy(null);
    }
  }, [branch.id, bump, say]);
  return { act, busy };
}
