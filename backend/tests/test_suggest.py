import json

import pytest

from app import suggest


@pytest.fixture
def roster():
    return [
        {
            "id": "backend",
            "name": "Backend",
            "role": "Backend developer",
            "description": "Implements service APIs",
            "provider": "codex",
        },
        {
            "id": "frontend",
            "name": "Frontend",
            "role": "Frontend developer",
            "description": "Builds interface UI",
            "provider": "agy",
        },
        {
            "id": "review",
            "name": "Reviewer",
            "role": "Quality reviewer",
            "description": "Reviews tests and verifies correctness",
            "provider": "deepcode",
        },
    ]


def test_local_uses_relevance_and_separate_reviewer(roster):
    result = suggest.local(roster, "Build backend service APIs and frontend interface")
    assert set(result["members"]) == {"backend", "frontend"}
    assert result["reviewer"] == "review"
    assert set(result["reasons"]) == {"backend", "frontend", "review"}
    assert "service" in result["reasons"]["backend"]


def test_provider_and_order_do_not_change_selection(roster):
    result = suggest.local(roster, "Backend API frontend")
    modified = [
        dict(item, provider="other", model="other") for item in reversed(roster)
    ]
    assert suggest.local(modified, "Backend API frontend") == result


def test_small_rosters(roster):
    assert suggest.local([], "") == {"members": [], "reviewer": "", "reasons": {}}
    single = suggest.local(roster[:1], "backend")
    assert single["members"] == ["backend"]
    assert single["reviewer"] == ""
    pair = suggest.local(roster[:2], "backend")
    assert pair["members"] == ["backend"]
    assert pair["reviewer"] == "frontend"


def test_limit_and_duplicate_ids(roster):
    expanded = roster + [dict(roster[0], id=f"extra{i}") for i in range(8)]
    assert len(suggest.local(expanded, "backend")["members"]) == 3
    with pytest.raises(ValueError):
        suggest.local(roster + roster[:1], "")


def test_prompt_excludes_provider_metadata(roster):
    prompt = suggest.advisor_prompt(roster, "Build API")
    data = json.loads(prompt.split("\n", 1)[1])
    assert data["objective"] == "Build API"
    assert all(
        set(item) == {"id", "name", "role", "description"}
        for item in data["candidates"]
    )


def test_parse_valid(roster):
    data = suggest.local(roster, "backend frontend")
    assert suggest.parse(json.dumps(data), roster) == data


@pytest.mark.parametrize(
    "response",
    [
        "not json",
        '{"members":["unknown"],"reviewer":"review","reasons":{}}',
        '{"members":["backend","backend"],"reviewer":"review","reasons":{}}',
        '{"members":["backend"],"reviewer":"backend","reasons":{}}',
        '{"members":["backend"],"reviewer":"","reasons":{"backend":"Do work"}}',
        '{"members":["backend"],"reviewer":"review","reasons":{"backend":"Do work","review":"<script>"}}',
        '{"members":["backend"],"reviewer":"review","reasons":{"backend":"https://x","review":"Review"}}',
        '{"members":[],"members":["backend"],"reviewer":"review","reasons":{}}',
        '{"members":["backend"],"reviewer":"review","reasons":{},"extra":"x"}',
        '{"members":[{}],"reviewer":"review","reasons":{}}',
    ],
)
def test_parse_rejects_invalid(roster, response):
    with pytest.raises(ValueError):
        suggest.parse(response, roster)
