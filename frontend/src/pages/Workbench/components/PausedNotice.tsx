import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Button from "../../../components/ui/Button";
import Icon from "../../../components/ui/Icon";
import { useToast } from "../../../context/ToastContext";
import { routePaths } from "../../../routes/routePaths";
import { formatDateTime, formatTimeLeft, formatTimeOfDay } from "../../../utils/formatters";
import { humanize } from "../../Migrations/migrationPresentation";
import { runsApi } from "../../Projects/api/projectsApi";
import type { Run } from "../../Projects/types/projectTypes";

const CHECK_EVERY_MS = 15 * 60_000;

/** Re-render every 30 s so "back in …" counts down. */
function useNow(): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

/**
 * A paused run, as a compact bar: why, when a model is expected back (top-right corner), Resume / Stop.
 * The per-model reasons are behind "Details". Resume continues from the step that did not finish
 * (LangGraph checkpoint), with the primary and fallback model chosen in Settings now. Stop ends the run
 * and keeps the partial results.
 */
export default function PausedNotice({ run, onChange }: { run: Run; onChange: (run: Run) => void }) {
  const pause = run.pause;
  const now = useNow();
  const { showToast } = useToast();
  const [busy, setBusy] = useState<"resume" | "stop" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmStop, setConfirmStop] = useState(false);
  const [open, setOpen] = useState(false);

  const act = async (kind: "resume" | "stop") => {
    setBusy(kind);
    setError(null);
    try {
      const updated = kind === "resume" ? await runsApi.resume(run.id) : await runsApi.stop(run.id);
      onChange(updated);
      showToast(kind === "resume" ? "Run resumed" : "Run stopped; saving the partial results", "success");
    } catch (e) {
      setError((e as Error).message);
      // The server refreshes the model times when they are still out.
      runsApi.get(run.id).then(onChange).catch(() => undefined);
    } finally {
      setBusy(null);
      setConfirmStop(false);
    }
  };

  // Ask the models again now and every 15 minutes, so the times follow the provider, not the moment
  // the run paused. The server answers from its last check if that is less than 15 minutes old.
  const runId = run.id;
  const paused = run.status === "paused" && pause?.kind === "models";
  useEffect(() => {
    if (!paused) return;
    const check = () => runsApi.checkModels(runId).then(onChange).catch(() => undefined);
    check();
    const id = window.setInterval(check, CHECK_EVERY_MS);
    return () => window.clearInterval(id);
  }, [runId, paused]); // eslint-disable-line react-hooks/exhaustive-deps

  const backAt = pause?.available_at ?? null;
  const left = formatTimeLeft(backAt, now);
  const restart = pause?.kind === "restart";
  const models = pause?.models ?? [];

  const when = restart
    ? null
    : backAt
      ? left
        ? `Back at ${formatTimeOfDay(backAt, now)} · in ${left}`
        : "Available now"
      : "Return time not given";

  return (
    <section className="paused" role="status" aria-labelledby="paused-title">
      <div className="paused-bar">
        <Icon name="clock" size={16} />
        <div className="paused-text">
          <strong id="paused-title">
            {restart ? "Paused: the server restarted" : "Paused: no model is available"}
          </strong>
          {pause?.phase && <span className="paused-phase">at {humanize(pause.phase)}</span>}
          <span className="paused-sub">
            {restart
              ? "Resume continues from the last finished step."
              : models.map((m) => `${m.role === "primary" ? "Primary" : "Fallback"} ${m.model}`).join(" · ")}
          </span>
        </div>
        {when && (
          <span className={backAt && !left ? "paused-when ready" : "paused-when"} title={
            pause?.checked_at ? `Models last checked at ${formatTimeOfDay(pause.checked_at, now)}; checked every 15 minutes` : undefined}>
            {when}
          </span>
        )}
      </div>

      <div className="paused-actions">
        {(models.length > 0 || pause) && (
          <button type="button" className="paused-toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Hide details" : "Details"}
          </button>
        )}
        {confirmStop ? (
          <>
            <span className="muted small">Stop and keep the partial results? It cannot be resumed afterwards.</span>
            <Button onClick={() => setConfirmStop(false)} disabled={busy !== null}>
              Keep paused
            </Button>
            <Button variant="danger" onClick={() => act("stop")} disabled={busy !== null}>
              {busy === "stop" ? "Stopping…" : "Stop run"}
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={() => setConfirmStop(true)} disabled={busy !== null}>
              Stop
            </Button>
            <Button variant="primary" icon="play" onClick={() => act("resume")} disabled={busy !== null}>
              {busy === "resume" ? "Checking…" : "Resume"}
            </Button>
          </>
        )}
      </div>

      {open && (
        <div className="paused-details">
          {models.length > 0 && (
            <ul className="paused-models">
              {models.map((m) => {
                const mLeft = formatTimeLeft(m.available_at, now);
                return (
                  <li key={`${m.role}-${m.model}`}>
                    <span className="paused-model">
                      <strong>{m.role === "primary" ? "Primary" : "Fallback"}</strong>
                      <span className="mono">{m.model}</span>
                      <span className="paused-model-when">
                        {m.available_at
                          ? mLeft
                            ? `back at ${formatTimeOfDay(m.available_at, now)} · in ${mLeft}`
                            : "available"
                          : "return time not given"}
                      </span>
                    </span>
                    <span className="paused-reason">{m.reason}</span>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="paused-note">
            Nothing is lost: finished steps and saved model answers are kept. Resume uses the models chosen in{" "}
            <Link to={`${routePaths.settings}?tab=models`}>Settings → AI Models</Link>. Paused since{" "}
            {formatDateTime(pause?.paused_at)}
            {pause?.checked_at && <>; models last checked at {formatTimeOfDay(pause.checked_at, now)}, again every 15 minutes</>}.
          </p>
        </div>
      )}

      {error && (
        <div className="mcard-alert" role="alert">
          <Icon name="alertTriangle" size={15} />
          <span>{error}</span>
        </div>
      )}
    </section>
  );
}
