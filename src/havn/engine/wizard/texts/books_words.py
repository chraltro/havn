"""Texts about the books: whether everything in them was loaded, the vouchers, and accounts without a line."""

from __future__ import annotations

WORDS: dict[str, dict[str, str]] = {
    "voucher.refused": {
        "nb": "Du har ikke tilgang til bilagene i hovedboken.",
        "en": "You do not have access to the vouchers in the ledger.",
    },
    "check.all_loaded": {
        "nb": "Alt som er bokført i {source}, er hentet",
        "en": "Everything posted in {source} has been loaded",
    },
    "check.all_loaded_yes": {
        "nb": "hver konto stemmer med saldobalansen i {source}, måned for måned",
        "en": "every account agrees with the trial balance in {source}, month by month",
    },
    "check.all_loaded_no": {
        "nb": "{accounts|konto|kontoer} stemmer ikke med saldobalansen i {source}. "
              "Størst forskjell: {account} i {month}, {amount}",
        "en": "{accounts|account does|accounts do} not agree with the trial balance in {source}. "
              "The largest difference: {account} in {month}, {amount}",
    },
    "books.forbidden": {
        "nb": "Brukeren bak nøkkelen får ikke se saldobalansen i {source}.",
        "en": "The user behind the token may not see the trial balance in {source}.",
    },
    "books.changed": {
        "nb": "Hovedboken er endret her etter forrige sammenligning. Hent på nytt.",
        "en": "The ledger was changed here after the last comparison. Load it again.",
    },
    "books.other": {
        "nb": "{source} svarte ikke. havn prøver igjen neste gang det hentes.",
        "en": "{source} did not answer. havn tries again the next time it loads.",
    },
    "accounts.title": {"nb": "Hvor hører disse kontoene hjemme?", "en": "Where do these accounts belong?"},
    "accounts.title_one": {"nb": "Hvor hører denne kontoen hjemme?", "en": "Where does this account belong?"},
    "accounts.text": {
        "nb": "Det er bokført her, men utenfor standard kontoplan. "
              "Velg linjen i regnskapet, så blir resultatet riktig fra start.",
        "en": "There are postings here, outside the standard chart of accounts. "
              "Choose the line in the statement, and the result is right from the start.",
    },
    "accounts.many": {"nb": "{first} til {last}, {count} kontoer", "en": "{first} to {last}, {count} accounts"},
    "accounts.amount": {"nb": "Virkning på resultatet: {amount}", "en": "Effect on the result: {amount}"},
    "accounts.go": {"nb": "Vis resultatregnskapet", "en": "Show the income statement"},
    "accounts.missing": {"nb": "Velg en linje for hver konto.", "en": "Choose a line for each account."},
    "accounts.back": {"nb": "Tilbake til svaret", "en": "Back to the answer"},
    "accounts.placing": {"nb": "Setter kontoene på plass", "en": "Placing the accounts"},
    "accounts.placed": {"nb": "Kontoene er på plass", "en": "The accounts are in place"},
    "accounts.placed_text": {"nb": "Tallene er regnet ut på nytt.", "en": "The numbers have been calculated again."},
    "accounts.change": {"nb": "Kontoer plassert i {title}", "en": "Accounts placed in {title}"},
    "accounts.failed": {
        "nb": "Kontoene kunne ikke settes på plass. Ingenting er endret.",
        "en": "The accounts could not be placed. Nothing has changed.",
    },
    "accounts.elsewhere": {
        "nb": "Beregningen er endret i teknisk visning. Plasser kontoene der.",
        "en": "The calculation has been changed in the engineer view. Place the accounts there.",
    },
}
