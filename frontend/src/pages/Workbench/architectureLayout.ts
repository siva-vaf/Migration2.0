// Layered ("flow") layout for the architecture diagram, left to right in import order:
// a file is placed one column right of the files that import it. Lines that skip columns get
// waypoints in the columns between, so they run through the gaps instead of behind other boxes.

export const NODE_W = 196;
export const NODE_H = 66;
const COL_GAP = 84;
const ROW_GAP = 14;
const WAY_H = 10;
const PAD = 16;

export interface LayoutNode {
  id: string;
  x: number;
  y: number;
}

export interface LayoutEdge {
  source: string;
  target: string;
  d: string;
}

export interface Layout {
  nodes: Map<string, LayoutNode>;
  edges: LayoutEdge[];
  /** Files with no import to or from another file, laid out separately. */
  loose: string[];
  width: number;
  height: number;
}

interface Slot {
  id: string;
  dummy: boolean;
  rank: number;
  order: number;
  y: number;
}

/** Longest path from the files nobody imports; import cycles are cut where they close. */
function ranks(ids: string[], out: Map<string, string[]>): Map<string, number> {
  const incoming = new Map(ids.map((id) => [id, 0]));
  const back = new Set<string>();
  const state = new Map<string, 1 | 2>();
  const visit = (id: string) => {
    state.set(id, 1);
    for (const t of out.get(id) ?? []) {
      if (state.get(t) === 1) back.add(`${id}>${t}`);
      else if (!state.has(t)) visit(t);
    }
    state.set(id, 2);
  };
  ids.forEach((id) => !state.has(id) && visit(id));
  for (const id of ids)
    for (const t of out.get(id) ?? [])
      if (!back.has(`${id}>${t}`)) incoming.set(t, (incoming.get(t) ?? 0) + 1);

  const rank = new Map(ids.map((id) => [id, 0]));
  const queue = ids.filter((id) => incoming.get(id) === 0);
  while (queue.length) {
    const id = queue.shift()!;
    for (const t of out.get(id) ?? []) {
      if (back.has(`${id}>${t}`)) continue;
      rank.set(t, Math.max(rank.get(t)!, rank.get(id)! + 1));
      incoming.set(t, incoming.get(t)! - 1);
      if (incoming.get(t) === 0) queue.push(t);
    }
  }
  return rank;
}

export function layoutGraph(
  ids: string[],
  edges: { source: string; target: string }[],
): Layout {
  const known = new Set(ids);
  const list = edges.filter(
    (e) => known.has(e.source) && known.has(e.target) && e.source !== e.target,
  );
  const linked = new Set(list.flatMap((e) => [e.source, e.target]));
  const placed = ids.filter((id) => linked.has(id));
  const loose = ids.filter((id) => !linked.has(id));

  const out = new Map<string, string[]>();
  for (const e of list)
    out.set(e.source, [...(out.get(e.source) ?? []), e.target]);
  const rank = ranks(placed, out);

  // Slots per column: real files plus waypoints of lines passing through.
  const columns: Slot[][] = [];
  const slots = new Map<string, Slot>();
  const add = (id: string, r: number, dummy: boolean) => {
    const slot = { id, dummy, rank: r, order: 0, y: 0 };
    (columns[r] ??= []).push(slot);
    slots.set(id, slot);
    return slot;
  };
  placed.forEach((id) => add(id, rank.get(id)!, false));
  const chains = list.map((e) => {
    const [a, b] = [rank.get(e.source)!, rank.get(e.target)!];
    const step = b > a ? 1 : -1;
    const chain = [e.source];
    for (let r = a + step; r !== b && Math.abs(b - a) > 1; r += step)
      chain.push(add(`~${e.source}>${e.target}@${r}`, r, true).id);
    chain.push(e.target);
    return { edge: e, chain };
  });

  // Order each column by the average position of its neighbours (a few sweeps both ways).
  const neighbours = new Map<string, string[]>();
  for (const { chain } of chains)
    for (let i = 0; i + 1 < chain.length; i++) {
      neighbours.set(chain[i], [
        ...(neighbours.get(chain[i]) ?? []),
        chain[i + 1],
      ]);
      neighbours.set(chain[i + 1], [
        ...(neighbours.get(chain[i + 1]) ?? []),
        chain[i],
      ]);
    }
  columns.forEach((col) => col.forEach((s, i) => (s.order = i)));
  for (let sweep = 0; sweep < 6; sweep++) {
    const order =
      sweep % 2 === 0
        ? columns.map((_, i) => i)
        : columns.map((_, i) => columns.length - 1 - i);
    for (const r of order) {
      const col = columns[r];
      if (!col) continue;
      const side = sweep % 2 === 0 ? -1 : 1;
      const score = (s: Slot) => {
        const near = (neighbours.get(s.id) ?? [])
          .map((n) => slots.get(n)!)
          .filter((n) => n.rank === r + side);
        return near.length
          ? near.reduce((sum, n) => sum + n.order, 0) / near.length
          : s.order;
      };
      col
        .sort((a, b) => score(a) - score(b) || a.order - b.order)
        .forEach((s, i) => (s.order = i));
    }
  }

  // Coordinates.
  let height = 0;
  for (const col of columns) {
    let y = PAD;
    for (const s of col ?? []) {
      s.y = y;
      y += (s.dummy ? WAY_H : NODE_H) + ROW_GAP;
    }
    height = Math.max(height, y);
  }
  // Centre shorter columns so the flow reads as one shape.
  for (const col of columns) {
    if (!col?.length) continue;
    const last = col[col.length - 1];
    const used = last.y + (last.dummy ? WAY_H : NODE_H) + ROW_GAP;
    const shift = (height - used) / 2;
    col.forEach((s) => (s.y += shift));
  }
  const xOf = (r: number) => PAD + r * (NODE_W + COL_GAP);
  const nodes = new Map<string, LayoutNode>();
  for (const s of slots.values())
    if (!s.dummy) nodes.set(s.id, { id: s.id, x: xOf(s.rank), y: s.y });

  const edgePaths: LayoutEdge[] = chains.map(({ edge, chain }) => {
    const [first, last] = [
      slots.get(chain[0])!,
      slots.get(chain[chain.length - 1])!,
    ];
    const forward = last.rank > first.rank;
    const mid = (s: Slot) => s.y + (s.dummy ? WAY_H : NODE_H) / 2;
    if (first.rank === last.rank) {
      // Same column (only in import cycles): loop around the right side.
      const x = xOf(first.rank) + NODE_W;
      return {
        ...edge,
        d: `M${x},${mid(first)} C${x + 40},${mid(first)} ${x + 40},${mid(last)} ${x},${mid(last)}`,
      };
    }
    const points = chain.map((id, i) => {
      const s = slots.get(id)!;
      const left = xOf(s.rank);
      if (i === 0) return [forward ? left + NODE_W : left, mid(s)];
      if (i === chain.length - 1)
        return [forward ? left : left + NODE_W, mid(s)];
      return [left + NODE_W / 2, mid(s)];
    });
    let d = `M${points[0][0]},${points[0][1]}`;
    for (let i = 1; i < points.length; i++) {
      const [px, py] = points[i - 1];
      const [x, y] = points[i];
      const c = (x - px) / 2;
      d += ` C${px + c},${py} ${x - c},${y} ${x},${y}`;
    }
    return { ...edge, d };
  });

  return {
    nodes,
    edges: edgePaths,
    loose,
    width: xOf(Math.max(columns.length - 1, 0)) + NODE_W + PAD,
    height: Math.max(height, PAD),
  };
}
