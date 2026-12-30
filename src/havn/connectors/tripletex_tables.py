"""Every list Tripletex gives, as tables: what each is called, where it is fetched and which columns it has.

The names and the addresses are written here. The columns are read from
Tripletex's own description of its API and kept in ``tripletex_tables.json``.
To bring them up to date, fetch https://tripletex.no/v2/openapi.json and run
``python -m havn.connectors.tripletex_tables openapi.json``. It stops at a list
it does not know, so that a new one is either given a name or left out on purpose.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).with_suffix(".json")
PREFIX = "tripletex_"

GROUPS = {
    "sales": ("Salg og kunder", "Sales and customers"),
    "ledger": ("Regnskap", "Accounting"),
    "purchase": ("Innkjøp og leverandører", "Purchases and suppliers"),
    "product": ("Varer og lager", "Products and stock"),
    "project": ("Prosjekter", "Projects"),
    "time": ("Timer", "Hours"),
    "people": ("Ansatte og lønn", "Employees and payroll"),
    "travel": ("Reiser og utlegg", "Travel and expenses"),
    "bank": ("Bank", "Bank"),
    "vat": ("Mva og årsoppgjør", "VAT and year end"),
    "company": ("Selskapet og faste lister", "The company and fixed lists"),
}

#: The tables whose rows are about persons. The fixed lists that go with them (types, zones, codes) are not.
_ABOUT_PERSONS = ("people", "time", "travel")
_OF_NOBODY = ("_type", "_category", "_category_group", "_zone", "_rate", "_code", "_settings", "_scheme", "_holiday", "activity")


def about_persons(table: Table) -> bool:
    if table.name == "tripletex_employee_hourly_cost_and_rate":
        return True
    return table.name == "tripletex_result_budget" or (table.group in _ABOUT_PERSONS and not table.name.endswith(_OF_NOBODY))


#: name: (group, address, Norwegian name, English name). In the order they are shown.
LISTS = {
    "customer": ("sales", "/customer", "Kunder", "Customers"),
    "invoice": ("sales", "/invoice", "Fakturaer", "Invoices"),
    "invoice_details": ("sales", "/invoice/details", "Fakturadetaljer for prosjekter", "Project invoice details"),
    "order": ("sales", "/order", "Ordrer", "Orders"),
    "order_group": ("sales", "/order/orderGroup", "Ordregrupper", "Order groups"),
    "reminder": ("sales", "/reminder", "Purringer", "Reminders"),
    "customer_category": ("sales", "/customer/category", "Kundekategorier", "Customer categories"),
    "contact": ("sales", "/contact", "Kontaktpersoner", "Contacts"),
    "delivery_address": ("sales", "/deliveryAddress", "Leveringsadresser", "Delivery addresses"),
    "crm_prospect": ("sales", "/crm/prospect", "Salgsmuligheter", "Prospects"),
    "invoice_payment_type": ("sales", "/invoice/paymentType", "Betalingstyper inn", "Incoming payment types"),
    "supplier_customer": ("sales", "/supplierCustomer/search", "Kunder og leverandører i én liste", "Customers and suppliers in one list"),

    "ledger_account": ("ledger", "/ledger/account", "Kontoplan", "Chart of accounts"),
    "ledger_posting": ("ledger", "/ledger/posting", "Hovedbok", "General ledger"),
    "ledger_voucher": ("ledger", "/ledger/voucher", "Bilag", "Vouchers"),
    "ledger_voucher_non_posted": ("ledger", "/ledger/voucher/>nonPosted", "Bilag som ikke er bokført", "Vouchers not posted"),
    "ledger_voucher_reception": ("ledger", "/ledger/voucher/>voucherReception", "Bilagsmottak", "Voucher reception"),
    "ledger_voucher_type": ("ledger", "/ledger/voucherType", "Bilagstyper", "Voucher types"),
    "ledger_close_group": ("ledger", "/ledger/closeGroup", "Lukkede poster", "Close groups"),
    "ledger_accounting_period": ("ledger", "/ledger/accountingPeriod", "Regnskapsperioder", "Accounting periods"),
    "ledger_annual_account": ("ledger", "/ledger/annualAccount", "Regnskapsår", "Annual accounts"),
    "ledger_payment_type_out": ("ledger", "/ledger/paymentTypeOut", "Betalingstyper ut", "Outgoing payment types"),
    "result_budget_company": ("ledger", "/resultbudget/company", "Budsjett for selskapet", "Company budget"),
    "result_budget": ("ledger", "/resultbudget", "Budsjett per avdeling, prosjekt, vare og ansatt", "Budget by department, project, product and employee"),
    "department": ("ledger", "/department", "Avdelinger", "Departments"),
    "accounting_dimension_name": ("ledger", "/ledger/accountingDimensionName", "Egne dimensjoner", "Free dimensions"),
    "accounting_dimension_value": ("ledger", "/ledger/accountingDimensionValue/search", "Verdier i egne dimensjoner", "Values of free dimensions"),
    "asset": ("ledger", "/asset", "Eiendeler", "Assets"),
    "voucher_message": ("ledger", "/voucherMessage", "Meldinger på bilag", "Voucher messages"),
    "voucher_status": ("ledger", "/voucherStatus", "Bilagsstatus fra integrasjoner", "Voucher status from integrations"),

    "supplier": ("purchase", "/supplier", "Leverandører", "Suppliers"),
    "supplier_invoice": ("purchase", "/supplierInvoice", "Leverandørfakturaer", "Supplier invoices"),
    "purchase_order": ("purchase", "/purchaseOrder", "Innkjøpsordrer", "Purchase orders"),
    "purchase_order_deviation": ("purchase", "/purchaseOrder/deviation", "Avvik på innkjøpsordrer", "Purchase order deviations"),
    "goods_receipt": ("purchase", "/purchaseOrder/goodsReceipt", "Varemottak", "Goods receipts"),
    "goods_receipt_line": ("purchase", "/purchaseOrder/goodsReceiptLine", "Linjer i varemottak", "Goods receipt lines"),
    "purchase_order_incoming_invoice": ("purchase", "/purchaseOrder/purchaseOrderIncomingInvoiceRelation",
                                        "Innkjøpsordrer og fakturaer", "Purchase orders and invoices"),

    "product": ("product", "/product", "Varer", "Products"),
    "product_group": ("product", "/product/group", "Varegrupper", "Product groups"),
    "product_group_relation": ("product", "/product/groupRelation", "Varer i varegrupper", "Products in product groups"),
    "product_price": ("product", "/product/productPrice", "Prishistorikk", "Price history"),
    "product_unit": ("product", "/product/unit", "Enheter", "Units"),
    "product_unit_master": ("product", "/product/unit/master", "Standardenheter", "Master units"),
    "supplier_product": ("product", "/product/supplierProduct", "Leverandørvarer", "Supplier products"),
    "discount_group": ("product", "/product/discountGroup", "Rabattgrupper", "Discount groups"),
    "discount_policy": ("product", "/discountPolicy", "Rabattavtaler", "Discount policies"),
    "product_inventory_location": ("product", "/product/inventoryLocation", "Varer på lagerplass", "Products by stock location"),
    "inventory": ("product", "/inventory", "Lagre", "Warehouses"),
    "inventory_location": ("product", "/inventory/location", "Lagerplasser", "Stock locations"),
    "inventory_stocktaking": ("product", "/inventory/stocktaking", "Varetellinger", "Stocktakings"),
    "inventory_stocktaking_line": ("product", "/inventory/stocktaking/productline", "Linjer i varetellinger", "Stocktaking lines"),
    "pickup_point": ("product", "/pickupPoint", "Hentesteder", "Pickup points"),

    "project": ("project", "/project", "Prosjekter", "Projects"),
    "project_category": ("project", "/project/category", "Prosjektkategorier", "Project categories"),
    "project_order_line": ("project", "/project/orderline", "Ordrelinjer på prosjekter", "Project order lines"),
    "project_task": ("project", "/project/task", "Oppgaver på prosjekter", "Project tasks"),
    "project_sub_contract": ("project", "/project/subcontract", "Underentrepriser", "Subcontracts"),
    "project_hourly_rate": ("project", "/project/hourlyRates", "Timesatser på prosjekter", "Project hourly rates"),
    "project_specific_rate": ("project", "/project/hourlyRates/projectSpecificRates", "Egne timesatser", "Project specific rates"),
    "project_control_form": ("project", "/project/controlForm", "Kontrollskjemaer", "Control forms"),
    "project_control_form_type": ("project", "/project/controlFormType", "Typer kontrollskjema", "Control form types"),
    "task": ("project", "/task", "Oppgaver", "Tasks"),

    "timesheet_entry": ("time", "/timesheet/entry", "Timelister", "Timesheet entries"),
    "timesheet_allocated": ("time", "/timesheet/allocated", "Tildelte timer", "Allocated hours"),
    "timesheet_time_clock": ("time", "/timesheet/timeClock", "Stemplingsur", "Time clock"),
    "timesheet_salary_type_specification": ("time", "/timesheet/salaryTypeSpecification", "Lønnsarter i timelister", "Salary types in timesheets"),
    "timesheet_project_salary_type_specification": ("time", "/timesheet/salaryProjectTypeSpecification",
                                                   "Lønnsarter per prosjekt i timelister", "Project salary types in timesheets"),
    "timesheet_company_holiday": ("time", "/timesheet/companyHoliday", "Fridager i timelister", "Holidays in timesheets"),
    "activity": ("time", "/activity", "Aktiviteter", "Activities"),
    "activity_category": ("time", "/activity/category/list", "Aktivitetskategorier", "Activity categories"),

    "employee": ("people", "/employee", "Ansatte", "Employees"),
    "employee_category": ("people", "/employee/category", "Ansattkategorier", "Employee categories"),
    "employment": ("people", "/employee/employment", "Arbeidsforhold", "Employments"),
    "employment_details": ("people", "/employee/employment/details", "Stilling, lønn og prosent", "Position, pay and percentage"),
    "leave_of_absence": ("people", "/employee/employment/leaveOfAbsence", "Permisjoner", "Leaves of absence"),
    "employee_hourly_cost_and_rate": ("people", "/employee/hourlyCostAndRate", "Timekost og timepris", "Hourly cost and rate"),
    "employee_standard_time": ("people", "/employee/standardTime", "Arbeidstid per ansatt", "Standard hours by employee"),
    "employee_next_of_kin": ("people", "/employee/nextOfKin", "Pårørende", "Next of kin"),
    "employee_entitlement": ("people", "/employee/entitlement", "Tilganger i Tripletex", "Access rights in Tripletex"),
    "payslip": ("people", "/salary/payslip", "Lønnsslipper", "Payslips"),
    "salary_type": ("people", "/salary/type", "Lønnsarter", "Salary types"),
    "salary_fixed_addition_deduction": ("people", "/salary/fixedAdditionDeduction", "Faste tillegg og trekk", "Fixed additions and deductions"),
    "salary_holiday_settings": ("people", "/salary/settings/holiday", "Ferieinnstillinger", "Holiday settings"),
    "salary_standard_time": ("people", "/salary/settings/standardTime", "Arbeidstid i selskapet", "Standard hours in the company"),
    "salary_pension_scheme": ("people", "/salary/settings/pensionScheme", "Pensjonsordninger", "Pension schemes"),
    "pension": ("people", "/pension", "Pensjonsleverandører", "Pension providers"),
    "employment_type": ("people", "/employee/employment/employmentType", "Typer arbeidsforhold", "Employment types"),
    "employment_salary_type": ("people", "/employee/employment/employmentType/salaryType", "Typer lønn", "Pay types"),
    "employment_schedule_type": ("people", "/employee/employment/employmentType/scheduleType", "Typer arbeidstid", "Schedule types"),
    "employment_form_type": ("people", "/employee/employment/employmentType/employmentFormType", "Ansettelsesformer", "Forms of employment"),
    "employment_end_reason_type": ("people", "/employee/employment/employmentType/employmentEndReasonType", "Sluttårsaker", "Reasons for leaving"),
    "leave_of_absence_type": ("people", "/employee/employment/leaveOfAbsenceType", "Permisjonstyper", "Types of leave"),
    "remuneration_type": ("people", "/employee/employment/remunerationType", "Avlønningstyper", "Remuneration types"),
    "working_hours_scheme": ("people", "/employee/employment/workingHoursScheme", "Arbeidstidsordninger", "Working hours schemes"),
    "occupation_code": ("people", "/employee/employment/occupationCode", "Yrkeskoder", "Occupation codes"),

    "travel_expense": ("travel", "/travelExpense", "Reiseregninger og utlegg", "Travel expenses"),
    "travel_expense_cost": ("travel", "/travelExpense/cost", "Kostnader på reiseregninger", "Travel expense costs"),
    "travel_expense_mileage_allowance": ("travel", "/travelExpense/mileageAllowance", "Kjøregodtgjørelse", "Mileage allowances"),
    "travel_expense_per_diem_compensation": ("travel", "/travelExpense/perDiemCompensation", "Diett", "Per diem compensations"),
    "travel_expense_accommodation_allowance": ("travel", "/travelExpense/accommodationAllowance", "Nattillegg", "Accommodation allowances"),
    "travel_expense_passenger": ("travel", "/travelExpense/passenger", "Passasjerer", "Passengers"),
    "travel_expense_cost_category": ("travel", "/travelExpense/costCategory", "Kostnadskategorier", "Cost categories"),
    "travel_expense_payment_type": ("travel", "/travelExpense/paymentType", "Betalingstyper for reiser", "Travel payment types"),
    "travel_expense_rate_category": ("travel", "/travelExpense/rateCategory", "Satskategorier", "Rate categories"),
    "travel_expense_rate_category_group": ("travel", "/travelExpense/rateCategoryGroup", "Grupper av satskategorier", "Groups of rate categories"),
    "travel_expense_rate": ("travel", "/travelExpense/rate", "Satser", "Rates"),
    "travel_expense_zone": ("travel", "/travelExpense/zone", "Soner", "Zones"),

    "bank": ("bank", "/bank", "Banker", "Banks"),
    "bank_reconciliation": ("bank", "/bank/reconciliation", "Bankavstemminger", "Bank reconciliations"),
    "bank_reconciliation_match": ("bank", "/bank/reconciliation/match", "Avstemte poster", "Reconciled entries"),
    "bank_reconciliation_payment_type": ("bank", "/bank/reconciliation/paymentType", "Betalingstyper i avstemming", "Reconciliation payment types"),
    "bank_statement": ("bank", "/bank/statement", "Kontoutskrifter", "Bank statements"),
    "bank_transaction": ("bank", "/bank/statement/transaction", "Banktransaksjoner", "Bank transactions"),

    "ledger_vat_type": ("vat", "/ledger/vatType", "Mva-koder", "VAT types"),
    "vat_return_status": ("vat", "/vatReturns/status/list", "Status på mva-meldinger", "VAT return status"),
    "vat_return_comment": ("vat", "/vatReturns/comment/>all", "Merknader i mva-meldingen", "VAT return comments"),
    "vat_return_code_comment": ("vat", "/vatReturns/comment", "Merknader per mva-kode", "Comments by VAT code"),
    "vat_term_size": ("vat", "/vatTermSizeSettings", "Lengde på mva-terminer", "VAT term settings"),
    "business_activity_type": ("vat", "/yearEnd/enumType/businessActivityTypes", "Typer virksomhet", "Business activity types"),

    "company_division": ("company", "/company/divisions", "Selskapets enheter", "The company's units"),
    "division": ("company", "/division", "Virksomheter", "Divisions"),
    "company_sales_module": ("company", "/company/salesmodules", "Aktive tilleggstjenester", "Active modules"),
    "currency": ("company", "/currency", "Valutaer", "Currencies"),
    "country": ("company", "/country", "Land", "Countries"),
    "municipality": ("company", "/municipality", "Kommuner", "Municipalities"),
    "saft_import": ("company", "/saft/imports", "SAF-T-importer", "SAF-T imports"),
    "event_subscription": ("company", "/event/subscription", "Varsler til andre systemer", "Event subscriptions"),
}

#: Lines that come only inside what they belong to: name: (its list, the field, group, Norwegian name, English name).
INSIDE = {
    "order_line": ("order", "orderLines", "sales", "Ordrelinjer", "Order lines"),
    "purchase_order_line": ("purchase_order", "orderLines", "purchase", "Linjer på innkjøpsordrer", "Purchase order lines"),
    "supplier_invoice_line": ("supplier_invoice", "orderLines", "purchase", "Linjer på leverandørfakturaer", "Supplier invoice lines"),
    "payslip_line": ("payslip", "specifications", "people", "Linjer på lønnsslipper", "Payslip lines"),
    "travel_expense_cost_participant": ("travel_expense_cost", "participants", "travel", "Deltakere på utlegg", "Cost participants"),
}

#: Lists Tripletex gives for one thing at a time: the parameter, and the list to take its values from.
ONE_BY_ONE = {
    "product_price": ("productId", "/product"),
    "project_order_line": ("projectId", "/project"),
    "project_task": ("projectId", "/project"),
    "project_sub_contract": ("projectId", "/project"),
    "project_control_form": ("projectId", "/project"),
    "purchase_order_deviation": ("purchaseOrderId", "/purchaseOrder"),
    "goods_receipt_line": ("purchaseOrderId", "/purchaseOrder"),
    "inventory_stocktaking_line": ("stocktakingId", "/inventory/stocktaking"),
    "bank_transaction": ("bankStatementId", "/bank/statement"),
    # Together they are more than a request may match.
    "travel_expense_rate": ("rateCategoryId", "/travelExpense/rateCategory"),
}

#: Given for a year at a time, and only the present one unless it is asked for.
BY_YEAR = {"result_budget_company", "result_budget"}

_ALWAYS = {
    "ledger_voucher_non_posted": {"includeNonApproved": "true"},
    "result_budget": {f"includeAll{of}ResultBudgets": "true" for of in ("Department", "Project", "Product", "Employee")},
}

#: What Tripletex has besides, and why it is no table.
LEFT_OUT = {
    "the same rows in another list": [
        "/activity/>forTimeSheet", "/bank/reconciliation/match/query", "/department/query", "/employee/searchForEmployeesAndContacts",
        "/ledger/accountingDimensionName/search", "/ledger/posting/openPost", "/ledger/postingByDate",
        "/ledger/voucher/>externalVoucherNumber", "/municipality/query", "/product/group/query", "/product/unit/query",
        "/project/>forTimeSheet", "/project/orderline/query", "/project/subcontract/query", "/supplierInvoice/forApproval",
        "/timesheet/entry/>recentActivities", "/timesheet/entry/>recentProjects",
    ],
    "sums of rows in another list": [
        "/balanceSheet", "/ledger", "/ledger/openPost", "/inventory/inventories", "/project/batchPeriod/budgetStatusByProjectIds",
        "/project/batchPeriod/invoicingReserveByProjectIds",
    ],
    "asked for by name, one employee and month at a time": [
        "/timesheet/month/byMonthNumber", "/timesheet/month/byMonthNumberList", "/timesheet/week",
    ],
    "not the company's own data": [
        "/accountantDashboard/news", "/accountantDashboard/news/tags", "/company/>withLoginAccess", "/employee/entitlement/client",
        "/product/external", "/supportDashboard/bankruptAndExcludedCustomers", "/transportType",
        "/employee/employment/employmentType/maritimeEmploymentType",
    ],
}

_A = "#/components/schemas/"
#: Lists that are in the description without a word of what is in them.
_UNDESCRIBED = {
    "/crm/prospect": ("Prospect", {
        "id": {"type": "integer", "format": "int64"}, "name": {"type": "string"}, "description": {"type": "string"},
        "createdDate": {"type": "string"}, "customer": {"$ref": _A + "Customer"}, "salesEmployee": {"$ref": _A + "Employee"},
        "isClosed": {"type": "boolean"}, "closedReason": {"type": "integer"}, "closedDate": {"type": "string"},
        "competitor": {"type": "string"}, "prospectType": {"type": "integer"}, "project": {"$ref": _A + "Project"},
        "projectOffer": {"$ref": _A + "Project"}, "finalIncomeDate": {"type": "string"}, "finalInitialValue": {"type": "number"},
        "finalMonthlyValue": {"type": "number"}, "finalAdditionalServicesValue": {"type": "number"}, "totalValue": {"type": "number"},
    }),
}

#: What havn has called a column since before every column was offered. The rest follow Tripletex's names.
_RENAMED = {
    "customer": {"postal_address_city": "city"},
    "invoice": {},
    "ledger_account": {},
    "ledger_posting": {},
}


@dataclass(frozen=True)
class Table:
    name: str
    group: str
    path: str
    nb: str
    en: str
    #: What to ask Tripletex for.
    fields: str
    #: ``(column, type, where it is in the answer)``.
    columns: tuple[tuple[str, str, str], ...]
    #: The two parameters for the time asked for, when Tripletex wants one.
    dates: tuple[str, str] | None = None
    always: dict[str, str] = field(default_factory=dict)
    #: The field its rows are in, for one that comes inside another.
    inside: str | None = None
    one_by_one: tuple[str, str] | None = None
    by_year: bool = False
    #: Whether it can be asked for the ones in use and the ones that are not, which some lists leave out.
    inactive: bool = False
    #: Whether its rows have an id, to sort and tell them apart by.
    has_id: bool = True


def _one(column: str) -> str:
    """``category`` for ``categories``."""
    return column[:-3] + "y" if column.endswith("ies") else column[:-1] if column.endswith("s") and not column.endswith("details") else column


def snake(name: str) -> str:
    """``is_ehf_sent`` for ``isEHFSent``."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()


