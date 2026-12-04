/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_DEV_PROXY_TARGET?: string;
  readonly VITE_STATUS_POLL_MS?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
