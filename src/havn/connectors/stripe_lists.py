"""What Stripe has, as its API of 2026 lists it, and how it is read."""

from __future__ import annotations

import time
from typing import Any

from havn.connectors.service_lists import ServiceList, ask, by_name, load_lists

BASE = "https://api.stripe.com"
PAGE_DELAY = 0.2  # seconds between pages

_PAY, _SELL = ("Betaling", "Payments"), ("Fakturering", "Billing")
_GOODS, _MONEY = ("Varer og rabatter", "Products and discounts"), ("Penger inn og ut", "Money movement")
_CARDS, _RISK = ("Kort dere utsteder", "Card issuing"), ("Svindel og identitet", "Fraud and identity")
_TREASURY, _TERMINAL = ("Kontoer i Stripe Treasury", "Stripe Treasury accounts"), ("Betalingsterminaler", "Payment terminals")
_OTHER = ("Oppsett og logg", "Setup and log")

# Left out: the lists for testing, previews of what is not made yet, and the keys that apps keep.
LISTS = by_name(
    ServiceList("charges", "/v1/charges", "Betalinger", "Charges", _PAY),
    ServiceList("customers", "/v1/customers", "Kunder", "Customers", _SELL),
    ServiceList("invoices", "/v1/invoices", "Fakturaer", "Invoices", _SELL),
    # Without the status, Stripe leaves out the ones that are cancelled.
    ServiceList("subscriptions", "/v1/subscriptions?status=all", "Abonnementer", "Subscriptions", _SELL),
    ServiceList("payment_intents", "/v1/payment_intents", "Betalingsforsøk", "Payment intents", _PAY),
    ServiceList("products", "/v1/products", "Varer", "Products", _GOODS),
    ServiceList("prices", "/v1/prices", "Priser", "Prices", _GOODS),
    ServiceList("balance_transactions", "/v1/balance_transactions", "Saldobevegelser", "Balance transactions", _MONEY),
    ServiceList("refunds", "/v1/refunds", "Refusjoner", "Refunds", _PAY),
    ServiceList("disputes", "/v1/disputes", "Tvister", "Disputes", _PAY),
    ServiceList("checkout_sessions", "/v1/checkout/sessions", "Økter i kassen", "Checkout sessions", _PAY),
    ServiceList("payment_links", "/v1/payment_links", "Betalingslenker", "Payment links", _PAY),
    ServiceList("payment_methods", "/v1/payment_methods", "Betalingsmåter", "Payment methods", _PAY),
    ServiceList("payment_records", "/v1/payment_records", "Registrerte betalinger", "Payment records", _PAY),
    ServiceList("setup_intents", "/v1/setup_intents", "Lagring av betalingsmåte", "Setup intents", _PAY),
    ServiceList("setup_attempts", "/v1/setup_attempts?setup_intent={id}", "Forsøk på å lagre betalingsmåte", "Setup attempts", _PAY, "setup_intents"),
    ServiceList("invoice_lines", "/v1/invoices/{id}/lines", "Fakturalinjer", "Invoice lines", _SELL, "invoices"),
    ServiceList("invoice_items", "/v1/invoiceitems", "Poster til kommende fakturaer", "Invoice items", _SELL),
    ServiceList("invoice_payments", "/v1/invoice_payments", "Innbetalinger på fakturaer", "Invoice payments", _SELL),
    ServiceList("subscription_items", "/v1/subscription_items?subscription={id}", "Abonnementslinjer", "Subscription items", _SELL, "subscriptions"),
    ServiceList("subscription_schedules", "/v1/subscription_schedules", "Planlagte abonnementer", "Subscription schedules", _SELL),
    ServiceList("credit_notes", "/v1/credit_notes", "Kreditnotaer", "Credit notes", _SELL),
    ServiceList("quotes", "/v1/quotes", "Tilbud", "Quotes", _SELL),
    ServiceList("customer_balance_transactions", "/v1/customers/{id}/balance_transactions", "Endringer i kundenes saldo", "Customer balance transactions", _SELL, "customers"),
    ServiceList("customer_tax_ids", "/v1/customers/{id}/tax_ids", "Kundenes mva-numre", "Customer tax IDs", _SELL, "customers"),
    ServiceList("billing_meters", "/v1/billing/meters", "Målere for forbruk", "Billing meters", _SELL),
    ServiceList("billing_alerts", "/v1/billing/alerts", "Varsler om forbruk", "Billing alerts", _SELL),
    ServiceList("billing_credit_grants", "/v1/billing/credit_grants", "Tildelt kreditt", "Credit grants", _SELL),
    ServiceList("billing_portal_configurations", "/v1/billing_portal/configurations", "Oppsett av kundeportalen", "Customer portal configurations", _OTHER),
    ServiceList("plans", "/v1/plans", "Planer", "Plans", _GOODS),
    ServiceList("coupons", "/v1/coupons", "Rabattkuponger", "Coupons", _GOODS),
    ServiceList("promotion_codes", "/v1/promotion_codes", "Rabattkoder", "Promotion codes", _GOODS),
    ServiceList("shipping_rates", "/v1/shipping_rates", "Fraktpriser", "Shipping rates", _GOODS),
    ServiceList("tax_rates", "/v1/tax_rates", "Mva-satser", "Tax rates", _GOODS),
    ServiceList("tax_codes", "/v1/tax_codes", "Mva-koder", "Tax codes", _GOODS),
    ServiceList("tax_registrations", "/v1/tax/registrations", "Mva-registreringer", "Tax registrations", _GOODS),
    ServiceList("entitlement_features", "/v1/entitlements/features", "Funksjoner i varene", "Entitlement features", _GOODS),
    ServiceList("active_entitlements", "/v1/entitlements/active_entitlements?customer={id}", "Funksjoner kundene har", "Active entitlements", _GOODS, "customers"),
    ServiceList("payouts", "/v1/payouts", "Utbetalinger til banken", "Payouts", _MONEY),
    ServiceList("transfers", "/v1/transfers", "Overføringer", "Transfers", _MONEY),
    ServiceList("topups", "/v1/topups", "Påfyll av saldo", "Top-ups", _MONEY),
    ServiceList("application_fees", "/v1/application_fees", "Plattformgebyrer", "Application fees", _MONEY),
    ServiceList("accounts", "/v1/accounts", "Tilknyttede kontoer", "Connected accounts", _MONEY),
    ServiceList("exchange_rates", "/v1/exchange_rates", "Valutakurser", "Exchange rates", _MONEY),
    ServiceList("financial_connections_accounts", "/v1/financial_connections/accounts", "Kundenes bankkontoer", "Financial connections accounts", _MONEY),
    ServiceList("financial_connections_transactions", "/v1/financial_connections/transactions?account={id}", "Bevegelser på kundenes bankkontoer", "Financial connections transactions", _MONEY, "financial_connections_accounts"),
    ServiceList("issuing_cards", "/v1/issuing/cards", "Utstedte kort", "Issued cards", _CARDS),
    ServiceList("issuing_cardholders", "/v1/issuing/cardholders", "Kortholdere", "Cardholders", _CARDS),
    ServiceList("issuing_authorizations", "/v1/issuing/authorizations", "Reservasjoner på kort", "Card authorizations", _CARDS),
    ServiceList("issuing_transactions", "/v1/issuing/transactions", "Kjøp på kort", "Card transactions", _CARDS),
    ServiceList("issuing_disputes", "/v1/issuing/disputes", "Tvister om kortkjøp", "Card disputes", _CARDS),
    ServiceList("issuing_tokens", "/v1/issuing/tokens?card={id}", "Kort i mobiler", "Card tokens", _CARDS, "issuing_cards"),
    ServiceList("issuing_personalization_designs", "/v1/issuing/personalization_designs", "Kortdesign", "Card designs", _CARDS),
    ServiceList("issuing_physical_bundles", "/v1/issuing/physical_bundles", "Korttyper", "Physical card bundles", _CARDS),
    ServiceList("radar_early_fraud_warnings", "/v1/radar/early_fraud_warnings", "Tidlige svindelvarsler", "Early fraud warnings", _RISK),
    ServiceList("radar_value_lists", "/v1/radar/value_lists", "Lister i svindelfilteret", "Radar value lists", _RISK),
    ServiceList("radar_value_list_items", "/v1/radar/value_list_items?value_list={id}", "Innholdet i svindellistene", "Radar value list items", _RISK, "radar_value_lists"),
    ServiceList("reviews", "/v1/reviews", "Manuelle kontroller", "Reviews", _RISK),
    ServiceList("identity_verification_sessions", "/v1/identity/verification_sessions", "Identitetskontroller", "Identity verification sessions", _RISK),
    ServiceList("identity_verification_reports", "/v1/identity/verification_reports", "Resultat av identitetskontroller", "Identity verification reports", _RISK),
    ServiceList("treasury_financial_accounts", "/v1/treasury/financial_accounts", "Kontoer", "Financial accounts", _TREASURY),
    *(ServiceList(f"treasury_{name}", f"/v1/treasury/{name}?financial_account={{id}}", nb, en, _TREASURY, "treasury_financial_accounts")
      for name, nb, en in (
          ("transactions", "Bevegelser", "Transactions"), ("transaction_entries", "Bevegelser, post for post", "Transaction entries"),
          ("inbound_transfers", "Overføringer inn", "Inbound transfers"), ("outbound_transfers", "Overføringer ut", "Outbound transfers"),
          ("outbound_payments", "Betalinger ut", "Outbound payments"), ("received_credits", "Mottatte innbetalinger", "Received credits"),
          ("received_debits", "Mottatte trekk", "Received debits"), ("credit_reversals", "Tilbakeførte innbetalinger", "Credit reversals"),
          ("debit_reversals", "Tilbakeførte trekk", "Debit reversals"))),
    ServiceList("terminal_locations", "/v1/terminal/locations", "Steder", "Locations", _TERMINAL),
    ServiceList("terminal_readers", "/v1/terminal/readers", "Terminaler", "Readers", _TERMINAL),
    ServiceList("terminal_configurations", "/v1/terminal/configurations", "Oppsett", "Configurations", _TERMINAL),
    ServiceList("climate_orders", "/v1/climate/orders", "Klimabestillinger", "Climate orders", _OTHER),
    ServiceList("climate_products", "/v1/climate/products", "Klimaprodukter", "Climate products", _OTHER),
    ServiceList("climate_suppliers", "/v1/climate/suppliers", "Klimaleverandører", "Climate suppliers", _OTHER),
    ServiceList("events", "/v1/events", "Hendelser de siste 30 dagene", "Events of the last 30 days", _OTHER),
    ServiceList("files", "/v1/files", "Filer", "Files", _OTHER),
    ServiceList("file_links", "/v1/file_links", "Lenker til filer", "File links", _OTHER),
    ServiceList("report_runs", "/v1/reporting/report_runs", "Kjørte rapporter", "Report runs", _OTHER),
    ServiceList("report_types", "/v1/reporting/report_types", "Rapporttyper", "Report types", _OTHER),
    ServiceList("scheduled_query_runs", "/v1/sigma/scheduled_query_runs", "Planlagte spørringer", "Scheduled query runs", _OTHER),
    ServiceList("payment_method_configurations", "/v1/payment_method_configurations", "Oppsett av betalingsmåter", "Payment method configurations", _OTHER),
    ServiceList("payment_method_domains", "/v1/payment_method_domains", "Domener for betaling", "Payment method domains", _OTHER),
    ServiceList("invoice_rendering_templates", "/v1/invoice_rendering_templates", "Fakturamaler", "Invoice templates", _OTHER),
    ServiceList("country_specs", "/v1/country_specs", "Regler per land", "Country specs", _OTHER),
    ServiceList("webhook_endpoints", "/v1/webhook_endpoints", "Mottakere av varsler", "Webhook endpoints", _OTHER),
)


def load(db: Any, tables: list[str], schema: str, api_key: str) -> None:
    """Every row and every field of ``tables``."""
    headers = {"Authorization": f"Bearer {api_key}"}

    def read(path: str, _: ServiceList) -> list[dict]:
        first = f"{BASE}{path}{'&' if '?' in path else '?'}limit=100"
        rows, url = [], first
        while url:
            data, _headers = ask(url, headers)
            page = data.get("data") or []
            rows += page
            url = f"{first}&starting_after={page[-1]['id']}" if data.get("has_more") and page else None
            if url:
                time.sleep(PAGE_DELAY)
        return rows

    load_lists(db, tables, schema, "stripe_", LISTS, read)
