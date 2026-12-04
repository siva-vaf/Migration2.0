// Mirrors backend/app/workbench/schemas.py (auth section).

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
  auth_provider: "password" | "github";
  github_login: string | null;
  avatar_url: string | null;
  has_password: boolean;
  created_at: string;
  last_login_at: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_at: string;
  user: User;
}

export interface AuthProviders {
  password: boolean;
  github: boolean;
}

export interface LoginFields {
  email: string;
  password: string;
}

export interface RegisterFields extends LoginFields {
  full_name: string;
}
