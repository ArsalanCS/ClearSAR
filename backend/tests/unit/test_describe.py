"""Unit tests: scene-description parsing (model/sar_describe.py), UC-04 Generate Description."""
import pytest

from model import sar_describe as sd


def test_claims_split_and_confidence():
    """UT-36 | Description text split into claims with confidence tags | 2 claims: high, low"""
    c = sd._claims("Water covers the north [high]. A road may cross it [low].")
    assert [x["confidence"] for x in c] == ["high", "low"]
    assert c[0]["text"] == "Water covers the north."


def test_claims_untagged_and_punctuation():
    """UT-37 | Untagged claim gets no confidence and a full stop | confidence None, text ends with '.'"""
    c = sd._claims("fields in the south")
    assert c == [{"text": "Fields in the south.", "confidence": None}]


def test_parse_sections_with_markdown_labels():
    """UT-38 | Sections found even with markdown decoration | Summary and Reliability bodies separated"""
    names = sd.PURPOSES["general"]["sections"]
    text = f"**{names[0]}:** Flat farmland [high].\n### {names[-1]}: Speckle limits detail [medium]."
    secs = sd.parse_sections(text, "general")
    assert [s["name"] for s in secs] == [names[0], names[-1]]
    assert secs[0]["claims"][0]["confidence"] == "high"


def test_parse_sections_unlabelled_text():
    """UT-39 | Unlabelled text is kept in the first section | 1 section containing the text"""
    secs = sd.parse_sections("Just a sentence.", "general")
    assert len(secs) == 1 and secs[0]["body"] == "Just a sentence."


def test_confidence_summary_counts():
    """UT-40 | Confidence tags counted for the UI | high=2, medium=1, low=0"""
    secs = [{"claims": [{"confidence": "high"}, {"confidence": "high"}, {"confidence": None}]},
            {"claims": [{"confidence": "medium"}]}]
    assert sd.confidence_summary(secs) == {"high": 2, "medium": 1, "low": 0}


@pytest.mark.parametrize("deg,words", [(0, "horizontal"), (179, "horizontal"), (90, "vertical"),
                                       (45, "top-left"), (135, "top-right"), (270, "vertical")])
def test_direction_words(deg, words):
    """UT-41 | Feature orientation described in words | Expected phrase for each angle"""
    assert words in sd._direction_words(deg)


def test_seed_is_stable():
    """UT-42 | Description seed is deterministic per job | Same job id -> same seed; different id -> different seed"""
    assert sd.seed_for("abc") == sd.seed_for("abc") != sd.seed_for("abd")
