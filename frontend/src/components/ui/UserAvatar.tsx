import type { User } from "../../pages/Auth/types/authTypes";

function initials(user: Pick<User, "full_name" | "email">): string {
  const source = user.full_name.trim() || user.email;
  const parts = source.split(/[\s@._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts[1]?.[0] ?? "")).toUpperCase();
}

export default function UserAvatar({ user, size = 32 }: { user: Pick<User, "full_name" | "email" | "avatar_url">; size?: number }) {
  if (user.avatar_url) {
    return <img className="avatar" src={user.avatar_url} alt="" width={size} height={size} referrerPolicy="no-referrer" />;
  }
  return (
    <span className="avatar avatar-initials" style={{ width: size, height: size, fontSize: size * 0.4 }} aria-hidden="true">
      {initials(user)}
    </span>
  );
}
