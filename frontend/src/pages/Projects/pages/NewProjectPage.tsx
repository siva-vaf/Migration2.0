import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import Button from "../../../components/ui/Button";
import Card from "../../../components/ui/Card";
import { Alert, LoadingState } from "../../../components/ui/FeedbackStates";
import { FileField, TextField } from "../../../components/ui/FormFields";
import { MAX_REPAIR_ITERATIONS } from "../../../config/aiModelSourceOptions";
import { useToast } from "../../../context/ToastContext";
import { workbenchPath } from "../../../routes/routePaths";
import { useEditorPreferencesStore } from "../../../store/editorPreferencesStore";
import { useProjectsStore } from "../../../store/projectsStore";
import { classNames } from "../../../utils/classNames";
import { settingsApi } from "../../Settings/api/settingsApi";
import type { ModelSlots } from "../../Settings/types/settingsTypes";
import { projectsApi } from "../api/projectsApi";
import RunOptionsFields from "../components/RunOptionsFields";
import type { NewProjectFields, StartRunOptions } from "../types/projectTypes";

const MAX_ZIP_MB = 200;
const MAX_PDF_MB = 25;
const EMPTY: NewProjectFields = { name: "", description: "", migration_type: "", source_stack: "", target_stack: "" };
const EXAMPLES = ["Flask to FastAPI", "Django 3.2 to Django 5.2", "Express (JavaScript) to NestJS", "Java 8 to Java 21"];

type Errors = Partial<Record<keyof NewProjectFields | "zip" | "pdf", string>>;

function validate(fields: NewProjectFields, zip: File | null, pdf: File | null): Errors {
  const errors: Errors = {};
  if (!fields.name.trim()) errors.name = "Give the project a name";
  if (!fields.migration_type.trim()) errors.migration_type = "Describe the migration, e.g. Flask to FastAPI";
  if (!zip) errors.zip = "Choose the project ZIP";
  else if (!zip.name.toLowerCase().endsWith(".zip")) errors.zip = "Must be a .zip file";
  else if (zip.size > MAX_ZIP_MB * 1024 * 1024) errors.zip = `Larger than ${MAX_ZIP_MB} MB`;
  if (pdf && !pdf.name.toLowerCase().endsWith(".pdf")) errors.pdf = "Must be a .pdf file";
  else if (pdf && pdf.size > MAX_PDF_MB * 1024 * 1024) errors.pdf = `Larger than ${MAX_PDF_MB} MB`;
  return errors;
}

