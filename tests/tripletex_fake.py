"""A local stand-in for the Tripletex API, for tests.

The field and parameter names are copied from Tripletex's OpenAPI document,
version 2.75.25, and a request that uses any other name is refused. Every
company, person, number and token is made up.
"""

from __future__ import annotations

import base64
import json
import random
import re
import threading
from collections import Counter
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

API_TOKEN = "tlxr_made-up-refresh-token"
OFFICE_TOKEN = "tlxr_made-up-accounting-office-token"
CONSUMER, EMPLOYEE = "made-up-consumer", "made-up-employee"

FIELDS = {
    "Customer": """
        accountManager bankAccountPresentation bankAccounts canBeMarkedAsIntercompany category1 category2
        category3 changes currency customerNumber deliveryAddress department description discountPercentage
        displayName email emailAttachmentType globalLocationNumber id invoiceEmail
        invoiceSMSNotificationNumber invoiceSendMethod invoiceSendSMSNotification invoicesDueIn
        invoicesDueInType isAutomaticNoticeOfDebtCollectionEnabled isAutomaticReminderEnabled
        isAutomaticSoftReminderEnabled isCustomer isFactoring isInactive isPrivateIndividual isSupplier
        language ledgerAccount name organizationNumber overdueNoticeEmail phoneNumber phoneNumberMobile
        physicalAddress postalAddress singleCustomerInvoice supplierNumber unitCompanyId url version website
    """.split(),
    "Address": """
        addressAsString addressLine1 addressLine2 bnr changes city country displayName
        displayNameInklMatrikkel fnr gnr id knr postalCode snr unitNumber url version
    """.split(),
    "Invoice": """
        amount amountCurrency amountCurrencyOutstanding amountCurrencyOutstandingTotal amountExcludingVat
        amountExcludingVatCurrency amountOutstanding amountOutstandingTotal amountRoundoff
        amountRoundoffCurrency changes comment creditedInvoice currency customer deliveryDate documentId
        ehfSendStatus id invoiceComment invoiceDate invoiceDueDate invoiceNumber invoiceRemark invoiceRemarks
        isApproved isCharged isCreditNote isCredited isHistorical isPeriodizationPossible isPlanned kid
        orderLines orders paidAmount paymentTypeId postings projectInvoiceDetails reminders sumRemits
        travelReports url version voucher
    """.split(),
    "Currency": """
        changes code description displayName factor id isDisabled url version
    """.split(),
    "Account": """
        balanceGroup bankAccountCountry bankAccountIBAN bankAccountNumber bankAccountSWIFT bankName changes
        currency department description displayName groupingCode id invoicingDepartment
        isApplicableForSupplierInvoice isBankAccount isCloseable isInactive isInvoiceAccount isPostingsExist
        ledgerType legalVatTypes name number numberPretty quantityType1 quantityType2 requireReconciliation
        requiresDepartment requiresFreeDimension1 requiresFreeDimension2 requiresFreeDimension3
        requiresProject saftCode type url vatLocked vatType version
    """.split(),
    "Posting": """
        account amortizationAccount amortizationEndDate amortizationStartDate amount amountCurrency
        amountGross amountGrossCurrency asset changes closeGroup currency customer date department description
        employee externalRef freeAccountingDimension1 freeAccountingDimension2 freeAccountingDimension3 id
        intercompanyId invoiceNumber isAmountVatClosed isVatReadonly matched postingRuleId product project
        quantityAmount1 quantityAmount2 quantityType1 quantityType2 row supplier systemGenerated
        taxTransactionType taxTransactionTypeId termOfPayment type url vatType version voucher
    """.split(),
    "Company": """
        accountantOrSimilar address changes companyMigration currency displayName email endDate faxNumber id
        invoiceShowDeliveryDate name organizationNumber phoneNumber phoneNumberMobile startDate type url version
    """.split(),
    "BalanceSheetAccount": "account balanceChange balanceIn balanceOut endDate startDate".split(),
    "WhoAmI": """
        actualEmployeeId company companyId employee employeeId employeeIsProxy language loggedInWithConnect
    """.split(),
    "Voucher": """
        attachment changes date description displayName document ediDocument externalVoucherNumber id number
        numberAsString postings reverseVoucher supplierVoucherType tempNumber url vendorInvoiceNumber version
        voucherType wasAutoMatched year
    """.split(),
}
REFS = {"postalAddress": "Address", "customer": "Customer", "currency": "Currency", "account": "Account",
        "voucher": "Voucher", "company": "Company", "postings": "Posting", "physicalAddress": "Address", "deliveryAddress": "Address"}
