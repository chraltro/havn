import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import { pageKey } from "../seen";
import type { MailAccount } from "../types";
import { useLoad } from "./useLoad";

const KINDS = ["gmail", "microsoft", "other"] as const;
type Kind = (typeof KINDS)[number];

/** The mail account e-mail is sent from: what it is, a trial, and the form that sets it up. For an administrator. */
export default function Mail() {
  const { locale, t } = useCopy();
  const { data, failure, reload, setData } = useLoad<MailAccount>(() => simple.mailAccount(), [], () => pageKey("mail", locale));
  const [editing, setEditing] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const keep = (now: MailAccount, text: string | null) => {
    setData(now);
    setSaid(text);
    setEditing(false);
  };
  return (
    <div className="sv-page">
      <Heading name={t("mail.title")} />
      {data.set_up && !editing ? <Set account={data} said={said} change={() => setEditing(true)} forget={(now) => keep(now, null)} /> : <Account account={data} saved={(now) => keep(now, t("mail.sent", { to: now.address! }))} />}
      <ActionBar>
        {editing && <Button onClick={() => setEditing(false)}>{t("action.cancel")}</Button>}
        <ButtonLink href="/simple/settings">{t("settings.title")}</ButtonLink>
        {/* The e-mail every morning is asked for there, and what led here. */}
        {said && !editing && <ButtonLink href="/simple">{t("action.home")}</ButtonLink>}
      </ActionBar>
    </div>
  );
}

function Set({ account, said, change, forget }: { account: MailAccount; said: string | null; change: () => void; forget: (now: MailAccount) => void }) {
  const { locale, t, why } = useCopy();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(said);
  const [problem, setProblem] = useState<string | null>(null);
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setSent(null);
    setProblem(null);
    try {
      await work();
    } catch (e) {
      setProblem(why(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <p className="sv-account">{t("mail.from", { address: account.address! })}</p>
      <p className="sv-inline">
        <Button disabled={busy} onClick={() => run(async () => setSent(t("mail.sent", { to: (await simple.tryMailAccount(locale)).to })))}>
          {t(busy ? "state.sending" : "mail.try")}
        </Button>
        <Button kind="quiet" disabled={busy} onClick={change}>
          {t("mail.change")}
        </Button>
        <Button kind="quiet" disabled={busy} onClick={() => run(async () => forget(await simple.forgetMailAccount()))}>
          {t("mail.forget")}
        </Button>
      </p>
      {sent && (
        <p className="sv-line" role="status">
          <Mark tone="pass" />
          <span>{sent}</span>
        </p>
      )}
      {problem && <p role="alert">{problem}</p>}
    </>
  );
}

function Account({ account, saved }: { account: MailAccount; saved: (now: MailAccount) => void }) {
  const { locale, t, why } = useCopy();
  const [kind, setKind] = useState<Kind>(account.kind ?? "gmail");
  const own = account.kind === "other";
  const [form, setForm] = useState({ address: account.address ?? "", password: "", host: own ? (account.host ?? "") : "", port: String((own && account.port) || 587) });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const put = (part: Partial<typeof form>) => setForm({ ...form, ...part });
  const ready = form.address.includes("@") && form.password && (kind !== "other" || (form.host.trim() && Number(form.port) > 0));
  const save = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const { address, password, host, port } = form;
      saved(await simple.setMailAccount({ kind, address: address.trim(), password, ...(kind === "other" ? { host: host.trim(), port: Number(port) } : {}) }, locale));
    } catch (e) {
      setProblem(why(e));
      setBusy(false);
    }
  };
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (ready && !busy) save();
      }}
    >
      <p className="sv-lead">{t("mail.text")}</p>
      <Field field={{ name: "kind", label: t("mail.kind"), type: "select", required: true, options: KINDS.map((id) => ({ id, label: t(`mail.kind_${id}`) })) }} value={kind} onChange={(v) => setKind(v as Kind)} disabled={busy} />
      {kind === "other" && (
        <>
          <Field field={{ name: "host", label: t("mail.host"), help: t("mail.host_help"), required: true }} value={form.host} onChange={(host) => put({ host })} disabled={busy} maxLength={253} />
          <Field field={{ name: "port", label: t("mail.port"), type: "number", required: true }} value={form.port} onChange={(port) => put({ port })} disabled={busy} />
        </>
      )}
      <Field field={{ name: "address", label: t("mail.address"), required: true }} value={form.address} onChange={(address) => put({ address })} disabled={busy} maxLength={254} />
      <Field
        field={{ name: "password", label: t(kind === "gmail" ? "mail.app_password" : "mail.password"), help: kind === "other" ? undefined : t(`mail.help_${kind}`), type: "secret", required: true, autocomplete: "off" }}
        value={form.password}
        onChange={(password) => put({ password })}
        disabled={busy}
        maxLength={500}
      />
      <Button type="submit" kind="primary" disabled={busy || !ready}>
        {t(busy ? "state.sending" : "mail.save")}
      </Button>
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </form>
  );
}
