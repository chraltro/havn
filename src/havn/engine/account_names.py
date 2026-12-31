"""The names of the Norwegian standard chart of accounts (NS 4102) in English.

A reader of an English page does not know what "Innkjøp av varer for videresalg"
is. Only the way a name is shown changes: the value itself is what the rows
behind it are found by. A name the company has made up itself is left alone,
because the number in front of it says nothing about what they use it for.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_NAMES = """
Forskning og utvikling = Research and development
Konsesjoner, patenter, lisenser = Concessions, patents and licences
Utsatt skattefordel = Deferred tax asset
Goodwill = Goodwill
Forretningsbygg = Commercial buildings
Bygningsmessige anlegg = Building installations
Tomter = Land
Boliger inkl. tomter = Homes including land
Maskiner = Machinery
Maskiner og anlegg = Machinery and plant
Biler = Cars
Inventar = Furniture and fixtures
Kontormaskiner = Office machines
Investeringer i datterselskap = Investments in subsidiaries
Lån til foretak i samme konsern = Loans to group companies
Investeringer i aksjer og andeler = Investments in shares
Råvarer = Raw materials
Varer under tilvirkning = Work in progress
Ferdig egentilvirkede varer = Finished goods made in-house
Innkjøpte varer for videresalg = Goods for resale
Varelager = Inventory
Forskuddsbetaling til leverandører = Prepayments to suppliers
Kundefordringer = Trade receivables
Andre kortsiktige fordringer = Other short-term receivables
Andre fordringer = Other receivables
Fordringer på ansatte = Receivables from employees
Avsetning tap på kundefordringer = Provision for bad debts
Avsetning tap på fordringer = Provision for bad debts
Forskuddsbetalt leiekostnad = Prepaid rent
Forskuddsbetalt husleie = Prepaid rent
Forskuddsbetalte kostnader = Prepaid expenses
Andre forskuddsbetalte kostnader = Other prepaid expenses
Opptjent, ikke fakturert inntekt = Accrued income
Kontanter = Cash in hand
Kasse = Cash in hand
Bankinnskudd = Bank deposits
Bankinnskudd for skattetrekk = Bank account for withheld tax
Skattetrekkskonto = Bank account for withheld tax
Bankinnskudd, skattetrekk = Bank account for withheld tax
Aksjekapital = Share capital
Overkurs = Share premium
Annen innskutt egenkapital = Other paid-in capital
Annen egenkapital = Other equity
Udekket tap = Uncovered loss
Privatuttak = Owner's withdrawals
Utsatt skatt = Deferred tax
Gjeld til kredittinstitusjoner = Debt to credit institutions
Annen langsiktig gjeld = Other long-term debt
Pantelån = Mortgage
Kassekreditt = Overdraft
Leverandørgjeld = Trade payables
Betalbar skatt, ikke utlignet = Tax payable, not assessed
Betalbar skatt = Tax payable
Forskuddstrekk = Withheld employee tax
Påleggstrekk = Attachment of earnings
Utgående merverdiavgift = Output VAT
Utgående merverdiavgift, høy sats = Output VAT, high rate
Utgående merverdiavgift, middels sats = Output VAT, middle rate
Utgående merverdiavgift, lav sats = Output VAT, low rate
Inngående merverdiavgift = Input VAT
Inngående merverdiavgift, høy sats = Input VAT, high rate
Inngående merverdiavgift, middels sats = Input VAT, middle rate
Inngående merverdiavgift, lav sats = Input VAT, low rate
Oppgjørskonto merverdiavgift = VAT settlement account
Skyldig merverdiavgift = VAT payable
Skyldig arbeidsgiveravgift = Employer's national insurance payable
Påløpt arbeidsgiveravgift = Accrued employer's national insurance
Påløpt arbeidsgiveravgift på påløpt lønn = Accrued employer's national insurance on accrued pay
Påløpt arbeidsgiveravgift av påløpte feriepenger = Accrued employer's national insurance on holiday pay
Avsatt utbytte = Provision for dividends
Forskudd fra kunder = Prepayments from customers
Skyldig lønn = Wages payable
Skyldige feriepenger = Holiday pay payable
Påløpte feriepenger = Accrued holiday pay
Påløpt lønn = Accrued pay
Påløpte renter = Accrued interest
Påløpt rente = Accrued interest
Påløpte kostnader = Accrued expenses
Annen kortsiktig gjeld = Other short-term debt
Gjeld til ansatte og eiere = Debt to employees and owners
Salgsinntekt = Sales revenue
Salgsinntekter = Sales revenue
Salgsinntekt, avgiftspliktig = Sales revenue subject to VAT
Salgsinntekter, avgiftspliktig = Sales revenue subject to VAT
Salgsinntekt, avgiftspliktig, høy sats = Sales revenue subject to VAT, high rate
Salgsinntekt, avgiftspliktig, middels sats = Sales revenue subject to VAT, middle rate
Salgsinntekt, avgiftspliktig, lav sats = Sales revenue subject to VAT, low rate
Salgsinntekt, avgiftsfri = Sales revenue, zero-rated
Salgsinntekter, avgiftsfri = Sales revenue, zero-rated
Salgsinntekt, utenfor avgiftsområdet = Sales revenue outside the scope of VAT
Salgsinntekt, tjenester = Service revenue
Salgsinntekter, tjenester = Service revenue
Rabatter = Discounts
Rabatt og annen salgsinntektsreduksjon = Discounts and other reductions in sales
Rabatter og annen reduksjon av salgsinntekt = Discounts and other reductions in sales
Leieinntekt = Rental income
Leieinntekter = Rental income
Provisjonsinntekt = Commission income
Offentlig tilskudd = Government grants
Offentlige tilskudd = Government grants
Spesielt offentlig tilskudd = Government grants
Annen driftsinntekt = Other operating income
Annen driftsrelatert inntekt = Other operating income
Andre driftsinntekter = Other operating income
Gevinst ved avgang av anleggsmidler = Gain on disposal of fixed assets
Innkjøp av råvarer og halvfabrikater = Purchases of raw materials and semi-finished goods
Innkjøp av varer for videresalg = Purchases of goods for resale
Innkjøp varer for videresalg = Purchases of goods for resale
Forbruk av varer for videresalg = Cost of goods for resale
Varekjøp = Purchases of goods
Varekjøp, høy sats = Purchases of goods, high rate
Varekjøp, middels sats = Purchases of goods, middle rate
Varekostnad = Cost of goods sold
Varekostnader = Cost of goods sold
Frakt, toll og spedisjon = Freight, customs and forwarding
Innkjøpsprisreduksjon = Reductions in purchase prices
Beholdningsendring = Change in inventory
Beholdningsendring varer for videresalg = Change in inventory of goods for resale
Endring i beholdning av varer for videresalg = Change in inventory of goods for resale
Fremmedytelse og underentreprise = Subcontractors
Underentreprenører = Subcontractors
Lønn = Wages
Lønn til ansatte = Wages to employees
Lønnskostnad = Payroll costs
Lønnskostnader = Payroll costs
Fast lønn = Fixed salaries
Fastlønn = Fixed salaries
Timelønn = Hourly wages
Overtid = Overtime
Overtidsbetaling = Overtime
Bonus = Bonuses
Provisjon = Commission
Provisjonskostnad = Commission expense
Feriepenger = Holiday pay
Påløpte ikke utbetalte feriepenger = Holiday pay accrued
Styrehonorar = Directors' fees
Godtgjørelse til styre- og bedriftsforsamling = Directors' fees
Fri bil = Company car
Fri telefon = Free telephone
Annen fordel i arbeidsforhold = Other employee benefits
Motkonto for gruppe 52 = Contra account for group 52
Motkonto gruppe 52 = Contra account for group 52
Arbeidsgiveravgift = Employer's national insurance
Arbeidsgiveravgift av påløpte feriepenger = Employer's national insurance on accrued holiday pay
Arbeidsgiveravgift av påløpt ferielønn = Employer's national insurance on accrued holiday pay
Innberetningspliktig pensjonskostnad = Pension cost subject to reporting
Pensjonskostnad = Pension costs
Pensjonskostnader = Pension costs
Pensjonsforsikring = Pension insurance
Pensjonsforsikring for ansatte = Pension insurance for employees
Obligatorisk tjenestepensjon = Mandatory occupational pension
Refusjon av sykepenger = Sick pay refunds
Refusjon sykepenger = Sick pay refunds
Refusjon av arbeidsgiveravgift = Refunded employer's national insurance
Gave til ansatte = Gifts to employees
Gaver til ansatte = Gifts to employees
Kantinekostnad = Canteen costs
Yrkesskadeforsikring = Occupational injury insurance
Personalforsikring = Staff insurance
Velferdstiltak = Staff welfare
Annen personalkostnad = Other staff costs
Andre personalkostnader = Other staff costs
Personalkostnad = Staff costs
Personalkostnader = Staff costs
Av- og nedskrivninger = Depreciation and impairment
Avskrivning = Depreciation
Avskrivninger = Depreciation
Avskrivning på bygninger = Depreciation of buildings
Avskrivning på maskiner = Depreciation of machinery
Avskrivning på maskiner og inventar = Depreciation of machinery and fixtures
Avskrivning på maskiner, inventar mv. = Depreciation of machinery and fixtures
Avskrivning på transportmidler = Depreciation of vehicles
Avskrivning på immaterielle eiendeler = Amortisation of intangible assets
Nedskrivning av varige driftsmidler = Impairment of fixed assets
Nedskrivning av varige driftsmidler og immaterielle eiendeler = Impairment of tangible and intangible assets
Frakt og transport ved salg = Freight on sales
Frakt, transportkostnad og forsikring ved vareforsendelse = Freight and insurance on goods sent
Transport = Transport
Leie lokale = Rent of premises
Leie av lokaler = Rent of premises
Leie lokaler = Rent of premises
Husleie = Rent
Fellesutgifter = Shared costs of premises
Renovasjon, vann, avløp mv. = Waste, water and sewage
Renovasjon, vann, avløp o.l. = Waste, water and sewage
Lys, varme = Light and heating
Lys og varme = Light and heating
Strøm = Electricity
Renhold = Cleaning
Annen kostnad lokaler = Other costs of premises
Andre kostnader lokaler = Other costs of premises
Leie maskiner = Machine rental
Leie inventar = Rental of furniture and fixtures
Leie datasystemer = Rental of computer systems
Leie av datasystemer = Rental of computer systems
Leie transportmidler = Vehicle rental
Leie av biler = Car rental
Annen leiekostnad = Other rental costs
Verktøy = Tools
Verktøy, inventar og driftsmaterialer = Tools, fixtures and supplies
Driftsmaterialer = Supplies
Driftsmateriale = Supplies
Datautstyr = Computer equipment
Datautstyr (hardware) = Computer hardware
Dataprogrammer = Software
Programvare = Software
Programvareanskaffelse = Software purchases
Lisenser = Licences
Arbeidsklær = Work clothes
Arbeidsklær og verneutstyr = Work clothes and protective equipment
Rekvisita = Supplies and stationery
Reparasjon og vedlikehold = Repairs and maintenance
Reparasjon og vedlikehold bygninger = Repairs and maintenance of buildings
Reparasjon og vedlikehold utstyr = Repairs and maintenance of equipment
Reparasjon og vedlikehold annet = Other repairs and maintenance
Revisjonshonorar = Audit fees
Revisjonshonorarer = Audit fees
Revisjon = Audit
Regnskapshonorar = Accounting fees
Honorar regnskap = Accounting fees
Honorar for økonomisk rådgivning = Financial advisory fees
Honorar for juridisk bistand = Legal fees
Juridisk bistand = Legal fees
Honorar for IT-tjenester = IT services
Konsulenthonorar = Consulting fees
Konsulenttjenester = Consulting fees
Innleid arbeidskraft = Hired labour
Annen fremmed tjeneste = Other external services
Andre fremmede tjenester = Other external services
Kontorrekvisita = Office supplies
Kontorkostnad = Office costs
Kontorkostnader = Office costs
Annen kontorkostnad = Other office costs
Trykksak = Printed matter
Trykksaker = Printed matter
Aviser, tidsskrifter, bøker = Newspapers, journals and books
Aviser, tidsskrifter, bøker o.l. = Newspapers, journals and books
Møte, kurs, oppdatering = Meetings and courses
Møte, kurs, oppdatering mv. = Meetings and courses
Møter, kurs, oppdatering = Meetings and courses
Kurs og konferanser = Courses and conferences
Telefon = Telephone
Telefoni = Telephone
Mobiltelefon = Mobile phones
Internett = Internet
Datakommunikasjon = Data communication
Elektronisk kommunikasjon = Electronic communication
Porto = Postage
Drivstoff = Fuel
Vedlikehold biler = Car maintenance
Vedlikehold bil = Car maintenance
Forsikring biler = Car insurance
Bilkostnad = Car expenses
Bilkostnader = Car expenses
Annen kostnad transportmidler = Other vehicle costs
Bilgodtgjørelse = Car allowance
Bilgodtgjørelse, oppgavepliktig = Car allowance subject to reporting
Bilgodtgjørelse, ikke oppgavepliktig = Car allowance not subject to reporting
Reisekostnad = Travel expenses
Reisekostnader = Travel expenses
Reisekostnad, oppgavepliktig = Travel expenses subject to reporting
Reisekostnad, ikke oppgavepliktig = Travel expenses not subject to reporting
Diettkostnad = Subsistence allowance
Diettkostnad, oppgavepliktig = Subsistence allowance subject to reporting
Diettkostnad, ikke oppgavepliktig = Subsistence allowance not subject to reporting
Salgskostnad = Selling expenses
Salgskostnader = Selling expenses
Reklamekostnad = Advertising
Reklamekostnader = Advertising
Reklame og annonser = Advertising
Markedsføring = Marketing
Representasjon = Entertainment
Representasjon, fradragsberettiget = Entertainment, tax deductible
Representasjon, ikke fradragsberettiget = Entertainment, not tax deductible
Kontingent = Membership fees
Kontingenter = Membership fees
Kontingent, fradragsberettiget = Membership fees, tax deductible
Kontingent, ikke fradragsberettiget = Membership fees, not tax deductible
Gave = Gifts
Gaver = Gifts
Gave, fradragsberettiget = Gifts, tax deductible
Gave, ikke fradragsberettiget = Gifts, not tax deductible
Forsikringspremie = Insurance premiums
Forsikring = Insurance
Forsikringer = Insurance
Garantikostnad = Warranty costs
Servicekostnad = Service costs
Lisensavgift = Licence fees
Lisensavgifter og royalties = Licence fees and royalties
Patentkostnad = Patent costs
Styremøter = Board meetings
Generalforsamling = General meeting
Eiendomsavgift = Property tax
Eiendomsskatt = Property tax
Bank- og kortgebyr = Bank and card fees
Bank og kortgebyrer = Bank and card fees
Bankgebyr = Bank charges
Bankgebyrer = Bank charges
Bank- og kortgebyrer = Bank and card fees
Øreavrunding = Rounding
Øredifferanser = Rounding
Annen kostnad = Other costs
Annen kostnad, fradragsberettiget = Other costs, tax deductible
Annen kostnad, ikke fradragsberettiget = Other costs, not tax deductible
Annen driftskostnad = Other operating expenses
Andre driftskostnader = Other operating expenses
Tap ved avgang av anleggsmidler = Loss on disposal of fixed assets
Tap på fordringer = Bad debts
Tap på krav = Bad debts
Tap på kundefordringer = Bad debts
Konstaterte tap på fordringer = Bad debts written off
Konstaterte tap på krav = Bad debts written off
Innkommet på tidligere nedskrevne fordringer = Recovered bad debts
Renteinntekt = Interest income
Renteinntekter = Interest income
Annen renteinntekt = Other interest income
Valutagevinst = Foreign exchange gains
Valutagevinst (agio) = Foreign exchange gains
Annen finansinntekt = Other financial income
Finansinntekter = Financial income
Utbytte = Dividends
Rentekostnad = Interest expense
Rentekostnader = Interest expense
Annen rentekostnad = Other interest expense
Rentekostnad, leverandørgjeld = Interest on trade payables
Forsinkelsesrenter = Late payment interest
Valutatap = Foreign exchange losses
Valutatap (disagio) = Foreign exchange losses
Annen finanskostnad = Other financial expenses
Finanskostnader = Financial expenses
Skattekostnad = Income tax expense
Ikke plassert = Not placed
Ikke med i resultatet = Not part of the result
Skatt = Income tax
Årsresultat = Result for the year
Overføringer annen egenkapital = Transfers to other equity
"""


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", name).strip().rstrip(".").lower()


ENGLISH = {_key(nb): en.strip() for nb, en in (line.split(" = ") for line in _NAMES.strip().splitlines())}

#: "4300 Innkjøp av varer for videresalg", as a ledger writes an account, also as "4300: ..." and "4300 - ...".
_ACCOUNT = re.compile(r"([1-8]\d{3,5})(?:\s*[-:.]\s*|\s+)(\S.*)", re.DOTALL)


def in_english(value: Any, *, account: bool = False) -> str | None:
    """The English name of ``value``, without its number, or None when it is not the name of a standard account.

    A name with no number is only taken for one where ``account`` says that the column is about accounts.
    """
    if not isinstance(value, str):
        return None
    found = _ACCOUNT.fullmatch(value.strip())
    if found:
        return ENGLISH.get(_key(found[2]))
    return ENGLISH.get(_key(value)) if account else None


def about_accounts(column: str | None) -> bool:
    return bool(re.search(r"account|konto", str(column or ""), re.IGNORECASE))


def names(values: Iterable[Any], locale: str, column: str | None = None) -> dict[Any, str]:
    """Each of ``values`` with its English name, for a reader of English. Two that would be called the same keep their number."""
    if locale != "en":
        return {}
    texts = [v for v in dict.fromkeys(values) if isinstance(v, str)]
    found = {v: name for v in texts if (name := in_english(v, account=about_accounts(column)))}
    taken = [*found.values(), *(v for v in texts if v not in found)]
    out = {}
    for value, name in found.items():
        number = _ACCOUNT.fullmatch(value.strip())
        if taken.count(name) == 1:
            out[value] = name
        elif number:
            out[value] = f"{name} ({number[1]})"
    return out


#: An account with its number in a running text, with or without the word before it. Longest name first.
_IN_TEXT = re.compile(
    r"(\b(?:accounts?|and|or)\s+|,\s+)?\b([1-8]\d{3})\s+(" + "|".join(
        re.escape(line.split(" = ")[0]) for line in sorted(_NAMES.strip().splitlines(), key=lambda x: -len(x.split(" = ")[0]))) + r")(?!\w)",
    re.IGNORECASE)


def in_text(text: Any, locale: str) -> Any:
    """``text`` with the English names of the accounts it mentions by number and name."""
    if locale != "en" or not isinstance(text, str):
        return text
    # "Account 1920" needs its number; "purchases on 4300" does not.
    return _IN_TEXT.sub(lambda m: f"{m[1]}{m[2]} {ENGLISH[_key(m[3])]}" if m[1] else ENGLISH[_key(m[3])], text)


def said(value: Any, locale: str) -> Any:
    """``value`` in a sentence: the English name of an account with a number, else as it is."""
    return (in_english(value) if locale == "en" else None) or value


def colours_for(colours: dict | None, shown: Iterable[Any]) -> dict | None:
    """``colours`` by name, also under the name an account is ``shown`` with here. They may be chosen in the other language."""
    if not colours:
        return colours
    out, by_name = dict(colours), {str(k).lower(): c for k, c in colours.items()}
    for name in shown:
        if not isinstance(name, str) or name.lower() in by_name:
            continue
        for key, colour in colours.items():
            if in_english(key, account=True) == name or in_english(name, account=True) == key:
                out[name] = colour
    return out
