import type { ReactNode } from "react";
import { useCopy } from "../context";
import ActionBar from "./ActionBar";
import Button, { ButtonLink } from "./Button";
import Heading from "./Heading";

/** A whole screen that says one thing: not found, no access, could not load. */
export default function Notice({ title, children, retry }: { title: string; children: ReactNode; retry?: () => void }) {
  const { t } = useCopy();
  return (
    <div className="sv-page">
      <Heading name={title} />
      <p className="sv-lead">{children}</p>
      <ActionBar>
        {retry ? (
          <Button kind="primary" onClick={retry}>
            {t("action.retry")}
          </Button>
        ) : (
          <ButtonLink kind="primary" href="/simple">
            {t("action.home")}
          </ButtonLink>
        )}
      </ActionBar>
    </div>
  );
}
