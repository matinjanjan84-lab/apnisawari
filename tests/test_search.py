"""Car search: free-text matching across make, model and year."""
import pytest


@pytest.mark.parametrize("text", [
    "suzuki alto",            # make + model
    "suzuki alto 2023",       # make + model + year
    "alto suzuki",            # any order
    "ALTO",                   # case-insensitive
    "2023",                   # year only
    "  suzuki   alto  ",      # extra spaces
])
def test_multi_word_queries_find_the_car(guest, text):
    assert "Alto VXL" in guest.get("/cars", params={"q": text}).text


@pytest.mark.parametrize("text", ["suzuki alto 2019", "toyota alto", "mehran"])
def test_every_word_must_match(guest, text):
    page = guest.get("/cars", params={"q": text}).text
    assert "Alto VXL" not in page


def test_search_combines_with_city_and_dates(guest):
    page = guest.get("/cars", params={"city": "Lahore", "q": "suzuki alto 2023",
                                      "start_date": "2030-01-01", "end_date": "2030-01-03"}).text
    assert "Alto VXL" in page
    assert "Civic" not in page
