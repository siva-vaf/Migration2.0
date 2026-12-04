// Turns a project's free-text stacks ("Python 3.11 / Flask 3") into structured lines for the
// project cards, and tells a version upgrade from a framework migration. Everything here is derived
// from what the user entered (source_stack, target_stack, migration_type); nothing is invented.
import { techForStack, type TechName } from "../../components/ui/TechIcon";
import type { Project } from "../Projects/types/projectTypes";

export type StackRole = "framework" | "language" | "other";

export interface StackItem {
  /** The text as entered, e.g. "Django REST Framework 3.14". */
  text: string;
  name: string;
  version: string;
  tech: TechName | null;
  role: StackRole;
}

export type MigrationKind = "version_upgrade" | "framework_migration";

export interface Transformation {
  source: StackItem[];
  target: StackItem[];
  /** null when the stacks do not say clearly which of the two it is. */
  kind: MigrationKind | null;
}

const LANGUAGES = new Set<TechName>(["python", "java", "kotlin", "javascript", "typescript", "php", "ruby", "go", "rust", "node", "dotnet"]);
const ROLE_ORDER: Record<StackRole, number> = { framework: 0, language: 1, other: 2 };

/** "/", ",", ";", "|", "+" (not "C++"), new lines, and " & ", " and ", " with " between spaces. */
const SEPARATOR = /\s*(?:[/,;|\n]|(?<!\+)\+(?!\+))\s*|\s+(?:&|and|with)\s+/i;
/** A trailing version: "3", "3.11", "5.2 LTS", "v20.1.0", "8.x". */
const VERSION = /^(.+?)\s+v?(\d[\w.*+-]*(?:\s+LTS)?)$/i;

function parseItem(text: string): Omit<StackItem, "role"> {
  const m = text.match(VERSION);
  return { text, name: m ? m[1] : text, version: m ? m[2] : "", tech: techForStack(text) };
}

/** The parts of one stack: frameworks first, then languages and runtimes, then everything else. */
export function parseStack(text: string): StackItem[] {
  const seen = new Set<TechName>();
  const items = text
    // "Express (JavaScript)": a bracketed technology is a part of its own; "(LTS)" stays put.
    .replace(/\s*\(([^()]+)\)/g, (whole, inner: string) => (techForStack(inner) ? ` / ${inner}` : whole))
    .split(SEPARATOR)
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part): StackItem => {
      const item = parseItem(part);
      let role: StackRole = "other";
      // The first part naming a technology is that technology; later ones ("Django REST Framework"
      // after "Django", "Flask-SQLAlchemy" after "Flask") are its libraries.
      if (item.tech && !seen.has(item.tech)) {
        seen.add(item.tech);
        role = LANGUAGES.has(item.tech) ? "language" : "framework";
      }
      return { ...item, role };
    });
  return items.map((item, i) => [item, i] as const).sort((a, b) => ROLE_ORDER[a[0].role] - ROLE_ORDER[b[0].role] || a[1] - b[1]).map(([item]) => item);
}

/** "Flask to FastAPI", "Upgrade Django 3.2 to 5.2" -> the two sides, or null. */
function splitDescription(migrationType: string): [string, string] | null {
  const m = migrationType
    .trim()
    .match(/^(?:(?:upgrade|migrate|migration|convert|port|move)\s+(?:from\s+)?)?(.+?)\s+(?:to|into|→|->|=>)\s+(.+)$/i);
  if (!m) return null;
  let [, from, to] = m;
  // "Django 3.2 to 5.2": the target names only a version, so it is the same technology.
  if (/^v?\d/.test(to)) {
    const first = parseStack(from)[0];
    if (first) to = `${first.name} ${to}`;
  }
  return [from, to];
}

function primary(items: StackItem[], role: StackRole): TechName | null {
  return items.find((i) => i.role === role)?.tech ?? null;
}

/** Same main framework (or, without frameworks, the same language) on both sides: a version upgrade. */
export function classify(source: StackItem[], target: StackItem[]): MigrationKind | null {
  const fromFw = primary(source, "framework");
  const toFw = primary(target, "framework");
  if (fromFw && toFw) return fromFw === toFw ? "version_upgrade" : "framework_migration";
  if (fromFw || toFw) return null;
  const fromLang = primary(source, "language");
  const toLang = primary(target, "language");
  return fromLang && fromLang === toLang ? "version_upgrade" : null;
}

/** The project's stacks as entered; a side left empty falls back to the migration description. */
export function transformationOf(project: Pick<Project, "source_stack" | "target_stack" | "migration_type">): Transformation {
  const described = splitDescription(project.migration_type);
  const source = parseStack(project.source_stack.trim() || described?.[0] || "");
  const target = parseStack(project.target_stack.trim() || described?.[1] || "");
  return { source, target, kind: classify(source, target) };
}

export const KIND_LABEL: Record<MigrationKind, string> = {
  version_upgrade: "Version upgrade",
  framework_migration: "Framework migration",
};
