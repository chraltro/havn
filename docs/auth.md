# Authentication

With sign-in on, people need a user name and a password to open the web UI, and a token to use the API. Their role decides what they can do. Without it, everybody who can reach the server is an administrator, which is fine on your own computer and nowhere else.

```bash
havn serve --auth
```

`HAVN_AUTH=1` in the environment does the same, which is handy in a container. The Docker image has sign-in off unless you turn it on, and `havn serve` warns when it is off on an address others can reach: everyone who can reach the server is then an admin who can run scripts.

havn itself speaks plain HTTP. When people reach it over a network, put a web server such as nginx or Caddy in front of it for HTTPS.

## The First User

The first time you open the web UI with `--auth`, it asks you to create an administrator. You can also do it on the server with `havn users create NAME PASSWORD --role admin`, or with the API:

```bash
curl -X POST http://localhost:3000/api/auth/setup \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "a-long-passphrase"}'
```

This works only as long as there are no users. The answer holds a token, as after a sign-in.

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

## Roles

| Role | Can do | Permissions |
|------|--------|-------------|
| `viewer` | Look at tables, models, dashboards, runs and files, and run queries that only read | `read` |
| `editor` | The same, and also edit files, build models, run scripts and jobs, import data and deploy | `read`, `write`, `execute` |
| `admin` | Everything, including users, secrets, masking policies and row policies | `read`, `write`, `execute`, `manage_users`, `manage_secrets` |

An editor can run Python on the server, so this role can read everything, masked or not. Give it only to people you trust with the machine. For anybody else there is one choice on an editor, **Cannot run Python**, under **Settings > Settings > Users** (`--no-python` for `havn users create`, the attribute `no_python`). Such a person builds models in SQL, runs jobs and makes dashboards, and masks and row policies hold for them everywhere. They cannot save or run scripts, notebooks and Python models, change `project.yml`, connect or import data, install packages, deploy, or read and write files with SQL. Steps of a job or a run that are scripts fail when they start it; a schedule runs them as before. [Governance](governance.md) describes what is limited for editors who see masked or filtered data, and what is not.

