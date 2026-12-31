"""What the merging of models says while it works, and when it cannot be done.

Part of :data:`havn.engine.wizard.copy.COPY`.
"""

WORDS: dict[str, dict[str, str]] = {
    "tidy.title": {"nb": "Slår sammen modeller", "en": "Merging models"},
    "tidy.ready": {"nb": "Klar til å slås sammen", "en": "Ready to merge"},
    "tidy.done": {"nb": "Slått sammen", "en": "Merged"},
    "tidy.undone": {"nb": "Angret", "en": "Undone"},
    "tidy.closed": {"nb": "Lukket", "en": "Closed"},
    "tidy.apply": {"nb": "Slå sammen", "en": "Merge"},
    "tidy.discard": {"nb": "Forkast", "en": "Discard"},
    "tidy.undo": {"nb": "Angre", "en": "Undo"},
    "tidy.close": {"nb": "Lukk", "en": "Close"},
    "task.tidy_read": {"nb": "Leser modellene og det som bruker dem", "en": "Reading the models and what uses them"},
    "task.tidy_write": {"nb": "Skriver den nye modellen", "en": "Writing the new model"},
    "task.tidy_prove": {
        "nb": "Bygger alt på begge måter og sammenligner hver rad",
        "en": "Building everything both ways and comparing every row",
    },
    "task.tidy_check": {"nb": "Kjører testene og kontraktene", "en": "Running the tests and the contracts"},
    "task.tidy_files": {"nb": "Skriver filene", "en": "Writing the files"},
    "task.tidy_build": {"nb": "Bygger modellene", "en": "Building the models"},
    "tidy.not_same": {
        "nb": "Forslagene ga ikke de samme radene som før, så ingenting er endret. "
        "{model} ble annerledes. Prøv igjen, eller slå dem sammen for hånd.",
        "en": "The suggestions did not give the same rows as before, so nothing has changed. "
        "{model} came out different. Try again, or merge them by hand.",
    },
    "tidy.not_written": {
        "nb": "Det kom ingen sammenslåing som virker, så ingenting er endret. Det siste som var galt: {why}",
        "en": "No merge came out that works, so nothing has changed. The last thing wrong: {why}",
    },
    "tidy.changed": {
        "nb": "Modellene eller svarene er endret siden forslaget ble laget. Lag et nytt forslag.",
        "en": "The models or the answers have changed since this was suggested. Make a new suggestion.",
    },
    "tidy.checks": {
        "nb": "Radene er de samme, men en test holder ikke, så ingenting er endret: {why}",
        "en": "The rows are the same, but a check does not hold, so nothing has changed: {why}",
    },
    "tidy.build_failed": {
        "nb": "Modellene lot seg ikke bygge, så alt er satt tilbake som det var: {why}",
        "en": "The models could not be built, so everything was put back as it was: {why}",
    },
    "tidy.undo_edited": {
        "nb": "Filene er endret etter sammenslåingen, så den kan ikke angres herfra. Bruk Git-siden.",
        "en": "The files have been edited since the merge, so it cannot be undone from here. Use the Git page.",
    },
    "tidy.too_slow": {
        "nb": "Det tok for lang tid å bygge modellene på begge måter, så ingenting er endret.",
        "en": "Building the models both ways took too long, so nothing has changed.",
    },
    "tidy.own_rules": {
        "nb": "{model} har egne tilgangsregler. Flytt dem for hånd først.",
        "en": "{model} has access rules of its own. Move them by hand first.",
    },
    "tidy.too_many": {
        "nb": "{count} modeller leser disse. Det er flere enn havn slår sammen på én gang.",
        "en": "{count} models read these. That is more than havn merges in one go.",
    },
}
