import React, { lazy, Suspense } from "react";
import ReactDOM from "react-dom/client";
import "./fonts.css";
import "./touch.css";
import ThemeProvider from "./ThemeProvider";
import { HintProvider } from "./HintSystem";
import { AuthProvider, askEarly } from "./AuthContext";
import ErrorBoundary from "./ErrorBoundary";
import { isSimplePath, opensSimple } from "./simple/entry";
import { applyLook } from "./simple/look";
import { readFirstPage } from "./simple/early";
import { readWords } from "./words";
import { together } from "./parts";
import { showBuild } from "./build";
import { keepBarInPlace } from "./barInPlace";
import { keepScreenFit } from "./fitScreen";

// A page for whoever has the link, with nothing of the app around it.
const alone = together.standalone?.find((page) => page.at.test(window.location.pathname));
// The simple view (/simple) shares the login with the engineer view and nothing else.
const simpleMatch = isSimplePath(window.location.pathname);
// Asked for now, while the view's own code is still being fetched.
if (!alone) askEarly();
if (simpleMatch) readFirstPage(window.location.pathname);
const fetchView = alone
  ? alone.view
  : simpleMatch
    ? () => import("./simple/SimpleApp")
    : () => readWords().then(() => import("./App"));

/**
 * The view's code, fetched before anything is rendered. Through Suspense
 * alone React shows its empty fallback first and then holds it for 300 ms,
 * however soon the code arrives. A fetch that fails is left to lazy(), so
 * the error boundary gets it and its Retry fetches again.
 */
const loadView = () => fetchView().then((m) => m.default, () => lazy(fetchView));

// The simple view and a shared report have their own light and dark, and leave
// the theme chosen in the engineer view alone.
const ownLook = simpleMatch || !!alone?.ownLook;
if (ownLook) applyLook(alone ? "light" : undefined);
const Theme = ownLook ? React.Fragment : ThemeProvider;

function render(View) {
  ReactDOM.createRoot(document.getElementById("root")).render(
    <React.StrictMode>
      <Theme>
        {/* Catches a chunk that cannot be fetched (a deploy replaced it) as
            well as a crash outside every panel's own boundary. */}
        <ErrorBoundary name="havn" fullScreen>
          <Suspense fallback={null}>
            {alone ? (
              <View shareKey={decodeURIComponent(window.location.pathname.match(alone.at)[1])} />
            ) : simpleMatch ? (
              <AuthProvider>
                <View />
              </AuthProvider>
            ) : (
              <HintProvider>
                <AuthProvider>
                  <View />
                </AuthProvider>
              </HintProvider>
            )}
          </Suspense>
        </ErrorBoundary>
      </Theme>
    </React.StrictMode>,
  );
}

if (!alone) showBuild();
keepScreenFit();
keepBarInPlace();

// Decided before anything renders, so neither view flashes on the way to the other.
if (alone || simpleMatch) loadView().then(render);
else
  opensSimple(window.location.pathname).then((simple) => {
    if (simple) window.location.replace("/simple");
    else loadView().then(render);
  });
