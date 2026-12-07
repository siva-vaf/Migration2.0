import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import Button from "../../../components/ui/Button";
import { Alert, LoadingState } from "../../../components/ui/FeedbackStates";
import { FileField } from "../../../components/ui/FormFields";
import Icon from "../../../components/ui/Icon";
import { classNames } from "../../../utils/classNames";
import { formatRelative } from "../../../utils/formatters";
import { githubApi } from "../api/githubApi";
import type { GitHubRepo, GitHubStatus } from "../types/projectTypes";

export type SourceKind = "upload" | "github";

interface Props {
  kind: SourceKind;
  onKind: (kind: SourceKind) => void;
  zip: File | null;
  onZip: (file: File | null) => void;
  maxZipMb: number;
  repo: GitHubRepo | null;
  onRepo: (repo: GitHubRepo | null) => void;
  branch: string;
  onBranch: (branch: string) => void;
  /** Validation message for the chosen source. */
  error?: string;
  /** Message GitHub sent back after a connection attempt (?github_error=…). */
  connectError?: string | null;
  /** Called just before the browser leaves for GitHub, to keep what was typed. */
  onLeave: () => void;
  /** The technical document field, shown next to the ZIP as before, or under the repository. */
  pdfField: ReactNode;
  /** The extra test files field: only with a repository (an uploaded ZIP already contains its tests). */
  testsField: ReactNode;
}

/**
 * Step 1's files: upload a ZIP (with the optional PDF next to it, as always), or connect GitHub (OAuth)
 * and pick a repository and branch, with the optional PDF and extra test files below it.
 */
export default function CodebaseSource(props: Props) {
  const { kind, onKind } = props;
  return (
    <div className="codebase-source">
      <div className="where-cards" role="radiogroup" aria-label="Codebase source">
        {(
          [
            ["upload", "folder", "Upload ZIP archive", "A zipped project from your computer"],
            ["github", "github", "Connect GitHub repository", "Import a live repo and choose a branch"],
          ] as const
        ).map(([value, icon, title, text]) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={kind === value}
            className={classNames("where-card", kind === value && "on")}
            onClick={() => onKind(value)}
          >
            <span className="where-card-head">
              <Icon name={icon} size={16} />
              {title}
              {value === "github" && <span className="badge badge-small badge-neutral">OAuth</span>}
              {kind === value && <Icon name="check" size={14} className="where-card-check" />}
            </span>
            <span className="where-card-text">{text}</span>
          </button>
        ))}
      </div>

      {kind === "upload" ? (
        <div className="grid-2">
          <FileField
            label="Project archive (.zip)"
            accept=".zip,application/zip"
            required
            file={props.zip}
            onChange={props.onZip}
            error={props.error}
            hint={`The source code, including its tests. Up to ${props.maxZipMb} MB.`}
          />
          {props.pdfField}
        </div>
      ) : (
        <>
          <GitHubPicker {...props} />
          <div className="grid-2">
            {props.pdfField}
            {props.testsField}
          </div>
        </>
      )}
    </div>
  );
}

