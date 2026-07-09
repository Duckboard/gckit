import pytest

from gckit.mandate_map import load_mandate_map


def test_load_mandate_map_basic(tmp_path):
    csv_path = tmp_path / "mandate_map.csv"
    csv_path.write_text(
        "Account Ref,Mandate ID,Customer Name,Email,CC Email\n"
        "ABC001,MD0001AAAA,ABC Distributors Ltd,accounts@example.com,\n"
        "DEF002,MD0002BBBB,Def Hospitality,finance@example.com,manager@example.com\n",
        encoding="utf-8",
    )

    mandates = load_mandate_map(csv_path)

    assert set(mandates) == {"ABC001", "DEF002"}
    assert mandates["ABC001"].mandate_id == "MD0001AAAA"
    assert mandates["DEF002"].cc_email == "manager@example.com"


def test_load_mandate_map_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_mandate_map(tmp_path / "nope.csv")


def test_load_mandate_map_skips_blank_account_ref(tmp_path):
    csv_path = tmp_path / "mandate_map.csv"
    csv_path.write_text(
        "Account Ref,Mandate ID,Customer Name\n"
        ",MD0001AAAA,Nobody\n"
        "ABC001,MD0002BBBB,Somebody\n",
        encoding="utf-8",
    )
    mandates = load_mandate_map(csv_path)
    assert set(mandates) == {"ABC001"}
