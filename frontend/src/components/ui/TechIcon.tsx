// Official technology logos from Simple Icons (CC0), drawn in their brand colour.
import {
  siAnthropic,
  siAngular,
  siDjango,
  siDotnet,
  siExpress,
  siFastapi,
  siFlask,
  siGithub,
  siGooglegemini,
  siGo,
  siJavascript,
  siKotlin,
  siLaravel,
  siNestjs,
  siNextdotjs,
  siNodedotjs,
  siOpenjdk,
  siPhp,
  siPython,
  siReact,
  siRuby,
  siRubyonrails,
  siRust,
  siSpring,
  siSpringboot,
  siSymfony,
  siTypescript,
  siVuedotjs,
  type SimpleIcon,
} from "simple-icons";

const ICONS = {
  python: siPython,
  flask: siFlask,
  fastapi: siFastapi,
  django: siDjango,
  github: siGithub,
  gemini: siGooglegemini,
  anthropic: siAnthropic,
  springboot: siSpringboot,
  spring: siSpring,
  java: siOpenjdk,
  kotlin: siKotlin,
  node: siNodedotjs,
  express: siExpress,
  nestjs: siNestjs,
  nextjs: siNextdotjs,
  react: siReact,
  angular: siAngular,
  vue: siVuedotjs,
  typescript: siTypescript,
  javascript: siJavascript,
  dotnet: siDotnet,
  php: siPhp,
  laravel: siLaravel,
  symfony: siSymfony,
  ruby: siRuby,
  rails: siRubyonrails,
  go: siGo,
  rust: siRust,
} satisfies Record<string, SimpleIcon>;

export type TechName = keyof typeof ICONS;

/** Most specific first: a framework wins over its language ("Python 3.11 / Flask 3" -> flask). */
const DETECT: [RegExp, TechName][] = [
  [/fast\s*api/i, "fastapi"],
  [/flask/i, "flask"],
  [/django/i, "django"],
  [/spring\s*boot/i, "springboot"],
  [/spring/i, "spring"],
  [/nest\s*js/i, "nestjs"],
  [/next(\.?js)?\b/i, "nextjs"],
  [/express/i, "express"],
  [/angular/i, "angular"],
  [/\bvue/i, "vue"],
  [/react/i, "react"],
  [/laravel/i, "laravel"],
  [/symfony/i, "symfony"],
  [/rails/i, "rails"],
  [/\.net|asp\.?net|\bc#/i, "dotnet"],
  [/node/i, "node"],
  [/typescript|\bts\b/i, "typescript"],
  [/javascript|\bjs\b/i, "javascript"],
  [/kotlin/i, "kotlin"],
  [/\bjava\b|\bjdk\b/i, "java"],
  [/python/i, "python"],
  [/\bphp\b/i, "php"],
  [/\bruby\b/i, "ruby"],
  [/\bgo(lang)?\b/i, "go"],
  [/\brust\b/i, "rust"],
];

/** The logo for a free-text stack such as "Python 3.12 / FastAPI", or null when none matches. */
export function techForStack(stack: string): TechName | null {
  return DETECT.find(([re]) => re.test(stack))?.[1] ?? null;
}

export default function TechIcon({ name, size = 18, color }: { name: TechName; size?: number; color?: string }) {
  const icon = ICONS[name];
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" role="img" aria-label={icon.title} fill={color ?? `#${icon.hex}`}>
      <path d={icon.path} />
    </svg>
  );
}
