export interface AuthStatus {
  auth_enabled: boolean;
  needs_setup?: boolean;
  /** Creating the first account also takes the code the server was started with. */
  setup_code_required?: boolean;
}

export interface UserInfo {
  username: string;
  role: string;
  display_name?: string;
  attributes?: Record<string, unknown>;
}

export interface LoginResult {
  token: string;
  username: string;
  role: string;
}

export interface SecretEntry {
  key: string;
  is_set: boolean;
  masked_value: string;
  /** Null for one written straight into the file. */
  changed_by?: string | null;
  changed_at?: string | null;
}

export interface UserEntry {
  username: string;
  role: string;
  display_name?: string;
  created_at?: string;
  last_login?: string;
  attributes?: Record<string, unknown>;
}
