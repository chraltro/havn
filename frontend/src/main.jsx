import React, { lazy, Suspense } from "react";
import ReactDOM from "react-dom/client";
import "./fonts.css";
import ThemeProvider from "./ThemeProvider";
import { HintProvider } from "./HintSystem";
import { AuthProvider, askEarly } from "./AuthContext";
import ErrorBoundary from "./ErrorBoundary";
import { isSimplePath, opensSimple } from "./simple/entry";
import { applyLook } from "./simple/look";
import { readFirstPage } from "./simple/early";

// Published dashboards (/p/<key>) are a separate, chrome-less page: load only
// what they need, so a phone opening a shared link never downloads the editor.
const publishedMatch = /^\/p\/[^/]+\/?$/.test(window.location.pathname);
// So is a shared meeting report (/r/<key>), which has no login either.
const sharedMatch = /^\/r\/[^/]+\/?$/.test(window.location.pathname);
// So is the simple view (/simple): it shares the login with the engineer view
// and nothing else.
const simpleMatch = isSimplePath(window.location.pathname);
// Asked for now, while the view's own code is still being fetched.
if (!publishedMatch && !sharedMatch) askEarly();
if (simpleMatch) readFirstPage(window.location.pathname);
const App = lazy(() => import("./App"));
const SimpleApp = lazy(() => import("./simple/SimpleApp"));
const SharedReport = lazy(() => import("./simple/SharedReport"));
const PublishedDashboard = lazy(() => import("./PublishedDashboard"));

function Published() {
  const key = decodeURIComponent(window.location.pathname.replace(/^\/p\//, "").replace(/\/$/, ""));
  return <PublishedDashboard shareKey={key} />;
}

function Shared() {
  const key = decodeURIComponent(window.location.pathname.replace(/^\/r\//, "").replace(/\/$/, ""));
  return <SharedReport shareKey={key} />;
}

// The simple view and a shared report have their own light and dark, and leave
// the theme chosen in the engineer view alone.
const ownLook = simpleMatch || sharedMatch;
if (ownLook) applyLook(sharedMatch ? "light" : undefined);
const Theme = ownLook ? React.Fragment : ThemeProvider;

function render() {
  ReactDOM.createRoot(document.getElementById("root")).render(
    <React.StrictMode>
      <Theme>
        {/* Catches a chunk that cannot be fetched (a deploy replaced it) as
            well as a crash outside every panel's own boundary. */}
        <ErrorBoundary name="havn" fullScreen>
          <Suspense fallback={null}>
            {publishedMatch ? (
              <Published />
            ) : sharedMatch ? (
              <Shared />
            ) : simpleMatch ? (
              <AuthProvider>
                <SimpleApp />
              </AuthProvider>
            ) : (
              <HintProvider>
                <AuthProvider>
                  <App />
                </AuthProvider>
              </HintProvider>
            )}
          </Suspense>
        </ErrorBoundary>
      </Theme>
    </React.StrictMode>,
  );
}

// Decided before anything renders, so neither view flashes on the way to the other.
if (publishedMatch || sharedMatch || simpleMatch) render();
else
  opensSimple(window.location.pathname).then((simple) => {
    if (simple) window.location.replace("/simple");
    else render();
  });
