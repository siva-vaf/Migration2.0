import { useMemo, useState } from "react";
import Icon from "../../../components/ui/Icon";
import { buildFileTree, type TreeNode } from "../../../lib/fileTree";
import { classNames } from "../../../utils/classNames";
import type { FileChangeKind } from "../../Projects/types/projectTypes";
import { fileChangeMeta } from "../workbenchPresentation";

export interface ExplorerItem {
  path: string;
  change?: FileChangeKind;
}

interface Props {
  items: ExplorerItem[];
  selected: string | null;
  onSelect: (path: string) => void;
  /** Prefix hidden from the displayed tree (e.g. a single top folder). */
  stripPrefix?: string;
}

export default function FileExplorer({ items, selected, onSelect, stripPrefix = "" }: Props) {
  const [filter, setFilter] = useState("");
  const [closed, setClosed] = useState<Set<string>>(new Set());

  const tree = useMemo(() => {
    const q = filter.trim().toLowerCase();
    const shown = items
      .filter((i) => !q || i.path.toLowerCase().includes(q))
      .map((i) => ({ ...i, display: i.path.slice(stripPrefix.length) }));
    return buildFileTree(shown.map((i) => ({ ...i, path: i.display, original: i.path })));
  }, [items, filter, stripPrefix]);

  const toggle = (path: string) =>
    setClosed((s) => {
      const next = new Set(s);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });

  const render = (nodes: TreeNode<ExplorerItem & { original: string }>[], depth: number) =>
    nodes.map((node) => {
      if (node.type === "folder") {
        const open = !closed.has(node.path) || !!filter;
        return (
          <li key={`d:${node.path}`}>
            <button className="tree-row" style={{ paddingLeft: 8 + depth * 14 }} onClick={() => toggle(node.path)}>
              <Icon name={open ? "chevronDown" : "chevronRight"} size={13} />
              <Icon name={open ? "folderOpen" : "folder"} size={14} className="tree-folder-icon" />
              <span className="tree-name">{node.name}</span>
            </button>
            {open && <ul>{render(node.children, depth + 1)}</ul>}
          </li>
        );
      }
      const meta = node.item.change ? fileChangeMeta[node.item.change] : null;
      return (
        <li key={`f:${node.item.original}`}>
          <button
            className={classNames("tree-row", selected === node.item.original && "on", node.item.change === "deleted" && "tree-deleted")}
            style={{ paddingLeft: 22 + depth * 14 }}
            onClick={() => onSelect(node.item.original)}
            title={node.item.original}
          >
            <Icon name="file" size={14} />
            <span className="tree-name">{node.name}</span>
            {meta?.letter && <span className={`tree-change tone-${meta.tone}`}>{meta.letter}</span>}
          </button>
        </li>
      );
    });

  return (
    <div className="explorer">
      <label className="search-box search-box-sm">
        <Icon name="search" size={14} />
        <input placeholder="Filter files" value={filter} onChange={(e) => setFilter(e.target.value)} />
      </label>
      <ul className="tree">{tree.length ? render(tree, 0) : <li className="muted small tree-empty">No files</li>}</ul>
    </div>
  );
}
