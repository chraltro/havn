"""Every string the simple view's server sends, in bokmål and English.

One dictionary keyed by string id. A step never carries an inline string:
flows call :func:`t` with an id and the session's language. A test fails
when a key lacks either language.
"""

from __future__ import annotations

import re

COPY: dict[str, dict[str, str]] = {
    # --- shared actions -----------------------------------------------------
    "action.continue": {"nb": "Fortsett", "en": "Continue"},
    "action.retry": {"nb": "Prøv igjen", "en": "Try again"},
    "action.back": {"nb": "Gå tilbake", "en": "Go back"},
    "action.engineer": {"nb": "Åpne ingeniørvisningen", "en": "Open the engineer view"},
    "action.home": {"nb": "Til forsiden", "en": "Go to the first page"},
    "action.cancel": {"nb": "Avbryt", "en": "Cancel"},
    # --- meeting reports ----------------------------------------------------
    "report.title": {"nb": "Møterapport", "en": "Meeting report"},
    "report.open": {"nb": "Åpne rapporten", "en": "Open the report"},
    "report.describe": {"nb": "Hva skal rapporten handle om?", "en": "What should the report be about?"},
    "report.describe_placeholder": {
        "nb": "For eksempel: styrerapport for tredje kvartal",
        "en": "For example: board report for the third quarter",
    },
    "report.nothing": {
        "nb": "En rapport viser tall fra dataene dine. Koble til en datakilde først.",
        "en": "A report shows numbers from your data. Connect a data source first.",
    },
    "report.propose": {"nb": "Foreslå en rapport", "en": "Suggest a report"},
    "report.by_hand": {"nb": "Velg innholdet selv", "en": "Choose the contents myself"},
    "report.proposing": {"nb": "Lager et forslag", "en": "Making a suggestion"},
    "task.propose_report": {"nb": "Finner ut hva rapporten skal inneholde", "en": "Working out what the report should contain"},
    "report.cap": {
        "nb": "Månedens grense for bruk av språkmodellen er nådd. Du kan fortsatt velge innholdet selv.",
        "en": "This month's limit for the language model is reached. You can still choose the contents yourself.",
    },
    "report.no_model": {
        "nb": "Språkmodellen svarte ikke. Prøv igjen, eller velg innholdet selv.",
        "en": "The language model did not answer. Try again, or choose the contents yourself.",
    },
    "report.no_match": {
        "nb": "Det ble ikke noe forslag av det du skrev. Skriv det på en annen måte, eller velg innholdet selv.",
        "en": "What you wrote did not give a suggestion. Put it another way, or choose the contents yourself.",
    },
    "report.cannot": {"nb": "Dette kan ikke være med:", "en": "This cannot be included:"},
    "report.setup": {"nb": "Forslag til rapport", "en": "Suggested report"},
    "report.other_period": {
        "nb": "Du skrev «{asked}», og den perioden kan ikke velges. En rapport handler om en periode som er over, så den er satt til {period}.",
        "en": "You wrote \"{asked}\", and that period cannot be chosen. A report is about a period that is over, so it is set to {period}.",
    },
    "report.no_period": {
        "nb": "Du nevnte ingen periode, så rapporten er satt til {period}.",
        "en": "You did not mention a period, so the report is set to {period}.",
    },
    "report.no_room": {
        "nb": "Det ble ikke plass til dette. Still det som et eget spørsmål: {question}",
        "en": "There was no room for this. Ask it as a question of its own: {question}",
    },
    "report.make": {"nb": "Lag utkastet", "en": "Make the draft"},
    "report.done_without": {
        "nb": "Utkastet til rapporten er klart, men uten disse tallene:",
        "en": "The draft of the report is ready, but without these numbers:",
    },
    "report.file.overview": {"nb": "Oversikt", "en": "Overview"},
    "report.file.part": {"nb": "Del av rapporten", "en": "Part of the report"},
    "report.file.value": {"nb": "Tall", "en": "Figure"},
    "report.file.unit": {"nb": "Enhet", "en": "Unit"},
    "report.file.about": {"nb": "Gjelder", "en": "For"},
    "report.file.against": {"nb": "Sammenlignet med", "en": "Compared with"},
    "report.file.was": {"nb": "Tallet da", "en": "Its figure"},
    "report.file.change": {"nb": "Endring", "en": "Change"},
    "report.file.percent": {"nb": "Endring i prosent", "en": "Change in percent"},
    "report.file.comment": {"nb": "Kommentar", "en": "Comment"},
    "report.file.budget": {"nb": "Budsjett", "en": "Budget"},
    "report.file.no_figure": {"nb": "Ikke noe tall her.", "en": "No figure here."},
    "report.file.month": {"nb": "Måned", "en": "Month"},
    "report.file.quarter": {"nb": "Kvartal", "en": "Quarter"},
    "report.file.year": {"nb": "År", "en": "Year"},
    "report.file.prepared": {"nb": "Klargjort {when}", "en": "Prepared {when}"},
    "report.file.prepared_by": {"nb": "Klargjort {when} av {who}", "en": "Prepared {when} by {who}"},
    "report.file.checks": {"nb": "Kontroller", "en": "Checks"},
    "report.file.check": {"nb": "Kontroll", "en": "Check"},
    "report.file.result": {"nb": "Resultat", "en": "Result"},
    "report.file.check_pass": {"nb": "Stemmer", "en": "Agrees"},
    "report.file.check_warn": {"nb": "Se på dette", "en": "Look at this"},
    "report.file.check_fail": {"nb": "Stemmer ikke", "en": "Does not agree"},
    "task.report": {"nb": "Setter sammen rapporten", "en": "Putting the report together"},
    "draft.title": {"nb": "Skriver utkast", "en": "Writing drafts"},
    "task.draft": {"nb": "Skriver utkast til tekstene", "en": "Drafting the texts"},
    "draft.done": {"nb": "Utkastet er skrevet.", "en": "The draft is written."},
    "draft.none": {
        "nb": "Det ble ikke noe utkast denne gangen. Rapporten står som før.",
        "en": "There is no draft this time. The report stands as before.",
    },
    # --- shared states -------------------------------------------------------
    "problem.title": {"nb": "Dette gikk ikke", "en": "This did not work"},
    "problem.text": {
        "nb": "Noe stoppet underveis. Du kan prøve igjen, gå et steg tilbake eller se på det i ingeniørvisningen.",
        "en": "Something stopped on the way. You can try again, go back one step or look at it in the engineer view.",
    },
    "problem.text_locked": {
        "nb": "Noe stoppet underveis. Du kan prøve igjen eller gå et steg tilbake.",
        "en": "Something stopped on the way. You can try again or go back one step.",
    },
    "problem.text_final": {
        "nb": "Å prøve på nytt gir det samme. Gå tilbake og endre planen, eller still spørsmålet på en annen måte.",
        "en": "Trying again gives the same. Go back and change the plan, or ask the question in another way.",
    },
    "problem.interrupted": {
        "nb": "Serveren startet på nytt mens dette pågikk.",
        "en": "The server restarted while this was running.",
    },
    "problem.unexpected": {
        "nb": "En uventet feil oppsto.",
        "en": "An unexpected error occurred.",
    },
    "cancelled.title": {"nb": "Avbrutt", "en": "Cancelled"},
    "cancelled.text": {
        "nb": "Ingenting mer skjer her. Det som allerede ble lagret, ligger der fortsatt.",
        "en": "Nothing more happens here. What was already saved is still there.",
    },
    "cap_reached": {
        "nb": "Månedens grense for bruk av språkmodellen er nådd. Ferdige spørsmål virker fortsatt.",
        "en": "This month's limit for the language model is reached. Ready questions still work.",
    },
    "model_failed": {
        "nb": "Språkmodellen svarte ikke slik den skulle.",
        "en": "The language model did not answer as expected.",
    },
    "model_not_installed": {
        "nb": "Språkmodellen er ikke satt opp: Claude Code finnes ikke på serveren. Be den som drifter havn installere "
              "Claude Code og logge inn der, eller velge en annen tjeneste i project.yml. Ferdige spørsmål virker uansett.",
        "en": "The language model is not set up: Claude Code is not on the server. Ask whoever runs havn to install "
              "Claude Code and sign in there, or to choose another service in project.yml. Ready questions still work.",
    },
    "model_not_signed_in": {
        "nb": "Språkmodellen er ikke satt opp: Claude Code på serveren er ikke logget inn. Be den som drifter havn "
              "åpne Claude Code på serveren og logge inn. Ferdige spørsmål virker uansett.",
        "en": "The language model is not set up: Claude Code on the server is not signed in. Ask whoever runs havn "
              "to open Claude Code on the server and sign in. Ready questions still work.",
    },
    "model_failed_because": {
        "nb": "Språkmodellen svarte ikke slik den skulle. Teknisk melding, på engelsk: {error}",
        "en": "The language model did not answer as expected. Technical message: {error}",
    },
    "needs_admin": {
        "nb": "Bare en administrator, eller den som lastet opp filen, kan endre denne datakilden.",
        "en": "Only an administrator, or the person who uploaded the file, can change this data source.",
    },
    "needs_editor": {
        "nb": "Du har ikke tilgang til å stille nye spørsmål. Be en administrator om tilgang.",
        "en": "You do not have access to ask new questions. Ask an administrator for access.",
    },
    "progress.waiting_gate": {
        "nb": "Venter på en annen kjøring",
        "en": "Waiting for another run",
    },
    # --- new_source ----------------------------------------------------------
    "choose_source.title": {"nb": "Hvor ligger dataene?", "en": "Where is the data?"},
    "choose_source.placeholder": {
        "nb": "Eller skriv hva du bruker, for eksempel Visma, PostgreSQL eller HubSpot",
        "en": "Or type what you use, for example Visma, PostgreSQL or HubSpot",
    },
    "choose_source.ask": {"nb": "Noe annet", "en": "Something else"},
    "choose_source.ask_description": {
        "nb": "Et regnskap, en nettbutikk eller et annet system. Det må en administrator koble til. Du kan be om det her.",
        "en": "Accounts, a web shop or another system. An administrator has to connect it. You can ask for it here.",
    },
    "ask_admin.title": {"nb": "Be en administrator", "en": "Ask an administrator"},
    "ask_admin.body": {
        "nb": "Systemer med passord eller nøkkel kobles til av en administrator: {names}. Den som kobler til, kan se alt som hentes inn.",
        "en": "Systems with a password or a key are connected by an administrator: {names}. Whoever connects it can see everything that is loaded.",
    },
    "ask_admin.body_nobody": {
        "nb": "Systemer med passord eller nøkkel kobles til av en administrator. Den som kobler til, kan se alt som hentes inn.",
        "en": "Systems with a password or a key are connected by an administrator. Whoever connects it can see everything that is loaded.",
    },
    "ask_admin.what": {"nb": "Hva trenger du?", "en": "What do you need?"},
    "ask_admin.help": {"nb": "For eksempel Tripletex. Ikke skriv passord her.", "en": "For example Tripletex. Do not write passwords here."},
    "ask_admin.send": {"nb": "Send forespørselen", "en": "Send the request"},
    "asked_admin.title": {"nb": "Forespørselen er sendt", "en": "The request is sent"},
    "asked_admin.text": {"nb": "Den står på forsiden i havn hos {names}.", "en": "It is on the front page of havn for {names}."},
    "asked_admin.text_nobody": {"nb": "Den står på forsiden i havn hos administratorene.", "en": "It is on the front page of havn for the administrators."},
    "choose_source.engineer_made": {
        "nb": "{source} er allerede koblet til fra ingeniørvisningen. Tilkoblingen må endres der.",
        "en": "{source} is already connected from the engineer view. Change the connection there.",
    },
    "source.test_server": {"nb": "Testserver, ikke {source}.", "en": "Test server, not {source}."},
    "company.with_number": {"nb": "{name} (org.nr. {number})", "en": "{name} (org. no. {number})"},
    "company.unnamed": {"nb": "et selskap uten navn", "en": "a company without a name"},
    "choose_company.title": {"nb": "Hvilket selskap skal hentes?", "en": "Which company should be loaded?"},
    "choose_company.body": {
        "nb": "Innloggingen hos {source} åpner regnskapet til flere selskaper. En kilde henter ett av dem.",
        "en": "The login at {source} opens the books of several companies. A source loads one of them.",
    },
    "choose_company.field": {"nb": "Selskap", "en": "Company"},
    "other_company.title": {"nb": "Dette er et annet selskap", "en": "This is another company"},
    "other_company.text": {
        "nb": "{source} henter nå regnskapet til {old}. Innloggingen du ga, er for {new}. "
              "Bytter du, blir alle tall og svar for {new}.",
        "en": "{source} loads the books of {old} now. The login you gave is for {new}. "
              "If you switch, every number and answer will be for {new}.",
    },
    "other_company.back": {"nb": "Bruk en annen innlogging", "en": "Use another login"},
    "other_company.replace": {"nb": "Bytt selskap", "en": "Switch company"},
    "other_company.keep": {"nb": "Behold det som er", "en": "Keep what is there"},
    "slot_taken.title": {"nb": "Arbeidsområdet har allerede et regnskap", "en": "This workspace already has accounting data"},
    "slot_taken.file_title": {"nb": "{source} kan ikke kobles til ennå", "en": "{source} cannot be connected yet"},
    "slot_taken.switch": {
        "nb": "Tallene kommer nå fra {existing}, og arbeidsområdet kan bare ha ett regnskap om gangen. havn henter {source} ved siden av "
              "og prøver svarene dine på de nye tallene. Du ser hva som skjer med hvert av dem før noe byttes.",
        "en": "The numbers come from {existing} now, and a workspace can only have one set of accounts at a time. havn loads {source} beside it "
              "and tries your answers on the new numbers. You see what happens to each of them before anything is switched.",
    },
    "slot_taken.other": {
        "nb": "Tallene kommer nå fra {existing}. Arbeidsområdet kan bare ha ett regnskap om gangen. "
              "Koble fra {existing} på siden Datakilder før du kobler til {source}.",
        "en": "The numbers come from {existing} now. A workspace can only have one set of accounts at a time. "
              "Disconnect {existing} on the Data sources page before you connect {source}.",
    },
    "slot_taken.file": {
        "nb": "{source} trenger filen {existing}, og den er laget eller endret i ingeniørvisningen. "
              "Den må flyttes derfra før du kan koble til.",
        "en": "{source} needs the file {existing}, and it was made or changed in the engineer view. "
              "It has to be moved there before you can connect.",
    },
    "slot_taken.sources": {"nb": "Gå til Datakilder", "en": "Go to Data sources"},
    # --- remove_source ---------------------------------------------------------
    "remove.title": {"nb": "Koble fra {source}?", "en": "Disconnect {source}?"},
    "remove.text": {
        "nb": "havn sletter dataene som er hentet, innloggingen og oppdateringene. Ingenting endres hos {source}.",
        "en": "havn deletes the data it loaded, the login and the updates. Nothing changes at {source}.",
    },
    "remove.text_file": {
        "nb": "havn sletter filen og radene som er lastet opp hit. Din egen kopi av filen blir liggende.",
        "en": "havn deletes the file and the rows that were uploaded here. Your own copy of the file stays.",
    },
    "remove.answers": {"nb": "Disse svarene forsvinner", "en": "These answers go away"},
    "remove.left": {
        "nb": "Dette er laget i ingeniørvisningen og slutter å virke",
        "en": "This was made in the engineer view and stops working",
    },
    "remove.edited": {
        "nb": "Hentingen fra {source} er endret i ingeniørvisningen. Kilden må kobles fra der.",
        "en": "The way {source} is loaded was changed in the engineer view. Disconnect the source there.",
    },
    "remove.confirm": {"nb": "Koble fra", "en": "Disconnect"},
    "remove.keep": {"nb": "Behold kilden", "en": "Keep the source"},
    "remove.running": {"nb": "Kobler fra en datakilde", "en": "Disconnecting a data source"},
    "removing.title": {"nb": "Kobler fra {source}", "en": "Disconnecting {source}"},
    "task.remove_answers": {"nb": "Fjerner svar og oppdateringer", "en": "Removing answers and updates"},
    "task.remove_file": {"nb": "Fjerner filen og beregningene", "en": "Removing the file and the calculations"},
    "task.remove_files": {"nb": "Fjerner innloggingen og beregningene", "en": "Removing the login and the calculations"},
    "task.remove_data": {"nb": "Sletter dataene", "en": "Deleting the data"},
    "removed.title": {"nb": "Kilden er koblet fra", "en": "The source is disconnected"},
    "removed.text": {"nb": "Dataene fra {source} er slettet her.", "en": "The data from {source} is deleted here."},
    "removed.sources": {"nb": "Til datakildene", "en": "Go to the data sources"},
    "removed.connect": {"nb": "Koble til en datakilde", "en": "Connect a data source"},
    "credentials.again": {
        "nb": "{source} er allerede koblet til. Fortsetter du, erstatter den nye tilkoblingen den gamle, "
              "og svarene du har bygger på dataene du kobler til nå.",
        "en": "{source} is already connected. If you continue, the new connection replaces the old one, "
              "and the answers you have will use the data you connect now.",
    },
    "credentials.title": {"nb": "Logg inn hos {source}", "en": "Sign in to {source}"},
    "credentials.body": {
        "nb": "Nøkler og passord lagres i havns hemmelighetslager. Språkmodellen ser dem aldri.",
        "en": "Keys and passwords go into havn's secret store. The language model never sees them.",
    },
    "credentials.test": {"nb": "Test tilkoblingen", "en": "Test the connection"},
    "credentials.failed": {
        "nb": "Tilkoblingen virket ikke: {message}",
        "en": "The connection did not work: {message}",
    },
    "field.required": {"nb": "Fyll ut dette feltet.", "en": "Fill in this field."},
    "field.number": {"nb": "Skriv et tall.", "en": "Enter a number."},
    "field.url": {"nb": "Skriv en adresse som starter med https://", "en": "Enter an address that starts with https://"},
    "field.pattern": {"nb": "Verdien har feil format.", "en": "The value has the wrong format."},
    "field.option": {"nb": "Velg et av alternativene.", "en": "Pick one of the options."},
    "field.choose": {"nb": "Velg minst ett alternativ.", "en": "Pick at least one option."},
    "field.choose_max": {"nb": "Velg høyst {max}.", "en": "Pick at most {max}."},
    "field.choose_one": {"nb": "Velg ett alternativ eller skriv med egne ord.", "en": "Pick one option or say it in your own words."},
    "field.decisions": {
        "nb": "Bestem synlighet for hver kolonne.",
        "en": "Decide visibility for every column.",
    },
    "identify.title": {"nb": "Finner kilden", "en": "Finding the source"},
    "task.identify": {"nb": "Ser hva du bruker", "en": "Looking up what you use"},
    "choose_source.demo_description": {
        "nb": "Et oppdiktet handelsfirma med kunder, fakturaer og hovedbok. Krever ingen innlogging.",
        "en": "An invented trading company with customers, invoices and a ledger. No login needed.",
    },
    "choose_tables.title": {"nb": "Hvilke tabeller skal hentes?", "en": "Which tables should be loaded?"},
    "upload.title": {"nb": "Last opp et regneark", "en": "Upload a spreadsheet"},
    "upload.title_again": {"nb": "Ny fil for {source}", "en": "A new file for {source}"},
    "upload.body_again": {
        "nb": "Radene fra den nye filen erstatter dem som ligger der nå. Svarene som bruker dem, regnes ut på nytt.",
        "en": "The rows of the new file replace the ones there now. The answers that use them are recalculated.",
    },
    "upload.keep": {"nb": "Behold filen som er", "en": "Keep the current file"},
    "upload.file": {"nb": "Fil", "en": "File"},
    "upload.file_help": {
        "nb": "Excel (.xlsx) eller CSV, opptil {megabytes} MB. Filen lagres på denne serveren til du sletter den. Administratorer kan åpne den.",
        "en": "Excel (.xlsx) or CSV, up to {megabytes} MB. The file is stored on this server until you delete it. Administrators can open it.",
    },
    "upload.name": {"nb": "Navn", "en": "Name"},
    "upload.name_help": {
        "nb": "Dette kaller vi tabellen, for eksempel Salgsbudsjett 2026.",
        "en": "This is what the table is called, for example Sales budget 2026.",
    },
    "upload.name_taken": {
        "nb": "Du har allerede et regneark med det navnet. Velg et annet, eller last opp en ny fil til det fra Datakilder.",
        "en": "You already have a spreadsheet with that name. Choose another, or upload a new file for it from Data sources.",
    },
    "upload.missing": {"nb": "Velg en fil først.", "en": "Choose a file first."},
    "sheet.too_big": {"nb": "Filen er for stor. Grensen er {megabytes} MB.", "en": "The file is too big. The limit is {megabytes} MB."},
    "sheet.too_many_rows": {"nb": "Filen har mer enn 200 000 rader.", "en": "The file has more than 200,000 rows."},
    "sheet.too_many_columns": {"nb": "Filen har mer enn 200 kolonner.", "en": "The file has more than 200 columns."},
    "sheet.old_excel": {
        "nb": "Filen er i det gamle Excel-formatet (.xls) eller har passord. Lagre den som .xlsx uten passord, og prøv igjen.",
        "en": "The file is in the old Excel format (.xls) or has a password. Save it as .xlsx without a password and try again.",
    },
    "sheet.not_a_table": {
        "nb": "Vi kan ikke lese filen som et regneark. Lagre den som .xlsx eller CSV fra Excel, og prøv igjen.",
        "en": "The file cannot be read as a spreadsheet. Save it as .xlsx or CSV from Excel and try again.",
    },
    "sheet.empty": {"nb": "Det står ingenting i arket.", "en": "There is nothing in the sheet."},
    "sheet.no_rows": {"nb": "Vi finner overskrifter, men ingen rader under dem.", "en": "There are headers, but no rows under them."},
    "sheet.no_such_sheet": {"nb": "Arket finnes ikke i filen.", "en": "The sheet is not in the file."},
    "sheet.gone": {"nb": "Filen er ikke her lenger. Last den opp på nytt.", "en": "The file is no longer here. Upload it again."},
    "reading.title": {"nb": "Leser filen", "en": "Reading the file"},
    "task.read_file": {"nb": "Finner overskrifter og kolonner", "en": "Finding headers and columns"},
    "preview.title": {"nb": "Stemmer dette?", "en": "Is this right?"},
    "preview.found": {"nb": "Vi fant {rows|rad|rader}.", "en": "The file has {rows|row|rows}."},
    "preview.look": {
        "nb": "Se over de første, og hva hver kolonne inneholder.",
        "en": "Look over the first ones, and what each column holds.",
    },
    "left_out.text": {"nb": "Utelatt: {what}.", "en": "Left out: {what}."},
    "left_out.and": {"nb": "og", "en": "and"},
    "left_out.above": {"nb": "{count|tittellinje|tittellinjer}", "en": "{count|title line|title lines}"},
    "left_out.empty": {"nb": "{count|tom rad|tomme rader}", "en": "{count|empty row|empty rows}"},
    "left_out.totals": {"nb": "{count|sumrad|sumrader}", "en": "{count|row of totals|rows of totals}"},
    "preview.no_header": {"nb": "Kolonne {number}", "en": "Column {number}"},
    "preview.kind_text": {"nb": "Tekst", "en": "Text"},
    "preview.kind_number": {"nb": "Tall", "en": "Number"},
    "preview.kind_date": {"nb": "Dato", "en": "Date"},
    "preview.kind_skip": {"nb": "Ta ikke med", "en": "Leave out"},
    "preview.header_row": {"nb": "Rad {row}: {text}", "en": "Row {row}: {text}"},
    "preview.header_none": {"nb": "Filen har ingen overskrifter", "en": "The file has no headers"},
    "preview.total_left_out": {
        "nb": "Sumraden er ikke med, så tallene ikke telles to ganger.",
        "en": "The row of totals is left out, so nothing is counted twice.",
    },
    "preview.merged": {
        "nb": "{rows|rad|rader} har fått verdien fra en sammenslått celle over seg, slik Excel viser det.",
        "en": "{rows|row|rows} got the value of a merged cell above, as Excel shows it.",
    },
    "preview.merged_numbers": {
        "nb": "{count|sammenslått celle|sammenslåtte celler} har et tall. Det står bare på den første raden, så det ikke telles flere ganger.",
        "en": "{count|merged cell|merged cells} with a number. It stands on the first row only, so that it is not counted more than once.",
    },
    "preview.missing": {
        "nb": "Disse kolonnene var i forrige fil, men er ikke i denne: {columns}.",
        "en": "These columns were in the last file and are not in this one: {columns}.",
    },
    "preview.missing_used": {
        "nb": "Filen mangler disse kolonnene: {columns}. Noe er bygget på regnearket, så de må være med.",
        "en": "The file lacks these columns: {columns}. Something is built on the spreadsheet, so they have to be there.",
    },
    "preview.none_left": {"nb": "Minst én kolonne må være med.", "en": "At least one column has to be kept."},
    "preview.other_file": {"nb": "Velg en annen fil", "en": "Choose another file"},
    "preview.reread": {"nb": "Les filen på nytt", "en": "Read the file again"},
    "preview.load": {"nb": "Hent inn", "en": "Load it"},
    "match.customer_name": {
        "nb": "{found} av {total} kundenavn i {sheet} finnes i regnskapet.",
        "en": "{found} of {total} customer names in {sheet} are in the accounts.",
    },
    "match.org_number": {
        "nb": "{found} av {total} organisasjonsnumre i {sheet} finnes i regnskapet.",
        "en": "{found} of {total} organisation numbers in {sheet} are in the accounts.",
    },
    "loading.title": {"nb": "Henter data", "en": "Loading data"},
    "task.explain": {"nb": "Skriver hva tallene sier", "en": "Writing what the numbers say"},
    "explain.not_why": {"nb": "Tallene viser ikke hvorfor.", "en": "The figures do not show why."},
    "explain.title": {"nb": "Skriver om tallene", "en": "Writing about the numbers"},
    "explain.done": {"nb": "Teksten er skrevet på nytt.", "en": "The text has been written again."},
    "explain.none": {"nb": "Det ble ingen ny tekst. Tallet står som før.", "en": "There is no new text. The number stands as before."},
    "task.load": {"nb": "Henter radene", "en": "Loading the rows"},
    "column_review.title": {"nb": "Hva får språkmodellen se?", "en": "What may the language model see?"},
    "column_review.body": {
        "nb": (
            "{model} regner for deg. Den ser navnene på alle kolonner, men innholdet bare i dem du lar stå synlige. Det sendes dit. "
            "Vi har gjettet hva som er personopplysninger, og skjult det. Kontroller selv. "
            "En skjult kolonne vises ikke for noen her heller, uten at du sier at folk kan se den. "
            "Administratorer ser alt i ingeniørvisningen."
        ),
        "en": (
            "{model} calculates for you. It sees the names of all columns, but the content only of those you leave visible. That is sent there. "
            "We have guessed what is personal data and hidden it. Check it yourself. "
            "A hidden column is not shown to anyone here either, unless you say that people may see it. "
            "Administrators see everything in the engineer view."
        ),
    },
    "model.claude": {"nb": "Språkmodellen Claude, fra Anthropic,", "en": "The language model Claude, from Anthropic,"},
    "model.other": {"nb": "Språkmodellen", "en": "The language model"},
    "column_review.save": {"nb": "Lagre og fortsett", "en": "Save and continue"},
    "visibility.visible": {"nb": "Synlig", "en": "Visible"},
    "visibility.hidden": {"nb": "Skjult", "en": "Hidden"},
    "reason.value_email": {"nb": "ser ut som e-postadresser", "en": "looks like email addresses"},
    "reason.value_phone": {"nb": "ser ut som telefonnumre", "en": "looks like phone numbers"},
    "reason.value_national_id": {
        "nb": "ser ut som fødselsnumre eller kontonumre",
        "en": "looks like national identity or bank account numbers",
    },
    "reason.masked": {"nb": "kolonnen er maskert", "en": "the column is masked"},
    "reason.behind": {"nb": "den er laget av en skjult kolonne", "en": "it is made from a hidden column"},
    "reason.name_person": {"nb": "navnet tyder på personopplysninger", "en": "the name suggests personal data"},
    "reason.name_contact": {"nb": "navnet tyder på personopplysninger", "en": "the name suggests personal data"},
    "reason.name_pay": {"nb": "navnet tyder på lønn", "en": "the name suggests pay"},
    "reason.name_health": {"nb": "navnet tyder på fravær eller helse", "en": "the name suggests absence or health"},
    "reason.value_health": {"nb": "ser ut som fravær eller helse", "en": "looks like absence or health"},
    "reason.alike": {"nb": "en kolonne med nesten samme navn var skjult før", "en": "a column with nearly the same name was hidden before"},
    "reason.free_text": {"nb": "fritekst som kan inneholde navn", "en": "free text that may contain names"},
    "reason.nested": {
        "nb": "feltet er sammensatt og kan inneholde flere opplysninger",
        "en": "the field is made up of several values and may contain anything",
    },
    "reason.nested_person": {
        "nb": "feltet er sammensatt, og navnet på en av delene tyder på personopplysninger",
        "en": "the field is made up of several values, and the name of one suggests personal data",
    },
    "reason.nested_contact": {
        "nb": "feltet er sammensatt, og navnet på en av delene tyder på personopplysninger",
        "en": "the field is made up of several values, and the name of one suggests personal data",
    },
    "preparing.title": {"nb": "Gjør dataene klare", "en": "Preparing the data"},
    "task.pack": {"nb": "Legger dataene i felles form", "en": "Putting the data in the shared shape"},
    "task.pack_build": {"nb": "Gjør tallene klare", "en": "Getting the numbers ready"},
    "preparing.second_accounting": {
        "nb": "Arbeidsområdet har allerede et regnskapssystem ({existing}). Det kan bare være ett om gangen.",
        "en": "This workspace already has an accounting system ({existing}). There can only be one at a time.",
    },
    "source_done.title": {"nb": "Kilden er klar", "en": "The source is ready"},
    "source_done.text": {
        "nb": "{rows|rad|rader} fra {tables|tabell|tabeller} er hentet fra {source}.",
        "en": "Loaded {rows|row|rows} from {tables|table|tables} in {source}.",
    },
    "source_done.sheet": {"nb": "{source} er hentet inn med {rows|rad|rader}.", "en": "{source} was loaded with {rows|row|rows}."},
    "source_done.company": {"nb": "Koblet til {company}.", "en": "Connected to {company}."},
    "source_done.ask": {"nb": "Still det første spørsmålet", "en": "Ask the first question"},
    "source_done.ask_more": {"nb": "Still et spørsmål", "en": "Ask a question"},
    "source_done.another": {"nb": "Koble til en kilde til", "en": "Connect another source"},
    "unsupported.title": {"nb": "havn har ingen ferdig kobling til dette", "en": "havn has no ready connection to this"},
    "unsupported.text": {
        "nb": "Du skrev «{typed}». De fleste systemer kan lagre det du ser som Excel eller CSV, og den filen kan du laste opp. "
              "Har systemet et API, og du har en nøkkel til det, kan havn hente dataene selv.",
        "en": "You wrote \"{typed}\". Most systems can save what you see as Excel or CSV, and you can upload that file. "
              "If the system has an API and you have a key to it, havn can load the data by itself.",
    },
    "unsupported.package": {
        "nb": "havn kan hente fra {source}, men serveren mangler programpakken {package}. Be den som drifter havn om å installere den. "
              "I mellomtiden kan du lagre det du trenger som Excel eller CSV og laste opp filen.",
        "en": "havn can load from {source}, but the server lacks the package {package}. Ask whoever runs havn to install it. "
              "Meanwhile you can save what you need as Excel or CSV and upload the file.",
    },
    "unsupported.package_title": {"nb": "{source} er ikke klar på denne serveren", "en": "{source} is not ready on this server"},
    "unsupported.webhook": {
        "nb": "En webhook tar imot det et annet system sender, og har ingen data før noe er sendt. Den settes opp i ingeniørvisningen. "
              "Tabellen den fyller, kan du stille spørsmål om her når den har rader.",
        "en": "A webhook receives what another system sends, and has no data until something is sent. It is set up in the engineer view. "
              "Once the table it fills has rows, you can ask questions about it here.",
    },
    "unsupported.upload": {"nb": "Last opp en fil", "en": "Upload a file"},
    "unsupported.api": {"nb": "Hent fra et API", "en": "Load from an API"},
    "unsupported.back": {"nb": "Velg en annen kilde", "en": "Choose another source"},
    "choose_source.more": {"nb": "Noe annet", "en": "Something else"},
    "choose_source.more_description": {
        "nb": "En database, et API, en fil på nett eller filer i skyen.",
        "en": "A database, an API, a file on the web or files in the cloud.",
    },
    "choose_more.title": {"nb": "Hva slags kilde er det?", "en": "What kind of source is it?"},
    "source_name.label": {"nb": "Hva skal kilden hete?", "en": "What should the source be called?"},
    "source_name.help": {
        "nb": "Navnet vises her i havn, for eksempel Ordresystemet.",
        "en": "The name is shown here in havn, for example Order system.",
    },
    "samples.test_server": {"nb": "{source} (testserver)", "en": "{source} (test server)"},
    "source_name.taken": {"nb": "Du har allerede en kilde som heter {label}. Velg et annet navn.",
                          "en": "You already have a source called {label}. Choose another name."},
    "credentials.connect_title": {"nb": "Koble til {source}", "en": "Connect {source}"},
    "credentials.keep_secret": {
        "nb": "Lim inn nøkkel eller passord på nytt. havn viser aldri det som er lagret.",
        "en": "Paste the key or password again. havn never shows what is stored.",
    },
    "choose_tables.load": {"nb": "Hent tabellene", "en": "Load the tables"},
    "choose_tables.rows": {"nb": "{rows|rad|rader}.", "en": "{rows|row|rows}."},
    "choose_tables.without": {
        "nb": "Uten denne kan havn ikke svare på: {questions}.",
        "en": "Without it havn cannot answer: {questions}.",
    },
    "choose_sheets.title": {"nb": "Hvilke ark skal hentes?", "en": "Which sheets should be loaded?"},
    "choose_sheets.together": {"nb": "Slå sammen ark med like overskrifter", "en": "Put sheets with the same headers together"},
    "choose_sheets.together_help": {
        "nb": "De blir én tabell, med arknavnet i en egen kolonne. Gjelder: {sheets}.",
        "en": "They become one table, with the sheet's name in a column of its own. This is about: {sheets}.",
    },
    "choose_sheets.alike": {
        "nb": "Arkene ser like ut. Slå dem sammen til én tabell?",
        "en": "The sheets look alike. Put them together in one table?",
    },
    "choose_sheets.alike_help": {
        "nb": "Gjelder: {sheets}. Arknavnet blir en egen kolonne. Like kolonner legges sammen, for eksempel {columns}.",
        "en": "This is about: {sheets}. The sheet's name becomes a column. Columns that are alike go together, for example {columns}.",
    },
    "choose_sheets.columns": {"nb": "Kolonner: {columns}", "en": "Columns: {columns}"},
    "choose_sheets.more": {"nb": "og {count} til", "en": "and {count} more"},
    "choose_sheets.left_out": {"nb": "Uten rader, og derfor ikke i listen: {sheets}.", "en": "Without rows, and therefore not in the list: {sheets}."},
    "choose_sheets.column": {"nb": "Ark", "en": "Sheet"},
    "preview.title_one_of": {"nb": "Stemmer {label}? ({at} av {total})", "en": "Is {label} right? ({at} of {total})"},
    "preview.together": {
        "nb": "Radene kommer fra arkene {sheets}. Arknavnet blir en egen kolonne.",
        "en": "The rows come from the sheets {sheets}. The sheet's name becomes a column.",
    },
    "preview.next": {"nb": "Neste tabell", "en": "Next table"},
    "preview.load_rest": {"nb": "Hent alle uten å se på resten", "en": "Load all without looking at the rest"},
    "trying.title": {"nb": "Prøver svarene dine på de nye tallene", "en": "Trying your answers on the new numbers"},
    "task.try": {"nb": "Regner ut hvert svar på nytt", "en": "Calculating each answer again"},
    "trying.failed": {
        "nb": "Dataene ble hentet, men havn fikk ikke satt dem opp ({tables}). Ingenting er endret.",
        "en": "The data was loaded, but havn could not set it up ({tables}). Nothing has changed.",
    },
    "switch.title": {"nb": "Bytt til {new}?", "en": "Switch to {new}?"},
    "switch.text": {
        "nb": "Tallene fra {new} er hentet og prøvd. Når du bytter, går {old} ut, og ingen av tallene derfra blir igjen.",
        "en": "The numbers from {new} are loaded and tried. When you switch, {old} goes, and none of its numbers stay.",
    },
    "switch.samples": {
        "nb": "{samples} går også ut, så oppdiktede og ekte tall ikke blandes.",
        "en": "{samples} goes too, so invented and real numbers are not mixed.",
    },
    "switch.kept": {"nb": "Disse svarene regnes ut på nytt", "en": "These answers are calculated again"},
    "switch.doubt": {
        "nb": "Disse regnes ut på nytt, men en kontroll stemmer ikke. Se på dem etterpå",
        "en": "These are calculated again, but one of their checks does not agree. Look at them afterwards",
    },
    "switch.gone_tables": {
        "nb": "Disse kan ikke regnes ut uten tabellene, og fjernes",
        "en": "These cannot be calculated without the tables, and are removed",
    },
    "switch.gone": {
        "nb": "Disse kan ikke regnes ut av de nye dataene, og fjernes",
        "en": "These cannot be calculated from the new data, and are removed",
    },
    "switch.confirm": {"nb": "Bytt", "en": "Switch"},
    "switch.keep": {"nb": "Behold {old}", "en": "Keep {old}"},
    "switch.tables_title": {"nb": "Noe bruker tabellene du tar bort", "en": "Something uses the tables you are leaving out"},
    "switch.tables_text": {
        "nb": "havn har prøvd svarene dine uten dem.",
        "en": "havn has tried your answers without them.",
    },
    "switch.tables_back": {"nb": "Velg tabeller på nytt", "en": "Choose the tables again"},
    "switch.tables_confirm": {"nb": "Ta dem bort", "en": "Leave them out"},
    "load_source.done_title": {"nb": "Dataene er hentet", "en": "The data is loaded"},
    "load_source.done": {
        "nb": "{source} har nå {rows|rad|rader}, og svarene som bruker dem er regnet ut på nytt.",
        "en": "{source} now has {rows|row|rows}, and the answers that use them are calculated again.",
    },
    "load_source.held": {
        "nb": "Nytt i kilden, og skjult til noen bestemmer noe annet: {columns}. Velg selv under Datakilder.",
        "en": "New in the source, and hidden until somebody decides otherwise: {columns}. Choose under Data sources."},
    "load_source.not_built": {
        "nb": "Noe som bygger på dem lot seg ikke regne ut: {tables}.",
        "en": "Something built on them could not be calculated: {tables}.",
    },
    "load_source.failed_title": {"nb": "{source} ble ikke hentet", "en": "{source} was not loaded"},
    "load_source.said": {"nb": "Kilden svarte: {message}", "en": "The source answered: {message}"},
    "load_source.silent": {"nb": "Hentingen stoppet uten å si hvorfor.", "en": "The load stopped without saying why."},
    "load_source.kept": {"nb": "Radene fra forrige henting ligger der fortsatt.", "en": "The rows from the last load are still there."},
    "load_source.gone": {"nb": "{source} er koblet fra.", "en": "{source} has been disconnected."},
    "load_source.new_login": {"nb": "Endre innloggingen", "en": "Change the login"},
    "load_source.new_file": {"nb": "Last opp en ny fil", "en": "Upload a new file"},
    "place.running": {"nb": "Setter inn en datakilde", "en": "Putting a data source in place"},
    "password.short": {"nb": "Passordet må ha minst {least} tegn.", "en": "The password must have at least {least} characters."},
    "password.wrong": {"nb": "Dette er ikke passordet du har nå.", "en": "This is not the password you have now."},
    "invite.no_username": {"nb": "Skriv et brukernavn.", "en": "Write a username."},
    "invite.bad_username": {
        "nb": "Bruk bare bokstavene a til z, tall, punktum, bindestrek og understrek.",
        "en": "Use only the letters a to z, digits, full stops, hyphens and underscores.",
    },
    "invite.taken": {"nb": "{username} er i bruk. Velg et annet brukernavn.", "en": "{username} is taken. Choose another username."},
    "place.undoing": {"nb": "Setter tilbake en datakilde", "en": "Putting a data source back"},
    "task.setup": {"nb": "Setter opp tilkoblingen", "en": "Setting up the connection"},
    "task.finish": {"nb": "Rydder opp og kontrollerer svarene", "en": "Tidying up and checking the answers"},
    "choose_tables.skipped": {
        "nb": "havn kan ikke hente tabeller med mellomrom eller spesialtegn i navnet: {tables}. Be om en visning med et enklere navn for dem du trenger.",
        "en": "havn cannot load tables with spaces or special characters in the name: {tables}. Ask for a view with a plainer name for those you need.",
    },
    "choose_tables.taken": {
        "nb": "{tables} finnes allerede fra {source}. Ta bort det valget, eller koble fra {source} først.",
        "en": "{tables} already exists from {source}. Remove that choice, or disconnect {source} first.",
    },
    "choose_tables.taken_engineer": {
        "nb": "{tables} finnes allerede og er laget i ingeniørvisningen. Ta bort det valget.",
        "en": "{tables} already exists and was made in the engineer view. Remove that choice.",
    },
    "source_done.partial": {
        "nb": "Adressen ga {rows|rad|rader}, men systemet har flere, og havn fant ikke veien til neste side. Tallene blir for lave. "
              "Be leverandøren om en adresse som gir alt, eller last opp en fil.",
        "en": "The address gave {rows|row|rows}, but the system has more, and havn found no way to the next page. The numbers will be too low. "
              "Ask the supplier for an address that gives everything, or upload a file.",
    },
    "source_done.empty": {"nb": "Uten rader, og derfor ikke med: {tables}.", "en": "Without rows, and therefore left out: {tables}."},
    # What went wrong at a source. havn.engine.wizard.failures finds the cause.
    "source_error.package_missing": {
        "nb": "Serveren mangler en programpakke som trengs for å hente fra {source}. Be den som drifter havn om å installere den.",
        "en": "The server lacks a package that is needed to load from {source}. Ask whoever runs havn to install it.",
    },
    "source_error.extension": {
        "nb": "Serveren fikk ikke lastet ned det DuckDB trenger for å lese fra {source}. Be den som drifter havn om å åpne for extensions.duckdb.org.",
        "en": "The server could not download what DuckDB needs to read from {source}. Ask whoever runs havn to allow extensions.duckdb.org.",
    },
    "source_error.refused": {
        "nb": "{source} godtok ikke innloggingen. Den kan være utløpt, slettet eller mangle tilgang.",
        "en": "{source} did not accept the login. It may have expired, been deleted or lack access.",
    },
    "source_error.not_found": {
        "nb": "{source} fant ikke det vi spurte etter. Sjekk adressen.",
        "en": "{source} did not find what we asked for. Check the address.",
    },
    "source_error.busy": {
        "nb": "{source} har for mange forespørsler akkurat nå. Vent litt og prøv igjen.",
        "en": "{source} has too many requests right now. Wait a while and try again.",
    },
    "source_error.their_error": {
        "nb": "{source} svarte med en feil hos dem. Prøv igjen om litt.",
        "en": "{source} answered with an error on their side. Try again in a while.",
    },
    "source_error.certificate": {
        "nb": "Sertifikatet til {source} kunne ikke godkjennes, så havn sendte ingenting. Be den som drifter systemet om å se på det.",
        "en": "The certificate of {source} could not be approved, so havn sent nothing. Ask whoever runs the system to look at it.",
    },
    "source_error.no_database": {"nb": "{source} har ingen database med det navnet.", "en": "{source} has no database with that name."},
    "source_error.no_table": {
        "nb": "En av tabellene finnes ikke lenger hos {source}. Velg tabeller på nytt.",
        "en": "One of the tables no longer exists at {source}. Choose the tables again.",
    },
    "source_error.no_column": {
        "nb": "En kolonne havn trenger, finnes ikke lenger hos {source}.",
        "en": "A column havn needs no longer exists at {source}.",
    },
    "source_error.no_tables": {
        "nb": "Innloggingen virker, men havn finner ingen tabeller der. Sjekk navnet på databasen og skjemaet, og at brukeren har lov til å lese.",
        "en": "The login works, but havn finds no tables there. Check the names of the database and the schema, and that the user may read.",
    },
    "source_error.unreachable": {
        "nb": "havn fikk ikke kontakt med {source}. Sjekk adressen, og at serveren til havn slipper til. Er den riktig, prøv igjen om litt.",
        "en": "havn could not reach {source}. Check the address, and that the server havn runs on is let in. If it is right, try again in a while.",
    },
    "source_error.no_rows": {
        "nb": "{source} svarte, men uten noen rader.",
        "en": "{source} answered, but without any rows.",
    },
    "preparing.second_provider": {
        "nb": "Arbeidsområdet har allerede en kilde av samme slag ({existing}). Det kan bare være én om gangen.",
        "en": "This workspace already has a source of the same kind ({existing}). There can only be one at a time.",
    },
    "preparing.file_changed": {
        "nb": "Filen {path} er endret av noen andre, så havn skriver ikke over den.",
        "en": "The file {path} was changed by someone else, so havn does not write over it.",
    },
    # --- new_question --------------------------------------------------------
    "goal.title": {"nb": "Hva vil du vite?", "en": "What do you want to know?"},
    "goal.placeholder": {
        "nb": "For eksempel: snittbeløp per faktura per kunde",
        "en": "For example: average invoice amount per customer",
    },
    "goal.sent": {
        "nb": "Det du skriver, sendes til Claude, fra Anthropic. Ikke skriv navn på folk.",
        "en": "What you write is sent to Claude, from Anthropic. Do not write people's names.",
    },
    "goal.sent_other": {
        "nb": "Det du skriver, sendes til språkmodellen. Ikke skriv navn på folk.",
        "en": "What you write is sent to the language model. Do not write people's names.",
    },
    "goal.no_source": {
        "nb": "Ingen data er koblet til ennå. Koble til en datakilde før du stiller et spørsmål.",
        "en": "No data is connected yet. Connect a data source before you ask a question.",
    },
    "goal.connect": {"nb": "Koble til en datakilde", "en": "Connect a data source"},
    "planning.title": {"nb": "Regner ut svaret", "en": "Calculating the answer"},
    "task.route": {"nb": "Forstår spørsmålet", "en": "Understanding the question"},
    "task.plan": {"nb": "Skriver planen", "en": "Writing the plan"},
    "task.plan_check": {"nb": "Sjekker planen", "en": "Checking the plan"},
    "clarify.title": {"nb": "Hva mener du?", "en": "What do you mean?"},
    "clarify.placeholder": {"nb": "Eller forklar med egne ord", "en": "Or explain in your own words"},
    "plan_review.title": {"nb": "Slik blir det regnet ut", "en": "How it will be calculated"},
    "plan_review.hidden": {
        "nb": "Spørsmålet bruker kolonner som er skjult: {columns}. De vises som stjerner for alle, også i tabeller og filer.",
        "en": "The question uses columns that are hidden: {columns}. They show as stars to everyone, also in tables and files.",
    },
    "few.cell": {"nb": "For få til å vises", "en": "Too few to show"},
    "few.note": {"nb": "Grupper på færre enn {limit} personer vises ikke.", "en": "Groups of fewer than {limit} people are not shown."},
    "drill.opening": {
        "nb": "Før {period} var saldoen {before}. {rows|raden|rader} i {period} endret den med {change}, til {after}.",
        "en": "Before {period} the balance was {before}. {rows|row|rows} in {period} changed it by {change}, to {after}.",
    },
    "about.customer_name": {"nb": "Kunde", "en": "Customer"},
    "about.description": {"nb": "Tekst", "en": "Text"},
    "drill.not_due": {"nb": "Ingenting er forbi forfallsdato per {day}.", "en": "Nothing is past its due date as of {day}."},
    "drill.overdue": {"nb": "Forbi forfallsdato per {day}: {amount}.", "en": "Past the due date as of {day}: {amount}."},
    "drill.age": {"nb": "{first} til {last} dager: {amount}", "en": "{first} to {last} days: {amount}"},
    "drill.age_over": {"nb": "over {last} dager: {amount}", "en": "over {last} days: {amount}"},
    "names.and": {"nb": "og", "en": "and"},
    "names.all": {"nb": "Alle tall som er lastet", "en": "All the figures there are"},
    "names.is": {"nb": "«{title}» ({label})", "en": "\u201c{title}\u201d ({label})"},
    "names.quoted": {"nb": "«{title}»", "en": "\u201c{title}\u201d"},
    "names.kind.invoice": {"nb": "fakturaene", "en": "the invoices"},
    "names.kind.ledger": {"nb": "hovedboken", "en": "the ledger"},
    "names.kind.order": {"nb": "ordrene", "en": "the orders"},
    "names.sources": {
        "nb": "Tallene leses fra forskjellige steder. Forskjellen er det som bare står det ene stedet, eller som har en annen dato der.",
        "en": "The numbers are read from different places. The difference is what is only in one of them, or has another date there.",
    },
    "check.calculation_changed": {
        "nb": "Beregningen er endret etter at kontrollene ble skrevet. De holder den nye opp mot den gamle",
        "en": "The calculation was changed after the checks were written. They hold the new one against the old",
    },
    "table.from": {"nb": "{what} fra {source}", "en": "{what} from {source}"},
    "table.tidied": {"nb": "{what}, ryddet og klargjort", "en": "{what}, tidied and made ready"},
    "table.ledger_account": {"nb": "Kontoplanen", "en": "The chart of accounts"},
    "table.ledger_posting": {"nb": "Posteringene i regnskapet", "en": "The postings in the books"},
    "table.customer": {"nb": "Kundene", "en": "The customers"},
    "table.invoice": {"nb": "Fakturaene", "en": "The invoices"},
    "table.order": {"nb": "Ordrene", "en": "The orders"},
    "table.order_line": {"nb": "Ordrelinjene", "en": "The order lines"},
    "table.product": {"nb": "Produktene", "en": "The products"},
    "table.in_silver": {"nb": "Regnet ut underveis", "en": "Worked out on the way"},
    "table.in_gold": {"nb": "Tallene svaret viser", "en": "The numbers the answer shows"},
    "changed.ask": {
        "nb": "Beregningen er endret i modellene. La den være som den er nå, og skriv forklaringen, kontrollene og radene bak på nytt slik at de passer til den.",
        "en": "The calculation has been changed in the models. Leave it as it is now, and write the explanation, the checks and the rows behind "
              "again so that they fit it.",
    },
    "changed.counts": {"nb": "Nå regnes det med konto {accounts} fra {source}.", "en": "It now counts accounts {accounts} from {source}."},
    "names.goods": {
        "nb": "{a} regner konto {accounts} med i varekostnaden. {b} gjør det ikke.",
        "en": "{a} counts account {accounts} in the cost of goods. {b} does not.",
    },
    "names.report": {
        "nb": "{name} er ikke det samme her som i {a}: her fra {one}, der fra {two}.",
        "en": "{name} is not the same here as in {a}: here from {one}, there from {two}.",
    },
    "names.time": {"nb": "{a} gjelder bare tiden i navnet sitt.", "en": "{a} is only about the time in its name."},
    "names.accounts": {
        "nb": "Kontoene {accounts} er bare med i {a}.",
        "en": "The accounts {accounts} are only counted in {a}.",
    },
    "names.account": {"nb": "Konto {accounts} er bare med i {a}.", "en": "Account {accounts} is only counted in {a}."},
    "names.other_rows": {
        "nb": "{a} og {b} leser samme kilde, men tar ikke med de samme radene. Hva hvert av dem regner med, står på siden til svaret.",
        "en": "{a} and {b} read the same source, but do not count the same rows. The page of each answer says what it counts.",
    },
    "few.rows": {
        "nb": "Radene vises ikke. De handler om færre enn {limit} personer.",
        "en": "The rows are not shown. They are about fewer than {limit} people.",
    },
    "dashboard.copy": {"nb": "{title} (kopi)", "en": "{title} (copy)"},
    "picture.kind": {"nb": "Bruk et bilde i PNG eller JPEG.", "en": "Use a picture in PNG or JPEG."},
    "picture.large": {"nb": "Bildet kan være på høyst 1 MB.", "en": "The picture can be at most 1 MB."},
    "picture.wrong": {"nb": "Bildet kan ikke leses. Prøv et annet.", "en": "The picture cannot be read. Try another."},
    "front.dates": {"nb": "Den siste dagen må være den første dagen eller senere.", "en": "The last day must be the first day or later."},
    "locked.one": {"nb": "{period} er låst på {then}. Med det som er ført etterpå, ville tallet vært {now} ({change}).",
                   "en": "{period} is locked at {then}. With what was posted afterwards it would be {now} ({change})."},
    "locked.some": {"nb": "Noe er ført i låste måneder etter at de ble låst, og er ikke med: {periods}.",
                    "en": "Something was posted in locked months after they were locked, and is left out: {periods}."},
    "locked.many": {"nb": "Noe er ført i {n} låste måneder etter at de ble låst, og er ikke med. De siste: {periods}.",
                    "en": "Something was posted in {n} locked months after they were locked, and is left out. The last ones: {periods}."},
    "house.locked_month": {"nb": "Velg en måned som er over.", "en": "Choose a month that is over."},
    "rules.missing": {"nb": "Fyll ut dette, eller ta bort linjen.", "en": "Fill this in, or remove the line."},
    "rules.twice": {"nb": "{name} står her to ganger.", "en": "{name} is here twice."},
    "rules.accounts": {"nb": "Skriv kontonumre med komma, for eksempel 5000-5999, 7100.",
                       "en": "Write account numbers with commas, for example 5000-5999, 7100."},
    "rules.in_two": {"nb": "Konto {account} er også i {name}. Den kan bare være ett sted.",
                     "en": "Account {account} is in {name} too. It can only be in one place."},
    "rules.many": {"nb": "Det er for mange regler. Ta bort noen.", "en": "There are too many rules. Remove some."},
    "figure.not_built": {"nb": "havn fikk ikke gjort feltene klare. Prøv igjen, eller velg noe annet.",
                         "en": "havn could not get the fields ready. Try again, or choose something else."},
    "figure.busy": {"nb": "havn laster eller bygger noe annet. Prøv igjen om litt.",
                    "en": "havn is loading or building something else. Try again in a moment."},
    "house.unknown": {"nb": "Dette kan ikke lagres.", "en": "This cannot be saved."},
    "house.smallest_group": {"nb": "Skriv et helt tall fra 0 til 100.", "en": "Write a whole number from 0 to 100."},
    "refused.reveal": {
        "nb": "Bare en administrator kan se de skjulte verdiene.",
        "en": "Only an administrator can see the hidden values.",
    },
    "refused.hidden": {
        "nb": "Dette kan ikke vises, fordi det bruker en kolonne som er skjult.",
        "en": "This cannot be shown, because it uses a column that is hidden.",
    },
    "plan_review.build": {"nb": "Regn ut", "en": "Calculate"},
    "plan_review.change": {"nb": "Endre noe", "en": "Change something"},
    "plan_review.placeholder": {"nb": "Hva skal være annerledes?", "en": "What should be different?"},
    "building.title": {"nb": "Regner ut svaret", "en": "Calculating the answer"},
    "task.write": {"nb": "Skriver beregningene", "en": "Writing the calculations"},
    "task.check": {"nb": "Kontrollerer dem", "en": "Checking them"},
    "task.build": {"nb": "Regner ut tallene", "en": "Calculating the numbers"},
    "task.reconcile": {"nb": "Avstemmer mot kildene", "en": "Reconciling against the sources"},
    "lookup.now": {"nb": "Ser i dataene", "en": "Looking in the data"},
    "lookup.now_for": {"nb": "Ser i dataene: {what}", "en": "Looking in the data: {what}"},
    "task.repair": {"nb": "Justerer beregningen", "en": "Adjusting the calculation"},
    "repair.plan": {"nb": "En kontroll stemte ikke, og beregningen endres", "en": "A check did not agree, and the calculation is being changed"},
    "repair.not_run": {
        "nb": "Beregningen kunne ikke kjøres slik den først var skrevet",
        "en": "The calculation could not be run as it was first written",
    },
    "repair.done": {"nb": "Beregningen ble skrevet om.", "en": "The calculation was rewritten."},
    "plan_review.needs_text": {"nb": "Skriv hva som skal være annerledes.", "en": "Write what should be different."},
    "result.needs_text": {"nb": "Skriv hva som skal være annerledes.", "en": "Write what should be different."},
    "change.keep": {"nb": "Behold svaret som det var", "en": "Keep the answer as it was"},
    "change.keep_plan": {"nb": "Behold planen som den var", "en": "Keep the plan as it was"},
    "change.nothing": {"nb": "Det ble det samme som før. Skriv endringen på en annen måte.",
                       "en": "It came out the same as before. Write the change in another way."},
    "change.unchanged": {"nb": "Svaret du hadde, er ikke endret.", "en": "The answer you had has not changed."},
    "follow_up.title": {"nb": "Hva vil du endre eller vite mer om?", "en": "What do you want to change or know more about?"},
    "follow_up.placeholder": {
        "nb": "For eksempel: per år i stedet",
        "en": "For example: per year instead",
    },
    "follow_up.back": {"nb": "Tilbake til svaret", "en": "Back to the answer"},
    "instead.failed": {"nb": "Det lot seg ikke regne ut", "en": "It could not be calculated"},
    "instead.retry": {"nb": "Prøv det samme en gang til", "en": "Try the same once more"},
    "instead.title": {"nb": "Dette finnes ikke i dataene", "en": "The data does not have this"},
    "instead.question": {"nb": "Hva vil du se i stedet?", "en": "What do you want to see instead?"},
    "instead.show_anyway": {"nb": "Null er riktig. Vis tallet likevel.", "en": "Zero is right. Show the number anyway."},
    "overlap.question": {
        "nb": "Svaret bruker beløp fra to steder: {a} og {b}. Er noe av det samme ført begge steder?",
        "en": "The answer uses amounts from two places: {a} and {b}. Is some of the same money in both?",
    },
    "overlap.inside": {"nb": "Ja, alt i {a} er også med i {b}", "en": "Yes, everything in {a} is also in {b}"},
    "overlap.apart": {"nb": "Nei, det er ulike beløp", "en": "No, they are different amounts"},
    "overlap.unknown": {"nb": "Jeg vet ikke", "en": "I do not know"},
    "twice.same": {"nb": "Det samme tallet finnes fra før i {where}.",
                   "en": "The same number is already in {where}."},
    "twice.nearly": {"nb": "Nesten det samme tallet finnes fra før i {where}.",
                     "en": "Nearly the same number is already in {where}."},
    "twice.parts": {"nb": "Tallene dette regnes ut av, finnes fra før i {where}.",
                    "en": "The numbers this is worked out from are already in {where}."},
    "twice.ask": {"nb": "Skal svaret hentes derfra?", "en": "Shall the answer be read from there?"},
    "twice.stored": {"nb": "Beholder du dette svaret, lagres tallet to steder.", "en": "If you keep this answer, the number is stored in two places."},
    "twice.read_there": {"nb": "Hent det derfra i stedet", "en": "Read it from there instead"},
    "twice.answer": {"nb": "svaret «{title}»", "en": "the answer “{title}”"},
    "twice.table": {"nb": "tabellen {table}", "en": "the table {table}"},
    "twice.read": {"nb": "Ja, hent det derfra", "en": "Yes, read it from there"},
    "twice.own": {"nb": "Nei, regn ut et eget tall", "en": "No, calculate its own number"},
    "clarify.needs_text": {"nb": "Velg et svar eller skriv med egne ord.", "en": "Pick an answer or say it in your own words."},
    "result.title": {"nb": "Svaret", "en": "The answer"},
    "result.confirm": {"nb": "Lagre svaret", "en": "Save the answer"},
    "result.wrong": {"nb": "Endre noe", "en": "Change something"},
    "result.placeholder": {
        "nb": "For eksempel: per år i stedet",
        "en": "For example: per year instead",
    },
    "result.replace": {"nb": "Erstatt svaret", "en": "Replace the answer"},
    "result.keep_both": {"nb": "Behold begge", "en": "Keep both"},
    "result.previous": {"nb": "Vis det forrige", "en": "Show the previous one"},
    "result.follows": {
        "nb": "«{title}» er lagret fra før. Erstatter du det, viser dashbord og rapporter det nye svaret. Behold begge, og det gamle blir som det er.",
        "en": "“{title}” is saved already. Replace it, and dashboards and reports show the new answer. Keep both, and the old one stays as it is.",
    },
    # What an answer was checked against, inside "Kontrollert mot regnskapet".
    "against.accounting.v1": {"nb": "regnskapet", "en": "the books"},
    "against.webshop.v1": {"nb": "nettbutikken", "en": "the webshop"},
    "check.answer_runs": {"nb": "Svaret er ikke tomt", "en": "The answer is not empty"},
    "check.rows": {"nb": "{rows|rad|rader}", "en": "{rows|row|rows}"},
    "check.drill_sums_match": {"nb": "Tallene stemmer med radene bak", "en": "The numbers equal the rows behind them"},
    "check.not_row_by_row": {"nb": "ikke kontrollert rad for rad", "en": "not checked row by row"},
    "check.drill_checked": {
        "nb": "{rows} av {all} tall er regnet ut på nytt fra radene bak",
        "en": "{rows} of {all} numbers were worked out again from the rows behind",
    },
    "check.drill_all": {
        "nb": "{rows} tall er regnet ut på nytt fra radene bak. Det er alle",
        "en": "{rows|number was|numbers were} worked out again from the rows behind. That is all of them",
    },
    "check.drill_no_metric": {
        "nb": "Svaret har ingen kolonne for tallet sitt",
        "en": "The answer has no column for its figure",
    },
    "check.drill_no_column": {
        "nb": "Radene bak deles på {name}, som svaret ikke har noen kolonne for",
        "en": "The rows behind are split by {name}, which the answer has no column for",
    },
    "check.drill_no_measure": {
        "nb": "Spørringen for radene bak henter ikke kolonnen den skal summere",
        "en": "The query for the rows behind does not select the column it adds up",
    },
    "check.drill_differs": {
        "nb": "Svaret har {left} for {where}, men radene bak gir {right}",
        "en": "The answer has {left} for {where}, but the rows behind it give {right}",
    },
    "check.no_name": {"nb": "rader uten verdi", "en": "rows without a value"},
    "check.the_whole": {"nb": "hele svaret", "en": "all of it"},
    "check.control_pass": {"nb": "Begge gir {value}", "en": "Both give {value}"},
    "check.rounding": {
        "nb": "Forskjellen er {difference}. Det er avrunding: svaret gir {left}, kontrollen gir {right}.",
        "en": "The difference is {difference}. That is rounding: the answer gives {left}, the control gives {right}.",
    },
    "check.control_together": {
        "nb": "Alle {all} {unit} samlet: begge gir {value}. Hver for seg er de ikke kontrollert.",
        "en": "All {all} {unit} together: both give {value}. They are not checked one by one.",
    },
    "check.control_balances": {
        "nb": "Alle {all} {unit} samlet stemmer. Hver for seg er de ikke kontrollert.",
        "en": "All {all} {unit} together agree. They are not checked one by one.",
    },
    "check.period_pass": {"nb": "{period}: begge gir {value}.", "en": "{period}: both give {value}."},
    "check.each_period": {
        "nb": "Alle {all} {unit} stemmer hver for seg, {span}.",
        "en": "All {all} {unit} agree one by one, {span}.",
    },
    "check.period_differs": {
        "nb": "{count} av {all} {unit} stemmer ikke, selv om summen gjør det. {period}: svaret gir {left}, kontrollen gir {right}. "
              "Da er noe ført på en annen dato i den ene.",
        "en": "{count} of {all} {unit} do not agree, though the total does. {period}: the answer gives {left}, the control gives {right}. "
              "Something then has another date in one of them.",
    },
    "check.nothing": {"nb": "ingenting", "en": "nothing"},
    "check.unit.day": {"nb": "dager", "en": "days"},
    "check.unit.week": {"nb": "uker", "en": "weeks"},
    "check.unit.month": {"nb": "måneder", "en": "months"},
    "check.unit.quarter": {"nb": "kvartaler", "en": "quarters"},
    "check.unit.year": {"nb": "år", "en": "years"},
    "check.warn_both": {
        "nb": "Totalen avviker fra kontrollen med {difference}. Svaret gir {left}, kontrollen gir {right}.",
        "en": "The total differs from the control by {difference}. The answer gives {left}, the control gives {right}.",
    },
    "check.no_table": {
        "nb": "Tabellen {name} finnes ikke. Kjør oppdateringen på nytt, eller lag svaret på nytt om tabellen er borte for godt.",
        "en": "The table {name} does not exist. Run the update again, or make the answer again if the table is gone for good.",
    },
    "check.stopped": {"nb": "Beregningen stoppet med en feil", "en": "The calculation stopped with an error"},
    "check.empty": {"nb": "Svaret er tomt", "en": "The answer is empty"},
    "check.empty_column": {"nb": "{name} er tom på alle rader", "en": "{name} is empty on every row"},
    "check.within_bounds": {"nb": "Tallet er mulig", "en": "The number is possible"},
    "check.no_lower": {"nb": "ingen rad er under {min}", "en": "no row is below {min}"},
    "check.no_higher": {"nb": "ingen rad er over {max}", "en": "no row is above {max}"},
    "check.between": {"nb": "alle rader er mellom {min} og {max}", "en": "every row is between {min} and {max}"},
    "check.too_low": {
        "nb": "{name} ble {value}, og kan ikke være under {limit}. Som regel mangler dataene da noe beregningen trenger.",
        "en": "{name} came out as {value}, and cannot be below {limit}. The data then usually lacks something the calculation needs.",
    },
    "check.too_high": {
        "nb": "{name} ble {value}, og kan ikke være over {limit}. Som regel mangler dataene da noe beregningen trenger.",
        "en": "{name} came out as {value}, and cannot be above {limit}. The data then usually lacks something the calculation needs.",
    },
    "check.parts": {"nb": "Delene gir tallet", "en": "The parts give the number"},
    "check.parts_pass": {
        "nb": "de kontrollerte delene gir {value}, regnet ut på nytt fra kildene",
        "en": "the checked parts give {value}, calculated again from the sources",
    },
    "check.parts_left": {
        "nb": "Denne delen av tallet er ikke kontrollert mot en kilde: {name}",
        "en": "This part of the number is not checked against a source: {name}",
    },
    "check.parts_unused": {
        "nb": "kontrollene gjelder ikke det tallet er regnet ut av",
        "en": "the controls are not about what the number is calculated from",
    },
    "check.comparison": {"nb": "Delene forklarer endringen", "en": "The parts explain the change"},
    "check.comparison_pass": {
        "nb": "fra {left} til {right}, og virkningene summerer til {change}",
        "en": "from {left} to {right}, and the effects add up to {change}",
    },
    "check.comparison_missing": {
        "nb": "dataene har ikke tall for begge periodene",
        "en": "the data has no number for both periods",
    },
    "check.comparison_uneven": {
        "nb": "periodene kan ikke sammenlignes, fordi dataene ikke dekker like mye av dem",
        "en": "the periods cannot be compared, because the data does not cover as much of each",
    },
    "check.comparison_differs": {
        "nb": "delene gir ikke tallet som vises",
        "en": "the parts do not give the number shown",
    },
    "check.due_day": {"nb": "Forfalt fra dagen etter forfall", "en": "Overdue from the day after the due date"},
    "check.due_day_early": {
        "nb": "Regninger som forfaller samme dag som det måles til, er regnet som forfalt. Skriv under svaret at de ikke skal være med, "
              "hvis det er feil",
        "en": "Bills that are due on the very day it is measured to are counted as overdue. If that is wrong, write below the answer "
              "that they should not be",
    },
    "check.same_time": {"nb": "Tallet holder også neste år", "en": "The number holds next year too"},
    "check.out_of_step": {
        "nb": "En del av beregningen gjelder et bestemt år, og en annen følger det nyeste. De skiller lag når det kommer tall for et nytt år. Be om å få svaret laget på nytt",
        "en": "One part of the calculation is about a fixed year, and another follows the newest. They will differ when there are numbers for a new year. Ask for the answer to be made again",
    },
    "check.sources": {"nb": "Alle kildene er kontrollert", "en": "Every source is checked"},
    "check.sources_all": {"nb": "tallet stemmer med {name}", "en": "the number agrees with {name}"},
    "check.sources_missing": {"nb": "ikke kontrollert mot {name}", "en": "not checked against {name}"},
    "links.rows": {"nb": "rader fra {source}", "en": "rows from {source}"},
    "links.finds": {"nb": "treff i {source}", "en": "a match in {source}"},
    "check.link": {"nb": "Kobling mellom {left} og {right}", "en": "Link between {left} and {right}"},
    "check.link_found": {"nb": "{found} av {all} {rows} fant {finds}.", "en": "{found} of {all} {rows} found {finds}."},
    "check.link_lost": {"nb": "Beløp uten treff: {value}.", "en": "Amount without a match: {value}."},
    "check.link_back": {
        "nb": "Motsatt vei har {found} av {all} rader treff.",
        "en": "The other way, {found} of {all} rows have a match.",
    },
    "check.empty_part": {"nb": "Alle delene finnes i dataene", "en": "Every part is in the data"},
    "check.part_is_zero": {
        "nb": "{name} er 0 i alle dataene, så tallet sier ikke noe.",
        "en": "{name} is 0 in all the data, so the number says nothing.",
    },
    "check.zero_everywhere": {"nb": "0 i alle dataene", "en": "0 in all the data"},
    "check.always_same": {
        "nb": "{name} er {value} på alle {rows} radene, så tallet sier ikke noe.",
        "en": "{name} is {value} on all {rows} rows, so the number says nothing.",
    },
    "check.some_too_low": {
        "nb": "{count} av {rows} rader er under {limit}: {which}. {why}",
        "en": "{count} of {rows} rows are below {limit}: {which}. {why}",
    },
    "check.some_too_high": {
        "nb": "{count} av {rows} rader er over {limit}: {which}. {why}",
        "en": "{count} of {rows} rows are above {limit}: {which}. {why}",
    },
    "check.some_why": {
        "nb": "Slikt kan komme av kreditnotaer, eller av at beløpene som sammenlignes gjelder ulike bilag eller perioder. "
              "Årsaken er ikke undersøkt.",
        "en": "Credit notes can do this, and so can amounts that belong to different documents or periods. "
              "The cause has not been looked into.",
    },
    "check.and_more": {"nb": "{which} og {count} til", "en": "{which} and {count} more"},
    "check.extra_pass": {
        "nb": "{value} {what} er det samme som regnet ut fra kilden, og {rows}",
        "en": "{value} {what} is the same as worked out from the source, and {rows}",
    },
    "check.extra_whole": {
        "nb": "{value} {what} er det samme som regnet ut fra kilden, men radene er ikke kontrollert hver for seg",
        "en": "{value} {what} is the same as worked out from the source, but the rows are not checked one by one",
    },
    "check.in_all": {"nb": "samlet", "en": "in all"},
    "check.in_newest": {"nb": "i den nyeste perioden", "en": "in the newest period"},
    "check.no_value": {"nb": "Tomt felt", "en": "An empty field"},
    "check.share_of_a_loss": {"nb": "Prosenten vises for rader der beløpet den er en del av, er under 0",
                              "en": "The percentage is shown for rows where the amount it is a part of is below 0"},
    "check.not_checked": {"nb": "ikke kontrollert mot kilden", "en": "not checked against the source"},
    "schedule.title": {"nb": "Hvor ofte skal tallene oppdateres?", "en": "How often should the numbers be updated?"},
    "schedule.daily": {"nb": "Hver morgen kl. 06", "en": "Every morning at 06:00"},
    "schedule.weekly": {"nb": "Hver mandag kl. 06", "en": "Every Monday at 06:00"},
    "schedule.hourly": {"nb": "Hver time", "en": "Every hour"},
    "schedule.manual": {"nb": "Bare når noen ber om det", "en": "Only when somebody asks"},
    "schedule.as_is": {"nb": "Som det er satt opp nå", "en": "The way it is set up now"},
    "schedule.title_of": {"nb": "Hvor ofte skal tallene fra {sources} oppdateres?", "en": "How often should the numbers from {sources} be updated?"},
    "schedule.concerns": {
        "nb": "Gjelder alle svar og dashbord med tall fra {sources}, også andres.",
        "en": "This applies to every answer and dashboard with numbers from {sources}, other people's too.",
    },
    "schedule.from_file": {
        "nb": "Tallene kommer fra en fil: {files}. De endres når du laster opp en ny under Datakilder.",
        "en": "The numbers come from a file: {files}. They change when you upload a new one under Data sources."},
    "schedule.also_file": {
        "nb": "{files} er lastet opp som fil, og endres bare når du laster opp en ny.",
        "en": "{files} came as a file, and changes only when you upload a new one."},
    "schedule.save": {"nb": "Lagre", "en": "Save"},
    "question_done.title": {"nb": "Svaret er lagret", "en": "The answer is saved"},
    "question_done.text": {"nb": "Tallene ligger på forsiden.", "en": "The numbers are on the first page."},
    "question_done.files": {"nb": "For den som vedlikeholder havn: {count} filer", "en": "For whoever maintains havn: {count} files"},
    "question_done.often": {
        "nb": "Alle tall fra {sources} oppdateres {often}.",
        "en": "Every number from {sources} is updated {often}.",
    },
    "question_done.often_own": {"nb": "De oppdateres {often}.", "en": "They are updated {often}."},
    "question_done.change_often": {"nb": "Endre hvor ofte", "en": "Change how often"},
    "question_done.change_often_of": {"nb": "Endre hvor ofte {sources} hentes", "en": "Change how often {sources} is loaded"},
    "question_done.too": {"nb": "Endre «{title}» også", "en": "Change \u201c{title}\u201d too"},
    "question_done.open": {"nb": "Åpne svaret", "en": "Open the answer"},
    "question_done.another": {"nb": "Still et nytt spørsmål", "en": "Ask a new question"},
    # --- dashboards ---------------------------------------------------------
    "dashboard.title": {"nb": "Hva skal dashbordet vise?", "en": "What should the dashboard show?"},
    "dashboard.ready_or_own": {
        "nb": "Trykk på et ferdig dashbord, så lages det med en gang. Eller skriv hva du vil se, og få et forslag først.",
        "en": "Press a ready dashboard, and it is made at once. Or write what you want to see, and get a suggestion first.",
    },
    "dashboard.placeholder": {
        "nb": "For eksempel: lønnsomhet, og hvem som skylder oss penger",
        "en": "For example: profit, and who owes us money",
    },
    "dashboard.nothing": {
        "nb": "Et dashbord viser tall fra dataene dine. Koble til en datakilde først.",
        "en": "A dashboard shows numbers from your data. Connect a data source first.",
    },
    "dashboard.set_holds": {"nb": "Viser: {titles}.", "en": "Shows: {titles}."},
    "dashboard.propose": {"nb": "Foreslå et dashbord", "en": "Suggest a dashboard"},
    "dashboard.proposing": {"nb": "Lager et forslag", "en": "Making a suggestion"},
    "task.propose": {
        "nb": "Finner ut hva dashbordet skal vise",
        "en": "Working out what the dashboard should show",
    },
    "task.arrange": {"nb": "Setter sammen dashbordet", "en": "Putting the dashboard together"},
    "dashboard.cap": {
        "nb": "Månedens grense for bruk av språkmodellen er nådd. Du kan fortsatt velge et av de ferdige dashbordene.",
        "en": "This month's limit for the language model is reached. You can still choose one of the ready dashboards.",
    },
    "dashboard.no_model": {
        "nb": "Språkmodellen svarte ikke. Velg et av de ferdige dashbordene, eller prøv igjen.",
        "en": "The language model did not answer. Choose one of the ready dashboards, or try again.",
    },
    "dashboard.no_match": {
        "nb": "Det ble ikke noe forslag av det du skrev. Skriv det på en annen måte.",
        "en": "What you wrote did not give a suggestion. Put it another way.",
    },
    "dashboard.untitled": {"nb": "Nytt dashbord", "en": "New dashboard"},
    "dashboard.will_build": {
        "nb": "De nye svarene lages sammen med dashbordet, og hvert av dem kontrolleres mot kildene.",
        "en": "The new answers are made together with the dashboard, and each is checked against the sources.",
    },
    "dashboard.all_saved": {"nb": "Alle svarene finnes fra før.", "en": "All the answers exist already."},
    "dashboard.col_answer": {"nb": "Svar", "en": "Answer"},
    "dashboard.col_form": {"nb": "Vises som, kan endres etterpå", "en": "Shown as, can be changed afterwards"},
    "dashboard.col_state": {"nb": "Status", "en": "Status"},
    "dashboard.which": {"nb": "Hvilket svar skal vises?", "en": "Which answer is to be shown?"},
    "dashboard.two_ways": {
        "nb": "Du har to lagrede svar om det samme, og de sier ikke det samme.",
        "en": "You have two saved answers about the same thing, and they do not say the same.",
    },
    "dashboard.both": {"nb": "Begge", "en": "Both"},
    "dashboard.which_one": {"nb": "Velg ett av svarene, eller begge.", "en": "Choose one of the answers, or both."},
    "dashboard.is_new": {"nb": "Nytt", "en": "New"},
    "dashboard.is_saved": {"nb": "Finnes", "en": "Exists"},
    "dashboard.suggested": {
        "nb": "Dette ble det ikke plass til. Du kan spørre om det fra dashbordet etterpå:",
        "en": "There was no room for this. You can ask about it from the dashboard afterwards:",
    },
    "dashboard.how": {"nb": "Slik regnes de nye ut:", "en": "How the new ones are calculated:"},
    "dashboard.cannot": {"nb": "Dette kan ikke vises:", "en": "This cannot be shown:"},
    "dashboard.create": {"nb": "Lag dashbordet", "en": "Create the dashboard"},
    "dashboard.rewrite": {"nb": "Skriv det på en annen måte", "en": "Put it another way"},
    "dashboard.none_built": {"nb": "Ingen av svarene kunne lages.", "en": "None of the answers could be made."},
    "dashboard.done": {"nb": "Dashbordet er klart.", "en": "The dashboard is ready."},
    "dashboard.done_without": {
        "nb": "Dashbordet er klart, men uten disse tallene:",
        "en": "The dashboard is ready, but without these numbers:",
    },
    "dashboard.retry": {"nb": "Prøv å lage dem på nytt", "en": "Try to make them again"},
    "dashboard.open": {"nb": "Åpne dashbordet", "en": "Open the dashboard"},
    "dashboard.period": {"nb": "Dashbordet åpnes med {period}.", "en": "The dashboard opens with {period}."},
    "dashboard.no_period": {
        "nb": "Dashbordet kan ikke åpnes med perioden du ba om. Velg en av periodene øverst på det.",
        "en": "The dashboard cannot open with the period you asked for. Choose one of the periods at the top of it.",
    },
    "dashboard.on_front": {
        "nb": "Alle ser «{title}» på forsiden. Skal alle se det nye der i stedet?",
        "en": "Everybody sees “{title}” on the front page. Should everybody see the new one there instead?",
    },
    "dashboard.front_answers": {
        "nb": "Forsiden er som før. Skal alle se dashbordet der?",
        "en": "The front page is as before. Should everybody see the dashboard there?",
    },
    "dashboard.to_front": {"nb": "Vis det for alle på forsiden", "en": "Show it to everybody on the front page"},
    "dashboard.published": {
        "nb": "Dashbordet er delt med noen som ser mer enn du gjør, så du kan ikke endre det. "
              "Be den som delte det, eller en administrator.",
        "en": "The dashboard is shared with someone who sees more than you do, so you cannot change it. "
              "Ask whoever shared it, or an administrator.",
    },
    # --- changing a dashboard in words --------------------------------------
    "change.ask": {"nb": "Hva vil du endre eller legge til?", "en": "What do you want to change or add?"},
    "change.placeholder": {
        "nb": "For eksempel: gjør alt mørkegrønt",
        "en": "For example: make everything dark green",
    },
    "change.propose": {"nb": "Vis hva som blir endret", "en": "Show what will change"},
    "change.proposing": {"nb": "Finner ut hva som skal endres", "en": "Working out what to change"},
    "task.change": {"nb": "Leser det du skrev, og ser på dashbordet", "en": "Reading what you wrote, and the dashboard"},
    "change.review": {"nb": "Endringer på {title}", "en": "Changes to {title}"},
    "change.col_tile": {"nb": "Flis", "en": "Tile"},
    "change.col_change": {"nb": "Endring", "en": "Change"},
    "change.rest": {"nb": "Resten av dashbordet blir som det er.", "en": "The rest of the dashboard stays as it is."},
    "change.renamed": {"nb": "Dashbordet får navnet «{title}».", "en": "The dashboard is named “{title}”."},
    "drop.none": {"nb": "Ikke slutt med noe for å spare penger: ingen av de {total} går i minus. Lavest er {name}, som gir {amount}.",
                  "en": "Do not drop anything to save money: none of the {total} loses any. The lowest is {name}, which brings in {amount}."},
    "drop.some": {"nb": "{count} av {total} går i minus. Slutter dere med {name}, sparer dere {amount}.",
                  "en": "{count} of {total} lose money. Dropping {name} saves {amount}."},
    "drop.this_one": {"nb": "Ja, {name} går i minus. Slutter dere, sparer dere {amount}.",
                      "en": "Yes, {name} loses money. Dropping it saves {amount}."},
    "drop.not_this_one": {"nb": "Nei, ikke slutt med {name} for å spare penger. Da mister dere {amount}.",
                          "en": "No, do not drop {name} to save money. You would lose {amount}."},
    "first.shop": {"nb": "Salg per dag i nettbutikken", "en": "Sales per day in the web shop"},
    "first.books": {"nb": "Salg per måned i regnskapet", "en": "Sales per month in the books"},
    "first.word": {"nb": "Salg uten mva", "en": "Sales excluding VAT"},
    "split.word": {"nb": "Fordeling av felleskostnader", "en": "Division of shared costs"},
    "split.costs": {"nb": "lønn, husleie og andre felles kostnader", "en": "wages, rent and other shared costs"},
    "split.some": {"nb": "lønn og husleie", "en": "wages and rent"},
    "split.they": {"nb": "de", "en": "those"},
    "split.share": {"nb": "{who} bærer {share} % av {costs}, like stor del som de er av salget.",
                    "en": "{who} carry {share}% of {costs}, the same part as they are of the sales."},
    "split.whole": {"nb": "{costs} er delt på {who} etter hvor mye de selger for.", "en": "{costs} are divided between {who} by how much they sell for."},
    "split.own": {"nb": "Felles kostnader er delt slik dere har bestemt: {own}.", "en": "Shared costs are divided the way you have decided: {own}."},
    "check.split": {"nb": "Fordelingen av felles kostnader", "en": "The division of shared costs"},
    "check.split_pass": {"nb": "{rows} deler er regnet ut på nytt fra regnskapet, måned for måned.", "en": "{rows} parts were worked out again from the books, month by month."},
    "check.split_off": {"nb": "{off} av {rows} deler er ikke etter salget den måneden.", "en": "{off} of {rows} parts are not by the sales of the month."},
    "drop.after": {"nb": "Etter lønn, husleie og andre felles kostnader", "en": "After wages, rent and other shared costs"},
    "drop.goods": {"nb": "varene", "en": "the products"},
    "drop.everyone": {"nb": "alle", "en": "all of them"},
    "drop.with": {"nb": "{name} med {amount}", "en": "{name} by {amount}"},
    "drop.and": {"nb": "{first} og {last}", "en": "{first} and {last}"},
    "drop.none_before": {"nb": "Ingen av de {total} går i minus før {costs} er med.",
                         "en": "None of the {total} loses money before {costs} are counted."},
    "drop.none_after": {"nb": "Ingen av de {total} går i minus, heller ikke når {costs} deles på {everyone}. Lavest er {name}, som gir {amount}.",
                        "en": "None of the {total} loses money, not even when {costs} are divided between {everyone}. The lowest is {name}, which brings in {amount}."},
    "drop.paper_one": {"nb": "{name} går {amount} i minus når {costs} deles på {everyone}.",
                       "en": "{name} loses {amount} when {costs} are divided between {everyone}."},
    "drop.paper_count": {"nb": "{count} går i minus når {costs} deles på {everyone}.",
                         "en": "{count} lose money when {costs} are divided between {everyone}."},
    "drop.paper_few": {"nb": "{count} går i minus når {costs} deles på {everyone}: {names}.",
                       "en": "{count} lose money when {costs} are divided between {everyone}: {names}."},
    "drop.paper_many": {"nb": "{count} går i minus når {costs} deles på {everyone}, mest {names}.",
                        "en": "{count} lose money when {costs} are divided between {everyone}, most of all {names}."},
    "drop.this_paper": {"nb": "{name} går {amount} i minus når {costs} deles på {everyone}, men de må betales uansett.",
                        "en": "{name} loses {amount} when {costs} are divided between {everyone}, but those must be paid either way."},
    "drop.stay_and_lose": {"nb": "De må betales uansett: slutter dere med {name}, sitter dere igjen med {amount} mindre.",
                           "en": "Those must be paid either way: without {name} you are left with {amount} less."},
    "drop.stay": {"nb": "De må betales uansett.", "en": "Those must be paid either way."},
    "drop.stay_whatever": {"nb": "{costs} må betales uansett.", "en": "Wages and rent must be paid either way."},
    "drop.shared": {"nb": "{name} bærer også {amount} av felles kostnader som lønn og husleie. De blir igjen uansett.",
                    "en": "{name} also carries {amount} of shared costs such as wages and rent. They stay either way."},
    "steps.no_undo": {"nb": "Det er ikke mer å angre.", "en": "There is nothing more to undo."},
    "steps.no_redo": {"nb": "Det er ikke mer å gjøre om.", "en": "There is nothing more to redo."},
    "change.anew": {"nb": "Regnes på nytt: {title}. Navn, farger, størrelse og plass blir som før",
                    "en": "Is calculated anew: {title}. Its name, colours, size and place stay as they are"},
    "change.added": {"nb": "Legges til", "en": "Is added"},
    "change.made": {"nb": "Lages og legges til", "en": "Is made and added"},
    "change.shown_as": {"nb": "{what}, vist som {form}", "en": "{what}, shown as {form}"},
    "change.removed": {"nb": "Tas bort", "en": "Is removed"},
    "change.form": {"nb": "Vises som {form}", "en": "Is shown as {form}"},
    "change.step": {"nb": "Vises {step}", "en": "Is shown {step}"},
    "change.full": {"nb": "Blir så bred som siden", "en": "Becomes as wide as the page"},
    "change.wide": {"nb": "Blir bred", "en": "Becomes wide"},
    "change.small": {"nb": "Blir smal", "en": "Becomes narrow"},
    "change.title": {"nb": "Får navnet «{title}»", "en": "Is named “{title}”"},
    "change.first": {"nb": "Står først", "en": "Stands first"},
    "change.last": {"nb": "Står sist", "en": "Stands last"},
    "change.place": {"nb": "Står som nummer {at}", "en": "Stands as number {at}"},
    "change.text_tile": {"nb": "Tekst", "en": "Text"},
    "change.unnamed_tile": {"nb": "Flis uten navn", "en": "Tile without a name"},
    "change.refused": {
        "nb": "Dette kan ikke vises slik du ba om, og blir som før: {titles}.",
        "en": "This cannot be shown the way you asked, and stays as it was: {titles}.",
    },
    "change.do": {"nb": "Gjør endringene", "en": "Make the changes"},
    "change.leave": {"nb": "La dashbordet være som det er", "en": "Leave the dashboard as it is"},
    "change.left": {"nb": "Dashbordet er som det var.", "en": "The dashboard is as it was."},
    "change.none": {
        "nb": "Det du skrev, ble ikke til noen endring.",
        "en": "What you wrote did not become a change.",
    },
    "change.say_more": {
        "nb": "Skriv hvilket kort det gjelder, og hva som skal bli annerledes. Bakgrunn og skrift velger du under «Utseende» når du trykker Endre.",
        "en": "Write which tile it is about, and what is to be different. Background and letters are chosen under “Look” when you press Change.",
    },
    "change.try_colour": {"nb": "Gjør alle figurene mørkegrønne", "en": "Make all the charts dark green"},
    "change.try_line": {"nb": "Vis «{title}» som linje", "en": "Show “{title}” as a line"},
    "change.try_first": {"nb": "Sett «{title}» først", "en": "Put “{title}” first"},
    "change.try_text": {"nb": "Gjør teksten større på alle kortene", "en": "Make the text larger on every card"},
    "change.cap": {
        "nb": "Månedens grense for bruk av språkmodellen er nådd. Du kan fortsatt endre dashbordet for hånd med «Endre».",
        "en": "This month's limit for the language model is reached. You can still change the dashboard by hand with “Change”.",
    },
    "change.no_model": {
        "nb": "Språkmodellen svarte ikke. Dashbordet er som før. Prøv igjen, eller endre det for hånd med «Endre».",
        "en": "The language model did not answer. The dashboard is as it was. Try again, or change it by hand with “Change”.",
    },
    "change.not_yet": {
        "nb": "Ikke alt lot seg lage, så dashbordet er ikke endret ennå. Under står det som gikk galt, og det som kan gjøres.",
        "en": "Not everything could be made, so the dashboard is not changed yet. "
              "Below is what went wrong, and what can be done.",
    },
    "change.arrange": {"nb": "Endrer dashbordet", "en": "Changing the dashboard"},
    "change.done": {"nb": "Dashbordet er endret.", "en": "The dashboard is changed."},
    "change.gone_tiles": {
        "nb": "Dashbordet er endret, men noen andre har tatt bort dette mens du holdt på: {titles}.",
        "en": "The dashboard is changed, but someone else has removed this in the meantime: {titles}.",
    },
    "change.gone": {"nb": "Dashbordet er slettet.", "en": "The dashboard has been deleted."},
    "change.no_room": {
        "nb": "Det er plass til {most} svar på et dashbord. Be om å ta bort noe samtidig.",
        "en": "A dashboard has room for {most} answers. Ask for something to be removed at the same time.",
    },
    "period.last12": {"nb": "de siste 12 månedene", "en": "the last 12 months"},
    "period.this_year": {"nb": "tallene for i år", "en": "the numbers for this year"},
    "period.last_year": {"nb": "tallene for i fjor", "en": "the numbers for last year"},
    "period.all": {"nb": "alle tallene", "en": "all the numbers"},
    "period.today": {"nb": "tallene for i dag", "en": "the numbers for today"},
    "period.yesterday": {"nb": "tallene for i går", "en": "the numbers for yesterday"},
    "period.this_week": {"nb": "tallene for denne uken", "en": "the numbers for this week"},
    "period.last_week": {"nb": "tallene for forrige uke", "en": "the numbers for last week"},
    "period.last7": {"nb": "tallene for de siste 7 dagene", "en": "the numbers for the last 7 days"},
    "period.this_month": {"nb": "tallene for denne måneden", "en": "the numbers for this month"},
    "period.last_month": {"nb": "tallene for forrige måned", "en": "the numbers for last month"},
    "period.other": {"nb": "tallene for {period}", "en": "the numbers for {period}"},
    "period.quarter": {"nb": "{quarter}. kvartal {year}", "en": "quarter {quarter} of {year}"},
    "figure.max": {"nb": "{label}, det høyeste", "en": "{label}, the highest"},
    "figure.min": {"nb": "{label}, det laveste", "en": "{label}, the lowest"},
    "figure.avg": {"nb": "{label}, i snitt", "en": "{label}, on average"},
    "covers.from": {"nb": "De første tallene er fra {first}.", "en": "The first numbers are from {first}."},
    "covers.to": {"nb": "De siste tallene er fra {last}.", "en": "The last numbers are from {last}."},
    "covers.both": {"nb": "De første tallene er fra {first} og de siste fra {last}.",
                    "en": "The first numbers are from {first} and the last from {last}."},
    "covers.part": {"nb": "Derfor er bare en del av {periods} med.", "en": "So only part of {periods} is included."},
    "covers.held": {
        "nb": "Til og med {last} er tallene ikke sammenlignet med en tidligere periode, fordi dataene ikke dekker hele den.",
        "en": "Up to and including {last} nothing is compared with an earlier period, because the data does not cover all of it."},
    "beside.where_there_is": {"nb": "der det finnes", "en": "where there is one"},
    "covers.span": {"nb": "{first} til {last}", "en": "{first} to {last}"},
    "covers.before": {"nb": "{months} er ikke med, fordi perioden bare har en del av {period}.",
                      "en": "{months} is not included, as the period only has part of {period}."},
    "covers.week": {"nb": "uken fra {day}", "en": "the week from {day}"},
    "covers.and": {"nb": "og", "en": "and"},
    "period.dates": {"nb": "{first} til {last}", "en": "{first} to {last}"},
    "step.day": {"nb": "per dag", "en": "per day"},
    "step.week": {"nb": "per uke", "en": "per week"},
    "step.month": {"nb": "per måned", "en": "per month"},
    "step.quarter": {"nb": "per kvartal", "en": "per quarter"},
    "step.year": {"nb": "per år", "en": "per year"},
    "colour.teal": {"nb": "turkis", "en": "teal"},
    "colour.orange": {"nb": "oransje", "en": "orange"},
    "colour.blue": {"nb": "blå", "en": "blue"},
    "colour.yellow": {"nb": "gul", "en": "yellow"},
    "colour.pink": {"nb": "rosa", "en": "pink"},
    "colour.green": {"nb": "grønn", "en": "green"},
    "colour.purple": {"nb": "lilla", "en": "purple"},
    "colour.red": {"nb": "rød", "en": "red"},
    "colour.grey": {"nb": "grå", "en": "grey"},
    "colour.black": {"nb": "svart (hvit på mørk side)", "en": "black (white on a dark page)"},
    "look.color": {"nb": "Farge: {color}", "en": "Colour: {color}"},
    "look.color_of": {"nb": "Farge på {name}: {color}", "en": "Colour of {name}: {color}"},
    "look.palette": {"nb": "Farger i rekkefølge: {colors}", "en": "Colours in order: {colors}"},
    "look.values_on": {"nb": "Tallene skrives i diagrammet", "en": "The numbers are written in the chart"},
    "look.values_off": {"nb": "Uten tall i diagrammet", "en": "No numbers in the chart"},
    "look.grid_on": {"nb": "Med rutenett", "en": "With grid lines"},
    "look.grid_off": {"nb": "Uten rutenett", "en": "Without grid lines"},
    "look.legend_on": {"nb": "Med forklaring av fargene", "en": "With a key to the colours"},
    "look.legend_off": {"nb": "Uten forklaring av fargene", "en": "Without a key to the colours"},
    "look.line": {"nb": "Strek ved {value}", "en": "Line at {value}"},
    "look.line_named": {"nb": "Strek ved {value}: «{label}»", "en": "Line at {value}: “{label}”"},
    "look.x_title": {"nb": "Tekst under diagrammet: «{value}»", "en": "Text below the chart: “{value}”"},
    "look.y_title": {"nb": "Tekst over tallene: «{value}»", "en": "Text above the numbers: “{value}”"},
    "look.min": {"nb": "Aksen begynner på {value}", "en": "The axis starts at {value}"},
    "look.max": {"nb": "Aksen slutter på {value}", "en": "The axis ends at {value}"},
    "look.auto_colors": {"nb": "Vanlige farger igjen", "en": "The usual colours again"},
    "look.auto_palette": {"nb": "Vanlige farger igjen", "en": "The usual colours again"},
    "look.auto_values": {"nb": "Uten tall i diagrammet", "en": "No numbers in the chart"},
    "look.auto_grid": {"nb": "Med rutenett", "en": "With grid lines"},
    "look.auto_legend": {"nb": "Med forklaring av fargene", "en": "With a key to the colours"},
    "look.auto_lines": {"nb": "Uten strek", "en": "Without a line"},
    "look.auto_x_title": {"nb": "Uten tekst under diagrammet", "en": "No text below the chart"},
    "look.auto_y_title": {"nb": "Uten tekst over tallene", "en": "No text above the numbers"},
    "look.auto_min": {"nb": "Aksen begynner der det passer", "en": "The axis starts where it suits the numbers"},
    "look.auto_max": {"nb": "Aksen slutter der det passer", "en": "The axis ends where it suits the numbers"},
    "form.not": {
        "nb": "«{form}» passer ikke for «{title}», fordi {why}. Det vises som «{instead}».",
        "en": "“{form}” does not fit “{title}”, because {why}. It is shown as “{instead}”.",
    },
    "form.why_share": {"nb": "tallet er en andel eller et snitt, og deler av det kan ikke legges sammen",
                       "en": "the number is a share or an average, and its parts cannot be added up"},
    "form.why_whole": {"nb": "tallet ikke er delt opp i noe", "en": "the number is not split into anything"},
    "form.why_time": {"nb": "tallet ikke har noen tid i seg", "en": "the number has no time in it"},
    "form.why_one": {"nb": "det bare er ett tall å vise", "en": "there is only one number to show"},
    "form.why_minus": {"nb": "noen av delene er under null", "en": "some of its parts are below zero"},
    "look.shades": {"nb": "Alle i nyanser av {color}", "en": "All in shades of {color}"},
    "look.one_chart_on": {"nb": "Alle tallene i samme diagram", "en": "All the numbers in one chart"},
    "look.one_chart_off": {"nb": "Et eget diagram for hver type tall", "en": "A chart of its own for each kind of number"},
    "look.auto_one_chart": {"nb": "Et eget diagram for hver type tall", "en": "A chart of its own for each kind of number"},
    "look.word_one_chart": {"nb": "alle tallene i samme diagram", "en": "all the numbers in one chart"},
    "look.text_small": {"nb": "Liten tekst", "en": "Small text"},
    "look.text_large": {"nb": "Stor tekst", "en": "Large text"},
    "look.text_huge": {"nb": "Veldig stor tekst", "en": "Very large text"},
    "look.amounts_ore": {"nb": "Beløp med øre", "en": "Amounts with two decimals"},
    "look.amounts_thousand": {"nb": "Beløp i 1000 kroner", "en": "Amounts in 1000 kroner"},
    "look.auto_amounts": {"nb": "Beløp i hele kroner", "en": "Amounts in whole kroner"},
    "look.word_amounts": {"nb": "hvordan beløpene skrives", "en": "how the amounts are written"},
    "look.auto_text": {"nb": "Vanlig størrelse på teksten", "en": "Text of the usual size"},
    "look.word_text": {"nb": "størrelsen på teksten", "en": "the size of the text"},
    "look.unseen_light": {
        "nb": "{color} synes ikke på lys side, så der brukes {instead}",
        "en": "{color} cannot be seen on a light page, so {instead} is used there",
    },
    "look.unseen_dark": {
        "nb": "{color} synes ikke på mørk side, så der brukes {instead}",
        "en": "{color} cannot be seen on a dark page, so {instead} is used there",
    },
    "look.no_place": {
        "nb": "«{title}» vises som {form}, og der kan dette ikke endres: {what}.",
        "en": "“{title}” is shown as {form}, where this cannot be changed: {what}.",
    },
    "look.one_colour": {
        "nb": "«{title}» viser ett tall og kan bare ha én farge. Den blir {color}.",
        "en": "“{title}” shows one number and can have one colour only. It will be {color}."},
    "look.no_name": {
        "nb": "Fant ikke «{name}» i «{title}», så den fargen er ikke tatt med.",
        "en": "“{name}” was not found in “{title}”, so that colour is left out.",
    },
    "look.no_color": {
        "nb": "Fargen «{color}» er ukjent. Skriv et vanlig fargenavn, eller en kode som #1f77b4.",
        "en": "The colour “{color}” is not known. Write a common colour name, or a code such as #1f77b4.",
    },
    "look.word_colors": {"nb": "én farge på alt", "en": "one colour for everything"},
    "look.word_palette": {"nb": "farger i rekkefølge", "en": "colours in order"},
    "look.word_values": {"nb": "tallene", "en": "the numbers"},
    "look.word_grid": {"nb": "rutenettet", "en": "the grid lines"},
    "look.word_legend": {"nb": "forklaringen av fargene", "en": "the key to the colours"},
    "look.word_lines": {"nb": "strek ved et tall", "en": "a line at a number"},
    "look.word_x_title": {"nb": "tekst under diagrammet", "en": "text below the chart"},
    "look.word_y_title": {"nb": "tekst over tallene", "en": "text above the numbers"},
    "look.word_min": {"nb": "hvor aksen begynner", "en": "where the axis starts"},
    "look.word_max": {"nb": "hvor aksen slutter", "en": "where the axis ends"},
    "change.rows": {"nb": "Viser {rows|rad|rader}", "en": "Shows {rows|row|rows}"},
    "form.figure": {"nb": "Tall", "en": "Figure"},
    "form.line": {"nb": "Linje", "en": "Line"},
    "form.column": {"nb": "Søyler", "en": "Columns"},
    "form.combo": {"nb": "Søyler med linje", "en": "Columns with a line"},
    "form.stacked": {"nb": "Stablede søyler", "en": "Stacked columns"},
    "form.grouped": {"nb": "Søyler side om side", "en": "Columns side by side"},
    "form.stacked100": {"nb": "Andeler over tid", "en": "Shares over time"},
    "form.lines": {"nb": "En linje per navn", "en": "A line per name"},
    "form.pie": {"nb": "Kakediagram", "en": "Pie chart"},
    "form.bars": {"nb": "Stolper per navn", "en": "Bars per name"},
    "form.table": {"nb": "Tabell", "en": "Table"},
    "problem.plan_invalid": {
        "nb": "Ingen av utregningene som ble prøvd, besto kontrollene.",
        "en": "None of the calculations that were tried passed the checks.",
    },
    "problem.build_failed": {
        "nb": "Tallene kunne ikke bekreftes mot kildene, så ingenting ble lagret.",
        "en": "The numbers could not be confirmed against the sources, so nothing was kept.",
    },
    "problem.impossible": {
        "nb": "Dataene kan ikke svare på dette spørsmålet, så ingenting ble lagret.",
        "en": "The data cannot answer this question, so nothing was kept.",
    },
    "problem.run_failed": {"nb": "Kjøringen feilet: {message}", "en": "The run failed: {message}"},
    "problem.gate_timeout": {
        "nb": "En annen kjøring holdt warehouse opptatt i over fem minutter.",
        "en": "Another run kept the warehouse busy for more than five minutes.",
    },
    # --- new_export -----------------------------------------------------------
    "export.describe": {"nb": "Hva skal eksporteres?", "en": "What should be exported?"},
    "export.describe_body": {
        "nb": "Skriv hvilke data du vil ha ut, og hvor de skal: en Excel-fil, en PDF, en CSV-fil eller et annet system. "
              "Du får se hva som blir laget før noe lagres eller sendes.",
        "en": "Say which data you want out and where it goes: an Excel file, a PDF, a CSV file or another system. "
              "You see what would be made before anything is saved or sent.",
    },
    "export.describe_placeholder": {
        "nb": "For eksempel: alle kunder med omsetning i år, som Excel",
        "en": "For example: every customer with this year's revenue, in Excel",
    },
    "export.nothing": {
        "nb": "Det er ingen data å eksportere ennå. Koble til en datakilde først.",
        "en": "There is no data to export yet. Connect a data source first.",
    },
    "export.all": {"nb": "Se eksportene", "en": "See the exports"},
    "export.write": {"nb": "Lag eksporten", "en": "Make the export"},
    "export.rewrite": {"nb": "Endre eksporten", "en": "Change the export"},
    "export.say_what": {"nb": "Skriv hva som skal eksporteres.", "en": "Say what should be exported."},
    "export.say_change": {"nb": "Skriv hva som skal endres.", "en": "Say what should change."},
    "export.change_title": {"nb": "Hva skal endres i {title}?", "en": "What should change in {title}?"},
    "export.change_placeholder": {
        "nb": "Ta med e-postadressen",
        "en": "Include the e-mail address",
    },
    "export.writing": {"nb": "Lager eksporten", "en": "Making the export"},
    "task.write_export": {"nb": "Setter opp eksporten", "en": "Setting up the export"},
    "task.try_export": {"nb": "Prøver det uten å lagre eller sende noe", "en": "Trying it without saving or sending anything"},
    "task.save_export": {"nb": "Lagrer eksporten", "en": "Saving the export"},
    "task.run_export": {"nb": "Kjører eksporten", "en": "Running the export"},
    "export.no_model": {
        "nb": "Claude svarte ikke, så eksporten ble ikke skrevet. Prøv igjen om litt.",
        "en": "Claude did not answer, so the export was not written. Try again in a moment.",
    },
    "export.would_not_run": {
        "nb": "Eksporten stoppet i forhåndsvisningen tre ganger, og er ikke lagret. Siste feil: {error}",
        "en": "The export stopped in the preview three times, and is not saved. Last error: {error}",
    },
    "export.untitled": {"nb": "Eksport", "en": "Export"},
    "export.preview_lead": {"nb": "Dette blir laget:", "en": "This is what would be made:"},
    "export.no_files": {
        "nb": "Eksporten laget ingen fil i forhåndsvisningen.",
        "en": "The export made no file in the preview.",
    },
    "export.rows": {"nb": "{n} rader.", "en": "{n} rows."},
    "export.first": {"nb": "De første {n} vises.", "en": "The first {n} are shown."},
    "export.sheet": {"nb": "Arket {name} har {n} rader.", "en": "The sheet {name} has {n} rows."},
    "export.other_file": {"nb": "{name} ({size}) kan ikke vises her.", "en": "{name} ({size}) cannot be shown here."},
    "export.pdf": {"nb": "PDF, {n} sider.", "en": "PDF, {n} pages."},
    "export.pdf_one": {"nb": "PDF, 1 side.", "en": "PDF, 1 page."},
    "export.pdf_plain": {"nb": "PDF, {size}.", "en": "PDF, {size}."},
    "export.first_pages": {"nb": "De {n} første sidene vises.", "en": "The first {n} pages are shown."},
    "export.picture": {"nb": "Bilde, {size}.", "en": "Picture, {size}."},
    "export.web_page": {"nb": "Nettside, {size}.", "en": "Web page, {size}."},
    "export.needs_key": {
        "nb": "Trenger {label}. Du blir spurt om den når du lagrer.",
        "en": "Needs {label}. You are asked for it when you save.",
    },
    "export.nothing_done": {
        "nb": "Ingenting er lagret eller sendt ennå. Dette er en forhåndsvisning.",
        "en": "Nothing is saved or sent yet. This is a preview.",
    },
    "export.trial_said": {"nb": "Fra prøvekjøringen: {line}", "en": "From the trial run: {line}"},
    "export.save_run": {"nb": "Lagre og kjør nå", "en": "Save and run now"},
    "export.change": {"nb": "Endre", "en": "Change"},
    "export.keys": {"nb": "Nøkler eksporten trenger", "en": "Keys the export needs"},
    "export.keys_body": {
        "nb": "De lagres i arbeidsområdets hemmeligheter. Claude får aldri se dem.",
        "en": "They are stored with the workspace's secrets. Claude never sees them.",
    },
    "export.not_saved": {"nb": "Eksporten kunne ikke lagres: {message}", "en": "The export could not be saved: {message}"},
    "export.schedule": {"nb": "Hvor ofte skal eksporten kjøres?", "en": "How often should the export run?"},
    "export.daily": {"nb": "Hver morgen kl. 07", "en": "Every morning at 07:00"},
    "export.weekly": {"nb": "Hver mandag kl. 07", "en": "Every Monday at 07:00"},
    "export.monthly": {"nb": "Den første i hver måned kl. 07", "en": "On the first of every month at 07:00"},
    "export.first_failed": {
        "nb": "Eksporten er lagret, men den første kjøringen stoppet: {error}",
        "en": "The export is saved, but its first run stopped: {error}",
    },
    "export.done": {"nb": "Eksporten er lagret og har kjørt.", "en": "The export is saved and has run."},
    "export.done_failed": {
        "nb": "Eksporten er lagret, men den første kjøringen stoppet. Åpne den for å kjøre på nytt eller endre den.",
        "en": "The export is saved, but its first run stopped. Open it to run it again or change it.",
    },
    "export.open": {"nb": "Åpne eksporten", "en": "Open the export"},
}