@lru_cache(maxsize=1)
def tables() -> dict[str, Table]:
    """Every table by its name in the warehouse, in the order they are shown."""
    out = {}
    for name, d in json.loads(FILE.read_text(encoding="utf-8")).items():
        out[PREFIX + name] = Table(
            name=PREFIX + name, columns=tuple((c, t, p or c) for c, t, p in d.pop("columns")),
            dates=tuple(d.pop("dates")) if "dates" in d else None,
            one_by_one=tuple(d.pop("one_by_one")) if "one_by_one" in d else None, **d)
    return out


# -- making the file ----------------------------------------------------------


_TYPES = {"int64": "BIGINT", "int32": "INTEGER"}
_DAY = re.compile(r"(^|[a-z])(date|Date|day|Day)(From|To|OfBirth|Of[A-Z]\w*)?$|^date|^(start|end)$")


class _Description:
    def __init__(self, openapi: dict) -> None:
        self.paths, self.shapes = openapi["paths"], openapi["components"]["schemas"]

    @staticmethod
    def _named(of: dict | None) -> str | None:
        return of["$ref"].rsplit("/", 1)[-1] if of and "$ref" in of else None

    def lists(self) -> dict[str, tuple[str | None, list[dict]]]:
        """``{address: (what its rows are, its parameters)}`` for every list that can be asked for without an id."""
        out = {}
        for path, ways in self.paths.items():
            get = ways.get("get")
            if not get or "{" in path:
                continue
            answer = get["responses"].get("200") or get["responses"].get("default") or {}
            shape = self._named(next(iter((answer.get("content") or {}).values()), {}).get("schema"))
            values = (self.shapes.get(shape or "", {}).get("properties") or {}).get("values")
            if values:
                out[path] = (self._named(values.get("items")), get.get("parameters") or [])
        return out

    def within(self, shape: str, field_name: str) -> str:
        return self._named(self.shapes[shape]["properties"][field_name]["items"])

    def columns(self, shape: str) -> tuple[list[list[str]], list[str]]:
        """The columns of a shape, and what has to be asked for by name for all of them to come."""
        out, ask = [], ["*"]
        for key, of in self.shapes[shape].get("properties", {}).items():
            # The address of the object itself, and a log of who changed it.
            if key in ("url", "changes"):
                continue
            column, other = snake(key), self._named(of)
            if other is None and of.get("type") == "array":
                inner = self._named(of.get("items"))
                if inner is None:
                    out.append([column, "VARCHAR", key])
                elif "id" in self.shapes[inner].get("properties", {}):
                    out.append([f"{_one(column)}_ids", "VARCHAR", f"{key}[].id"])
                else:
                    out.append([column, "VARCHAR", key])
                    ask.append(f"{key}(*)")
                continue
            if other is None:
                out.append([column, self._type(key, of), key])
                continue
            inner = self.shapes[other].get("properties", {})
            if "id" in inner:
                out.append([f"{column}_id", "BIGINT", f"{key}.id"])
            if "id" not in inner or other in ("Address", "DeliveryAddress", "InvoiceRemark"):
                ask.append(f"{key}(*)")
                for name, part in inner.items():
                    if name in ("id", "version", "url", "changes") or part.get("type") == "array":
                        continue
                    ref, called = self._named(part), f"{column}_{snake(name)}".replace("address_address_line", "address_line")
                    if ref is None:
                        out.append([called, self._type(name, part), f"{key}.{name}"])
                    elif "id" in self.shapes[ref].get("properties", {}):
                        out.append([f"{called}_id", "BIGINT", f"{key}.{name}.id"])
        return out, ask

    @staticmethod
    def _type(key: str, of: dict) -> str:
        kind = of.get("type")
        if kind == "integer":
            return _TYPES.get(of.get("format", ""), "BIGINT")
        if kind == "number":
            return "DECIMAL(24,6)"
        if kind == "boolean":
            return "BOOLEAN"
        if of.get("format") == "date" or (kind == "string" and _DAY.search(key) and "enum" not in of):
            return "DATE"
        return "VARCHAR"


