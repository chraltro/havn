/*
 * What went wrong, in the reader's language. The server's own sentences are in
 * English unless it wrote them for this page, and the client puts a status in
 * front of them, which says nothing to the reader.
 */
import type { Locale } from "./types";

const NETWORK = /^(Network error|Request timed out|Failed to fetch|Load failed)/;
/** Whether a request never got its answer, and not that somebody refused it. */
export const lostNetwork = (e: unknown): boolean => NETWORK.test(e instanceof Error ? e.message : String(e));
const DOWN = /^Server error|^Error \(5\d\d\)/;

const SETTINGS = /\bproject\.yml\b/;

const GENERAL = {
  network: {
    nb: "Ingen nett. Prøv igjen når du er på nett.",
    en: "No network. Try again when you are online.",
  },
  down: { nb: "Noe gikk galt på serveren. Prøv igjen.", en: "Something went wrong on the server. Try again." },
  settings: {
    nb: "Innstillingene for havn har en feil. Den som har satt opp havn, må rette den.",
    en: "The settings of havn have an error. Whoever set up havn has to correct it.",
  },
  refused: { nb: "Brukeren din har ikke lov til dette.", en: "Your user is not allowed to do this." },
  gone: { nb: "Det finnes ikke lenger. Last siden på nytt.", en: "It no longer exists. Reload the page." },
  invalid: { nb: "Noe i skjemaet er ikke gyldig.", en: "Something in the form is not valid." },
  signed_out: { nb: "Du er logget ut. Logg inn igjen.", en: "You have been signed out. Sign in again." },
  many: { nb: "For mange forsøk. Vent et minutt og prøv igjen.", en: "Too many attempts. Wait a minute and try again." },
};

