"""Work out which vendor records belong to the same vendor.

The port changed systems in 2024 and some vendors got new IDs. Two records are linked when they
share a vendor ID or a cleaned name. Names that are only similar are never linked, but they are
listed for a person to review.
"""

import json

import pandas as pd

COMPANY_WORDS = (
    "INC INCORPORATED LLC LLP LP LTD LIMITED CO COMPANY CORP CORPORATION THE"  # ignored in names
).split()
SHORTEST_SIMILAR_NAME = 12


def clean_name(names: pd.Series) -> pd.Series:
    """Drop case, punctuation and company endings, so `Rope Co., Inc.` equals `ROPE`."""
    plain = (
        names.str.upper()
        .str.replace("&", " AND ")
        .str.replace(r"['.]", "", regex=True)
        .str.replace(r"[^A-Z0-9]+", " ", regex=True)
        .str.strip()
    )
    short = (
        plain.str.replace(rf"\b(?:{'|'.join(COMPANY_WORDS)})\b", " ", regex=True)
        .str.replace(r" +", " ", regex=True)
        .str.strip()
    )
    return short.where(short != "", plain).where(plain != "", names)


def link_vendors(lines: pd.DataFrame) -> pd.Series:
    """Return the vendor key of each line.

    The key is the vendor's earliest-paid ID, so it stays the same when new IDs are added. City
    system vendors use other ID numbers, so they are only linked to each other.
    """
    group = lines["system"].where(lines["system"] == "city", "port")
    records = (
        pd.DataFrame(
            {
                "id": group + ":" + lines["vendor_id"],
                "name": group + ":" + clean_name(lines["vendor_name"]),
                "paid_on": lines["paid_on"],
            }
        )
        .groupby(["id", "name"], as_index=False)["paid_on"]
        .min()
        .sort_values(["paid_on", "id", "name"])
    )

    parent: dict[tuple[str, str], tuple[str, str]] = {}

    def root(node: tuple[str, str]) -> tuple[str, str]:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for vendor_id, name in zip(records["id"], records["name"], strict=True):
        parent[root(("name", name))] = root(("id", vendor_id))

    key_of_group: dict[tuple[str, str], str] = {}
    key_of_id: dict[str, str] = {}
    for vendor_id in records["id"]:
        key_of_id[vendor_id] = key_of_group.setdefault(root(("id", vendor_id)), vendor_id)
    return (group + ":" + lines["vendor_id"]).map(key_of_id)


def build_vendors(lines: pd.DataFrame) -> pd.DataFrame:
    def as_json(values: pd.Series) -> str:
        return json.dumps(sorted(values.unique()))

    records = lines.groupby(["vendor_key", "vendor_id", "vendor_name"], as_index=False)
    return (
        records["paid_on"]
        .min()
        .groupby("vendor_key", as_index=False)
        .agg(
            vendor_ids=("vendor_id", as_json),
            names=("vendor_name", as_json),
            first_paid_on=("paid_on", "min"),
        )
    )


def similar_names(lines: pd.DataFrame) -> list[dict[str, str]]:
    """List vendors new to the new system whose name starts with an older vendor's name."""
    port = lines[lines["system"] != "city"]
    first_system = port.sort_values("paid_on").drop_duplicates("vendor_key")
    started_new = set(first_system.loc[first_system["system"] == "new", "vendor_key"])

    named = port[["vendor_key", "vendor_name"]].drop_duplicates()
    named = named.assign(name=clean_name(named["vendor_name"])).drop_duplicates(
        ["vendor_key", "name"]
    )
    is_new = named["vendor_key"].isin(started_new)
    older = dict(zip(named.loc[~is_new, "name"], named.loc[~is_new, "vendor_key"], strict=True))

    pairs = {}
    for key, name in zip(named.loc[is_new, "vendor_key"], named.loc[is_new, "name"], strict=True):
        for length in range(len(name) - 1, SHORTEST_SIMILAR_NAME - 1, -1):
            if name[:length] in older:
                other = older[name[:length]]
                pairs[key, other] = {
                    "vendor_key": key,
                    "name": name,
                    "similar_to": other,
                    "similar_name": name[:length],
                }
                break
    return list(pairs.values())


def ids_with_unrelated_names(lines: pd.DataFrame) -> list[dict]:
    """List vendor IDs used with names that have no word in common, often a renamed company."""
    port = lines.loc[lines["system"] != "city", ["vendor_id", "vendor_name"]].drop_duplicates()
    port = port.assign(name=clean_name(port["vendor_name"]))
    found = []
    for vendor_id, names in port.groupby("vendor_id")["name"].unique().items():
        words = [set(name.split()) for name in names]
        if any(not (a & b) for i, a in enumerate(words) for b in words[i + 1 :]):
            found.append({"vendor_id": vendor_id, "names": sorted(names)})
    return found
