import pandas as pd
import pytest

from auditpulse.clean.vendors import (
    build_vendors,
    clean_name,
    ids_with_unrelated_names,
    link_vendors,
    similar_names,
)


def payments(*rows):
    """Payment lines from (vendor ID, name, date), or with a system as a fourth value."""
    lines = pd.DataFrame(
        [(*row, "new" if row[2] >= "2024-10-01" else "old")[:4] for row in rows],
        columns=["vendor_id", "vendor_name", "paid_on", "system"],
    )
    lines["vendor_key"] = link_vendors(lines)
    return lines


@pytest.mark.parametrize(
    ("name", "cleaned"),
    [
        ("Rope Co., Inc.", "ROPE"),
        ("THE ROPE COMPANY", "ROPE"),
        ("S.P.L. Marine L.L.C.", "SPL MARINE"),
        ("Knot & Sons", "KNOT AND SONS"),
        ("O'Hara-Lee  Ltd", "OHARA LEE"),
        ("Cooper Incline", "COOPER INCLINE"),
        ("The Co.", "THE CO"),
        ("***", "***"),
    ],
)
def test_names_are_cleaned(name, cleaned):
    assert clean_name(pd.Series([name])).tolist() == [cleaned]


def test_a_vendor_with_a_new_id_keeps_its_first_payment_date():
    lines = payments(("77", "ROPE INC", "2024-11-02"), ("100", "Rope Co", "2018-03-01"))

    [vendor] = build_vendors(lines).to_dict("records")

    assert vendor == {
        "vendor_key": "port:100",
        "vendor_ids": '["100", "77"]',
        "names": '["ROPE INC", "Rope Co"]',
        "first_paid_on": "2018-03-01",
    }


def test_a_renamed_vendor_with_the_same_id_is_linked():
    lines = payments(("100", "Rope", "2018-03-01"), ("100", "Global Cordage", "2025-01-01"))

    assert lines["vendor_key"].nunique() == 1
    assert ids_with_unrelated_names(lines) == [
        {"vendor_id": "100", "names": ["GLOBAL CORDAGE", "ROPE"]}
    ]


def test_links_carry_through_a_chain_of_ids_and_names():
    lines = payments(
        ("100", "Rope", "2018-03-01"),
        ("100", "Cordage", "2019-03-01"),
        ("200", "Cordage", "2025-01-01"),
        ("200", "Global Cordage", "2025-02-01"),
        ("300", "Paint", "2025-02-01"),
    )

    assert lines["vendor_key"].tolist() == ["port:100"] * 4 + ["port:300"]


def test_people_who_share_a_base_id_stay_separate():
    lines = payments(("100", "Ana Lopez", "2025-01-01"), ("100.1", "Ben Wu", "2025-01-01"))

    assert lines["vendor_key"].nunique() == 2


def test_city_vendors_are_not_linked_to_port_vendors():
    lines = payments(("100", "Rope", "2025-01-01"), ("100", "Rope", "2025-01-01", "city"))

    assert lines["vendor_key"].tolist() == ["port:100", "city:100"]


def test_similar_names_are_listed_but_not_linked():
    lines = payments(
        ("100", "Harbor Rope Supply", "2018-03-01"),
        ("200", "Harbor Rope Supply Holdings", "2025-01-01"),
        ("300", "Harbor", "2018-03-01"),
        ("400", "Harbor Paint", "2025-01-01"),
    )

    assert lines["vendor_key"].nunique() == 4
    assert similar_names(lines) == [
        {
            "vendor_key": "port:200",
            "name": "HARBOR ROPE SUPPLY HOLDINGS",
            "similar_to": "port:100",
            "similar_name": "HARBOR ROPE SUPPLY",
        }
    ]
