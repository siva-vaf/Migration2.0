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
 * A paused run: why, when each model is expected back, and Resume / Stop.
 * Resume continues from the step that did not finish (LangGraph checkpoint), with the primary and
 * fallback model chosen in Settings now. Stop ends the run and keeps the partial results.
 */
export default function PausedNotice({ run, onChange }: { run: Run; onChange: (run: Run) => void }) {
  const pause = run.pause;
  const now = useNow();
  const { showToast } = useToast();
  const [busy, setBusy] = useState<"resume" | "stop" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmStop, setConfirmStop] = useState(false);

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

  const backAt = pause?.available_at ?? null;
  const left = formatTimeLeft(backAt, now);
  const restart = pause?.kind === "restart";

  return (
    <section className="paused" role="status" aria-labelledby="paused-title">
      <div className="paused-head">
        <span className="paused-icon" aria-hidden>
          <Icon name="clock" size={20} />
        </span>
        <div>
          <h3 id="paused-title">
            {restart ? "Paused: the server restarted" : "Paused: no model is available"}
            {pause?.phase && <span className="paused-phase">at {humanize(pause.phase)}</span>}
          </h3>
          <p>
            {restart
              ? "The run was interrupted. Resume it to continue from the last finished step."
              : backAt
                ? left
                  ? <>A model should be back at <strong>{formatTimeOfDay(backAt, now)}</strong> (in {left}).</>
                  : <>A model should be available again now (since {formatTimeOfDay(backAt, now)}).</>
                : "The providers did not say when the models are back. Try Resume later, or choose another model in Settings."}
          </p>
        </div>
      </div>

      {pause && pause.models.length > 0 && (
        <ul className="paused-models">
          {pause.models.map((m) => {
            const mLeft = formatTimeLeft(m.available_at, now);
            return (
              <li key={`${m.role}-${m.model}`}>
                <span className="paused-model">
                  <strong>{m.role === "primary" ? "Primary" : "Fallback"}</strong>
                  <span className="mono">{m.model}</span>
                </span>
                <span className="paused-when">
                  {m.available_at
                    ? mLeft
                      ? `back at ${formatTimeOfDay(m.available_at, now)} · in ${mLeft}`
                      : `should be back (since ${formatTimeOfDay(m.available_at, now)})`
                    : "return time not given"}
                </span>
                <span className="paused-reason">{m.reason}</span>
              </li>
            );
          })}
        </ul>
      )}

      <p className="paused-note">
        <Icon name="info" size={13} />
        <span>
          Nothing is lost: the finished steps and the model answers of the unfinished step are saved. Resume uses your
          current primary and fallback model from{" "}
          <Link to={`${routePaths.settings}?tab=models`}>Settings → AI Models</Link>, so you can also switch to another
          model and resume now. Paused since {formatDateTime(pause?.paused_at)}.
        </span>
      </p>

      {error && (
        <div className="mcard-alert" role="alert">
          <Icon name="alertTriangle" size={15} />
          <span>{error}</span>
        </div>
      )}

      <div className="paused-actions">
        {confirmStop ? (
          <>
            <span className="muted small">Stop the run and keep the partial results? It cannot be resumed afterwards.</span>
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
              Stop and keep partial results
            </Button>
            <Button variant="primary" icon="play" onClick={() => act("resume")} disabled={busy !== null}>
              {busy === "resume" ? "Checking the models…" : "Resume"}
            </Button>
          </>
        )}
      </div>
    </section>
  );
}
