import React, { useEffect, useState } from "react";
import { api } from "./api";
import { useAuth } from "./AuthContext";
import { isSimplePath, rememberView, simpleConfig } from "./simple/entry";

const TEXT = {
  en: {
    signIn: "Sign in",
    signInLead: "Sign in to your data platform",
    create: "Create account",
    createForm: "Create admin account",
    createLead: "Create your admin account",
    displayName: "Display Name",
    displayNameHint: "Your name",
    username: "Username",
    usernameHint: "Enter username",
    password: "Password",
    passwordHint: "Enter password",
    code: "Setup code",
    codeHint: "The code this server was started with",
    working: "...",
  },
  nb: {
    signIn: "Logg inn",
    signInLead: "Logg inn for å se tallene",
    create: "Opprett konto",
    createForm: "Opprett konto",
    createLead: "Opprett den første kontoen",
    displayName: "Navn",
    displayNameHint: "Fornavn og etternavn",
    username: "Brukernavn",
    usernameHint: "Bokstavene a til z, tall, punktum og strek",
    password: "Passord",
    passwordHint: "Minst 8 tegn",
    code: "Oppsettskode",
    codeHint: "Koden du fikk sammen med adressen",
    working: "Et øyeblikk",
  },
};

/** What went wrong, in Norwegian. The server and the request layer answer in English. */
function errorInNorwegian(message) {
  if (/Authentication required|Invalid credentials/.test(message)) return "Feil brukernavn eller passord.";
  if (/setup code/i.test(message)) return "Oppsettskoden stemmer ikke.";
  if (/\(429\)|Rate limited/.test(message)) return "For mange forsøk. Vent et minutt og prøv igjen.";
  if (/> password:/.test(message)) return "Passordet må ha minst 8 tegn.";
  if (/> username:/.test(message)) return "Brukernavnet kan ha bokstavene a til z, tall, punktum og strek.";
  if (/Setup already completed/.test(message)) return "Kontoen er alt opprettet. Last siden på nytt og logg inn.";
  if (/Network error|timed out/.test(message)) return "Fikk ikke kontakt med serveren. Prøv igjen.";
  return "Det gikk ikke. Prøv igjen om litt.";
}

// A server that does not say which view it opens with gets the English page.
const CONFIG_WAIT_MS = 1500;

/**
 * The page's language and look: Norwegian on a server that opens with the
 * simple view in Norwegian, and the simple view's own look where that is the
 * view people come to. Null until the server has said which.
 */
