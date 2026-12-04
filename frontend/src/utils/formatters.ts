export function formatDateTime(iso?: string | null): string {
  return iso ? new Date(iso).toLocaleString() : "–";
}

export function formatTime(iso?: string | null): string {
  return iso ? new Date(iso).toLocaleTimeString() : "";
}

export function formatNumber(n?: number | null): string {
  return (n ?? 0).toLocaleString();
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDuration(seconds: number): string {
  return seconds < 60 ? `${seconds.toFixed(1)}s` : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
}

export function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

export function shortId(id: string): string {
  return id.slice(0, 8);
}
