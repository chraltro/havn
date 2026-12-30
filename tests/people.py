"""People to try havn's rules on: from the part that is installed beside havn, else from tests/stand_in.

A part that brings people has a module ``testing`` with these, so that havn's own
tests also run with it.
"""
from __future__ import annotations

from importlib import import_module

from havn import parts

_people = import_module(f"{parts.every()[0].name}.testing")

authenticate = _people.authenticate
create_user = _people.create_user
delete_user = _people.delete_user
query_audit_log = _people.query_audit_log
set_user_attributes = _people.set_user_attributes
update_user = _people.update_user
#: Drops what is remembered about who has signed in, after a change made straight in the warehouse.
forget = _people.forget
