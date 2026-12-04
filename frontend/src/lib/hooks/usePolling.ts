import { useEffect, useRef } from "react";

/**
 * Calls `task` now and then every `intervalMs` while `enabled`.
 * The next call is scheduled only after the previous one finished, so calls never overlap.
 */
export function usePolling(task: () => Promise<void> | void, intervalMs: number, enabled = true): void {
  const taskRef = useRef(task);
  taskRef.current = task;

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const tick = async () => {
      try {
        await taskRef.current();
      } finally {
        if (!cancelled) timer = setTimeout(tick, intervalMs);
      }
    };
    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [intervalMs, enabled]);
}
