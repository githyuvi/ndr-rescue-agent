import pytest

from app.domain.remark import parcel_is_gone


@pytest.mark.parametrize(
    "remark",
    [
        "parcel lost",
        "Shipment damaged at hub",
        "box was found broken",
        "lost in transit",
        "stolen from the van",
        "damaged",
        "saman toot gaya",
        "पार्सल खो गया",
        "பார்சல் சேதம் அடைந்தது",
    ],
)
def test_a_lost_damaged_or_stolen_parcel_is_seen(remark):
    assert parcel_is_gone(remark)


@pytest.mark.parametrize(
    "remark",
    [
        None,
        "",
        "customer not reachable",
        "lift broken, rider could not go up",
        "rider lost the way",
        "address incomplete, landmark missing",
        "customer refused the parcel",
        "phone switched off, order not delivered",
    ],
)
def test_other_trouble_is_not(remark):
    assert not parcel_is_gone(remark)
