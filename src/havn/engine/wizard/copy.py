"""Every string the simple view's server sends, in bokmål and English.

One dictionary keyed by string id. A step never carries an inline string:
flows call :func:`t` with an id and the session's language. A test fails
when a key lacks either language.
"""

from __future__ import annotations

COPY: dict[str, dict[str, str]] = {
    # --- shared actions -----------------------------------------------------
    "action.continue": {"nb": "Fortsett", "en": "Continue"},
    "action.retry": {"nb": "Prøv igjen", "en": "Try again"},
    "action.back": {"nb": "Gå tilbake", "en": "Go back"},
    "action.engineer": {"nb": "Åpne ingeniørvisningen", "en": "Open the engineer view"},
    "action.home": {"nb": "Til forsiden", "en": "Go to the first page"},
    "action.cancel": {"nb": "Avbryt", "en": "Cancel"},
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
    "model_failed_because": {
        "nb": "Språkmodellen svarte ikke slik den skulle. Teknisk melding, på engelsk: {error}",
        "en": "The language model did not answer as expected. Technical message: {error}",
    },
    "needs_admin": {
        "nb": "Bare en administrator kan koble til datakilder. Be en administrator om å gjøre det, eller om å gi deg tilgang.",
        "en": "Only an administrator can connect data sources. Ask an administrator to do it, or to give you access.",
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
        "nb": "Eller skriv hva du bruker, for eksempel Tripletex",
        "en": "Or type what you use, for example Tripletex",
    },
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
    "slot_taken.sample": {
        "nb": "Tallene kommer nå fra {existing}. Arbeidsområdet kan bare ha ett regnskap om gangen, "
              "så {existing} må fjernes før du kobler til {source}.",
        "en": "The numbers come from {existing} now. A workspace can only have one set of accounts at a time, "
              "so {existing} has to be removed before you connect {source}.",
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
    "slot_taken.clear": {"nb": "Fjern {existing} og fortsett", "en": "Remove {existing} and continue"},
    "slot_taken.sources": {"nb": "Gå til Datakilder", "en": "Go to Data sources"},
    "clearing.title": {"nb": "Fjerner {existing}", "en": "Removing {existing}"},
    # --- remove_source ---------------------------------------------------------
    "remove.title": {"nb": "Koble fra {source}?", "en": "Disconnect {source}?"},
    "remove.text": {
        "nb": "havn sletter dataene som er hentet, innloggingen og oppdateringene. Ingenting endres hos {source}.",
        "en": "havn deletes the data it loaded, the login and the updates. Nothing changes at {source}.",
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
        "nb": "Et oppdiktet firma med kunder, fakturaer og hovedbok. Krever ingen innlogging.",
        "en": "An invented company with customers, invoices and a ledger. No login needed.",
    },
    "task.save_visibility": {"nb": "Lagrer hva språkmodellen får se", "en": "Saving what the language model may see"},
    "choose_tables.title": {"nb": "Hvilke tabeller skal hentes?", "en": "Which tables should be loaded?"},
    "upload.title": {"nb": "Last opp et regneark", "en": "Upload a spreadsheet"},
    "upload.title_again": {"nb": "Ny fil for {source}", "en": "A new file for {source}"},
    "upload.body_again": {
        "nb": "Radene fra den nye filen erstatter dem som ligger der nå. Svarene som bruker dem, regnes ut på nytt.",
        "en": "The rows of the new file replace the ones there now. The answers that use them are recalculated.",
    },
    "upload.file": {"nb": "Fil", "en": "File"},
    "upload.file_help": {
        "nb": "Excel (.xlsx) eller CSV, opptil {megabytes} MB. Filen lagres på denne serveren.",
        "en": "Excel (.xlsx) or CSV, up to {megabytes} MB. The file is stored on this server.",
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
    "preview.body": {
        "nb": "Vi fant {rows} rader. Se over de første, og hva hver kolonne inneholder.",
        "en": "The file has {rows} rows. Look over the first ones, and what each column holds.",
    },
    "preview.no_header": {"nb": "Kolonne {number}", "en": "Column {number}"},
    "preview.kind_text": {"nb": "Tekst", "en": "Text"},
    "preview.kind_number": {"nb": "Tall", "en": "Number"},
    "preview.kind_date": {"nb": "Dato", "en": "Date"},
    "preview.kind_skip": {"nb": "Ta ikke med", "en": "Leave out"},
    "preview.header_row": {"nb": "Rad {row}: {text}", "en": "Row {row}: {text}"},
    "preview.header_none": {"nb": "Filen har ingen overskrifter", "en": "The file has no headers"},
    "preview.total_left_out": {
        "nb": "Den siste raden er en sum og blir ikke med, så tallene ikke telles to ganger.",
        "en": "The last row is a total and is left out, so nothing is counted twice.",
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
    "task.setup": {"nb": "Setter opp tilkoblingen", "en": "Setting up the connection"},
    "task.load": {"nb": "Henter radene", "en": "Loading the rows"},
    "task.count": {"nb": "Teller radene", "en": "Counting the rows"},
    "column_review.title": {"nb": "Hva får språkmodellen se?", "en": "What may the language model see?"},
    "column_review.body": {
        "nb": (
            "En språkmodell skriver beregningene for deg. Den får alltid se navnene på tabeller og kolonner. "
            "Innhold får den bare se fra kolonnene du lar stå som synlige, og da noen få eksempelrader. "
            "Kolonner som ser ut som personopplysninger er skjult på forhånd. "
            "Skjulte kolonner lastes fortsatt inn og kan brukes i tabellene dine."
        ),
        "en": (
            "A language model writes the calculations for you. It always sees the names of tables and columns. "
            "It only sees content from the columns you leave visible, and then a few sample rows. "
            "Columns that look like personal data are hidden already. "
            "Hidden columns are still loaded and can be used in your tables."
        ),
    },
    "column_review.save": {"nb": "Lagre og fortsett", "en": "Save and continue"},
    "visibility.visible": {"nb": "Synlig", "en": "Visible"},
    "visibility.hidden": {"nb": "Skjult", "en": "Hidden"},
    "reason.value_email": {"nb": "ser ut som e-postadresser", "en": "looks like email addresses"},
    "reason.value_phone": {"nb": "ser ut som telefonnumre", "en": "looks like phone numbers"},
    "reason.value_national_id": {
        "nb": "ser ut som fødselsnumre eller kontonumre",
        "en": "looks like national identity or bank account numbers",
    },
    "reason.name_person": {"nb": "navnet tyder på personopplysninger", "en": "the name suggests personal data"},
    "reason.name_contact": {"nb": "navnet tyder på personopplysninger", "en": "the name suggests personal data"},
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
    "task.pack_build": {"nb": "Bygger tabellene", "en": "Building the tables"},
    "task.pack_visibility": {"nb": "Overfører synlighet", "en": "Carrying over visibility"},
    "preparing.second_accounting": {
        "nb": "Arbeidsområdet har allerede et regnskapssystem ({existing}). Det kan bare være ett om gangen.",
        "en": "This workspace already has an accounting system ({existing}). There can only be one at a time.",
    },
    "source_done.title": {"nb": "Kilden er klar", "en": "The source is ready"},
    "source_done.text": {
        "nb": "{rows} rader fra {tables} tabeller er hentet fra {source}.",
        "en": "{rows} rows from {tables} tables were loaded from {source}.",
    },
    "source_done.sheet": {"nb": "{source} er hentet inn med {rows} rader.", "en": "{source} was loaded with {rows} rows."},
    "source_done.company": {"nb": "Koblet til {company}.", "en": "Connected to {company}."},
    "source_done.ask": {"nb": "Still det første spørsmålet", "en": "Ask the first question"},
    "source_done.another": {"nb": "Koble til en kilde til", "en": "Connect another source"},
    "unsupported.title": {"nb": "Den kilden kan vi ikke ennå", "en": "That source is not supported yet"},
    "unsupported.text": {
        "nb": "Vi har notert at du bruker den. Du kan prøve eksempelfirmaet i mellomtiden.",
        "en": "We have noted that you use it. You can try the sample company in the meantime.",
    },
    # --- new_question --------------------------------------------------------
    "goal.title": {"nb": "Hva vil du vite?", "en": "What do you want to know?"},
    "goal.placeholder": {
        "nb": "Skriv det med egne ord, for eksempel: snittbeløp per faktura per kunde",
        "en": "Say it in your own words, for example: average invoice amount per customer",
    },
    "goal.no_source": {
        "nb": "Ingen data er koblet til ennå. Koble til en datakilde før du stiller et spørsmål.",
        "en": "No data is connected yet. Connect a data source before you ask a question.",
    },
    "goal.connect": {"nb": "Koble til en datakilde", "en": "Connect a data source"},
    "planning.title": {"nb": "Lager en plan", "en": "Making a plan"},
    "task.route": {"nb": "Forstår spørsmålet", "en": "Understanding the question"},
    "task.plan": {"nb": "Skriver planen", "en": "Writing the plan"},
    "task.plan_check": {"nb": "Sjekker planen", "en": "Checking the plan"},
    "clarify.title": {"nb": "Hva mener du?", "en": "What do you mean?"},
    "clarify.placeholder": {"nb": "Eller forklar med egne ord", "en": "Or explain in your own words"},
    "plan_review.title": {"nb": "Slik blir det regnet ut", "en": "How it will be calculated"},
    "plan_review.build": {"nb": "Bygg dette", "en": "Build this"},
    "plan_review.change": {"nb": "Endre noe", "en": "Change something"},
    "plan_review.placeholder": {"nb": "Hva skal være annerledes?", "en": "What should be different?"},
    "building.title": {"nb": "Bygger svaret", "en": "Building the answer"},
    "task.write": {"nb": "Skriver beregningene", "en": "Writing the calculations"},
    "task.check": {"nb": "Kontrollerer dem", "en": "Checking them"},
    "task.build": {"nb": "Bygger tabellene", "en": "Building the tables"},
    "task.reconcile": {"nb": "Avstemmer mot kildene", "en": "Reconciling against the sources"},
    "task.repair": {"nb": "Retter feil", "en": "Fixing what failed"},
    "plan_review.needs_text": {"nb": "Skriv hva som skal være annerledes.", "en": "Write what should be different."},
    "result.needs_text": {"nb": "Skriv hva som er feil.", "en": "Write what is wrong."},
    "clarify.needs_text": {"nb": "Velg et svar eller skriv med egne ord.", "en": "Pick an answer or say it in your own words."},
    "result.title": {"nb": "Svaret", "en": "The answer"},
    "result.confirm": {"nb": "Dette stemmer", "en": "This is right"},
    "result.wrong": {"nb": "Noe er feil", "en": "Something is wrong"},
    "result.placeholder": {"nb": "Hva er feil?", "en": "What is wrong?"},
    "check.answer_runs": {"nb": "Svaret har rader", "en": "The answer has rows"},
    "check.rows": {"nb": "{rows} rader", "en": "{rows} rows"},
    "check.drill_sums_match": {"nb": "Hver sum stemmer med radene bak", "en": "Every sum equals the rows behind it"},
    "check.not_row_by_row": {"nb": "ikke kontrollert rad for rad", "en": "not checked row by row"},
    "check.drill_checked": {
        "nb": "{rows} rader kontrollert mot radene bak dem",
        "en": "{rows} rows checked against the rows behind them",
    },
    "check.drill_differs": {
        "nb": "Raden {where} viser {left}, men radene bak gir {right}",
        "en": "The row {where} shows {left}, but the rows behind it give {right}",
    },
    "check.control_pass": {"nb": "Begge gir {value}", "en": "Both give {value}"},
    "check.warn_both": {
        "nb": "Totalen avviker fra kontrollen med {difference}. Svaret gir {left}, kontrollen gir {right}.",
        "en": "The total differs from the control by {difference}. The answer gives {left}, the control gives {right}.",
    },
    "check.empty": {"nb": "Svaret har ingen rader", "en": "The answer has no rows"},
    "check.empty_column": {"nb": "{name} er tom på alle rader", "en": "{name} is empty on every row"},
    "check.not_checked": {"nb": "ikke kontrollert mot kilden", "en": "not checked against the source"},
    "schedule.title": {"nb": "Hvor ofte skal tallene oppdateres?", "en": "How often should the numbers be updated?"},
    "schedule.daily": {"nb": "Hver morgen kl. 06", "en": "Every morning at 06:00"},
    "schedule.weekly": {"nb": "Hver mandag kl. 06", "en": "Every Monday at 06:00"},
    "schedule.hourly": {"nb": "Hver time", "en": "Every hour"},
    "schedule.manual": {"nb": "Bare når jeg ber om det", "en": "Only when I ask"},
    "schedule.save": {"nb": "Lagre", "en": "Save"},
    "question_done.title": {"nb": "Ferdig", "en": "Done"},
    "question_done.text": {"nb": "Ferdig. Tallene ligger på forsiden.", "en": "Done. The numbers are on the first page."},
    "question_done.open": {"nb": "Åpne svaret", "en": "Open the answer"},
    "question_done.another": {"nb": "Still et nytt spørsmål", "en": "Ask a new question"},
    "problem.plan_invalid": {
        "nb": "Planen besto ikke kontrollene to ganger på rad.",
        "en": "The plan failed the checks twice in a row.",
    },
    "problem.build_failed": {
        "nb": "Tallene kunne ikke bekreftes mot kildene, så ingenting ble lagret.",
        "en": "The numbers could not be confirmed against the sources, so nothing was kept.",
    },
    "problem.too_many_changes": {
        "nb": "Planen er endret for mange ganger. Start et nytt spørsmål.",
        "en": "The plan has been changed too many times. Start a new question.",
    },
    "problem.run_failed": {"nb": "Kjøringen feilet: {message}", "en": "The run failed: {message}"},
    "problem.gate_timeout": {
        "nb": "En annen kjøring holdt warehouse opptatt i over fem minutter.",
        "en": "Another run kept the warehouse busy for more than five minutes.",
    },
}


def t(key: str, locale: str, **fmt) -> str:
    """The text for ``key`` in ``locale`` (falling back to English)."""
    entry = COPY.get(key)
    if entry is None:
        raise KeyError(f"no copy for {key!r}")
    text = entry.get(locale) or entry["en"]
    return text.format(**fmt) if fmt else text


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
