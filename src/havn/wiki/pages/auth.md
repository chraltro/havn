# Authentication and Authorization

havn includes built-in authentication with role-based access control (RBAC). When enabled, users must log in to access the web UI and API. Roles control what actions each user can perform.

## Web UI Experience

### Login Screen

When auth is enabled, visiting `localhost:3000` shows a login screen. Enter your username and password to access the platform. The token is stored in the browser and used for all subsequent API requests.

### Initial Setup Wizard

On first launch with `--auth` and no users configured, the web UI shows a setup screen:

1. Enter a username, password, and display name for the first admin user
2. Click **Create Admin Account**
3. You are automatically logged in and redirected to Home

### User Management in Settings

1. Go to **Configure** > **Settings** > **Users** (requires admin role)
2. View all users with their roles, display names, and last login times
3. **Create User** -- Add new users with username, password, role (admin/editor/viewer), and display name
4. **Edit User** -- Change a user's role, display name, or password
5. **Delete User** -- Remove a user and revoke all their active tokens

### Secrets Management in Settings

1. Go to **Configure** > **Settings** > **Secrets** (requires admin role)
2. View all `.env` variable keys (values are always masked as `****`)
3. **Add Secret** -- Set a new environment variable
4. **Delete Secret** -- Remove an environment variable

## Enabling Authentication

Start the server with the `--auth` flag:

```bash
havn serve --auth
```

Without `--auth`, all endpoints are accessible without authentication (suitable for local development).

`HAVN_AUTH=1` in the environment does the same, which is handy in a container. The Docker image has sign-in off unless you turn it on, and `havn serve` warns when it is off on an address others can reach: everyone who can reach the server is then an admin who can run scripts.

## Initial Setup

On first launch with `--auth`, no users exist. The web UI presents a setup screen to create the first admin user. Alternatively, use the API:

```bash
curl -X POST http://localhost:3000/api/auth/setup \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "your-password", "role": "admin"}'
```

This creates the first admin user and returns a token:

```json
{
  "token": "abc123...",
  "username": "admin",
  "role": "admin"
}
```

The setup endpoint only works when no users exist. After the first user is created, additional users must be created by an admin.

### Servers others can reach

Until the first account exists, whoever opens the page first can create it and is then the admin. On a server that anyone else can reach, close that window with one of these environment variables:

| Variable | Effect |
|----------|--------|
| `HAVN_SETUP_CODE` | Creating the first account also takes this code, at least 12 characters. The setup screen asks for it, and the API takes it as `setup_code`. `havn serve` does not start with a shorter one |
| `HAVN_SETUP=off` | Nobody can create the first account through the web UI or the API. Create it on the server with `havn users create` before starting it |

```bash
HAVN_SETUP_CODE=a-long-code-nobody-guesses havn serve --auth
```

The code guards account creation only, and has no effect once a user exists. havn takes it out of its environment when it starts, so scripts do not see it, and never logs it. It can also stand in `.env`, where scripts can read the file. Five attempts per minute are allowed from one address.

## Roles and Permissions

havn defines three roles with cumulative permissions:

| Role | Permissions | Description |
|------|------------|-------------|
| `viewer` | `read` | Browse tables, view DAG, run queries (read-only) |
| `editor` | `read`, `write`, `execute` | All viewer permissions plus run pipelines, edit files, manage data |
| `admin` | `read`, `write`, `execute`, `manage_users`, `manage_secrets` | Full access including user management and secrets |

### Permission Details

- **read** -- View tables, run SELECT queries, browse files, view DAG, view history, view wiki
- **write** -- Edit files, save models, create versions, manage masking policies, edit wiki
- **execute** -- Run pipelines, execute scripts, trigger transforms, import data, run contracts
- **manage_users** -- Create, update, delete users
- **manage_secrets** -- View, set, delete secrets in `.env`

## Managing Users via CLI

```bash
havn users create analyst 'a-long-passphrase' --role viewer   # password: 8 characters or more
havn users create kari --password-stdin -a simple_only=true < password.txt
havn users list
havn users delete analyst
```

## Authentication Flow

### Login

```bash
curl -X POST http://localhost:3000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "your-password"}'
```

Returns:

```json
{
  "token": "abc123...",
  "username": "admin"
}
```

### Using Tokens

Include the token in the `Authorization` header for all subsequent requests:

```bash
curl http://localhost:3000/api/tables \
  -H "Authorization: Bearer abc123..."
```

### Token Lifetime

Tokens expire after 30 days by default. After expiration, the user must log in again to get a new token.

### Check Auth Status

```bash
curl http://localhost:3000/api/auth/status
```

Returns whether auth is enabled and whether initial setup is needed:

```json
{
  "auth_enabled": true,
  "needs_setup": false
}
```

### Get Current User

```bash
curl http://localhost:3000/api/auth/me \
  -H "Authorization: Bearer abc123..."
```

Returns:

```json
{
  "username": "admin",
  "role": "admin",
  "display_name": "Admin User"
}
```

## User Management via API

All user management operations require the `admin` role.

### List Users

