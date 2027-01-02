import { useState } from "react";
import JudgePanel from "../../judge/JudgePanel";
import type { Finding } from "../../judge/why";
import { useCopy } from "../context";
import Heading from "../parts/Heading";
import VoucherSheet from "../parts/VoucherSheet";

/** The rows that wait for somebody to say something about them. */
export default function Judge({ model }: { model: string | null }) {
  const { locale, t } = useCopy();
  const [voucher, setVoucher] = useState<{ number: string | null; of: Finding } | null>(null);
  return (
    <div className="sv-page sv-judge">
      <Heading name={t("judge.title")} />
      <JudgePanel locale={locale} model={model} onVoucher={(number, of) => setVoucher({ number, of })} />
      {voucher && <VoucherSheet at={voucher.number === null ? null : { by: "voucher_number", value: voucher.number }} of={voucher.of} onClose={() => setVoucher(null)} />}
    </div>
  );
}
