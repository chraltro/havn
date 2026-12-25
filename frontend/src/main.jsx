import React, { lazy, Suspense } from "react";
import ReactDOM from "react-dom/client";
import "./fonts.css";
import ThemeProvider from "./ThemeProvider";
import { HintProvider } from "./HintSystem";
import { AuthProvider } from "./AuthContext";
import ErrorBoundary from "./ErrorBoundary";
import { isSimplePath, opensSimple } from "./simple/entry";

// Published dashboards (/p/<key>) are a separate, chrome-less page: load only
// what they need, so a phone opening a shared link never downloads the editor.
const publishedMatch = /^\/p\/[^/]+\/?$/.test(window.location.pathname);
// So is a shared meeting report (/r/<key>), which has no login either.
const sharedMatch = /^\/r\/[^/]+\/?$/.test(window.location.pathname);
// So is the simple view (/simple): it shares the login and the theme with the
// engineer view and nothing else.
const simpleMatch = isSimplePath(window.location.pathname);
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

function render() {
  ReactDOM.createRoot(document.getElementById("root")).render(
    <React.StrictMode>
      <ThemeProvider>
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
      </ThemeProvider>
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
