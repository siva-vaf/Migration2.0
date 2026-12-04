# StackShift AI — Frontend

React + TypeScript (Vite) workbench for the backend in [`../backend`](../backend/README.md). Orange theme, light and dark.

- **Sign in:** email and password, or GitHub (when the backend has GitHub OAuth configured).
- **Projects dashboard:** run statistics and project cards with live progress.
- **New project wizard:**
  1. Name, migration, stacks, project ZIP and an optional technical PDF.
  2. Choose the primary or secondary model, the automatic fallback and the repair rounds.
- **Workbench** for each project and run:
  - **Studio:** file explorer and code viewer for the original or the migrated code.
  - **Pipeline:** live agent activity.
  - **Diff:** side-by-side diff of every changed file.
  - **Results:** verified test report, report documents and download of the migrated ZIP.
- **Settings:** primary and secondary model with its API key (stored encrypted by the backend), theme, and editor and run defaults.
- **Profile:** name, role, email and password.

## Run

```bash
# 1. backend (from backend/), listening on every interface, port 8020
.venv\Scripts\activate                         # macOS/Linux: . .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8020

# 2. frontend (from frontend/), port 8010
npm install
npm run dev
```

Open `http://<machine IP>:8010` (for example `http://192.168.0.100:8010`) or `http://localhost:8010`.

The Vite server forwards `/api` to the backend (`VITE_DEV_PROXY_TARGET`, default `http://127.0.0.1:8020`). The browser therefore talks only to port 8010, and no CORS setup is needed.

Other machines need inbound TCP 8010 allowed in the firewall.

| Script | What it does |
|---|---|
| `npm run dev` | Dev server on port 8010, all interfaces (uses `environments/.env.development`) |
| `npm run build` | Type-check, then build to `dist/` (uses `environments/.env.production`) |
| `npm run preview` | Serve `dist/` on port 8010, with the same proxy |
| `npm run typecheck` | TypeScript only |

## Environments

All env files live in [`environments/`](environments) and only `src/config/environment.ts` reads them.

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Backend origin the browser calls. Empty = same origin through the proxy. If you set another origin, add the frontend's origin to `MIG_CORS_ORIGINS` in `backend/.env`. |
| `VITE_DEV_PROXY_TARGET` | Where the dev/preview proxy forwards `/api` (default `http://127.0.0.1:8020`). |
| `VITE_STATUS_POLL_MS` | How often a running migration is refreshed. |

For GitHub sign-in, `MIG_FRONTEND_URL` in `backend/.env` must be the address users open, for example `http://192.168.0.100:8010`.

## Structure

```
src/
├── main.tsx
├── components/
│   ├── layout/        # AppLayout · AppHeader (theme switch, user, sign out) · SidebarNavigation · RequireAuth
│   └── ui/            # Button · Card · Modal · FormFields · FeedbackStates · StatusBadge · Icon · UserAvatar
├── config/            # environment.ts · brandAssets · sidebarNavigation · aiModelSourceOptions · phaseAndStatusConfig
├── context/           # ThemeContext (light/dark/system) · ToastContext
├── lib/               # backendHttpClient (token, errors, downloads) · lineDiff (Myers) · fileTree · hooks/
├── routes/            # AppRoutes · routePaths
├── store/             # authStore · projectsStore · editorPreferencesStore (zustand)
├── styles/            # variables (orange theme) · global · layout · page · migrations · auth · workbench
├── utils/
└── pages/
    ├── Auth/          # Login · Register · GitHub callback
    ├── Dashboard/     # stats and project cards
    ├── Projects/      # api (projects + runs) · types · New project wizard · RunOptionsFields
    ├── Workbench/     # WorkbenchPage · FileExplorer · CodeViewer · DiffViewer · PipelinePanel · ResultsPanel · StartRunModal
    ├── Settings/      # Models (primary/secondary) · Appearance · Editor & runs
    ├── Profile/
    ├── Migrations/    # report components shared by the Results tab (ReportSummary, tables, stepper)
    └── NotFound/
```

## Security notes

- **Login token:** kept in localStorage and sent as a Bearer header. Downloads are fetched with that header, so the token never appears in a URL.
- **API keys:** typed only in Settings, sent once, then cleared from the page. The server returns only the last 4 characters.
- **Untrusted code:** the backend runs uploaded projects' build and test commands on the host. Expose it only on a trusted network (see the backend README).
