import Icon from "../../../components/ui/Icon";
import TechIcon, { techForStack } from "../../../components/ui/TechIcon";

function Stack({ text }: { text: string }) {
  if (!text) return <span className="stack-empty">Auto-detected</span>;
  const tech = techForStack(text);
  return (
    <span className="stack-item" title={text}>
      {tech && (
        <span className="stack-logo">
          <TechIcon name={tech} size={13} />
        </span>
      )}
      <span className="stack-text">{text}</span>
    </span>
  );
}

/** Source → target, as the user entered them (empty = left for the pipeline to detect or propose). */
export default function StackFlow({ source, target }: { source: string; target: string }) {
  return (
    <span className="stack-flow-row">
      <Stack text={source} />
      <Icon name="arrowRight" size={13} className="stack-arrow" />
      <Stack text={target} />
    </span>
  );
}