# What the shapes not copied here have, for the few that are asked for.
EVERY = {"bankAccountPresentation": ["bban"], "invoiceRemark": ["id", "description"], "/department": ["id", "name", "departmentNumber", "isInactive"],
         "/order": ["id", "number", "orderDate", "customer", "orderLines"], "orderLines": ["id", "description", "count", "order"]}
# path -> (every parameter, the required ones)
PARAMS = {
    "/customer": ("""
        id customerAccountNumber organizationNumber email invoiceEmail customerName phoneNumberMobile
        isInactive accountManagerId changedSince category1Id category2Id category3Id onlyAnonymizable from
        count sorting fields
    """.split(), ()),
    "/invoice": ("""
        id invoiceDateFrom invoiceDateTo invoiceNumber kid voucherId customerId status from count sorting
        fields
    """.split(), ('invoiceDateFrom', 'invoiceDateTo')),
    "/ledger/account": ("""
        id number isBankAccount isInactive isApplicableForSupplierInvoice ledgerType isBalanceAccount saftCode
        query accountNumberFrom accountNumberTo from count sorting fields
    """.split(), ()),
    "/ledger/posting": ("""
        dateFrom dateTo openPostings accountId supplierId customerId employeeId departmentId projectId
        productId accountNumberFrom accountNumberTo type accountingDimensionValue1Id
        accountingDimensionValue2Id accountingDimensionValue3Id voucherId from count sorting fields
    """.split(), ('dateFrom', 'dateTo')),
    "/ledger/postingByDate": ("""
        dateFrom dateTo from count sorting fields
    """.split(), ('dateFrom', 'dateTo')),
    "/balanceSheet": ("""
        dateFrom dateTo accountNumberFrom accountNumberTo customerId employeeId departmentId projectId
        includeSubProjects includeActiveAccountsWithoutMovements customerIds employeeIds departmentIds projectIds
        freeDimension1 freeDimension2 freeDimension3 from count sorting fields
    """.split(), ('dateFrom', 'dateTo')),
    "/token/session/>whoAmI": ("""
        fields
    """.split(), ()),
    "/company/>withLoginAccess": ("""
        from count sorting fields
    """.split(), ()),
}
SCHEMA = {"/customer": "Customer", "/invoice": "Invoice", "/ledger/account": "Account", "/ledger/posting": "Posting",
          "/ledger/postingByDate": "Posting", "/balanceSheet": "BalanceSheetAccount", "/token/session/>whoAmI": "WhoAmI", "/company/>withLoginAccess": "Company"}


