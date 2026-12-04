import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Env files live in ./environments (see src/config/environment.ts for how the app reads them).
const ENV_DIR = "environments";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ENV_DIR, "VITE_");
  // In dev, the browser calls the Vite server and it forwards /api and /health to the backend,
  // so the backend needs no CORS setup.
  const proxyTarget = env.VITE_DEV_PROXY_TARGET || "http://127.0.0.1:8020";
  // UI port (default 8010); set VITE_DEV_PORT in environments/.env.<mode> to use another one.
  const port = Number(env.VITE_DEV_PORT) || 8010;
  const proxy = { "/api": proxyTarget, "/health": proxyTarget };

  return {
    envDir: ENV_DIR,
    plugins: [react()],
    // host: true listens on every interface, so the UI is reachable at http://<this machine's IP>:<port>
    server: { host: true, port, strictPort: true, proxy },
    preview: { host: true, port, strictPort: true, proxy },
  };
});
