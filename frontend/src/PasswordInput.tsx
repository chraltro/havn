import { useState, type CSSProperties, type InputHTMLAttributes } from "react";

interface Props extends InputHTMLAttributes<HTMLInputElement> {
  /** What the button that shows the characters is called, and the one that hides them again. */
  words: { show: string; hide: string };
  box?: CSSProperties;
}

/** A field for something secret, with an eye that shows what was typed. */
export default function PasswordInput({ words, box, style, disabled, ...rest }: Props) {
  const [seen, setSeen] = useState(false);
  return (
    <span style={{ position: "relative", display: "block", ...box }}>
      <input {...rest} disabled={disabled} type={seen ? "text" : "password"} style={{ ...style, width: "100%", boxSizing: "border-box", paddingRight: 48 }} />
      <button
        type="button"
        aria-label={seen ? words.hide : words.show}
        title={seen ? words.hide : words.show}
        disabled={disabled}
        // The field keeps the cursor, and a phone its keyboard.
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => setSeen(!seen)}
        style={{
          position: "absolute", inset: "0 0 0 auto", width: 46, minHeight: 0, display: "grid", placeItems: "center",
          padding: 0, border: 0, background: "none", color: "inherit", opacity: 0.7, cursor: "pointer",
        }}
      >
        <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
          <path d="M1.8 10S4.8 4.4 10 4.4 18.2 10 18.2 10 15.2 15.6 10 15.6 1.8 10 1.8 10Z" />
          <circle cx="10" cy="10" r="2.5" />
          {seen && <path d="M3.5 16.5 16.5 3.5" />}
        </svg>
      </button>
    </span>
  );
}