export default function NewProjectPage() {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const defaultRepairs = useEditorPreferencesStore((s) => s.defaultRepairIterations);
  const [step, setStep] = useState<1 | 2>(1);
  const [fields, setFields] = useState<NewProjectFields>(EMPTY);
  const [zip, setZip] = useState<File | null>(null);
  const [pdf, setPdf] = useState<File | null>(null);
  const [errors, setErrors] = useState<Errors>({});
  const [slots, setSlots] = useState<ModelSlots | null>(null);
  const [options, setOptions] = useState<StartRunOptions>({
    model_slot: "primary",
    use_fallback: true,
    max_repair_iterations: Math.min(defaultRepairs, MAX_REPAIR_ITERATIONS),
  });
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const busy = busyLabel !== null;
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    settingsApi
      .runSlots()
      .then((s) => {
        setSlots(s);
        if (!s.primary && s.secondary) setOptions((o) => ({ ...o, model_slot: "secondary" }));
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const set = (key: keyof NewProjectFields) => (e: { target: { value: string } }) =>
    setFields((f) => ({ ...f, [key]: e.target.value }));

  const next = (e: FormEvent) => {
    e.preventDefault();
    const found = validate(fields, zip, pdf);
    setErrors(found);
    if (Object.keys(found).length === 0) setStep(2);
  };

  const create = async (startNow: boolean) => {
    if (!zip) return;
    setBusyLabel("Uploading project…");
    setError(null);
    let projectId: string | null = null;
    try {
      const project = await projectsApi.create(fields, zip, pdf);
      projectId = project.id;
      useProjectsStore.getState().upsert(project);
      if (!startNow) {
        showToast("Project created", "success");
        navigate(workbenchPath(project.id, "studio"));
        return;
      }
      setBusyLabel("Checking the model key…");
      const run = await projectsApi.startRun(project.id, options);
      showToast("Migration started", "success");
      useProjectsStore.getState().refresh();
      navigate(workbenchPath(project.id, "pipeline", run.id));
    } catch (e) {
      if (projectId) {
        // The project exists; the run could not start (e.g. the model check failed).
        showToast(`Project created, but the run did not start: ${(e as Error).message}`, "error");
        navigate(workbenchPath(projectId, "studio"));
      } else {
        setError((e as Error).message);
      }
    } finally {
      setBusyLabel(null);
    }
  };

  const canRun = !!slots && !!(slots.primary || slots.secondary) && !!slots[options.model_slot];

  return (
    <div className="page page-narrow">
      <div className="page-head">
        <div>
          <h1>New project</h1>
          <p className="muted">Upload the code to migrate, then choose the model that runs the pipeline.</p>
        </div>
      </div>

      <ol className="wizard-steps">
        <li className={classNames(step === 1 && "current", step > 1 && "done")}>
          <span>1</span> Project & files
        </li>
        <li className={classNames(step === 2 && "current")}>
          <span>2</span> Model & run
        </li>
      </ol>

      {error && <Alert>{error}</Alert>}

      {step === 1 ? (
        <form onSubmit={next} noValidate>
          <Card title="Project">
            <div className="form-stack">
              <TextField label="Project name" required maxLength={100} value={fields.name} onChange={set("name")} error={errors.name} />
              <TextField
                label="Migration"
                required
                maxLength={300}
                list="migration-examples"
                placeholder="e.g. Flask to FastAPI"
                value={fields.migration_type}
                onChange={set("migration_type")}
                error={errors.migration_type}
                hint="What should the code be migrated from and to?"
              />
              <datalist id="migration-examples">
                {EXAMPLES.map((x) => (
                  <option key={x} value={x} />
                ))}
              </datalist>
              <div className="grid-2">
                <TextField
                  label="Source stack"
                  placeholder="e.g. Python 3.9 / Flask 2"
                  maxLength={300}
                  value={fields.source_stack}
                  onChange={set("source_stack")}
                  hint="Optional, detected automatically"
                />
                <TextField
                  label="Target stack"
                  placeholder="e.g. Python 3.12 / FastAPI"
                  maxLength={300}
                  value={fields.target_stack}
                  onChange={set("target_stack")}
                  hint="Optional, proposed by the architecture step"
                />
              </div>
              <label className="field">
                <span className="field-label">Description</span>
                <textarea rows={3} maxLength={4000} value={fields.description} onChange={set("description")} />
              </label>
            </div>
          </Card>
          <Card title="Files">
            <div className="grid-2">
              <FileField
                label="Project archive (.zip)"
                accept=".zip,application/zip"
                required
                file={zip}
                onChange={setZip}
                error={errors.zip}
                hint={`The source code, including its tests. Up to ${MAX_ZIP_MB} MB.`}
              />
              <FileField
                label="Technical document (.pdf)"
                accept=".pdf,application/pdf"
                file={pdf}
                onChange={setPdf}
                error={errors.pdf}
                hint="Optional migration guidelines the agents follow."
              />
            </div>
          </Card>
          <div className="form-actions">
            <Button variant="primary" type="submit" icon="chevronRight">
              Continue
            </Button>
          </div>
        </form>
      ) : (
        <>
          <Card title="Model">
            {slots ? <RunOptionsFields slots={slots} value={options} onChange={setOptions} /> : <LoadingState />}
          </Card>
          <Card title="Summary">
            <dl className="summary-list">
              <dt>Project</dt>
              <dd>{fields.name}</dd>
              <dt>Migration</dt>
              <dd>{fields.migration_type}</dd>
              <dt>Archive</dt>
              <dd className="mono">{zip?.name}</dd>
              <dt>Document</dt>
              <dd className="mono">{pdf?.name ?? "none"}</dd>
            </dl>
          </Card>
          <div className="form-actions spread">
            <Button icon="chevronLeft" onClick={() => setStep(1)} disabled={busy}>
              Back
            </Button>
            <div className="page-actions">
              <Button onClick={() => create(false)} disabled={busy}>
                Create without running
              </Button>
              <Button variant="primary" icon="play" onClick={() => create(true)} disabled={busy || !canRun}>
                {busyLabel ?? "Create & start migration"}
              </Button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
