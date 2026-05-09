from charger.protocol_tables import FRAME_SPECS, FRAME_LENGTHS

EXPECTED_NAMES = {
    "CHM", "CRM", "BHM", "BRM",
    "CTS", "CML", "CRO", "BRO", "BCP",
    "BCL", "CCS", "BCS", "BST", "CST",
}


def test_all_frame_names_present():
    assert set(FRAME_SPECS.keys()) == EXPECTED_NAMES
    assert set(FRAME_LENGTHS.keys()) == EXPECTED_NAMES


def test_field_offsets_within_payload():
    for name, spec in FRAME_SPECS.items():
        plen = FRAME_LENGTHS[name]
        for f in spec:
            assert f.byte_offset + f.length <= plen, \
                f"{name}.{f.name}: offset+length > {plen}"


def test_field_lengths_supported():
    for name, spec in FRAME_SPECS.items():
        for f in spec:
            assert f.length in (1, 2, 4), \
                f"{name}.{f.name} unsupported length {f.length}"


def test_no_field_overlap_within_frame():
    for name, spec in FRAME_SPECS.items():
        used = set()
        for f in spec:
            for b in range(f.byte_offset, f.byte_offset + f.length):
                assert b not in used, f"{name}.{f.name} overlaps byte {b}"
                used.add(b)


def test_single_frame_payloads_eight_bytes():
    single_frame = {"CHM", "CRM", "BHM", "CTS", "CML",
                    "CRO", "BRO", "BCL", "CCS", "BCS", "BST", "CST"}
    for name in single_frame:
        assert FRAME_LENGTHS[name] == 8, f"{name} is single-frame, expected 8"


def test_multi_frame_payloads_over_eight():
    assert FRAME_LENGTHS["BRM"] > 8
    assert FRAME_LENGTHS["BCP"] > 8
