// Syntax highlighting (highlight.js) split into per-line HTML, so the line-numbered code viewer
// and the side-by-side diff can colour every line, including multi-line strings and comments.
import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import csharp from "highlight.js/lib/languages/csharp";
import css from "highlight.js/lib/languages/css";
import dockerfile from "highlight.js/lib/languages/dockerfile";
import go from "highlight.js/lib/languages/go";
import ini from "highlight.js/lib/languages/ini";
import java from "highlight.js/lib/languages/java";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import kotlin from "highlight.js/lib/languages/kotlin";
import markdown from "highlight.js/lib/languages/markdown";
import php from "highlight.js/lib/languages/php";
import python from "highlight.js/lib/languages/python";
import ruby from "highlight.js/lib/languages/ruby";
import rust from "highlight.js/lib/languages/rust";
import scss from "highlight.js/lib/languages/scss";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";

const LANGUAGES = {
  bash, csharp, css, dockerfile, go, ini, java, javascript, json, kotlin, markdown, php, python, ruby, rust, scss, sql,
  typescript, xml, yaml,
};
Object.entries(LANGUAGES).forEach(([name, lang]) => hljs.registerLanguage(name, lang));

const BY_EXTENSION: Record<string, keyof typeof LANGUAGES> = {
  py: "python", pyi: "python", js: "javascript", jsx: "javascript", mjs: "javascript", cjs: "javascript",
  ts: "typescript", tsx: "typescript", java: "java", kt: "kotlin", kts: "kotlin", cs: "csharp", go: "go", rb: "ruby",
  php: "php", rs: "rust", json: "json", md: "markdown", yml: "yaml", yaml: "yaml", toml: "ini", ini: "ini", cfg: "ini",
  env: "ini", xml: "xml", html: "xml", htm: "xml", svg: "xml", css: "css", scss: "scss", sql: "sql", sh: "bash",
  bash: "bash", ps1: "bash", gradle: "kotlin",
};
const BY_NAME: Record<string, keyof typeof LANGUAGES> = {
  dockerfile: "dockerfile", makefile: "bash", "requirements.txt": "ini", ".gitignore": "bash", "pytest.ini": "ini",
};

/** Keywords VS Code colours as control flow (purple) rather than declarations (blue). */
const CONTROL_KEYWORDS = new Set([
  "import", "from", "return", "if", "elif", "else", "for", "while", "try", "except", "finally", "raise", "with",
  "yield", "await", "break", "continue", "pass", "assert", "del", "export", "default", "switch", "case", "throw",
  "catch", "do", "goto", "using", "package", "require", "match",
]);

const MAX_HIGHLIGHT_CHARS = 400_000;

export function languageForPath(path: string): string | null {
  const name = path.split("/").pop()?.toLowerCase() ?? "";
  if (BY_NAME[name]) return BY_NAME[name];
  const ext = name.includes(".") ? name.split(".").pop()! : "";
  return BY_EXTENSION[ext] ?? null;
}

function escapeHtml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** Splits highlighted HTML at newlines, closing and reopening spans so every line is valid HTML. */
function splitHtmlLines(html: string): string[] {
  const lines: string[] = [];
  const open: string[] = [];
  let current = "";
  for (const part of html.split(/(<span[^>]*>|<\/span>|\n)/)) {
    if (!part) continue;
    if (part === "\n") {
      lines.push(current + "</span>".repeat(open.length));
      current = open.join("");
    } else if (part.startsWith("<span")) {
      open.push(part);
      current += part;
    } else if (part === "</span>") {
      open.pop();
      current += part;
    } else {
      current += part;
    }
  }
  lines.push(current + "</span>".repeat(open.length));
  return lines;
}

/**
 * HTML for each line of `text` (already split the same way as splitLines in lineDiff.ts).
 * highlight.js escapes the source, so the result is safe to render as HTML.
 */
export function highlightLines(text: string, path: string): string[] {
  const normalized = text.replace(/\r\n?/g, "\n").replace(/\n$/, "");
  if (!text) return [];
  const language = languageForPath(path);
  if (!language || normalized.length > MAX_HIGHLIGHT_CHARS) return normalized.split("\n").map(escapeHtml);
  let html: string;
  try {
    html = hljs.highlight(normalized, { language, ignoreIllegals: true }).value;
  } catch {
    return normalized.split("\n").map(escapeHtml);
  }
  html = html.replace(/<span class="hljs-keyword">([A-Za-z_]+)<\/span>/g, (whole, word: string) =>
    CONTROL_KEYWORDS.has(word) ? `<span class="hljs-keyword hljs-control">${word}</span>` : whole
  );
  return splitHtmlLines(html);
}