def books(credit_sign: int = -1) -> dict:
    """A made-up company: 12 customers, two years of invoices, and a ledger that agrees with them.

    ``credit_sign`` is the sign credit notes are reported with: the document does not say which it is.
    """
    rng = random.Random(7)
    customers = [{"id": 100 + i, "customerNumber": 10000 + i, "name": f"Prøvekunde {i} AS", "organizationNumber": f"00000000{i % 10}",
                  "email": f"post{i}@example.com", "phoneNumber": "00000000", "isPrivateIndividual": i == 3,
                  "isInactive": i in (4, 9), "postalAddress": {"id": 900 + i, "city": "Bergen"} if i != 5 else None}
                 for i in range(12)]
    accounts = [{"id": 5000 + n, "number": n, "name": name, "type": kind, "isInactive": False} for n, name, kind in (
        (1500, "Kundefordringer", "ASSETS"), (2700, "Utgående merverdiavgift", "LIABILITIES"),
        (3000, "Salgsinntekt, avgiftspliktig", "OPERATING_REVENUES"), (5000, "Lønn", "OPERATING_EXPENSES"),
        (1920, "Bankinnskudd", "ASSETS"))]
    invoices, postings = [], []

    def post(day: date, voucher: int, number: int, ore: int, customer: int | None) -> None:
        postings.append({"id": 700000 + len(postings), "date": day.isoformat(), "amount": ore / 100,
                         "voucher": {"id": 40000 + voucher, "number": voucher, "year": day.year},
                         "account": {"id": 5000 + number, "number": number}, "customer": customer and {"id": customer},
                         "description": f"Bilag {voucher}", "invoiceNumber": str(voucher) if number == 1500 else ""})

    for i in range(260):
        day = date(2025, 1, 2) + timedelta(days=i * 2 + rng.randrange(2))
        net = rng.randrange(10_000, 9_000_000)
        vat = round(net * 0.25)
        credit = i % 20 == 19
        euro = i % 25 == 7
        customer = 100 + rng.randrange(12)
        sign = -1 if credit else 1
        shown = credit_sign if credit else 1
        rate = 11.5 if euro else 1
        gross_currency = round((net + vat) / rate)
        open_ = i > 240 or i == 7
        invoices.append({
            "id": 20000 + i, "invoiceNumber": 1 + i, "customer": {"id": customer}, "invoiceDate": day.isoformat(),
            "invoiceDueDate": (day + timedelta(days=14)).isoformat(), "isCreditNote": credit, "isHistorical": False,
            "currency": {"id": 2 if euro else 1, "code": "EUR" if euro else "NOK"},
            "amount": shown * (net + vat) / 100, "amountCurrency": shown * gross_currency / 100,
            "amountExcludingVat": shown * net / 100, "amountCurrencyOutstanding": shown * gross_currency / 100 if open_ else 0,
        })
        own = {"id": 800000 + i, "date": day.isoformat(), "amount": sign * (net + vat) / 100, "type": "OUTGOING_INVOICE_CUSTOMER_POSTING"}
        paid = {"id": 810000 + i, "date": (day + timedelta(days=10 + i % 9)).isoformat(), "amount": -own["amount"], "type": None}
        # Half of one that is unpaid has come in, and one was only credited.
        half = {**paid, "amount": paid["amount"] / 2}
        invoices[-1]["postings"] = [own, {**paid, "type": own["type"]}] if i == 3 else [own, half] if i == 250 else [own] if open_ else [own, paid]
        for number, ore in ((1500, net + vat), (3000, -net), (2700, -vat)):
            post(day, 1 + i, number, sign * ore, customer)
        if i % 12 == 0:
            post(day, 5000 + i, 5000, 4_000_000, None)
            post(day, 5000 + i, 1920, -4_000_000, None)
    # Pay after the last invoice, so the ledger covers the same half year in two years.
    post(date(2026, 7, 10), 6000, 5000, 4_200_000, None)
    post(date(2026, 7, 10), 6000, 1920, -4_200_000, None)
    # Invoiced before the company used Tripletex: number 0 and no posting.
    invoices.append({**invoices[0], "id": 29999, "invoiceNumber": 0, "isHistorical": True, "invoiceDate": "2025-03-01"})
    return {"/customer": customers, "/invoice": invoices, "/ledger/account": accounts, "/ledger/posting": postings,
            "/ledger/postingByDate": postings,
            "/department": [{"id": 1, "name": "Salg", "departmentNumber": "1", "isInactive": False},
                            {"id": 2, "name": "Nedlagt", "departmentNumber": "2", "isInactive": True}],
            "/order": [{"id": 60 + i, "number": str(i), "orderDate": f"2026-0{i}-05", "customer": {"id": 100 + i},
                        "orderLines": [{"id": 600 + 10 * i + n, "description": f"Linje {n}", "count": n, "order": {"id": 60 + i}} for n in (1, 2)]}
                       for i in (1, 2, 3)]}