/** The server's sentences, with a group for each part that varies. $1 is the first. */
export const SENTENCES: [RegExp, string][] = [
  [
    /^This warehouse has accounts, and havn by itself/,
    "Dette lageret har brukere, og havn alene spør ikke hvem som spør. Åpne det der folk logger inn, eller åpne et prosjekt som bare er ditt.",
  ],
  [/^There is no language model to write it$/, "Ingen språkmodell er koblet til."],
  [/^Something reads this model now, or it is gone$/, "Noe leser denne modellen nå, eller så er den borte. Last siden på nytt."],
  [/^(\S+) has no rows to judge$/, "$1 har ingen rader å gå gjennom."],
  [/^The row is no longer in the list$/, "Raden er ikke lenger i listen. Last siden på nytt."],
  [/^The row has changed since the page was opened$/, "Raden er endret etter at siden ble åpnet. Last siden på nytt."],
  [/^The rule is no longer there$/, "Regelen finnes ikke lenger. Last siden på nytt."],
  [/^You do not have access to the column that names the rows$/, "Du har ikke tilgang til kolonnen som sier hvilken rad som er hvilken."],
  [/^A rule needs at least one column$/, "Velg minst én ting radene skal være like i."],
  [/^(\S+) has no column (.+)$/, "$1 har ingen kolonne som heter $2."],
  [/^The rules in rules\.yml do not fit (\S+): (.+)$/s, "Reglene i rules.yml passer ikke til $1: $2"],
  [/^rules\.yml is not valid YAML: (.+)$/s, "rules.yml er ikke gyldig YAML: $1"],
  [/^rules\.yml should be a list of rules$/, "rules.yml skal være en liste med regler."],
  [/^Rule (\d+) in rules\.yml has no `(\w+)`$/, "Regel $1 i rules.yml mangler `$2`."],
  [/^Rule (\d+) in rules\.yml: `when` is not one SQL condition$/, "Regel $1 i rules.yml: `when` er ikke én SQL-betingelse."],
  [/^The other version was kept$/, "Den andre versjonen ble beholdt."],
  [/^Not in this report$/, "Rapporten har ikke dette lenger. Last siden på nytt."],
  [/^a dashboard holds at most (\d+) answers$/, "Det er plass til $1 svar på et dashbord. Ta bort et først."],
  [/^The text is about figures you see only a part of$/, "Teksten handler om tall du bare ser en del av."],
  [/^Unknown number$/, "Dette tallet finnes ikke i svaret lenger. Last siden på nytt."],
  [/^Write what it is, and an amount$/, "Skriv hva det er, og et beløp."],
  [/^Choose two different lists$/, "Velg to forskjellige lister."],
  [/^Unknown month$/, "Denne måneden finnes ikke. Velg en annen."],
  [/^Unknown voucher$/, "Dette bilaget finnes ikke. Last siden på nytt."],
  [/^a dashboard needs a name$/, "Dashbordet trenger et navn."],
  [/^User not found$/, "Brukeren finnes ikke lenger. Last siden på nytt."],
  [/^Table not found$/, "Tabellen finnes ikke lenger. Last siden på nytt."],
  [/^An administrator sees everything$/, "En administrator ser alt."],
  [/^Choose at least one value$/, "Velg minst én verdi."],
  [/^Another administrator has to remove your login$/, "En annen administrator må ta bort innloggingen din."],
  [/^the widget is there already$/, "Den er allerede tilbake."],
  [/^The tile can no longer be brought back\. Add it again\.$/, "Figuren kan ikke hentes tilbake lenger. Legg den til på nytt."],
  [/^No tile on this dashboard has a job$/, "Ingen figurer på dashbordet har noe å oppdatere fra."],
  [/^This tile cannot be shown that way$/, "Figuren kan ikke vises slik."],
  [/^This tile cannot be shown per that length of time$/, "Figuren kan ikke vises med den inndelingen."],
  [/^This tile cannot be put in that order$/, "Figuren kan ikke sorteres slik."],
  [/^The rest is shown together or left out$/, "Resten kan vises samlet eller utelates."],
  [/^Not a colour: (.+)$/, "Dette er ikke en farge: $1."],
  [/^The look of this tile is changed where it was made$/, "Utseendet på denne figuren endres der den ble laget."],
  [/^A tile is low or high$/, "Diagrammet kan være lavt eller høyt."],
  [/^This tile has no text to change$/, "Denne figuren har ingen tekst å endre."],
  [/^A tile shows an answer, a text or a picture$/, "En figur viser et svar, en tekst eller et bilde."],
  [/^unknown (?:name|background|font)$/, "Utseendet finnes ikke."],
  [/^A tile is a quarter, small, half, wide or full$/, "Figuren kan være en fjerdedel, en tredjedel, halvparten, to tredjedeler eller så bred som siden."],
  [/^The filters could not be read$/, "Valgene i filtrene kunne ikke leses. Last inn siden på nytt."],
  [/^Filter '(.+)' (?:must be|is too long|has too many)/, "Verdien i filteret $1 passer ikke der. Velg en annen."],
  [/^Filter not found$/, "Filteret finnes ikke lenger. Last inn siden på nytt."],
  [/^The choices could not be read$/, "Valgene i filteret kunne ikke hentes nå."],
  [/^a dashboard has at least one page$/, "Et dashbord må ha minst én side."],
  [/^Unknown period$/, "Perioden finnes ikke."],
  [/^Email is not set up here$/, "E-post er ikke satt opp her ennå. Det gjøres i Innstillinger."],
  [/^The mail server did not take the address and the password$/, "E-postserveren godtok ikke adressen og passordet. Se over begge. Noen kontoer må ha et eget app-passord."],
  [/^The mail server did not take the e-mail address$/, "E-postserveren godtok ikke e-postadressen."],
  [/^There is no mail server at that address$/, "Det finnes ingen e-postserver på den adressen. Se over «E-postserver»."],
  [/^The mail server does not offer a secure connection there$/, "E-postserveren har ingen sikker forbindelse på den porten. Prøv 587 eller 465."],
  [/^The mail server did not answer$/, "E-postserveren svarte ikke. Se over serveren og porten, og prøv igjen."],
  [/^The mail server needs an address$/, "Skriv adressen til e-postserveren, for eksempel smtp.example.no."],
  [/^The mail server did not take the e-mail$/, "E-posten ble ikke sendt. Se over adressen, eller spør den som drifter havn."],
  [/^'.*' is not a valid email address$/, "Dette er ikke en e-postadresse."],
  [/^'.*' is outside the allowed recipient domains.*$/, "Det kan ikke sendes til denne adressen herfra. Bruk en adresse i bedriften."],
  [/^Another job loads this source. Change the time there$/, "Kilden hentes av en jobb i ingeniørvisningen. Endre tidspunktet der."],
  [/^Only an administrator can change this source$/, "Bare en administrator kan endre denne kilden."],
  [/^Not a time$/, "Svaret kan ikke vises for den tiden."],
  [/^Unknown number$/, "Radene bak tallet kunne ikke hentes."],
  [/^Unknown drill parameter: .+$/, "Radene bak tallet kunne ikke hentes."],
  [/^Invalid skip$/, "Resten av radene kunne ikke hentes."],
  [/^Missing drill parameter: .+$/, "Radene bak tallet kunne ikke hentes."],
  [/^This answer has no drill$/, "Dette svaret har ingen rader å vise."],
  [/^This answer has no job$/, "Dette svaret har ikke noe å oppdatere fra."],
  [/^An operation is already running\.$/, "En annen oppdatering er i gang. Prøv igjen når den er ferdig."],
  [/^The answer needs a name$/, "Svaret trenger et navn."],
  [/^The number is not there any more$/, "Tallet er ikke her lenger. Last siden på nytt."],
  [/^The figure needs a name$/, "Figuren trenger et navn."],
  [/^This answer cannot be shown that way$/, "Svaret kan ikke vises slik."],
  [/^The table cannot be read$/, "Tabellen kunne ikke leses."],
  [/^Warehouse not found/, "Det er ingen data her ennå."],
  [/^The link has been used or is too old$/, "Lenken er brukt eller for gammel. Be administratoren om en ny."],
  [/^There is no such person here$/, "Det er ingen med dette brukernavnet her."],
  [/^This server runs without logins$/, "Denne serveren kjører uten innlogging."],
  [/^You are looking at havn as somebody else sees it\. Nothing can be changed here\.$/, "Du ser havn slik en annen ser det. Ingenting kan endres her."],
  [/^Only an administrator can see havn as somebody else$/, "Bare en administrator kan se havn slik en annen ser det."],
  [/^There is nobody by that name to see havn as$/, "Det finnes ingen med det navnet."],
  [/^Another administrator has to change what you may do$/, "En annen administrator må endre hva du kan gjøre."],
  [/^There is no number called (.+)$/, "Det finnes ikke noe tall som heter $1."],
  [/^(\S+) cannot be shown per \w+$/, "$1 kan ikke vises med den inndelingen."],
  [/^Names to keep need something to be split by$/, "Velg hva tallet skal deles på først."],
  [/^Unknown schedule$/, "Tidspunktet er ikke gyldig."],
  [/^Something is being updated\. Try again when it is done$/, "Noe oppdateres nå. Prøv igjen når det er ferdig."],
  [/^The export is running$/, "Eksporten kjører. Vent til den er ferdig."],
  [
    /^This file holds what its last run could see, which is more than you may$/,
    "Filen inneholder det den siste kjøringen fikk se, og det er mer enn du har tilgang til.",
  ],
  [/^There is no picture of that page$/, "Det finnes ikke noe bilde av den siden."],
  [/^The preview is no longer kept$/, "Forhåndsvisningen er borte. Lag en ny."],
  [/^Unknown answer: (.+)$/, "Dette svaret finnes ikke: $1."],
  [/^A report has at most (\d+) answers$/, "En rapport har plass til $1 svar."],
  [/^The period is not over yet$/, "Perioden er ikke over ennå."],
  [/^Not in this report: (.+)$/, "Dette er ikke med i rapporten: $1."],
  [/^A comment can be at most (\d+) characters$/, "En kommentar kan ha $1 tegn."],
  [
    /^The report has been prepared, and cannot be changed until it is opened again$/,
    "Rapporten er ferdigstilt. Åpne den igjen for å endre den.",
  ],
  [/^(.+) was not loaded the last time$/, "$1 ble ikke hentet sist. Hent dataene på nytt først."],
  [/^The report has already been prepared$/, "Rapporten er allerede ferdigstilt."],
  [/^The figures have changed since you opened the report$/, "Tallene er endret siden du åpnet rapporten. Se over den igjen."],
  [/^The report has never been prepared$/, "Rapporten er ikke ferdigstilt ennå."],
  [/^The report already has a schedule$/, "Rapporten lages allerede automatisk."],
  [/^Public links are disabled for this project.*$/, "Offentlige lenker er slått av i dette prosjektet."],
  [/^A link lasts (.+) days$/, "En lenke varer i $1 dager."],
  [/^Prepare the report before you share it$/, "Ferdigstill rapporten før du deler den."],
  [
    /^The report holds figures you do not have access to, so you cannot share it$/,
    "Rapporten inneholder tall du ikke har tilgang til, så du kan ikke dele den.",
  ],
  [/^Too many requests\. Try again in a minute\.$/, "For mange forsøk. Vent et minutt og prøv igjen."],
  [/^Unknown wizard kind: .+$/, "Dette kan ikke startes herfra."],
  [
    /^(Answer|Dashboard|Tile|Source|Session|Export|File|Report|Schedule|Link|Job '.*') not found$/,
    "Det finnes ikke lenger. Last siden på nytt.",
  ],
];

