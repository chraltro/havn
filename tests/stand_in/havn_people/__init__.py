"""A few people, so that havn's rules for who may do and see what can be tried on somebody.

havn by itself is for one person and asks nobody to sign in, but its masks, row
rules and permissions are for whoever a part (:mod:`havn.parts`) says is
asking. This is the smallest such part, for the tests alone: passwords are kept
as they are typed. ``tests/conftest.py`` puts it beside havn when no other part
is installed.
"""
from havn.parts import Part

PART = Part(
    name="havn_people",
    people="havn_people.testing:PEOPLE",
    log="havn_people.testing:LOG",
    routes=("havn_people.testing:router",),
)
