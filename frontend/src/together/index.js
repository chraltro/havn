/* The pages for several people. Everything here is fetched when it is needed. */
import { lazyWithPreload } from "../lazyLoad";

const bi = () => import("./bi");

export default {
  standalone: [
    // A published dashboard and a shared page load only what they need, so that
    // a phone opening a link never downloads the editor.
    { at: /^\/p\/([^/]+)\/?$/, ownLook: false, view: () => import("./PublishedDashboard") },
    { at: /^\/r\/([^/]+)\/?$/, ownLook: true, view: () => import("./simple/SharedReport") },
  ],
  SignIn: lazyWithPreload(() => import("./LoginPage")),
  tabs: {
    Ship: lazyWithPreload(() => import("./ShipPanel")),
    Governance: lazyWithPreload(() => import("./GovernancePanel")),
  },
  settings: {
    users: lazyWithPreload(() => import("./UsersSection")),
    password: lazyWithPreload(() => import("./PasswordSection")),
    tokens: lazyWithPreload(() => import("./TokensSection")),
    bi: lazyWithPreload(() => import("./BiSection")),
  },
  Reviews: lazyWithPreload(() => import("./ReviewsPanel")),
  ShareDialog: lazyWithPreload(() => import("./ShareDialog")),
  ViewAsDialog: lazyWithPreload(() => import("./ViewAsDialog")),
  BiConnectDialog: lazyWithPreload(() => import("./BiConnectDialog")),
  simpleReads: {
    connect: {
      connect: () => bi().then((m) => m.biConnection()),
      connect_tables: () => bi().then((m) => m.biTables()),
    },
  },
};
