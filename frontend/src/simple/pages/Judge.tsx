import { useState } from "react";
import JudgePanel from "../../judge/JudgePanel";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import VoucherSheet from "../parts/VoucherSheet";

/** The rows that wait for somebody to say something about them. */
export default function Judge({ model }: { model: string | null }) {
  const { locale, t } = useCopy();
  const [voucher, setVoucher] = useState<string | null>(null);
  return (
    <div className="sv-page sv-judge">
      <Heading name={t("judge.title")} />
      <JudgePanel locale={locale} model={model} onVoucher={setVoucher} />
      {voucher && <VoucherSheet at={{ by: "voucher_number", value: voucher }} onClose={() => setVoucher(null)} />}
      <ActionBar>
        <ButtonLink href="/simple">{t("action.home")}</ButtonLink>
      </ActionBar>
    </div>
  );
}
