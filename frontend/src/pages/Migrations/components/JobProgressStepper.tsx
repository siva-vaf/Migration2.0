import { pipelineSteps } from "../../../config/phaseAndStatusConfig";
import { classNames } from "../../../utils/classNames";
import { humanize, stepIndexForPhase } from "../migrationPresentation";

export default function JobProgressStepper({ phase, progress }: { phase: string; progress: number }) {
  const current = stepIndexForPhase(phase);
  return (
    <div className="job-progress">
      <div className="job-progress-row">
        <span>
          Current phase: <strong>{phase ? humanize(phase) : "queued"}</strong>
        </span>
        <span className="mono">{progress}%</span>
      </div>
      <div className="progress-track">
        <div className="progress-bar" style={{ width: `${Math.min(100, Math.max(0, progress))}%` }} />
      </div>
      <ol className="stepper">
        {pipelineSteps.map((step, i) => (
          <li key={step.key} className={classNames(i < current && "done", i === current && "current")}>
            <span className="stepper-dot" />
            {step.label}
          </li>
        ))}
      </ol>
    </div>
  );
}
