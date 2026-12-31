"""What the page with findings says (:mod:`.findings`). Part of :data:`havn.engine.wizard.copy.COPY`."""

WORDS: dict[str, dict[str, str]] = {
    "looking.title": {"nb": "Ser gjennom dataene", "en": "Looking through the data"},
    "task.look": {"nb": "Finner tallene som gir svaret", "en": "Finding the numbers that answer it"},
    "task.look_check": {"nb": "Kontrollerer hvert tall mot radene det kommer fra",
                        "en": "Checking each number against the rows it comes from"},
    "findings.title": {"nb": "Dette skiller seg ut", "en": "What stands out"},
    "findings.answer": {"nb": "Svaret", "en": "The answer"},
    "findings.none": {"nb": "Ingen av setningene holdt da tallene ble kontrollert. Prøv igjen, eller spør om noe mer bestemt.",
                      "en": "None of the sentences held when the numbers were checked. Try again, or ask about something "
                            "more specific."},
    "findings.fewer": {"nb": "{count} av {asked} funn holdt da tallene ble kontrollert.",
                       "en": "{count} of {asked} findings held when the numbers were checked."},
    "findings.ask": {"nb": "Spør videre", "en": "Ask a follow-up"},
    "findings.unsave": {"nb": "Ta bort fra lagrede", "en": "Remove from saved"},
    "findings.placeholder": {"nb": "Hvorfor er det slik, eller vis det første som et diagram …",
                            "en": "Why is that, or show the first one as a chart …"},
}
