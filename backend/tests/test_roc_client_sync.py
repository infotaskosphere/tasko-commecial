from backend.roc_sphere import _client_entity_category as cat

def test_clients_in_any_spelling_reach_roc_sphere():
    assert cat({"client_type": "pvt_ltd"}) == "private"
    assert cat({"client_type": "Private Limited"}) == "private"
    assert cat({"client_type": "Public Limited Company"}) == "public"
    assert cat({"client_type": "LLP"}) == "llp"
    assert cat({"client_type": "", "company_name": "Acme Foods Pvt. Ltd."}) == "private"
    assert cat({"client_type": "other", "company_name": "Zed Ventures LLP"}) == "llp"
    assert cat({"client_type": None, "company_name": "X", "cin": "U12345GJ2020PTC123456"}) == "private"
    assert cat({"client_type": "individual", "company_name": "Ramesh Shah"}) is None
    assert cat({"client_type": "proprietorship", "company_name": "Shah Traders"}) is None


def test_cin_or_llpin_is_conclusive_whatever_the_type():
    assert cat({"client_type": "individual", "company_name": "X", "cin": "U74999GJ2020PTC123456"}) == "private"
    assert cat({"client_type": "", "company_name": "X", "company_cin": "L17110MH1973PLC019786"}) == "public"
    assert cat({"client_type": "", "company_name": "X", "cin": "U85300GJ2015NPL083456"}) == "section_8"
    assert cat({"client_type": "", "company_name": "X (OPC) Pvt Ltd", "cin": "U74999GJ2020PTC123456"}) == "opc"
    assert cat({"client_type": "pvt_ltd", "company_name": "X", "llpin": "AAB-1234"}) == "llp"
    assert cat({"client_type": "", "company_name": "X", "cin": "AAB-1234"}) == "llp"
    assert cat({"client_type": "", "company_name": "X", "cin": "NA"}) is None
    assert cat({"client_type": "", "company_name": "X", "master_data": {"cin": "U74999GJ2020PTC123456"}}) == "private"
