import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { coalesce } from "./coalesce";

/** Loads when ``key`` changes, and again on ``reload``. Old data stays while reloading. */
export function useLoad<T>(load: () => Promise<T>, key: string) {
  const [state, setState] = useState<{ key: string; data?: T; error?: unknown }>({ key });
  const latest = useRef({ load, key });
  latest.current = { load, key };

  const reload = useMemo(
    () =>
      coalesce(async () => {
        const { load: current, key: forKey } = latest.current;
        try {
          const data = await current();
          if (latest.current.key === forKey) setState({ key: forKey, data });
        } catch (error) {
          if (latest.current.key === forKey) {
            setState((s) => ({ key: forKey, data: s.key === forKey ? s.data : undefined, error }));
          }
        }
      }),
    [],
  );

  useEffect(() => {
    void reload();
  }, [key, reload]);

  const fresh = state.key === key;
  return {
    data: fresh ? state.data : undefined,
    error: fresh ? state.error : undefined,
    reload: useCallback(() => reload(), [reload]),
  };
}