_COUNTED_RE = re.compile(r"\{(\w+)\|([^|}]*)\|([^}]*)\}")


def t(key: str, locale: str, **fmt) -> str:
    """The text for ``key`` in ``locale`` (falling back to English).

    ``{rows}`` is the value; ``{rows|row|rows}`` is the value and the word for one or for several.
    """
    entry = COPY.get(key)
    if entry is None:
        raise KeyError(f"no copy for {key!r}")
    text = entry.get(locale) or entry["en"]
    if not fmt:
        return text
    text = _COUNTED_RE.sub(lambda m: f"{{{m[1]}}} {m[2] if str(fmt.get(m[1])) == '1' else m[3]}", text)
    return text.format(**fmt)


def num(value, locale: str) -> str:
    """A whole number with the locale's thousands separator."""
    text = f"{int(value):,}"
    return text.replace(",", "\u00a0") if locale == "nb" else text


def pick(value, locale: str):
    """A ``{nb, en}`` mapping (from a playbook or plan) in ``locale``.

    Plans from the model carry only the session's language: fall back to
    whichever key is present.
    """
    if isinstance(value, dict):
        if locale in value:
            return value[locale]
        for other in ("en", "nb"):
            if other in value:
                return value[other]
        return next(iter(value.values()), "")
    return value
