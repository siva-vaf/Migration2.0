// Line diff (Myers O(ND)) and side-by-side rows for the diff viewer.

export type DiffOp = { type: "equal" | "insert" | "delete"; text: string };

const MAX_EDIT_DISTANCE = 4000;

function myers(a: string[], b: string[]): DiffOp[] | null {
  const n = a.length;
  const m = b.length;
  const max = Math.min(n + m, MAX_EDIT_DISTANCE);
  const offset = max + 1;
  const v = new Int32Array(2 * max + 3);
  const trace: Int32Array[] = [];

  for (let d = 0; d <= max; d++) {
    trace.push(v.slice(offset - d - 1, offset + d + 2)); // k in [-d-1, d+1]
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && v[offset + k - 1] < v[offset + k + 1]) ? v[offset + k + 1] : v[offset + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) {
        x++;
        y++;
      }
      v[offset + k] = x;
      if (x >= n && y >= m) return backtrack(a, b, trace, d);
    }
  }
  return null; // too different: the caller shows a full replacement
}

function backtrack(a: string[], b: string[], trace: Int32Array[], dEnd: number): DiffOp[] {
  const ops: DiffOp[] = [];
  let x = a.length;
  let y = b.length;
  for (let d = dEnd; d >= 0; d--) {
    const row = trace[d];
    const at = (k: number) => row[k + d + 1];
    const k = x - y;
    const prevK = k === -d || (k !== d && at(k - 1) < at(k + 1)) ? k + 1 : k - 1;
    const prevX = d === 0 ? 0 : at(prevK);
    const prevY = d === 0 ? 0 : prevX - prevK;
    while (x > prevX && y > prevY) {
      ops.push({ type: "equal", text: a[x - 1] });
      x--;
      y--;
    }
    if (d > 0) {
      if (x === prevX) ops.push({ type: "insert", text: b[y - 1] });
      else ops.push({ type: "delete", text: a[x - 1] });
    }
    x = prevX;
    y = prevY;
  }
  return ops.reverse();
}

export function splitLines(text: string | null | undefined): string[] {
  if (!text) return [];
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

export function diffLines(before: string[], after: string[]): DiffOp[] {
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start++;
  let endA = before.length;
  let endB = after.length;
  while (endA > start && endB > start && before[endA - 1] === after[endB - 1]) {
    endA--;
    endB--;
  }
  const head: DiffOp[] = before.slice(0, start).map((text) => ({ type: "equal", text }));
  const tail: DiffOp[] = before.slice(endA).map((text) => ({ type: "equal", text }));
  const midA = before.slice(start, endA);
  const midB = after.slice(start, endB);
  const middle = myers(midA, midB) ?? [
    ...midA.map((text): DiffOp => ({ type: "delete", text })),
    ...midB.map((text): DiffOp => ({ type: "insert", text })),
  ];
  return [...head, ...middle, ...tail];
}

export interface SideCell {
  no: number;
  text: string;
}

export type SideRow =
  | { kind: "equal" | "change" | "delete" | "insert"; left?: SideCell; right?: SideCell }
  | { kind: "skip"; count: number; from: number };

/** Pairs deletions with insertions so changed lines sit side by side. */
export function sideBySide(ops: DiffOp[]): Extract<SideRow, { left?: SideCell }>[] {
  const rows: Extract<SideRow, { left?: SideCell }>[] = [];
  let l = 1;
  let r = 1;
  let i = 0;
  while (i < ops.length) {
    if (ops[i].type === "equal") {
      rows.push({ kind: "equal", left: { no: l++, text: ops[i].text }, right: { no: r++, text: ops[i].text } });
      i++;
      continue;
    }
    const dels: string[] = [];
    const ins: string[] = [];
    while (i < ops.length && ops[i].type !== "equal") {
      (ops[i].type === "delete" ? dels : ins).push(ops[i].text);
      i++;
    }
    for (let j = 0; j < Math.max(dels.length, ins.length); j++) {
      const left = j < dels.length ? { no: l++, text: dels[j] } : undefined;
      const right = j < ins.length ? { no: r++, text: ins[j] } : undefined;
      rows.push({ kind: left && right ? "change" : left ? "delete" : "insert", left, right });
    }
  }
  return rows;
}

/** Folds long runs of unchanged rows, keeping `context` rows around each change. */
export function foldUnchanged(rows: Extract<SideRow, { left?: SideCell }>[], context = 3): SideRow[] {
  const keep = new Array(rows.length).fill(false);
  rows.forEach((row, i) => {
    if (row.kind !== "equal") for (let j = Math.max(0, i - context); j <= Math.min(rows.length - 1, i + context); j++) keep[j] = true;
  });
  const out: SideRow[] = [];
  let i = 0;
  while (i < rows.length) {
    if (keep[i]) {
      out.push(rows[i++]);
      continue;
    }
    const from = i;
    while (i < rows.length && !keep[i]) i++;
    out.push({ kind: "skip", count: i - from, from });
  }
  return out;
}