function useLogin() {
  const [login, setLogin] = useState(null);
  useEffect(() => {
    let stopped = false;
    const settle = (value) => !stopped && setLogin((known) => known ?? value);
    const plainEnglish = { locale: "en", simple: false };
    simpleConfig().then(
      (c) => {
        const simple = c.enabled && c.default_view === "simple";
        settle({ locale: simple && c.locale === "nb" ? "nb" : "en", simple });
      },
      () => settle(plainEnglish),
    );
    const timer = setTimeout(() => settle(plainEnglish), CONFIG_WAIT_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);
  return login;
}

function Field({ st, id, label, hint, value, onChange, type, required, ...rest }) {
  return (
    <div style={st.fieldGroup}>
      <label htmlFor={id} style={st.label}>{label}</label>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={hint}
        type={type}
        style={st.input}
        aria-required={required ? "true" : undefined}
        {...rest}
      />
    </div>
  );
}

export default function LoginPage({ onLogin, needsSetup }) {
  const { setupCodeRequired } = useAuth();
  const login = useLogin();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [setupCode, setSetupCode] = useState("");
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  if (!login) return null;
  const { locale, simple } = login;
  const st = simple ? quiet : loud;
  const t = TEXT[locale];
  const norwegian = locale === "nb";
  const needsCode = needsSetup && setupCodeRequired;

  async function handleSubmit(e) {
    e.preventDefault();
    const missing = [...e.currentTarget.querySelectorAll("[aria-required]")].find((field) => !field.value);
    if (missing) {
      missing.focus();
      return;
    }
    setLoading(true);
    setError(null);
    try {
      let result;
      if (needsSetup) {
        result = await api.setup(username, password, displayName || username, needsCode ? setupCode.trim() : undefined);
      } else {
        result = await api.login(username, password);
      }
      api.setToken(result.token);
      if (needsSetup && norwegian && !isSimplePath(window.location.pathname)) {
        // The workspace is empty and its owner starts in the simple view,
        // whichever address they arrived on.
        rememberView("simple");
        window.location.replace("/simple");
        return;
      }
      onLogin(result);
    } catch (err) {
      setError(norwegian ? errorInNorwegian(err.message) : err.message);
    }
    setLoading(false);
  }

  // The Norwegian hints are rules for a new account, which nobody needs to sign in.
  const hints = needsSetup || !norwegian;
  const action = needsSetup ? t.create : t.signIn;
  return (
    <div style={st.backdrop} lang={locale}>
      <form onSubmit={handleSubmit} style={st.card} aria-label={needsSetup ? t.createForm : t.signIn}>
        <div style={st.logo}>
          <img src="/logo.svg" alt="havn" width={simple ? 40 : 48} height={simple ? 40 : 48} style={{ marginBottom: "8px" }} />
          <div>havn</div>
        </div>
        <div style={st.subtitle}>{needsSetup ? t.createLead : t.signInLead}</div>

        {error && <div style={st.error} role="alert">{error}</div>}

        {needsCode && (
          <Field
            st={st} id="login-setup-code" label={t.code} hint={t.codeHint} value={setupCode} onChange={setSetupCode}
            required autoFocus autoComplete="off" spellCheck={false}
          />
        )}
        {needsSetup && (
          <Field
            st={st} id="login-display-name" label={t.displayName} hint={t.displayNameHint}
            value={displayName} onChange={setDisplayName}
          />
        )}
        <Field
          st={st} id="login-username" label={t.username} hint={hints ? t.usernameHint : undefined}
          value={username} onChange={setUsername} required autoFocus={!needsCode}
        />
        <Field
          st={st} id="login-password" label={t.password} hint={hints ? t.passwordHint : undefined}
          value={password} onChange={setPassword} type="password" required
        />
        <button type="submit" disabled={loading || (!simple && (!username || !password || (needsCode && !setupCode)))} style={st.btn} aria-label={action}>
          {loading ? t.working : action}
        </button>
      </form>
    </div>
  );
}

const loud = {
  // The screen the browser's bars leave free, which on a phone is less than 100vh, and room to grow when the form is taller.
  backdrop: { display: "flex", alignItems: "center", justifyContent: "center", minHeight: "100dvh", boxSizing: "border-box", background: "var(--havn-bg)", fontFamily: "var(--havn-font)" },
  card: { width: "360px", padding: "36px", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", display: "flex", flexDirection: "column", gap: "16px", boxShadow: "0 4px 24px rgba(0,0,0,0.15)" },
  logo: { display: "flex", flexDirection: "column", alignItems: "center", fontSize: "36px", fontWeight: 800, fontFamily: "var(--havn-font)", color: "var(--havn-accent)", textAlign: "center", letterSpacing: "-2px" },
  subtitle: { fontSize: "13px", color: "var(--havn-text-secondary)", textAlign: "center", marginBottom: "4px" },
  error: { padding: "8px 12px", background: "color-mix(in srgb, var(--havn-red) 12%, transparent)", border: "1px solid color-mix(in srgb, var(--havn-red) 30%, transparent)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-red)", fontSize: "12px" },
  fieldGroup: { display: "flex", flexDirection: "column", gap: "4px" },
  label: { fontSize: "11px", fontWeight: 600, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: "0.5px" },
  input: { padding: "10px 12px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", fontSize: "14px" },
  btn: { padding: "11px", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)", borderRadius: "var(--havn-radius-lg)", color: "var(--havn-on-green)", cursor: "pointer", fontSize: "14px", fontWeight: 600, marginTop: "4px" },
};

/** The simple view's panel, fields and button. */
const quiet = {
  backdrop: loud.backdrop,
  // Tighter on a short screen, so that creating the account needs no scrolling.
  card: { width: "400px", maxWidth: "100vw", padding: "clamp(20px, 4dvh, 32px) clamp(20px, 7vw, 32px)", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)", display: "flex", flexDirection: "column", gap: "clamp(12px, 2.4dvh, 20px)" },
  logo: { display: "flex", flexDirection: "column", alignItems: "center", fontSize: "26px", fontWeight: 500, lineHeight: 1.2, color: "var(--havn-text)", letterSpacing: "-0.015em" },
  subtitle: { fontSize: "16px", color: "color-mix(in srgb, var(--havn-text) 30%, var(--havn-text-secondary))", textAlign: "center" },
  error: { ...loud.error, borderRadius: "var(--havn-radius)", color: "color-mix(in srgb, var(--havn-text) 25%, var(--havn-red))", fontSize: "15px" },
  fieldGroup: { display: "flex", flexDirection: "column", gap: "6px" },
  label: { fontSize: "15px", fontWeight: 500, color: "var(--havn-text)" },
  input: { height: "48px", padding: "0 14px", background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-text-secondary)", borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "16px" },
  btn: { minHeight: "48px", background: "var(--havn-accent)", border: "1px solid var(--havn-accent)", borderRadius: "var(--havn-radius)", color: "var(--havn-on-accent)", cursor: "pointer", fontSize: "15px", fontWeight: 500, marginTop: "4px" },
};