function GitHubPicker({ repo, onRepo, branch, onBranch, error, connectError, onLeave }: Props) {
  const [status, setStatus] = useState<GitHubStatus | null>(null);
  const [repos, setRepos] = useState<GitHubRepo[] | null>(null);
  const [branches, setBranches] = useState<string[] | null>(null);
  const [query, setQuery] = useState("");
  const [problem, setProblem] = useState<string | null>(connectError ?? null);
  const [busy, setBusy] = useState(false);

  const loadStatus = useCallback(() => {
    githubApi
      .status()
      .then(setStatus)
      .catch((e: Error) => setProblem(e.message));
  }, []);

  const loadRepos = useCallback(() => {
    setRepos(null);
    githubApi
      .repos()
      .then(setRepos)
      .catch((e: Error) => {
        setProblem(e.message);
        setRepos([]);
        loadStatus(); // a revoked token ends the connection
      });
  }, [loadStatus]);

  useEffect(loadStatus, [loadStatus]);
  useEffect(() => {
    if (status?.connected) loadRepos();
  }, [status?.connected, loadRepos]);

  const repoName = repo?.full_name;
  useEffect(() => {
    if (!repoName) return;
    setBranches(null);
    githubApi
      .branches(repoName)
      .then((r) => setBranches(r.branches))
      .catch((e: Error) => {
        setProblem(e.message);
        setBranches([]);
      });
  }, [repoName]);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!repos || !q) return repos ?? [];
    return repos.filter((r) => [r.full_name, r.description, r.language ?? ""].some((v) => v.toLowerCase().includes(q)));
  }, [repos, query]);

  const connect = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const { url } = await githubApi.connect(window.location.pathname);
      onLeave();
      window.location.assign(url);
    } catch (e) {
      setProblem((e as Error).message);
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    try {
      await githubApi.disconnect();
      onRepo(null);
      onBranch("");
      setRepos(null);
      loadStatus();
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const choose = (r: GitHubRepo) => {
    onRepo(r);
    onBranch(r.default_branch);
  };

  if (!status) return problem ? <Alert>{problem}</Alert> : <LoadingState label="Checking GitHub…" />;

  if (!status.enabled)
    return (
      <Alert tone="info" title="GitHub is not set up on this server">
        Upload a ZIP instead, or ask your administrator to register a GitHub OAuth app for StackShift AI.
      </Alert>
    );

  if (!status.connected)
    return (
      <div className="gh-connect">
        {problem && <Alert>{problem}</Alert>}
        <Icon name="github" size={26} />
        <div>
          <strong>Connect your GitHub account</strong>
          <span className="muted small">
            StackShift AI reads your repositories (public and private) to import the code. It never writes to them.
            If you signed in with GitHub before this option existed, connect once to grant repository access.
          </span>
        </div>
        <Button variant="primary" icon="github" onClick={connect} disabled={busy}>
          {busy ? "Opening GitHub…" : "Connect GitHub"}
        </Button>
      </div>
    );

  return (
    <div className="gh-picker">
      <div className="gh-account">
        {status.avatar_url ? (
          <img src={status.avatar_url} alt="" className="gh-avatar" referrerPolicy="no-referrer" />
        ) : (
          <Icon name="github" size={28} />
        )}
        <div className="gh-account-who">
          <span>
            <strong>{status.name || status.login}</strong> <span className="mono muted">@{status.login}</span>{" "}
            <span className="badge badge-small badge-ok">Connected</span>
          </span>
          {status.email && <span className="muted small">{status.email}</span>}
        </div>
        <div className="gh-account-actions">
          <Button variant="ghost" icon="refresh" onClick={loadRepos} disabled={busy || repos === null} title="Reload repositories" aria-label="Reload repositories" />
          <Button variant="ghost" icon="logout" onClick={disconnect} disabled={busy} className="gh-disconnect">
            Disconnect
          </Button>
        </div>
      </div>

      {problem && <Alert>{problem}</Alert>}

      <div className={classNames("field", error && "field-invalid")}>
        <span className="field-label">
          Repository<span className="required">*</span>
        </span>
        <label className="gh-search">
          <Icon name="search" size={15} />
          <input
            type="search"
            placeholder="Search by name, owner or description…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search repositories"
          />
        </label>
        <div className="gh-repos" role="listbox" aria-label="Repositories">
          {repos === null ? (
            <LoadingState label="Loading repositories…" />
          ) : shown.length === 0 ? (
            <div className="gh-empty muted small">
              {repos.length === 0
                ? "No repositories were found on this GitHub account."
                : `No repositories match “${query.trim()}”.`}
            </div>
          ) : (
            shown.map((r) => (
              <button
                key={r.full_name}
                type="button"
                role="option"
                aria-selected={repo?.full_name === r.full_name}
                className={classNames("gh-repo", repo?.full_name === r.full_name && "on")}
                onClick={() => choose(r)}
              >
                <span className="gh-repo-head">
                  <Icon name={r.private ? "shield" : "folderCode"} size={14} />
                  <span className="gh-repo-name">
                    <span className="muted">{r.owner}/</span>
                    {r.name}
                  </span>
                  {r.private && <span className="badge badge-small badge-neutral">Private</span>}
                  {r.archived && <span className="badge badge-small badge-warn">Archived</span>}
                  <span className="gh-repo-meta muted small">
                    {r.language && <span>{r.language}</span>}
                    {r.pushed_at && <span>updated {formatRelative(r.pushed_at)}</span>}
                  </span>
                </span>
                {r.description && <span className="gh-repo-desc muted small">{r.description}</span>}
              </button>
            ))
          )}
        </div>
        {error && <span className="field-error">{error}</span>}
      </div>

      {repo && (
        <label className="field">
          <span className="field-label">
            Branch<span className="required">*</span>
          </span>
          <span className="gh-branch">
            <Icon name="gitBranch" size={15} />
            <select value={branch} onChange={(e) => onBranch(e.target.value)} disabled={branches === null}>
              {(branches ?? [branch]).map((b) => (
                <option key={b} value={b}>
                  {b}
                  {b === repo.default_branch ? " (default)" : ""}
                </option>
              ))}
            </select>
          </span>
          <span className="field-hint">The branch's latest commit is imported when the project is created.</span>
        </label>
      )}
    </div>
  );
}
