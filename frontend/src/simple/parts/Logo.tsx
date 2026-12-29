import { useEffect, useState } from "react";
import { simple } from "../api";
import { useLook } from "../look";

let asked: Promise<string | null> | null = null;

/** Fetched once for all the pages that show it. A page is complete without it. */
const logo = () =>
  (asked ??= simple.logo().then(
    (got) => got.logo ?? null,
    () => {
      asked = null;
      return null;
    },
  ));

/** The settings changed it. */
export const forgetLogo = () => {
  asked = null;
};

/** The company's own logo. It says nothing a reader is not told by the title under it. */
export function LogoPicture({ src, dark }: { src: string | null | undefined; dark?: boolean }) {
  const look = useLook();
  // Most logos are made for white paper.
  return src ? <img className={(dark ?? look === "dark") ? "sv-logo sv-logo-paper" : "sv-logo"} src={src} alt="" /> : null;
}

export default function Logo({ dark }: { dark?: boolean }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let there = true;
    void logo().then((got) => there && setSrc(got));
    return () => {
      there = false;
    };
  }, []);
  return <LogoPicture src={src} dark={dark} />;
}
