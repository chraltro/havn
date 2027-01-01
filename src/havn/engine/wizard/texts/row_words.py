"""What a look into the rows that wait says (:mod:`havn.engine.wizard.row_advice`).

Part of :data:`havn.engine.wizard.copy.COPY`.
"""

WORDS: dict[str, dict[str, str]] = {
    "look.title": {"nb": "Ser på radene", "en": "Looking into the rows"},
    "task.rows": {"nb": "Ser etter hva som forklarer dem", "en": "Looking for what explains them"},
    "look.done": {"nb": "Radene er sett på.", "en": "The rows are looked into."},
    "look.none": {"nb": "Det kom ikke noe svar som holdt da tallene ble kontrollert.",
                  "en": "No answer held when the numbers were checked."},
    "look.hidden": {"nb": "Språkmodellen får ikke se radene. Velg hva den kan se under «Dataene dine».",
                    "en": "The language model may not see the rows. Choose what it may see under “Your data”."},
    "match.in_books": {"nb": "Regnskapet, konto {account}", "en": "The books, account {account}"},
    "match.day_in_books": {"nb": "Dato på konto {account}", "en": "Date on account {account}"},
    "match.day_in": {"nb": "Dato i {list}", "en": "Date in {list}"},
    "match.day_in_other": {"nb": "Dato i listen", "en": "Date in the list"},
    "match.missing_in_books": {"nb": "Mangler på konto {account}", "en": "Missing from account {account}"},
    "match.missing_in": {"nb": "Mangler i {list}", "en": "Missing from {list}"},
    "match.reversed": {"nb": "ført tilbake i en annen måned", "en": "reversed in another month"},
    "match.column.day": {"nb": "Dato", "en": "Date"},
    "match.column.text": {"nb": "Tekst", "en": "Text"},
    "match.column.reference": {"nb": "Referanse", "en": "Reference"},
    "match.column.voucher_number": {"nb": "Bilag", "en": "Voucher"},
    "match.column.amount": {"nb": "Beløp", "en": "Amount"},
    "moved.voucher_date": {"nb": "Dato", "en": "Date"},
    "moved.amount_before": {"nb": "Før", "en": "Before"},
    "moved.amount_now": {"nb": "Nå", "en": "Now"},
    "moved.amount_change": {"nb": "Endring", "en": "Change"},
}
