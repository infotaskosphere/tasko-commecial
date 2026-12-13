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
