/**
 * Asks once before a branch is built into the tables everybody reads.
 *
 * A server with sign-in has one database for every branch. What the header
 * knows about the branch is noted here, and every button that builds asks
 * `mayBuildHere()` first. The answer holds for the branch until the tab closes.
 */
let branch = null;
let ask = null;

export const noteBranch = (b) => { branch = b || null; };
export const setBuildAsker = (showConfirm) => { ask = showConfirm; };

const keyOf = (name) => `havn_builds_shared:${name}`;

export async function mayBuildHere() {
  const name = branch?.branch;
  if (!ask || !name || !branch.shared || !branch.sign_in) return true;
  try { if (sessionStorage.getItem(keyOf(name))) return true; } catch { /* asked again, then */ }
  const ok = await ask(
    `Build ${name} into the shared tables?`,
    `This server is on ${name}, and everybody reads the tables it builds. Ship builds the branch apart and shows what would change.`,
    "Build here anyway", true,
  );
  if (ok) try { sessionStorage.setItem(keyOf(name), "1"); } catch { /* asked again, then */ }
  return !!ok;
}