Two more things decide what somebody sees: [masking](masking.md) hides the values of a column, and [row policies](governance.md#row-policies) hide rows. A user with the attribute `simple_only` can only open the [simple view](simple-view.md).

## Users

Administrators manage users under **Settings > Settings**, in the section **Users**. There you can add and delete users, change their role, and set their attributes, which row policies can read. To change a display name or somebody else's password, use the API. Everybody can change their own password under **Settings**, in both views. In the engineer view a click on your name goes there.

The only administrator cannot be deleted or given another role. Make somebody else an administrator first.

```bash
havn users create analyst 'a-long-passphrase' --role viewer
havn users create kari --password-stdin -a simple_only=true < password.txt
havn users list
havn users delete analyst
```

A password given as an argument ends up in the shell history; `--password-stdin` reads it from standard input instead. `-a` sets an attribute.

`create` and `delete` open the warehouse, so stop `havn serve` first, or use **Settings**.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/users` | All users, with role, attributes and last sign-in |
| `POST /api/users` | Add one: `username`, `password`, `role`, `display_name`, `simple_only`. Leave out `password` and one is made, in the answer to this one request |
| `PUT /api/users/{username}` | Change `role`, `password` or `display_name`. Send only what changes. |
| `PUT /api/users/{username}/attributes` | Set attributes: `{"attributes": {"region": "north"}}` |
| `DELETE /api/users/{username}` | Delete the user and end the user's sessions |

A user name has letters, numbers, `_`, `.` and `-`. A password has at least 8 characters. Accounts from the time when 4 were enough can still sign in; give them a longer password.

A new password signs the user out everywhere. When administrators change their own password, the session they did it from stays signed in.

## Tokens

Signing in returns a token. Send it with every request:

```bash
curl -X POST http://localhost:3000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "analyst", "password": "a-long-passphrase"}'

curl http://localhost:3000/api/tables -H "Authorization: Bearer $HAVN_TOKEN"
```

A token from signing in works for 30 days.

### Tokens for programs

Under **Settings > Settings**, in the section **Tokens**, everyone makes tokens for their own scripts, Excel files and commands on other machines. Give it a name, choose how long it works (at most a year) and type your password. The token is shown once; havn keeps only its hash.

A program with your token works as you: the same role, masks and row policies. Withdraw a token in the same list and it is refused at once. A new password ends all of them, and so does deleting the user. For a program that should do less than you, make a user for it and sign in as that user to make the token.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/auth/tokens` | Your tokens: name, when it was made, when it stops working |
| `POST /api/auth/tokens` | Make one: `name`, `days` (1 to 365, 90 if left out), `password`. The answer has the token |
| `DELETE /api/auth/tokens/{id}` | Withdraw one |

### Commands and a running server

While `havn serve` runs, it has the warehouse open, and no other process can open it. Commands that read, build, check and list therefore go through the server, and print the same as without it. See [the CLI reference](cli-reference.md#with-havn-serve-running) for the ones that do not.

The user of the operating system who started the server needs no token for this. The server makes a new key each time it starts and writes it to `.havn/serve.key`, which only that user can read. The key works from the same machine only, not through a proxy, and ends with the server. Such a command is logged as `command line` in the audit log, and like a command without a server it is held to no mask or role. That person could stop the server and open the file, so the key gives them nothing new.

Everybody else sets `HAVN_TOKEN`. It works for the commands that ask a question: `havn query`, `havn tables`, `havn history`, `havn shell`, `havn api`, `havn metrics query`, `havn ask`, `havn live`, `havn reports`, `havn backup` and `havn mcp`. When `HAVN_TOKEN` is set, those use it rather than the key.

`GET /api/auth/me` tells who a token belongs to. `GET /api/auth/status` tells whether sign-in is on and whether the first user is missing. It needs no token.

## Protection Against Guessing

- **From one address**: 5 attempts to sign in per 60 seconds.
- **For one user name**: 10 failed attempts per 15 minutes from one address, and 50 from all addresses together, without regard to upper and lower case. A successful sign-in does not count. The second limit holds when attempts are spread over many addresses, and it is not applied to an address the user has signed in from in the last 90 days. When every client appears to come from the same address (see [Behind a reverse proxy](#behind-a-reverse-proxy)), the first limit is for all of them together.

After that the answer is `429 Too many login attempts. Try again later.` It is the same whether the user exists or not. Somebody who knows a user name keeps that user out for up to 15 minutes from the address they guess from. With 50 failed attempts from several addresses they keep the user out of addresses the user has not signed in from before, and the user still gets in from where they usually work. The audit log shows each failed attempt with its address.

Creating the first user is limited to 5 attempts per 60 seconds from one address.

Passwords are stored as PBKDF2-SHA256 hashes with 600,000 iterations and a random salt for each user. Accounts from older versions, with 100,000 iterations, get a new hash the next time they sign in. Tokens are stored as hashes as well.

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

- Give the address, or the network, that the proxy connects from: for a proxy in another container, the container network. `--trusted-proxy` can be repeated and replaces the list in `project.yml`.
- With nothing given, only a proxy on the same machine (127.0.0.1) is believed. `--trusted-proxy none` believes nobody.
- The proxy must set the header itself. Caddy and Traefik do. nginx needs `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`, and without that line it passes on whatever the client wrote.

## Audit Log

havn records who did what in `_havn.audit_log`:

- sign-ins, failed sign-ins and requests that were refused because of the role
- queries, with the first 500 characters of the SQL
- builds started through the API, and restored data
- changes to users, secrets, masking policies, row policies and what the language model may see
- connectors that are added or run
- shared dashboards, reports, questions to Ask, and change sets
- tokens made and withdrawn, and commands that write and went through the server

`GET /api/audit` returns it, newest first. `limit`, `user`, `action` and `resource` narrow it down. `access=true` gives only what changed who may do or see something: users, masks, row rules, shared links, tokens and secrets. The same list is under Settings, Users, Access log. Users, masks and row rules changed on the command line are in it too. Only an administrator can read it. File edits are not recorded; use git for those. Nothing is ever deleted from the log.

## Secrets

Passwords and keys for connections belong in `.env`, never in `project.yml`. Administrators manage them under **Settings > Settings**, in the section **Secrets (.env)**, with `havn secrets`, or through `GET /api/secrets`, `POST /api/secrets` and `DELETE /api/secrets/{key}`. Values are shown masked. See [Configuration](configuration.md#secrets-env).

## Related Pages

- [Masking](masking.md): hide the values of a column
- [Governance](governance.md): row policies and personal data
- [Simple View](simple-view.md): people who only ask questions
- [API Reference](api-reference.md): all endpoints with the permission they need
