import pytest

from foreign_gifts.pipeline.gift_types import GIFT_TYPES, classify_by_rules


@pytest.mark.parametrize(
    "description, expected",
    [
        ("Gold ring with diamonds.", "Jewelry"),
        ("Rolex wristwatch in presentation box.", "Watches & clocks"),
        ("Book about the history of engineering.", "Books, music & documents"),  # not a "ring"
        ("Demilitarized gold-plated AK\u201347.", "Weapons & armor"),
        ("Hand-knotted wool rug.", "Rugs & textiles"),
        ("Six bottles of champagne.", "Food & drink"),
        ("Champagne pearl necklace.", "Jewelry"),
        ("TRAVEL: Airfare, lodging and meals.", "Travel & hospitality"),
        ("Thing.", "Other"),
    ],
)
def test_main_type(description, expected):
    assert expected in GIFT_TYPES
    assert classify_by_rules(description)["gift_type"] == expected
