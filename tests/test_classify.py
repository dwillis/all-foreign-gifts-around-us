import json
from types import SimpleNamespace as NS

import pytest

import foreign_gifts.pipeline.classify as classify_module
from foreign_gifts.pipeline.classify import add_classifications, classify


class FakeModel:
    def __init__(self):
        self.prompts = []

    def prompt(self, description, system, schema):
        self.prompts.append(description)
        answer = dict(
            gift_type="Animals & plants", other_types=[], items=["falcon"], materials=[], unusual_score=5, unusual_reason="A live bird"
        )
        return NS(text=lambda: json.dumps(answer))


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(classify_module, "get_model", lambda model_id=None: fake)
    return fake


def test_only_new_descriptions_are_sent(model, tmp_path):
    source, output = tmp_path / "gifts.json", tmp_path / "classifications.json"
    descriptions = ["Falcon", "Falcon", "TRAVEL: Airfare"]
    source.write_text(json.dumps([{"gift_description": d} for d in descriptions]))
    classify(str(source), str(output))
    assert model.prompts == ["Falcon"]

    source.write_text(json.dumps([{"gift_description": d} for d in [*descriptions, "Camel"]]))
    classify(str(source), str(output))
    assert model.prompts == ["Falcon", "Camel"]
    assert set(json.loads(output.read_text())) == {"Falcon", "Camel"}


def test_saved_result_wins_and_rules_fill_the_rest():
    saved = dict(
        gift_type="Animals & plants", other_types=["Animals & plants", "Jewelry"], items=["falcon", "ring"],
        materials=["gold"], unusual_score=5, unusual_reason="A live bird",
    )
    rows = [{"gift_description": "Falcon"}, {"gift_description": "Wool rug"}]
    add_classifications(rows, {"Falcon": saved})
    assert (rows[0]["gift_type"], rows[0]["other_types"], rows[0]["classified_by"]) == ("Animals & plants", "Jewelry", "llm")
    assert (rows[1]["gift_type"], rows[1]["unusual_score"], rows[1]["classified_by"]) == ("Rugs & textiles", None, "rules")
