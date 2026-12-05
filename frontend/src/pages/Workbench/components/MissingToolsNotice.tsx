import Button from "../../../components/ui/Button";

function list(tools: string[]): string {
  return tools.length > 1 ? `${tools.slice(0, -1).join(", ")} and ${tools[tools.length - 1]}` : tools[0];
}

/** Bold notice when the code could not be tested because a tool (Java, Node.js, …) is not installed on the server. */
export default function MissingToolsNotice({ tools, onDownload }: { tools?: string[]; onDownload?: () => void }) {
  if (!tools?.length) return null;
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
      </p>
      {onDownload && (
        <Button variant="primary" icon="download" onClick={onDownload}>
          Download migrated project
        </Button>
      )}
    </div>
  );
}
