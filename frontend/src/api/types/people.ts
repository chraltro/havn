export interface AuthStatus {
  auth_enabled: boolean;
  needs_setup?: boolean;
  /** Creating the first account also takes the code the server was started with. */
  setup_code_required?: boolean;
  /** Whoever makes the first account also says what the workspace is called. */
  names_workspace?: boolean;
}

export interface UserInfo {
  username: string;
  role: string;
  display_name?: string;
  attributes?: Record<string, unknown>;
}

export interface SecretEntry {
  key: string;
  is_set: boolean;
  masked_value: string;
  /** Null for one written straight into the file. */
  changed_by?: string | null;
  changed_at?: string | null;
}
