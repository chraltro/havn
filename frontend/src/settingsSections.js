/*
 * What is on the Settings page, in its order. The menu beside the page and the
 * search box (Ctrl+K) read the same list. `words` are other words a section is
 * looked for with; `for` says who has it.
 */
const signedIn = ({ signInOn }) => signInOn;
const may = (permission) => ({ can }) => can(permission);

export const SETTINGS = [
  { group: "Access", id: "users", name: "Users", words: "people roles invite access", for: may("manage_users") },
  { group: "Access", id: "password", name: "Your password", words: "change password account", for: signedIn },
  { group: "Access", id: "tokens", name: "Tokens", words: "api key", for: signedIn },
  { group: "Access", id: "secrets", name: "Secrets", words: ".env password key", for: may("manage_secrets") },
  { group: "Access", id: "alerts", name: "Alerts", words: "slack webhook notify e-mail email smtp mail server watcher heartbeat uptime", for: may("write") },
  { group: "Project", id: "scheduler", name: "Scheduler", words: "cron schedule starts", for: may("write") },
  { group: "Project", id: "backups", name: "Backups", words: "backup restore copy", for: may("write") },
  { group: "Project", id: "lint", name: "SQLFluff Config", words: "lint style format", for: may("write") },
  { group: "Project", id: "resources", name: "Resources", words: "memory threads", for: may("write") },
  { group: "Project", id: "currency", name: "Currency", words: "NOK euro money", for: may("write") },
  { group: "Project", id: "bi", name: "Power BI and Tableau", words: "excel odata bi", for: may("manage_users") },
  { group: "Look and help", id: "look", name: "Colors and fonts", words: "theme dark light palette", for: () => true },
  { group: "Look and help", id: "tips", name: "Tips and guide", words: "hints tour help", for: () => true },
];

/** The sections somebody with ``can`` has. */
export const settingsFor = (who) => SETTINGS.filter((s) => s.for(who));
