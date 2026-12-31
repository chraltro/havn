"""The registry: candidates, review, approval, and a second workspace that gets the question for free."""

from __future__ import annotations

import copy
import shutil
import subprocess
from pathlib import Path

import yaml
from typer.testing import CliRunner

from havn.cli import app
from havn.engine.wizard import registry, sessions
from tests.test_wizard_new_question import (  # noqa: F401 - fixtures
    ROUTE_BUILD,
    Scripted,
    ai_calls,
    ask_typed,
    built_plan,
    client_for,
    connect_sample,
    project,
    provider,
    start_question,
    step_to,
)
from tests.test_wizard_new_source import NoModel

run = CliRunner().invoke


def planted_plan() -> dict:
    """Revenue without one named customer: the name is this workspace's own data."""
    plan = built_plan()
    gold = plan["files"][1]
    gold["content"] = gold["content"].replace("GROUP BY", "WHERE customer_name <> 'Planted Kunde AS'\nGROUP BY")
    return plan


def confirm(project: Path, provider, plan: dict) -> str:  # noqa: F811
    """Build ``plan`` in a workspace and confirm it; returns the candidate's id."""
    before = set(registry.candidates(project))
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c, "how much did each customer buy?"), "build", expect="result")
        step_to(c, body, "confirm", expect="question_done")
    provider["p"] = NoModel()
    (cid,) = set(registry.candidates(project)) - before
    return cid


def second_workspace(project: Path) -> Path:  # noqa: F811
    root = project.parent / "second"
    root.mkdir()
    shutil.copy(project / "project.yml", root / "project.yml")
    for d in ("ingest", "transform/bronze", "transform/silver", "transform/gold", "metrics", "export", "simple"):
        (root / d).mkdir(parents=True)
    shutil.copy(project / "simple" / "settings.yml", root / "simple" / "settings.yml")
    sessions.forget_scan()
    return root


def test_a_planted_literal_is_reviewed_and_holds_approval(project, provider):  # noqa: F811
    cid = confirm(project, provider, planted_plan())
    raw = yaml.safe_load((project.parent / f"registry/inbox/playbooks/{cid}.yml").read_text())
    assert raw["review"] == ["Planted Kunde AS"]
    assert {r["table"] for r in raw["requires"]} == {"bronze.acc_invoice", "bronze.acc_customer"}
    assert raw["plan"]["title"] == {"en": "Revenue per customer"}

    r = run(app, ["registry", "approve", cid])
    assert r.exit_code == 1 and "Planted Kunde AS" in r.output and "--reviewed" in r.output
    assert registry.approved_playbooks(project) == {}
    assert "1 to review" in run(app, ["registry", "list"]).output
    shown = run(app, ["registry", "show", cid]).output
    assert "how much did each customer buy?" in shown and "Review these values" in shown

    r = run(app, ["registry", "approve", cid, "--reviewed"])
    assert r.exit_code == 0, r.output
    assert set(registry.approved_playbooks(project)) == {cid} and registry.candidates(project) == {}


def test_a_review_list_emptied_by_hand_does_not_help(project, provider):  # noqa: F811
    cid = confirm(project, provider, planted_plan())
    path = project.parent / f"registry/inbox/playbooks/{cid}.yml"
    path.write_text(path.read_text().replace("- Planted Kunde AS\n", "", 1))
    assert run(app, ["registry", "approve", cid]).exit_code == 1


def test_a_second_workspace_gets_the_question_without_a_model_call(project, provider):  # noqa: F811
    cid = confirm(project, provider, built_plan())
    second = second_workspace(project)
    with client_for(second) as c:
        connect_sample(c)
        offered = [o["id"] for o in start_question(c)["step"]["props"]["options"]]
        assert cid not in offered

    assert run(app, ["registry", "approve", cid]).exit_code == 0
    with client_for(second) as c:
        body = start_question(c)
        option = next(o for o in body["step"]["props"]["options"] if o["id"] == cid)
        assert option["label"] == "Revenue per customer"
        body = step_to(c, body, "continue", {"selected": [cid]}, expect="plan_review")
        assert body["step"]["props"]["origin"] == "ready"
        body = step_to(c, body, "build", expect="result")
        assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        step_to(c, body, "confirm", expect="question_done")
        assert ai_calls() == []
    # A question that came from the registry is not a new candidate.
    assert registry.candidates(project) == {}