```bash
curl http://localhost:3000/api/users \
  -H "Authorization: Bearer <admin-token>"
```

Returns:

```json
[
  {
    "username": "admin",
    "role": "admin",
    "display_name": "Admin User",
    "created_at": "2025-01-15 06:00:00",
    "last_login": "2025-01-15 12:30:00"
  }
]
```

### Create User

```bash
curl -X POST http://localhost:3000/api/users \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{
    "username": "analyst",
    "password": "secure-password",
    "role": "viewer",
    "display_name": "Data Analyst"
  }'
```

Username constraints: alphanumeric, underscores, dots, and hyphens. Password minimum: 8 characters when a password is set (creating a user, changing a password, first-run setup, `havn users create`). Sign-in accepts any length, so accounts created under the older 4-character rule still work; give them a longer password when convenient.

### Update User

```bash
curl -X PUT http://localhost:3000/api/users/analyst \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"role": "editor", "display_name": "Senior Analyst"}'
```

You can update `role`, `password`, and `display_name` independently.

Changing a password signs the user out everywhere: every token issued before the change is revoked. When admins change their own password, the session that sent the request stays signed in and their other sessions end.

### Delete User

```bash
curl -X DELETE http://localhost:3000/api/users/analyst \
  -H "Authorization: Bearer <admin-token>"
```

Deleting a user also revokes all their active tokens.

## Password Security

Passwords are stored using PBKDF2 with SHA-256 and 600,000 iterations (current OWASP guidance):

- A 32-byte random salt is generated per user
- The password is hashed with `PBKDF2(SHA256, password, salt, 600000)`
- The hash, the salt and the iteration count are stored -- passwords are never stored in plaintext
- Accounts created before havn stored the count were hashed with 100,000 iterations. Their next successful sign-in re-hashes the password at 600,000; nothing else changes for the user. A hash at a higher count than the default is left as it is.

## Rate Limiting

The login endpoint is rate-limited to prevent brute-force attacks, with two limits:

- **Per client address:** 5 attempts per 60 seconds.
- **Per username:** 10 failed attempts per 15 minutes, counted across all addresses. The username is compared case-insensitively. A successful sign-in does not count. This limit holds when attempts are spread over many addresses, or when every client appears to come from the same address (see [Behind a reverse proxy](#behind-a-reverse-proxy)).

Either limit returns `429 Too many login attempts. Try again later.` The per-username limit applies the same way whether the username exists or not, so it does not reveal which accounts exist. Someone who knows a username can still use up its limit and keep that user from signing in for up to 15 minutes; the audit log records each failed attempt with its address.

First-run setup (`POST /api/auth/setup`) is limited to 5 attempts per 60 seconds per address, and creates the first admin only once even if two requests arrive together.

### Behind a reverse proxy

havn takes a client's address from the connection. A reverse proxy opens that connection itself, so every user has the proxy's address in the rate limits and the audit log, unless havn believes the `X-Forwarded-For` header the proxy adds. Anyone can send that header, so havn believes it only from a proxy you name:

```bash
havn serve --auth --trusted-proxy 172.18.0.0/16
```

or in `project.yml`:

```yaml
server:
  trusted_proxies:
    - 172.18.0.0/16
```

- Give the address, or the network, that the proxy connects *from*: for a proxy in another container, the container network. `--trusted-proxy` can be repeated and replaces the list in `project.yml`.
- With nothing given, only a proxy on the same machine (127.0.0.1) is believed. `--trusted-proxy none` believes nobody.
- The proxy must set the header itself. Caddy and Traefik do. nginx needs `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`, and without that line it passes on whatever the client wrote.

## Secrets Management

Admin users can manage secrets (`.env` variables) through the CLI, web UI, or API.

### List Secrets

```bash
# CLI
havn secrets list

# API
curl http://localhost:3000/api/secrets \
  -H "Authorization: Bearer <admin-token>"
```

Returns keys with masked values (never exposes actual secret values).

### Set a Secret

```bash
# CLI
havn secrets set DB_PASSWORD new-password

# API
curl -X POST http://localhost:3000/api/secrets \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"key": "DB_PASSWORD", "value": "new-password"}'
```

### Delete a Secret

```bash
# CLI
havn secrets delete DB_PASSWORD

# API
curl -X DELETE http://localhost:3000/api/secrets/DB_PASSWORD \
  -H "Authorization: Bearer <admin-token>"
```

## Data Storage

Auth data is stored in the DuckDB database under `_havn`:

| Table | Contents |
|-------|----------|
| `_havn.users` | User accounts (username, password hash, salt, role, display name, timestamps) |
| `_havn.tokens` | Active authentication tokens with expiration |

## Audit Logging

When auth is enabled, user actions are logged to `_havn.audit_log`:

- Login events
- Query execution
- Pipeline runs
- File edits
- User management operations

View the audit log via API:

```bash
GET /api/audit?limit=100
```

## Related Pages

- [Masking](masking) -- Data masking with role-based exemptions
- [Configuration](configuration) -- Project configuration
- [API Reference](api-reference) -- Full API endpoint reference
