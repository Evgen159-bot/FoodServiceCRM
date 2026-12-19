import pytest

from app.search_key import model_key


@pytest.mark.parametrize("raw", ["CM107-S", "cm107-s", "CM 107 S", "CM107S", "СМ107-S", "cm107_s", "CM107–S"])
def test_variants_give_same_key(raw):
    assert model_key(raw) == "CM107S"


def test_cyrillic_model_kept():
    assert model_key("ПКА 10-1/1ПМ") == "ПKA1011ПM"
