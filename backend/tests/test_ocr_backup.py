"""The backup reader steps in only where Tesseract reads little or nothing. All names here are made up."""
import pytest

from backend import ocr_backup, trademark_papers

GOOD = "Legal Name Trade Name Constitution of Business Address Sample Street Near Clock Tower Pune Maharashtra India"


def line(text, left, top, right, bottom):
    return {"text": text, "box": [left, top, right, bottom], "words": []}


def test_lines_level_with_each_other_read_as_one():
    found = [line("ASHA EXAMPLE", 300, 101, 500, 131), line("Legal Name :", 40, 100, 200, 130),
             line("Pune", 40, 160, 120, 190)]
    assert ocr_backup.as_text(found) == "Legal Name :  ASHA EXAMPLE\nPune"


def test_only_a_poor_reading_is_replaced_and_only_by_a_fuller_one(monkeypatch):
    asked = []

    def read(pictures):
        asked.extend(pictures)
        return [[line(GOOD, 0, 0, 900, 30)] if p == "blurred" else [] for p in pictures]

    monkeypatch.setattr(ocr_backup, "read", read)
    assert ocr_backup.improve(["clear", "blurred", "blank"], [GOOD + " as read", "~~ l1l", ""]) == [GOOD + " as read", GOOD, ""]
    assert asked == ["blurred", "blank"]


@pytest.mark.parametrize("first, second, kind, kept", [
    (2, 5, "gst", "second"),          # half a certificate from a shadowed photo
    (5, 5, "gst", "second"),          # level: the second reading
    (7, 3, "tm_form", "first"),       # a full form, which the second reader follows less well
    (3, 3, "aadhaar", "first"),       # level on a card: the block by block reading
    (0, 0, "gst", None),
])
def test_a_photo_keeps_the_reading_that_gives_more_details(monkeypatch, first, second, kind, kept):
    found = {"first": first, "second": second}
    keys = [key for key, _ in trademark_papers.FIELDS]
    monkeypatch.setattr(trademark_papers, "text_of", lambda name, raw: ("first", None))
    monkeypatch.setattr(trademark_papers, "_second_reading", lambda name, raw: "second")
    monkeypatch.setattr(trademark_papers, "read_one", lambda name, text, raw, sources=None: {
        "kind": kind, "dated": "", "values": {key: f"{text} reading" for key in keys[:found[text]]}})
    fields = trademark_papers.read_all([("photo.jpg", b"")])["fields"]
    assert {f["value"] for f in fields if f["key"] != "place"} == ({f"{kept} reading"} if kept else set())


@pytest.mark.parametrize("printed", ["Class : 35", "Class = 35", "Class  35"])
def test_the_class_is_found_however_a_scan_reads_the_colon(printed):
    form = f"FORM TM-1\nApplication for registration of a trade mark\n{printed}\nMark : KAVERI"
    assert trademark_papers._tm_form(form).get("class_no") == "35"


@pytest.mark.parametrize("line_read, pieces", [
    ("Business12,Pune411001", ["Business", "12,", "Pune", "41", "1", "001"]),       # a number cut at each "1"
    ("Business12,Pune411001", ["Business", "12,", "Pune", "41", "00"]),             # a digit lost in the pieces
    ("Business 12,Pune 411001", ["Business", "1", "2,", "Pune", "411001"]),
])
def test_spaces_are_put_in_without_changing_or_cutting_a_number(line_read, pieces):
    spans = [(piece, i / 10, i / 10 + 0.05) for i, piece in enumerate(pieces)]
    assert " ".join(word for word, _, _ in ocr_backup._spaced(line_read, spans)) == "Business 12, Pune 411001"


def test_without_the_engine_the_first_reading_stands(monkeypatch):
    monkeypatch.setattr(ocr_backup, "available", lambda: False)
    assert ocr_backup.one(b"not even a picture", "~~") == "~~"
    assert trademark_papers._second_reading("card.jpg", b"x") == ""


def test_a_picture_that_cannot_be_opened_keeps_the_first_reading(monkeypatch):
    monkeypatch.setattr(ocr_backup, "available", lambda: True)
    assert ocr_backup.one(b"not a picture", "~~") == "~~"


def test_the_trademark_reader_asks_again_when_nothing_could_be_made_of_a_photo(monkeypatch):
    monkeypatch.setattr(trademark_papers, "text_of", lambda name, raw: ("smudge words that mean nothing at all", None))
    monkeypatch.setattr(trademark_papers, "_second_reading", lambda name, raw: (
        "FORM TM-1\nTHE TRADE MARKS ACT, 1999\nClass : 35\nMark : K. R. EXAMPLE\n"))
    result = trademark_papers.read_all([("tm.jpg", b"x")])
    assert {f["key"]: f["value"] for f in result["fields"]} == {"mark": "K. R. EXAMPLE", "class_no": "35"}
    assert result["files"][0]["note"] == ""


def test_the_real_engine_reads_a_tilted_shadowed_page():
    pytest.importorskip("rapidocr_onnxruntime")          # installed by the Dockerfile
    from PIL import Image, ImageDraw, ImageFont
    page = Image.new("L", (1000, 320), 225)
    draw = ImageDraw.Draw(page)
    for number, words in enumerate(["Legal Name : ASHA RAMAN EXAMPLE", "Trade Name : KAVERI SAMPLE TRADERS"]):
        draw.text((60, 80 + 80 * number), words, font=ImageFont.load_default(size=34), fill=60)
    text = ocr_backup.one(page.rotate(5, expand=True, fillcolor=170), "")
    assert "ASHA RAMAN EXAMPLE" in text and "KAVERI SAMPLE TRADERS" in text