def test_a_candidate_brings_the_project_models_it_reads(project, provider):  # noqa: F811
    first = built_plan()
    confirm(project, provider, first)
    again = copy.deepcopy(first)
    again["files"] = [f for f in again["files"] if "silver" not in f["path"]]
    for f in again["files"]:
        f["path"] = f["path"].replace("wz_revenue", "wz_sold")
        f["content"] = f["content"].replace("wz_revenue", "wz_sold")
    again["answer"]["slug"] = "sold-per-customer"
    again["answer"]["spec"].update(metrics=["wz_sold"], order_by=[])
    again["answer"]["chart"]["y"] = "wz_sold"

    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[again])
    with client_for(project) as c:
        body = step_to(c, ask_typed(c), "build", expect="result")
        step_to(c, body, "confirm", expect="question_done")
    cid = next(i for i in registry.candidates(project) if i.startswith("sold-per-customer"))
    files = [f["path"] for f in registry.entry(project, cid)[1]["plan"]["files"]]
    assert files == ["transform/silver/wz_invoices.sql", "transform/gold/wz_sold_by_customer.sql", "metrics/wz_sold.yml"]
    assert run(app, ["registry", "approve", cid]).exit_code == 0


def test_a_candidate_that_needs_something_unnamed_is_refused(project, provider):  # noqa: F811
    cid = confirm(project, provider, built_plan())
    path = project.parent / f"registry/inbox/playbooks/{cid}.yml"
    raw = yaml.safe_load(path.read_text())
    raw["plan"]["files"] = raw["plan"]["files"][1:]
    path.write_text(yaml.safe_dump(raw))
    r = run(app, ["registry", "approve", cid, "--reviewed"])
    assert r.exit_code == 1 and "would not build in another workspace" in r.output
    assert "silver.wz_invoices" in r.output


def test_a_registry_playbook_replaces_a_built_in_one(project):  # noqa: F811
    from havn.engine.wizard import library

    pb = library.playbooks()["revenue_per_month"]
    folder = registry.playbooks_dir(project)
    folder.mkdir(parents=True)
    raw = {"id": pb.id, "version": 9, "requires": pb.requires, "examples": {}, "plan": {**pb.plan, "title": "Ours"}}
    (folder / f"{pb.id}.yml").write_text(yaml.safe_dump(raw))
    found = registry.all_playbooks(project)
    assert found[pb.id].plan["title"] == "Ours" and found[pb.id].version == 9
    assert set(found) == set(library.playbooks())


def test_reject_deletes_candidates_only(project, provider):  # noqa: F811
    cid = confirm(project, provider, built_plan())
    assert run(app, ["registry", "reject", cid]).exit_code == 0
    assert registry.candidates(project) == {}
    assert run(app, ["registry", "reject", cid]).exit_code == 1
    (project.parent / "outside.yml").write_text("id: outside")
    for bad in ("../../../outside", "", ".", "a/b"):
        assert run(app, ["registry", "reject", bad]).exit_code == 1
        assert run(app, ["registry", "approve", bad]).exit_code == 1
        assert run(app, ["registry", "show", bad]).exit_code == 1
    assert (project.parent / "outside.yml").exists()


def test_the_default_directory_and_the_request_list(tmp_path, monkeypatch):
    monkeypatch.delenv("HAVN_REGISTRY_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert run(app, ["registry", "list"]).exit_code == 1
    (tmp_path / "project.yml").write_text("name: p\n")
    assert "empty" in run(app, ["registry"]).output
    registry.append_request(tmp_path, "source", "our old [Visma] system")
    out = run(app, ["registry", "list"]).output
    assert "our old [Visma] system" in out
    assert (tmp_path / ".havn/registry/inbox/requests.jsonl").is_file()


def test_the_inbox_stays_out_of_git_wherever_the_registry_is(tmp_path, monkeypatch):
    def seen() -> str:
        return subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=tmp_path, capture_output=True, text=True, check=True).stdout

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.setenv("HAVN_REGISTRY_DIR", str(tmp_path / ".registry"))
    registry.ignore_inbox(tmp_path)
    assert not (tmp_path / ".registry").exists()
    # One written by an earlier version.
    waiting = tmp_path / ".registry/inbox/playbooks/revenue-ws-1.yml"
    waiting.parent.mkdir(parents=True)
    waiting.write_text("id: revenue-ws-1\n")
    assert "revenue-ws-1" in seen()
    registry.ignore_inbox(tmp_path)
    registry.append_request(tmp_path, "source", "Visma")
    assert seen() == ""
    approved = tmp_path / ".registry/playbooks/revenue.yml"
    approved.parent.mkdir()
    approved.write_text("id: revenue\n")
    assert "playbooks/revenue.yml" in seen()
