import { useContext, useId, useState } from "react";
import { useAuth } from "../../AuthContext";
import { chooseBoards, OfferedContext } from "../boards/choice";
import { useCopy, useEngineerLink } from "../context";
import { chooseLook, useHighContrast, useLook } from "../look";
import { navigate } from "../route";
import Link from "./Link";
import { useMenu } from "./useMenu";
import { inWindow } from "../../a11y";

const MAY = { viewer: "see", editor: "ask", admin: "connect" } as const;

/** Who is signed in, what they are called and may do, and the way out. */
export function useMe() {
  const { t } = useCopy();
  const { authEnabled, currentUser, handleLogout } = useAuth();
  const me = authEnabled ? currentUser : null;
  // An administrator sees the page as anybody with a role.
  const role = me?.username.match(/^role:(viewer|editor)$/)?.[1] as "viewer" | "editor" | undefined;
  const signOut = () => {
    navigate("/simple", { replace: true });
    handleLogout();
  };
  return { me, name: me ? me.display_name || (role ? t(`nav.${role}`) : me.username) : t("nav.menu"), may: me && MAY[me.role as keyof typeof MAY], signOut };
}

/** Who is signed in and what they may do, their settings and the way out. In the top right corner of every page. */
export default function MeMenu() {
  const { t } = useCopy();
  const { me, name, may, signOut } = useMe();
  const boards = useContext(OfferedContext);
  const engineer = useEngineerLink();
  const dark = useLook() === "dark";
  const contrast = useHighContrast();
  const [open, setOpen] = useState(false);
  const id = useId();
  const { box, onKeyDown } = useMenu(open, setOpen);
  const [first, ...rest] = name.split(" ");
  return (
    <span className="sv-menu sv-more sv-me" ref={box} onKeyDown={onKeyDown}>
      <button type="button" aria-label={name} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>
        {first}
        {!!rest.length && <span className="sv-me-rest"> {rest.join(" ")}</span>}
      </button>
      {open && (
        <span ref={inWindow} className="sv-menu-list" role="menu" id={id} aria-label={name}>
          {may && (
            <span className="sv-menu-said" role="presentation">
              {t(`settings.can_${may}`)}
            </span>
          )}
          <Link role="menuitem" href="/simple/settings" onClick={() => setOpen(false)}>
            {t("settings.title")}
          </Link>
          {!contrast && (
            <button type="button" role="menuitem" onClick={() => (chooseLook(dark ? "light" : "dark"), setOpen(false))}>
              {t(dark ? "look.to_light" : "look.to_dark")}
            </button>
          )}
          {boards && (
            <button type="button" role="menuitem" onClick={() => chooseBoards(true)}>
              {t("boards.newer")}
            </button>
          )}
          {engineer && (
            <Link role="menuitem" href="/">
              {t("nav.engineer")} <span className="sv-small">{t("nav.engineer_for")}</span>
            </Link>
          )}
          {me && (
            <button type="button" role="menuitem" className="sv-menu-new" onClick={signOut}>
              {t("nav.sign_out")}
            </button>
          )}
        </span>
      )}
    </span>
  );
}
