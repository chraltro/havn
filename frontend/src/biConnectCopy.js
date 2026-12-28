import { useCallback } from "react";
import { useLanguage } from "./simple/language";

/*
 * The dialog that connects a BI tool, in Norwegian for someone who reads the
 * simple view in Norwegian. Each text is kept by the English it has in the
 * dialog, so English is what the dialog says without this file.
 * `{name}` in a text is filled in when it is shown.
 */
export const NB = {
  "Connect a BI tool": "Koble til et BI-verktøy",
  "Close": "Lukk",
  "Everyone signs in with their own havn username and password. Masks and row policies apply, and nothing can be changed from the tool.":
    "Alle logger inn med sitt eget brukernavn og passord i havn. Masker og radregler gjelder, og ingenting kan endres fra verktøyet.",
  "Loading the connection details": "Henter tilkoblingen",
  "Try again": "Prøv igjen",
  "The PostgreSQL endpoint is not running, so Power BI and Tableau cannot connect. Start havn with --pg-port to turn it on. Excel already works.":
    "PostgreSQL-endepunktet kjører ikke, så Power BI og Tableau kan ikke koble til. Start havn med --pg-port for å slå det på. Excel virker allerede.",
  "Only this machine can connect to the PostgreSQL endpoint. Give havn a certificate with --pg-cert and --pg-key to let other machines in.":
    "Bare denne maskinen kan koble til PostgreSQL-endepunktet. Gi havn et sertifikat med --pg-cert og --pg-key for å slippe inn andre maskiner.",
  "The PostgreSQL endpoint is not encrypted. Use it only on a network you trust.":
    "PostgreSQL-endepunktet er ikke kryptert. Bruk det bare på et nett du stoler på.",
  "Mode": "Modus",
  "Live (DirectQuery)": "Direkte (DirectQuery)",
  "Copy of the data (Import)": "Kopi av dataene (Import)",
  "Open in Power BI": "Åpne i Power BI",
  "The file opens Power BI Desktop on this warehouse. Pick the tables in its navigator.":
    "Filen åpner Power BI Desktop mot dette datavarehuset. Velg tabellene i navigatoren der.",
  "The file opens Power BI Desktop on this warehouse. Pick {table} in its navigator.":
    "Filen åpner Power BI Desktop mot dette datavarehuset. Velg {table} i navigatoren der.",
  "Table": "Tabell",
  "Open in Tableau": "Åpne i Tableau",
  "The file opens Tableau on that table and asks for the password.": "Filen åpner Tableau på den tabellen og spør om passordet.",
  "There are no tables to open yet.": "Det er ingen tabeller å åpne ennå.",
  "OData address": "OData-adresse",
  "Copy address": "Kopier adressen",
  "Text selected": "Teksten er merket",
  "In Excel: Data, Get Data, From Other Sources, From OData Feed. Paste the address, choose Basic and sign in.":
    "I Excel: Data, Hent data, Fra andre kilder, Fra OData-feed. Lim inn adressen, velg Grunnleggende og logg inn.",
  "Any PostgreSQL client": "Alle PostgreSQL-klienter",
  "Server": "Server",
  "Port": "Port",
  "Database": "Database",
  "Username": "Brukernavn",
  "Copy": "Kopier",
  "Copied": "Kopiert",
  "Copy the {what}": "Kopier {what}",
  "server": "server",
  "port": "port",
  "database": "database",
  "username": "brukernavn",
  "The password is the havn password of whoever connects.": "Passordet er havn-passordet til den som kobler til.",
};

const has = (object, key) => Object.prototype.hasOwnProperty.call(object, key);

/** `text` in `locale`: the Norwegian for it where there is one, else the English as it stands, with `values` filled in. */
export function translated(locale, text, values) {
  const found = locale === "nb" && has(NB, text) ? NB[text] : text;
  return values ? found.replace(/\{(\w+)\}/g, (all, name) => (has(values, name) ? String(values[name]) : all)) : found;
}

/** `tr(text, values?)` for the dialog: Norwegian for someone who chose it in the simple view, English for everyone else. */
export function useTr() {
  const locale = useLanguage(undefined);
  return useCallback((text, values) => translated(locale, text, values), [locale]);
}
