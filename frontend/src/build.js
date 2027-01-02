import "./build.css";

/**
 * Which build this is, shown small in the top right corner while 0.9.7 is being tried out.
 * The last number goes up by one every time the demo gets a new one. Empty shows nothing: a release has it empty.
 */
export const BUILD = "0.9.7.11";

export function showBuild(build = BUILD) {
  if (!build || document.querySelector(".hv-build")) return;
  const made = document.createElement("div");
  made.className = "hv-build";
  made.setAttribute("aria-hidden", "true");
  made.textContent = build;
  document.body.append(made);
}
