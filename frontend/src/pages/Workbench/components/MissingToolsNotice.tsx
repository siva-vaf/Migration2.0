import { useState } from "react";
import Button from "../../../components/ui/Button";
import { useToast } from "../../../context/ToastContext";
import { runsApi } from "../../Projects/api/projectsApi";
import { safeFileName, saveFile } from "../reportExport";

/** Written by the backend (app/reporting.py MANUAL_GUIDE_NAME) when a tool is missing on the server. */
export const MANUAL_GUIDE = "manual_testing_guide.md";

function list(tools: string[]): string {
  return tools.length > 1 ? `${tools.slice(0, -1).join(", ")} and ${tools[tools.length - 1]}` : tools[0];
}

/**
 * Bold notice when the code could not be tested because a tool (Java, Node.js, …) is not installed on the
 * server, with the migrated code and the testing guide the AI wrote for this project to download.
 */
export default function MissingToolsNotice({
  tools,
  runId,
  projectName,
  hasGuide,
  onDownload,
}: {
  tools?: string[];
  runId: string;
  projectName: string;
  hasGuide: boolean;
  onDownload?: () => void;
}) {
  const { showToast } = useToast();
  const [busy, setBusy] = useState(false);
  if (!tools?.length) return null;

  const downloadGuide = async () => {
    setBusy(true);
    try {
      const text = await runsApi.document(runId, MANUAL_GUIDE);
      saveFile(`${safeFileName(projectName)}_${MANUAL_GUIDE}`, text, "text/markdown;charset=utf-8");
    } catch (e) {
      showToast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="alert alert-warn missing-tools" role="alert">
      <p className="missing-tools-title">
        <strong>
          {list(tools)} {tools.length > 1 ? "are" : "is"} not available on the server.
        </strong>
      </p>
      <p>
        <strong>Download the code to your machine and test it manually.</strong> The code was migrated, but it could not
        be built or tested here.
        {hasGuide &&
          " The testing guide was written for this project: what to install, how to build and run the tests, and what to check by hand."}
      </p>
      <div className="missing-tools-actions">
        {onDownload && (
          <Button variant="primary" icon="download" onClick={onDownload}>
            Download migrated project
          </Button>
        )}
        {hasGuide && (
          <Button icon="doc" onClick={downloadGuide} disabled={busy}>
            {busy ? "Preparing…" : "Download testing guide"}
          </Button>
        )}
      </div>
    </div>
  );
}
