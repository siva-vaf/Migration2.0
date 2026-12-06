import { useEffect, useState } from "react";
import Button from "../../../components/ui/Button";
import { Alert, LoadingState } from "../../../components/ui/FeedbackStates";
import Modal from "../../../components/ui/Modal";
import { MAX_REPAIR_ITERATIONS } from "../../../config/aiModelSourceOptions";
import { useEditorPreferencesStore } from "../../../store/editorPreferencesStore";
import { projectsApi } from "../../Projects/api/projectsApi";
import RunOptionsFields from "../../Projects/components/RunOptionsFields";
import type { RunSummary, StartRunOptions } from "../../Projects/types/projectTypes";
import { settingsApi } from "../../Settings/api/settingsApi";
import type { ModelSlots } from "../../Settings/types/settingsTypes";

interface Props {
  open: boolean;
  projectId: string;
  onClose: () => void;
  onStarted: (run: RunSummary) => void;
}

export default function StartRunModal({ open, projectId, onClose, onStarted }: Props) {
  const defaultRepairs = useEditorPreferencesStore((s) => s.defaultRepairIterations);
  const [slots, setSlots] = useState<ModelSlots | null>(null);
  const [options, setOptions] = useState<StartRunOptions>({
    model_slot: "primary",
    use_fallback: true,
    max_repair_iterations: Math.min(defaultRepairs, MAX_REPAIR_ITERATIONS),
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    settingsApi
      .runSlots()
      .then((s) => {
        setSlots(s);
        if (!s.primary && s.secondary) setOptions((o) => ({ ...o, model_slot: "secondary" }));
      })
      .catch((e: Error) => setError(e.message));
  }, [open]);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      onStarted(await projectsApi.startRun(projectId, options));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      title="Start a migration run"
      onClose={onClose}
      wide
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" icon="play" onClick={start} disabled={busy || !slots?.[options.model_slot]}>
            {busy ? "Checking model…" : "Start"}
          </Button>
        </>
      }
    >
      {error && <Alert>{error}</Alert>}
      {slots ? <RunOptionsFields slots={slots} value={options} onChange={setOptions} /> : <LoadingState />}
    </Modal>
  );
}