class Refused(Exception):
    def __init__(self, status: int, code: int, message: str, headers: dict | None = None) -> None:
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}


class FakeTripletex:
    """Serve ``data`` on localhost. ``limit`` is the most rows a request may match."""

    def __init__(self, data: dict | None = None, limit: int = 10_000) -> None:
        self.data = data or books()
        self.limit = limit
        self.calls: list[tuple[str, dict]] = []
        self.too_large = 0
        self.sessions: set[str] = set()
        self.made = Counter()
        self.trouble: list[Refused] = []      # answered first, one per request
        self.hidden: set[str] = set()         # fields the user may not see
        self.sees_all_vouchers = True
        self.has_trial_balance = True
        #: Postings the lists do not give, and the trial balance counts.
        self.unlisted: list[dict] = []
        self.company = {"id": 1, "name": "Prøveselskapet AS", "organizationNumber": "000000001"}
        # An accounting office's token (OFFICE_TOKEN) reaches these and not the office itself.
        self.clients: list[dict] = []
        self.office_sessions: set[str] = set()
        self.users: list[str] = []            # the user name of each GET
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:
                self._reply(lambda: fake.get(self.path, self.headers))

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                self._reply(lambda: fake.post(self.path, json.loads(body)), 201)

            def _reply(self, make, status: int = 200) -> None:
                headers: dict = {}
                try:
                    body = make()
                except Refused as e:
                    status, headers = e.status, e.headers
                    body = {"status": e.status, "code": e.code, "message": e.message, "validationMessages": None}
                raw = json.dumps(body).encode()
                self.send_response(status)
                for k, v in {"Content-Type": "application/json", "Content-Length": str(len(raw)), **headers}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._server.server_port}/v2"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def paths(self) -> set[str]:
        return {p for p, _ in self.calls}

    def post(self, path: str, body: dict) -> dict:
        path = unquote(path).removeprefix("/v2")
        self.calls.append((path, body))
        if path == "/token/session/:createFromRefreshToken":
            ok = body.get("refreshToken") in (API_TOKEN, OFFICE_TOKEN) and 300 <= body["ttlSeconds"] <= 28800
        elif path == "/token/session/:create":
            ok = (body.get("consumerToken"), body.get("employeeToken")) == (CONSUMER, EMPLOYEE)
            ok = ok and body["expirationDate"] > date.today().isoformat()
        else:
            raise Refused(404, 6000, "Not Found")
        if not ok:
            raise Refused(401, 3000, "Unauthorized")
        self.made[path] += 1
        token = f"session-{sum(self.made.values())}"
        self.sessions.add(token)
        if body.get("refreshToken") == OFFICE_TOKEN:
            self.office_sessions.add(token)
        return {"value": {"id": 1, "token": token}}

    def get(self, target: str, headers) -> dict:
        parts = urlsplit(target)
        path = unquote(parts.path).removeprefix("/v2")
        params = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        self.calls.append((path, params))
        if self.trouble:
            raise self.trouble.pop(0)
        user, _, token = base64.b64decode(headers["Authorization"].removeprefix("Basic ")).decode().partition(":")
        self.users.append(user)
        office = token in self.office_sessions
        if token not in self.sessions or user not in ({"0"} | {str(c["id"]) for c in self.clients if office}):
            raise Refused(401, 3000, "Unauthorized")
        if office and user == "0" and path not in ("/token/session/>whoAmI", "/company/>withLoginAccess"):
            raise Refused(403, 9000, "Company owned users(employeeToken) can only access /token/session/>whoAmI & "
                                     "/company/>withLoginAccess in their own company")
        if path == "/balanceSheet" and not self.has_trial_balance:
            raise Refused(403, 9000, "You do not have permission to access this feature.")
        if path not in PARAMS and path not in self.data:
            raise Refused(403, 9000, "You do not have permission to access this feature.")
        known, required = PARAMS.get(path) or (list(params), ())
        if set(params) - set(known) or set(required) - set(params):
            raise Refused(422, 21000, "Validation failed")
        if path == "/token/session/>whoAmI":
            me = {"companyId": self.company["id"], "employeeId": 1, "company": self.company}
            return {"value": self._shape(me, parse_fields(params.get("fields", "companyId,employeeId"), "WhoAmI"))}
        if path == "/ledger/postingByDate" and not self.sees_all_vouchers:
            raise Refused(422, 18000, "Validation failed")
        rows = self._matching(path, params)
        if len(rows) > self.limit:
            self.too_large += 1
            raise Refused(422, 23000, "Limit reached")
        first, count = int(params.get("from", 0)), int(params.get("count", 1000))
        wanted = parse_fields(params.get("fields", "*"), SCHEMA.get(path, path))
        page = sorted(rows, key=lambda r: r["id"] if "id" in r else r["account"]["number"])[first:first + count]
        return {"fullResultSize": min(len(rows), count) + 1, "from": first, "count": len(page),
                "values": [self._shape(r, wanted) for r in page]}

    def _balances(self, params: dict) -> list[dict]:
        change: Counter = Counter()
        for p in [*self.data["/ledger/posting"], *self.unlisted]:
            if params["dateFrom"] <= p["date"] < params["dateTo"]:
                change[p["account"]["number"]] += round(p["amount"] * 100)
        names = {a["number"]: a["name"] for a in self.data["/ledger/account"]}
        return [{"account": {"id": 5000 + n, "number": n, "name": names.get(n)}, "balanceChange": ore / 100} for n, ore in change.items()]

    def _matching(self, path: str, params: dict) -> list[dict]:
        if path == "/balanceSheet":
            return self._balances(params)
        rows = self.clients if path == "/company/>withLoginAccess" else self.data[path]
        if path in ("/company/>withLoginAccess", "/ledger/account"):
            return rows
        if path == "/customer":
            return [r for r in rows if r["isInactive"] == (params.get("isInactive", "false") == "true")]
        if path == "/department":
            return [r for r in rows if r["isInactive"] == (params.get("isInactive", "false") == "true")]
        names = {"/order": ("orderDate", "orderDateFrom", "orderDateTo"), "/invoice": ("invoiceDate", "invoiceDateFrom", "invoiceDateTo")}.get(path, ("date", "dateFrom", "dateTo"))
        if params[names[1]] >= params[names[2]]:
            raise Refused(422, 18000, "Validation failed")
        return [r for r in rows if params[names[1]] <= r[names[0]] < params[names[2]]]

    def _shape(self, row: dict, wanted: dict) -> dict:
        out = {}
        for field, inner in wanted.items():
            if field in self.hidden or field not in row:
                continue
            value = row[field]
            if isinstance(value, dict):
                value = self._shape(value, inner) if inner else {"id": value["id"], "url": "x"}
            elif isinstance(value, list):
                value = [self._shape(v, inner) if inner else {"id": v["id"], "url": "x"} for v in value]
            out[field] = value
        return out


def parse_fields(text: str, schema: str) -> dict:
    """``id,customer(id)`` as a tree; a name the schema does not have is refused, as Tripletex does."""
    out, known = {}, FIELDS.get(schema)
    for name, inner in re.findall(r"(\w+|\*)(?:\(([^()]*)\))?", text):
        if name == "*":
            out.update(dict.fromkeys(known or EVERY[schema]))
            continue
        if known and name not in known:
            raise Refused(422, 16000, f"Illegal field {name}")
        out[name] = parse_fields(inner, REFS.get(name, name)) if inner else None
    return out
