import { Suspense } from "react";
import { useAuth } from "./AuthContext";
import { together } from "./parts";
import ClashDialog from "./simple/clash";

const { SignIn } = together;

/**
 * The app behind the login page.
 *
 * When a session ends while somebody works, the app stays where it is under
 * the login page: what they had typed is there when they are back.
 */
export default function SessionGate({ children }) {
  const { authRequired, currentUser, needsSetup, handleLogin, left } = useAuth();
  if (authRequired && !currentUser) return <Suspense fallback={null}><SignIn onLogin={handleLogin} needsSetup={needsSetup} left={left} /></Suspense>;
  return (
    <>
      {authRequired && (
        <div style={{ position: "fixed", inset: 0, zIndex: 20000, overflow: "auto" }}>
          <Suspense fallback={null}><SignIn onLogin={handleLogin} endedFor={currentUser.username} /></Suspense>
        </div>
      )}
      <div style={{ display: "contents" }} inert={authRequired}>{children}<ClashDialog /></div>
    </>
  );
}