export function problem(locale: Locale, e: unknown): string {
  const said = String((e as Error | null)?.message ?? "").trim();
  if (!said || NETWORK.test(said)) return GENERAL.network[locale];
  if (DOWN.test(said) && SETTINGS.test(said)) return GENERAL.settings[locale];
  if (DOWN.test(said)) return GENERAL.down[locale];
  if (said === "Authentication required") return GENERAL.signed_out[locale];
  if (said.startsWith("Rate limited")) return GENERAL.many[locale];
  if (said.startsWith("Validation error")) return GENERAL.invalid[locale];
  if (said.startsWith("Not found") || /^(Error \(404\): )?Not Found$/i.test(said)) return GENERAL.gone[locale];
  const text = said.replace(/^Error \(\d+\): /, "");
  if (/^Permission denied\b/i.test(text) || /^Error \(403\)$/.test(said)) return GENERAL.refused[locale];
  if (/^Error \(\d+\)$/.test(said)) return GENERAL.down[locale];
  const known = locale === "nb" && SENTENCES.find(([pattern]) => pattern.test(text));
  if (known) return text.replace(known[0], known[1]);
  // The engine's own sentences start in lower case and have no full stop.
  const whole = text.charAt(0).toUpperCase() + text.slice(1);
  return /[.!?]$/.test(whole) ? whole : `${whole}.`;
}
