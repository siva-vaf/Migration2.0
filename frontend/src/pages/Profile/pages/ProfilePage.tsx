import { useEffect, useState, type FormEvent } from "react";
import Button from "../../../components/ui/Button";
import Card from "../../../components/ui/Card";
import { Alert, LoadingState } from "../../../components/ui/FeedbackStates";
import { TextField } from "../../../components/ui/FormFields";
import Icon from "../../../components/ui/Icon";
import UserAvatar from "../../../components/ui/UserAvatar";
import { useToast } from "../../../context/ToastContext";
import { useAuthStore } from "../../../store/authStore";
import { formatDateTime } from "../../../utils/formatters";
import { authApi } from "../../Auth/api/authApi";

export default function ProfilePage() {
  const user = useAuthStore((s) => s.user);
  const { showToast } = useToast();
  const [fullName, setFullName] = useState("");
  const [role, setRole] = useState("");
  const [email, setEmail] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [pwError, setPwError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    setFullName(user.full_name);
    setRole(user.role);
    setEmail(user.email);
  }, [user]);

  if (!user) return <LoadingState />;

  const dirty = fullName !== user.full_name || role !== user.role || email !== user.email;

  const saveProfile = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const updated = await authApi.updateProfile({ full_name: fullName.trim(), role: role.trim(), email: email.trim() });
      useAuthStore.getState().setUser(updated);
      showToast("Profile saved", "success");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const changePassword = async (e: FormEvent) => {
    e.preventDefault();
    if (next.length < 8) return setPwError("Use at least 8 characters.");
    if (next !== confirm) return setPwError("The new passwords do not match.");
    setPwBusy(true);
    setPwError(null);
    try {
      await authApi.changePassword(current, next);
      setCurrent("");
      setNext("");
      setConfirm("");
      useAuthStore.getState().setUser({ ...user, has_password: true });
      showToast("Password updated", "success");
    } catch (err) {
      setPwError((err as Error).message);
    } finally {
      setPwBusy(false);
    }
  };

  return (
    <div className="page page-narrow">
      <Card>
        <div className="profile-head">
          <UserAvatar user={user} size={64} />
          <div>
            <h1>{user.full_name || user.email}</h1>
            <p className="muted">
              {user.role || "No role set"} · member since {formatDateTime(user.created_at)}
            </p>
            <div className="profile-badges">
              {user.github_login ? (
                <span className="pill">
                  <Icon name="github" size={13} /> Connected as {user.github_login}
                </span>
              ) : (
                <span className="pill pill-muted">
                  <Icon name="github" size={13} /> GitHub not connected
                </span>
              )}
              {user.has_password && (
                <span className="pill">
                  <Icon name="key" size={13} /> Email & password
                </span>
              )}
            </div>
          </div>
        </div>
      </Card>

      <form onSubmit={saveProfile}>
        <Card title="Personal information">
          {error && <Alert>{error}</Alert>}
          <div className="form-stack">
            <div className="grid-2">
              <TextField label="Full name" value={fullName} maxLength={200} onChange={(e) => setFullName(e.target.value)} />
              <TextField
                label="Role"
                value={role}
                maxLength={120}
                placeholder="e.g. Senior engineer"
                onChange={(e) => setRole(e.target.value)}
              />
            </div>
            <TextField label="Email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="card-footer">
            <span className="muted small">Last sign-in {formatDateTime(user.last_login_at)}</span>
            <Button variant="primary" type="submit" disabled={!dirty || saving}>
              {saving ? "Saving…" : "Save changes"}
            </Button>
          </div>
        </Card>
      </form>

      <form onSubmit={changePassword}>
        <Card title={user.has_password ? "Change password" : "Set a password"}>
          {!user.has_password && (
            <p className="muted small card-intro">You signed up with GitHub. Set a password to also sign in with your email.</p>
          )}
          {pwError && <Alert>{pwError}</Alert>}
          <div className="form-stack">
            {user.has_password && (
              <TextField
                label="Current password"
                type="password"
                autoComplete="current-password"
                required
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
              />
            )}
            <div className="grid-2">
              <TextField
                label="New password"
                type="password"
                autoComplete="new-password"
                required
                value={next}
                onChange={(e) => setNext(e.target.value)}
              />
              <TextField
                label="Confirm new password"
                type="password"
                autoComplete="new-password"
                required
                value={confirm}
                onChange={(e) => setConfirm(e.target.value)}
              />
            </div>
          </div>
          <div className="card-footer">
            <span />
            <Button type="submit" disabled={pwBusy || !next}>
              {pwBusy ? "Updating…" : "Update password"}
            </Button>
          </div>
        </Card>
      </form>
    </div>
  );
}
