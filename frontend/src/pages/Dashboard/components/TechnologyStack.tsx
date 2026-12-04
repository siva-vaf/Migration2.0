import TechIcon from "../../../components/ui/TechIcon";
import { classNames } from "../../../utils/classNames";
import type { StackItem } from "../stackModel";

/** One side of a migration: its main technology first, then language and libraries, one per line. */
export default function TechnologyStack({
  side,
  items,
  limit,
  id,
}: {
  side: "source" | "target";
  items: StackItem[];
  /** Lines shown while collapsed; undefined shows all of them. */
  limit?: number;
  id?: string;
}) {
  const shown = limit === undefined ? items : items.slice(0, limit);
  return (
    <div className={classNames("tstack", `tstack-${side}`)} id={id}>
      <span className="tstack-label">{side === "source" ? "Source" : "Target"}</span>
      {items.length === 0 ? (
        <span className="tstack-empty">{side === "source" ? "Detected during the run" : "Proposed during the run"}</span>
      ) : (
        <ul className="tstack-items">
          {shown.map((item, i) => (
            <li key={`${item.text}-${i}`} className={classNames("tstack-item", i === 0 && "tstack-primary")}>
              <span className="tstack-logo" aria-hidden={!item.tech}>
                {item.tech ? <TechIcon name={item.tech} size={i === 0 ? 15 : 13} /> : <span className="tstack-bullet" />}
              </span>
              <span className="tstack-text">
                <span className="tstack-name">{item.name}</span>
                {item.version && <span className="tstack-version">{item.version}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
