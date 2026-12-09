import json

import pytest
from species_data import SpeciesRecord, compute_pool_sizes
from species_pinned_metadata import (
    PINNED_METADATA_FORMAT,
    PinnedSpeciesMetadataError,
    PinnedSpeciesRecord,
    build_pinned_species_metadata,
    load_pinned_species_metadata,
    pinned_species_pool_sizes,
    validate_pinned_species_metadata,
)


def _record(
    name: str,
    *,
    csv_class: str = "Aves",
    iucn_status: str = "LC",
    bucket: str | None = "birds",
    threatened: bool = False,
    endemic: bool = False,
    range_km2: float | None = 10.0,
) -> SpeciesRecord:
    return SpeciesRecord(
        scientific_name=name,
        csv_class=csv_class,
        iucn_status=iucn_status,
        range_km2=range_km2,
        bucket=bucket,
        threatened=threatened,
        endemic=endemic,
    )


def _sample_records() -> list[SpeciesRecord]:
    return [
        _record("Aves one", iucn_status="EN", bucket="birds", threatened=True, endemic=True),
        _record(
            "Mammalia one",
            csv_class="Mammalia",
            iucn_status="LC",
            bucket="mammals",
            endemic=False,
        ),
        _record(
            "Unmapped one",
            csv_class="Actinopteri-ish",
            iucn_status="LC",
            bucket=None,
            range_km2=None,
        ),
    ]


def _source_sha256s() -> dict[str, str]:
    return {"speciesCsv": "a" * 64, "endemicCsv": "b" * 64}


def test_build_round_trip(tmp_path):
    document = build_pinned_species_metadata(
        _sample_records(),
        version="species-metadata-20261203",
        source_sha256s=_source_sha256s(),
    )
    assert document["format"] == PINNED_METADATA_FORMAT
    assert document["version"] == "species-metadata-20261203"
    assert document["summary"]["totalSpecies"] == 3
    assert document["summary"]["countsByBucket"]["birds"] == 1
    assert document["summary"]["countsByBucket"]["mammals"] == 1

    path = tmp_path / "pinned-species-metadata.json"
    path.write_text(json.dumps(document), encoding="utf-8")

    loaded_document, records = load_pinned_species_metadata(path)
    assert loaded_document == document
    assert len(records) == 3
    assert all(isinstance(record, PinnedSpeciesRecord) for record in records)

    endemic_names = {record.scientific_name for record in records if record.endemic}
    assert endemic_names == {"Aves one"}

    unmapped = next(r for r in records if r.scientific_name == "Unmapped one")
    assert unmapped.bucket is None
    assert unmapped.range_km2 == 0.0  # None range coerces to 0.0, never null


def test_load_missing_file_raises_actionable_error(tmp_path):
    missing = tmp_path / "does-not-exist.json"
    with pytest.raises(FileNotFoundError, match="build_pinned_species_metadata"):
        load_pinned_species_metadata(missing)


def test_validate_rejects_wrong_format():
    document = build_pinned_species_metadata(
        _sample_records(), version="v1", source_sha256s=_source_sha256s()
    )
    document["format"] = "something-else"
    with pytest.raises(PinnedSpeciesMetadataError, match="format"):
        validate_pinned_species_metadata(document)


def test_validate_rejects_duplicate_species_id():
    document = build_pinned_species_metadata(
        _sample_records(), version="v1", source_sha256s=_source_sha256s()
    )
    document["rows"].append(document["rows"][0])
    with pytest.raises(PinnedSpeciesMetadataError):
        validate_pinned_species_metadata(document)


def test_validate_rejects_row_count_mismatch():
    document = build_pinned_species_metadata(
        _sample_records(), version="v1", source_sha256s=_source_sha256s()
    )
    document["rows"][0] = document["rows"][0][:-1]  # drop the last column
    with pytest.raises(PinnedSpeciesMetadataError):
        validate_pinned_species_metadata(document)


def test_validate_rejects_summary_mismatch():
    document = build_pinned_species_metadata(
        _sample_records(), version="v1", source_sha256s=_source_sha256s()
    )
    document["summary"]["totalSpecies"] += 1
    with pytest.raises(PinnedSpeciesMetadataError, match="summary"):
        validate_pinned_species_metadata(document)


def test_build_requires_version_and_records():
    with pytest.raises(PinnedSpeciesMetadataError):
        build_pinned_species_metadata([], version="v1", source_sha256s=_source_sha256s())
    with pytest.raises(PinnedSpeciesMetadataError):
        build_pinned_species_metadata(
            _sample_records(), version="", source_sha256s=_source_sha256s()
        )
    with pytest.raises(PinnedSpeciesMetadataError):
        build_pinned_species_metadata(_sample_records(), version="v1", source_sha256s={})


def test_pool_sizes_match_species_data_compute_pool_sizes():
    records = _sample_records()
    expected = compute_pool_sizes(records)

    document = build_pinned_species_metadata(
        records, version="v1", source_sha256s=_source_sha256s()
    )
    _, pinned_records = load_pinned_species_metadata_from_document(document)
    actual = pinned_species_pool_sizes(pinned_records)

    assert actual.total_non_fish == expected.total_non_fish
    assert actual.threatened_total == expected.threatened_total
    assert actual.by_bucket == expected.by_bucket


def load_pinned_species_metadata_from_document(document):
    """Round-trip a document through validate + row parsing without a file."""
    validate_pinned_species_metadata(document)
    records = [
        PinnedSpeciesRecord(
            species_id=row[0],
            scientific_name=row[1],
            bucket=row[2],
            iucn_status=row[3],
            threatened=row[4],
            endemic=row[5],
            range_km2=row[6],
        )
        for row in document["rows"]
    ]
    return document, records
