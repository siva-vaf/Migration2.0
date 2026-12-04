// Turns flat file paths into a folder tree for the explorer.

export interface TreeFile<T> {
  type: "file";
  name: string;
  path: string;
  item: T;
}

export interface TreeFolder<T> {
  type: "folder";
  name: string;
  path: string;
  children: TreeNode<T>[];
}

export type TreeNode<T> = TreeFile<T> | TreeFolder<T>;

export function buildFileTree<T extends { path: string }>(items: T[]): TreeNode<T>[] {
  const root: TreeFolder<T> = { type: "folder", name: "", path: "", children: [] };
  const folders = new Map<string, TreeFolder<T>>([["", root]]);

  for (const item of items) {
    const parts = item.path.split("/").filter(Boolean);
    let parent = root;
    parts.slice(0, -1).forEach((part, i) => {
      const path = parts.slice(0, i + 1).join("/");
      let folder = folders.get(path);
      if (!folder) {
        folder = { type: "folder", name: part, path, children: [] };
        folders.set(path, folder);
        parent.children.push(folder);
      }
      parent = folder;
    });
    parent.children.push({ type: "file", name: parts[parts.length - 1] ?? item.path, path: item.path, item });
  }

  const sort = (nodes: TreeNode<T>[]) => {
    nodes.sort((a, b) => (a.type !== b.type ? (a.type === "folder" ? -1 : 1) : a.name.localeCompare(b.name)));
    nodes.forEach((n) => n.type === "folder" && sort(n.children));
  };
  sort(root.children);
  return root.children;
}

/** Common top folder of every path (e.g. "my-app/") so it can be hidden. */
export function commonRoot(paths: string[]): string {
  if (paths.length === 0) return "";
  const first = paths[0].split("/");
  if (first.length < 2) return "";
  const top = `${first[0]}/`;
  return paths.every((p) => p.startsWith(top)) ? top : "";
}