def build(openapi: dict, before: dict[str, list[tuple[str, str]]] | None = None) -> dict:
    """What ``tripletex_tables.json`` holds. ``before`` are the tables whose columns keep their order and type."""
    api, out = _Description(openapi), {}
    api.shapes.update({shape: {"properties": fields} for shape, fields in _UNDESCRIBED.values()})
    every, before = api.lists(), before or {}
    known = {path for _, path, _, _ in LISTS.values()} | {p for some in LEFT_OUT.values() for p in some}
    if every.keys() - known:
        raise ValueError(f"Lists with no name and no reason to be left out: {', '.join(sorted(every.keys() - known))}")
    if known - every.keys():
        raise ValueError(f"No longer in Tripletex: {', '.join(sorted(known - every.keys()))}")
    for name, (group, path, nb, en) in LISTS.items():
        shape, parameters = every[path]
        if shape is None:
            shape = _UNDESCRIBED[path][0]
        must = [p["name"] for p in parameters if p.get("required")]
        columns, ask = api.columns(shape)
        entry = {"group": group, "path": path, "nb": nb, "en": en, "fields": ",".join(ask), "columns": columns}
        dates = [n for n in must if n.endswith(("From", "To"))]
        if dates:
            entry["dates"] = dates
        if name in ONE_BY_ONE:
            entry["one_by_one"] = list(ONE_BY_ONE[name])
        if name in _ALWAYS:
            entry["always"] = _ALWAYS[name]
        if name in BY_YEAR:
            entry["by_year"] = True
        if any(p["name"] == "isInactive" for p in parameters):
            entry["inactive"] = True
        if not any(c == "id" for c, _, _ in columns):
            entry["has_id"] = False
        rest = set(must) - set(dates) - set(_ALWAYS.get(name, {})) - ({ONE_BY_ONE[name][0]} if name in ONE_BY_ONE else set())
        if rest:
            raise ValueError(f"{path} wants {', '.join(sorted(rest))}")
        entry["_shape"] = shape
        out[name] = entry
    for name, (parent, key, group, nb, en) in INSIDE.items():
        of = out[parent]
        columns, ask = api.columns(api.within(of["_shape"], key))
        own = snake(re.sub(r"^\w+_(?=[a-z]+$)", "", parent)) if parent == "travel_expense_cost" else parent
        if not any(c == f"{own}_id" for c, _, _ in columns):
            columns.insert(1, [f"{own}_id", "BIGINT", "^id"])
        out[name] = {**{k: v for k, v in of.items() if k in ("path", "dates", "always", "one_by_one")},
                     "group": group, "nb": nb, "en": en, "inside": key, "columns": columns,
                     "fields": f"id,{key}({','.join(ask)})", **({} if any(c == "id" for c, _, _ in columns) else {"has_id": False})}
    for name, entry in out.items():
        entry.pop("_shape", None)
        entry["columns"] = [[c, t, "" if p == c else p] for c, t, p in _in_order(name, entry["columns"], before.get(PREFIX + name) or [])]
    return out


def _in_order(name: str, columns: list, first: list[tuple[str, str]]) -> list:
    """``columns`` with those havn has had longest at the front, under the names and types they have there."""
    renamed = _RENAMED.get(name, {})
    have = {renamed.get(c, c): [renamed.get(c, c), t, p] for c, t, p in columns}
    # One that havn works out itself has no place in the answer.
    front = [[c, t, have[c][2] if c in have else "="] for c, t in first]
    return front + [v for c, v in have.items() if c not in {x for x, _ in first}]


if __name__ == "__main__":
    from havn.connectors.tripletex_client import TABLES

    made = build(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")), TABLES)
    lines = [f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False, separators=(',', ':'))}" for k, v in made.items()]
    FILE.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
    print(f"{len(made)} tables, {sum(len(t['columns']) for t in made.values())} columns")
