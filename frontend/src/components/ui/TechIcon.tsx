// Official technology logos from Simple Icons (CC0), drawn in their brand colour.
import { siFastapi, siFlask, siGithub, siPython, type SimpleIcon } from "simple-icons";

const ICONS = { python: siPython, flask: siFlask, fastapi: siFastapi, github: siGithub } satisfies Record<string, SimpleIcon>;

export type TechName = keyof typeof ICONS;

export default function TechIcon({ name, size = 18, color }: { name: TechName; size?: number; color?: string }) {
  const icon = ICONS[name];
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" role="img" aria-label={icon.title} fill={color ?? `#${icon.hex}`}>
      <path d={icon.path} />
    </svg>
  );
}
