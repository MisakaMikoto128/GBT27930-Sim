from charger.protocol_tables import FRAME_SPECS, FRAME_LENGTHS

EXPECTED_NAMES = {
    # core charging-flow messages (§11.1–§11.3)
    "CHM", "CRM", "BHM", "BRM",
    "CTS", "CML", "CRO", "BRO", "BCP",
    "BCL", "CCS", "BCS", "BSM", "BMV", "BMT", "BSP", "BST", "CST",
    # charge-end statistics (§11.4)
    "BSD", "CSD",
    # error reports (§11.5)
    "BEM", "CEM",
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
            assert 1 <= f.length <= 8, \
                f"{name}.{f.name} unsupported length {f.length}"


def test_no_field_overlap_within_frame():
    for name, spec in FRAME_SPECS.items():
        used = set()
        for f in spec:
            for b in range(f.byte_offset, f.byte_offset + f.length):
                assert b not in used, f"{name}.{f.name} overlaps byte {b}"
                used.add(b)


def test_single_frame_payloads_at_or_under_eight_bytes():
    """Frames ≤8 bytes ride a single CAN frame; >8 must use TP.BAM."""
    single_frame = {"CHM", "CRM", "BHM", "CTS", "CML",
                    "CRO", "BRO", "BCL", "CCS", "BSM", "BST",
                    "CST", "BSD", "CSD", "BEM", "CEM"}
    for name in single_frame:
        assert FRAME_LENGTHS[name] <= 8, f"{name} expected ≤8, got {FRAME_LENGTHS[name]}"


def test_multi_frame_payloads_over_eight():
    """BRM(49) / BCP(13) / BCS(9) / BSP(16) all exceed a single CAN frame."""
    for name in ("BRM", "BCP", "BCS", "BSP"):
        assert FRAME_LENGTHS[name] > 8, f"{name} expected >8, got {FRAME_LENGTHS[name]}"


def test_concrete_frame_lengths_match_standard():
    """Spot-check exact byte counts against GB/T 27930-2015 §11.x tables."""
    expected = {
        "CHM": 3, "CRM": 8, "BHM": 2, "BRM": 49, "CTS": 7, "CML": 8,
        "CRO": 1, "BRO": 1, "BCP": 13, "BCL": 5, "BCS": 9, "CCS": 7,
        "BSM": 7, "BSP": 16, "BST": 4, "CST": 4,
        "BSD": 7, "CSD": 8, "BEM": 4, "CEM": 4,
        # BMV / BMT are variable; FRAME_LENGTHS only carries the minimum.
        "BMV": 2, "BMT": 1,
    }
    for name, length in expected.items():
        assert FRAME_LENGTHS[name] == length, \
            f"{name} expected {length}, got {FRAME_LENGTHS[name]}"
