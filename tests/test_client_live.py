"""Test the production binding prompt, grammar and model identity on the local server."""

import dataclasses

import pytest

from ftmap.cli import _resolve
from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import Grid
from ftmap.plan.client import LlamaClient, ModelError
from ftmap.plan.prompt import BINDING_SYSTEM, binding_prompt
from ftmap.plan.response_schema import binding_schema, valid_pairs
from ftmap.profile.columns import profile_frame
from ftmap.vocab.catalogue import Catalogue

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def cfg():
    """Use the deployment selected by the CLI in the current directory."""
    cfg = Config.load(_resolve(None))
    if not cfg.model_revision:
        pytest.fail(
            "Copy configs/A.toml to ftmap.toml in the live test directory. "
            "See REPRODUCING.md under 'Optional deployment and memory checks'.")
    return cfg


def _production_request() -> tuple[str, str, dict]:
    """One birth-date column, shaped by the production prompt builder."""
    offline = Config.load(None)
    frame = build_frame(
        Grid(rows=[["Дата народження"], ["17.09.1980"], ["01.02.1990"]],
             sheet="s", merges=[]),
        "/x.csv", "0" * 64, "sid/s", offline)
    profiles = profile_frame(frame, offline)
    column = profiles[0].id
    declared = {"person": "Person"}
    cat = Catalogue.load()
    shortlists = {column: ["Person:birthDate", "Person:name"]}
    pairs = {column: valid_pairs(shortlists[column], declared, cat)}
    prompt = binding_prompt(
        profiles, pairs, "Person", declared, cat,
        entities=[{"key": "person", "schema": "Person", "keys": [column]}])
    schema = binding_schema([column], shortlists, declared, cat, pairs)
    return column, prompt, schema


COLUMN, USER, SCHEMA = _production_request()


def test_real_server_honours_the_grammar_and_answers(cfg, tmp_path):
    with LlamaClient(cfg, cache_path=str(tmp_path / "c.jsonl")) as c:
        out = c.complete(BINDING_SYSTEM, USER, SCHEMA, max_tokens=120)
    answer, = out["bindings"]
    assert answer["column"] == COLUMN
    assert answer["binding"] == "person|Person:birthDate"


def test_a_live_answer_carries_the_producing_model_into_provenance(cfg, tmp_path):
    with LlamaClient(cfg, cache_path=str(tmp_path / "c.jsonl")) as c:
        c.complete(BINDING_SYSTEM, USER, SCHEMA, max_tokens=120)
        provenance = c.model_provenance()

    assert provenance["revision"] == cfg.model_revision
    assert provenance["producing_model"] == cfg.model_identity


def test_a_server_answering_under_another_name_fails_the_run(cfg, tmp_path):
    wrong = dataclasses.replace(cfg, model_identity=cfg.model_identity + "-not")
    with LlamaClient(wrong, cache_path=str(tmp_path / "c.jsonl")) as c:
        with pytest.raises(ModelError) as caught:
            c.complete(BINDING_SYSTEM, USER, SCHEMA, max_tokens=120)

    assert cfg.model_identity in str(caught.value)
    # Keep unverified responses out of the cache.
    assert not (tmp_path / "c.jsonl").exists() or not (
        tmp_path / "c.jsonl").read_text(encoding="utf-8").strip()
