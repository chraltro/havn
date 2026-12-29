import { useCopy } from "../context";
import type { OpeningRow, Price } from "../types";

/** What a product is sold for now, and what it must cost, with and without VAT. */
export function PriceOf({ of }: { of: Price }) {
  const { t } = useCopy();
  if (!of.now) return <p>{of.said}</p>;
  return (
    <>
      <table className="sv-prices">
        <thead>
          <tr>
            <td />
            <th scope="col">{t("price.now")}</th>
            <th scope="col">{t("price.must")}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">{t(of.vat ? "price.without_vat" : "price.price")}</th>
            <td>{of.now}</td>
            <td>
              <b>{of.must}</b>
            </td>
          </tr>
          {of.vat && (
            <tr>
              <th scope="row">{of.vat.label}</th>
              <td>{of.vat.now}</td>
              <td>
                <b>{of.vat.must}</b>
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {of.enough && <p>{of.said}</p>}
    </>
  );
}

/** The products with their prices, one under the other. */
export default function Prices({ rows }: { rows: OpeningRow[] }) {
  const { t } = useCopy();
  const priced = rows.flatMap((r) => (r.detail?.price ? [{ name: r.label, ...r.detail.price }] : []));
  const vat = priced.find((p) => p.vat)?.vat;
  return (
    <table className="sv-prices" data-list="">
      <thead>
        <tr>
          <td />
          <th scope="col">{t("price.now")}</th>
          <th scope="col">{t("price.must")}</th>
        </tr>
      </thead>
      {priced.map((p) => (
        <tbody key={p.name}>
          <tr>
            <th scope="row">{p.name}</th>
            <td>{p.now ?? ""}</td>
            <td>
              <b>{p.must}</b>
            </td>
          </tr>
          {p.vat && (
            <tr className="sv-small">
              <th scope="row">{vat!.label}</th>
              <td>{p.vat.now}</td>
              <td>{p.vat.must}</td>
            </tr>
          )}
        </tbody>
      ))}
    </table>
  );
}
