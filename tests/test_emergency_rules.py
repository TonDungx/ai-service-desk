"""Every emergency rule must be able to fire. A typo once left "elevator is stuck" in the list as a pattern that
could never match, and other rules hid it."""
import re

import pytest

from app import text

# In the order of text._RULES: a sentence only that rule recognises, in English and in Vietnamese. None where
# the rule has no words in that language. A new rule without a line here fails the first test.
SENTENCES = [
    ("The gas keeps leaking from my stove", "bình ga nhà em bị xì"),
    ("The digger hit the gas main", "thợ cắt đứt ống dẫn gas"),
    ("I left the gas on and went out", "trong bếp có hơi gas"),
    (None, "phòng khách có mùi khét"),
    (None, "bếp từ tóe lửa"),
    (None, "thay khoi day phong ngu"),
    (None, "nha toi dang chay"),
    (None, "cai tu lanh bi chay roi"),
    ("The curtains are on fire", None),
    ("The plug has melted", None),
    (None, "máy giặt vừa nổ"),
    (None, "ổ cắm bị chập"),
    (None, "máy giặt bị rò điện"),
    (None, "bị chập mạch ở bếp"),
    (None, "nước chảy vào ổ cắm"),
    (None, "ổ điện ướt hết rồi"),
    ("The heater is sparking", None),
    ("I got a shock when I touched the washing machine", None),
    ("The fridge buzzes my fingers when I touch it", None),
    (None, "cứ chạm vào tủ lạnh là thấy giật"),
    (None, "sờ vào tủ lạnh thấy tê tê"),
    ("There are bare wires behind the bed", None),
    ("The socket is very hot", None),
    ("The kitchen light is crackling", None),
    ("The metal sink is live", None),
    ("A live cable is hanging in the garden", None),
    ("Water is dripping onto the socket", None),
    ("The kitchen is flooding", "tầng trệt ngập rồi"),
    (None, "nước phun khắp bếp"),
    (None, "ống nước nhà tôi bị vỡ"),
    (None, "duong ong be tung"),
    ("Water is pouring out under the sink", None),
    ("The basement is filling up", None),
    (None, "trần thạch cao rớt từng mảng"),
    (None, "tường rào đổ xuống sân"),
    ("The shed has collapsed", "nhà kho bị sập"),
    ("The ceiling is sagging", None),
    ("Bits are falling from the ceiling", None),
    ("My neighbour is bleeding", None),
    ("My son is stuck behind the bath", None),
    ("The elevator is stuck and my mum is inside", None),
    (None, "thang máy bị kẹt, có người bên trong"),
    ("We all feel sick since the boiler came on", "ông nội bị thương ở chân"),
    (None, "tủ đè lên chân con tôi"),
    (None, "bà ngoại nằm lơ mơ"),
    ("My dad fell in the bathroom", None),
    (None, "bé nhà em kẹt trong phòng tắm"),
    (None, "máy báo khí CO kêu, đốt than trong phòng"),
]


def fired(sentence):
    words = text._without_harmless(text._words(sentence))
    return [i for i, rule in enumerate(text._RULES) if text._any(rule).search(words)]


def test_every_rule_has_a_line():
    assert len(SENTENCES) == len(text._RULES) and all(any(pair) for pair in SENTENCES)


@pytest.mark.parametrize("number,sentence", [(i, s) for i, pair in enumerate(SENTENCES) for s in pair if s])
def test_rule_fires_alone(number, sentence):
    assert fired(sentence) == [number], text._RULES[number][:80]
    assert text.is_emergency(sentence)


@pytest.mark.parametrize("name", ["_ALARM", "_RUNS", "_HARMLESS", "_NO_SMELL", "_DOUBT", "_EMERGENCY"])
def test_no_pattern_asks_for_what_the_words_can_never_contain(name):
    """_words() leaves letters without accents, digits, _ and ' . '. A brace that is not a repeat count is a typo."""
    pattern = getattr(text, name).pattern
    assert pattern.isascii() and "'" not in pattern
    assert not re.search(r"[{}]", re.sub(r"\{\d*,?\d*\}", "", pattern))
    assert not re.search(r"\(\d+, \d+\)", pattern)  # {0,3} inside an f-string becomes (0, 3)
