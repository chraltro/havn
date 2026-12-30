/*
 * What a part for several people adds to the pages (src/together): signing in,
 * links, pull requests, Power BI. havn works without the folder, so nothing
 * outside it imports from it: a page that has room for something looks here.
 */
const found = import.meta.glob("./together/index.js", { eager: true, import: "default" });

export const together = Object.values(found)[0] ?? {};
