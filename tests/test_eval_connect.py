"""The eval's ``ask_bot`` (eval/connect.py), offline: fakes for Triage and the lanes."""

import importlib.util
from pathlib import Path

import pytest

import ask_data_bot.main
from ask_data_bot.graph import make_graph
from tests.test_graph import fake_engine, fake_metrics, fake_triage

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"


def load(name):
    """Load a module from eval/, which isn't a package."""
    spec = importlib.util.spec_from_file_location(f"eval_{name}", EVAL_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def no_build(channels):
    """Fail the test: importing connect.py must not build the graph."""
    raise AssertionError("the graph was built on import")


def fake_build(channels):
    """Build the graph with the fakes, in the channels the eval passes."""
    return make_graph(fake_triage, fake_engine, fake_metrics, channels)


@pytest.fixture
def connect(monkeypatch):
    """eval/connect.py, loaded with nothing built, then given the fakes."""
    monkeypatch.setattr(ask_data_bot.main, "build_graph", no_build)
    module = load("connect")
    monkeypatch.setattr(module, "build_graph", fake_build)
    return module


def test_ask_bot_returns_the_answer_without_query_or_footer(connect):
    """No query and no footer: their dates can't pass a number check."""
    reply = connect.ask_bot("How much revenue did we make last month?")
    assert "Revenue: $1,234.00" in reply
    assert "SELECT" not in reply
    assert "Data up to" not in reply
    checks = load("checks")
    assert checks.check_number(reply, 1234)
    assert not checks.check_number(reply, 24)


def test_a_refusal_passes_the_refusal_check(connect):
    """Our refusal wording is one of the kit's decline phrases."""
    reply = connect.ask_bot("What was the weather in Stockholm last month?")
    assert reply.startswith("We don't have that data")
    assert load("checks").check_refusal(reply)


def test_a_graph_that_cant_be_built_stops_the_run(connect, monkeypatch):
    """SystemExit, which run_eval.py doesn't catch, instead of 20 failed questions."""

    def broken_build(channels):
        raise KeyError("DB_HOST")

    monkeypatch.setattr(connect, "build_graph", broken_build)
    with pytest.raises(SystemExit):
        connect.ask_bot("How many users do we have?")
