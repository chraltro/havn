"""The tests are shared out between GitHub's machines: every file is run once, and none waits long for another."""

from __future__ import annotations

from tests.machines import HERE, files, split


def test_every_test_file_is_in_one_part():
    shared = [name for part in split(files(), 4) for name in part]
    assert sorted(shared) == sorted(p.relative_to(HERE).as_posix() for p in HERE.rglob("test_*.py"))


def test_the_parts_take_about_as_long():
    seconds = {"slow.py": 90.0, "b.py": 30.0, "c.py": 30.0, "d.py": 30.0, "e.py": 1.0}
    assert split(seconds, 2) == [["slow.py", "e.py"], ["b.py", "c.py", "d.py"]]
