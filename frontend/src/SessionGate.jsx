import React from "react";
import { useAuth } from "./AuthContext";
import LoginPage from "./LoginPage";
import ClashDialog from "./simple/clash";

/**
 * The app behind the login page.
 *
 * When a session ends while somebody works, the app stays where it is under
 * the login page: what they had typed is there when they are back.
 */
export default function SessionGate({ children }) {
  const { authRequired, currentUser, needsSetup, handleLogin, left } = useAuth();
  if (authRequired && !currentUser) return <LoginPage onLogin={handleLogin} needsSetup={needsSetup} left={left} />;
  return (
    <>
      {authRequired && (
        <div style={{ position: "fixed", inset: 0, zIndex: 20000, overflow: "auto" }}>
          <LoginPage onLogin={handleLogin} endedFor={currentUser.username} />
        </div>
      )}
      <div style={{ display: "contents" }} inert={authRequired}>{children}<ClashDialog /></div>
    </>
  );
}
