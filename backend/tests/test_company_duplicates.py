from backend.company_duplicates import duplicate_reason

# Made-up companies and tax numbers
SAVED = [
    {"id": "a", "name": "Alpha Beta And Associates", "gstin": "", "pan": "AAAPA1111A"},
    {"id": "b", "name": "GAMMA SERVICES LLP", "gstin": "", "pan": ""},
    {"id": "c", "name": "Delta Ventures Private Limited", "gstin": "99BBBBB2222B1Z1", "pan": "BBBBB2222B"},
]


def refused(**new):
    return duplicate_reason(new, SAVED) is not None


def test_same_tax_identity_is_refused_whatever_the_name():
    assert refused(name="Other", gstin="99bbbbb2222b1z1")
    assert refused(name="Other", pan="AAAPA1111A")


def test_same_name_is_refused_unless_tax_numbers_tell_them_apart():
    assert refused(name="Alpha Beta & Associates")
    assert refused(name="gamma services llp", pan="CCCCC3333C")  # the saved one has no number
    assert refused(name="Delta Ventures Pvt. Ltd.")
    assert not refused(name="Alpha Beta and Associates", pan="DDDDD4444D")


def test_another_state_registration_and_a_new_company_are_allowed():
    assert not refused(name="Delta Ventures Private Limited", gstin="98BBBBB2222B1Z2")
    assert not refused(name="New Firm", pan="CCCCC3333C")
    assert duplicate_reason(SAVED[2], SAVED) is None  # saving itself
