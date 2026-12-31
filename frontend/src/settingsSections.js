/*
 * What is on the Settings page, in its order. The page and the search box
 * (Ctrl+K) read the same list. `words` are other words a section is looked for
 * with; `for` says who has it; `several` has more than one heading of its own.
 * The ones marked `brought` are there when a part brings them (parts.js).
 */
import { $t } from "./words";
import { together } from "./parts";

const signedIn = ({ signInOn }) => signInOn;
const may = (permission) => ({ can }) => can(permission);

export const SETTINGS = [
  { group: $t("Access"), id: "users", brought: true, name: $t("Users"), words: "people roles invite access", for: may("manage_users") },
  { group: $t("Access"), id: "password", brought: true, name: $t("Your password"), words: "change password account", for: signedIn },
  { group: $t("Access"), id: "tokens", brought: true, name: $t("Tokens"), words: "api key", for: signedIn },
  { group: $t("Access"), id: "secrets", name: $t("Secrets"), words: ".env password key", for: may("manage_secrets") },
  { group: $t("Access"), id: "alerts", name: $t("Alerts"), words: "slack webhook notify e-mail email smtp mail server watcher heartbeat uptime", for: may("write") },
  { group: $t("Project"), id: "scheduler", name: $t("Scheduler"), words: "cron schedule starts", for: may("write") },
  { group: $t("Project"), id: "backups", name: $t("Backups"), words: "backup restore copy", for: may("write") },
  { group: $t("Project"), id: "lint", name: $t("SQLFluff Config"), words: "lint style format", for: may("write") },
  { group: $t("Project"), id: "resources", name: $t("Resources"), words: "memory threads", for: may("write") },
  { group: $t("Project"), id: "model", name: $t("Language model"), words: "claude ai llm opus sonnet effort thinking speed", for: may("write") },
  { group: $t("Project"), id: "notes", name: $t("What havn should remember"), words: "notes memory claude rules", for: () => true },
  { group: $t("Project"), id: "currency", name: $t("Currency"), words: "NOK euro money", for: may("write") },
  { group: $t("Project"), id: "bi", brought: true, name: $t("Power BI and Tableau"), words: "excel odata bi", for: may("manage_users") },
  { group: $t("Look and help"), id: "language", name: $t("Language"), words: "norwegian english norsk", for: () => true },
  { group: $t("Look and help"), id: "look", name: $t("Colors and fonts"), words: "theme dark light palette", several: true, for: () => true },
  { group: $t("Look and help"), id: "tips", name: $t("Tips and guide"), words: "hints tour help", several: true, for: () => true },
];

/** The sections somebody with ``can`` has. */
export const settingsFor = (who) => SETTINGS.filter((s) => (!s.brought || together.settings?.[s.id]) && s.for(who));
