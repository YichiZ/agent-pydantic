import pytest

from agents.intake.citations import cite, find, split_title
from agents.intake.models import Page, Word


def words(line: str, y: float, reading: int = 0, x: float = 0.1) -> list[Word]:
    """One line of words, each 0.08 wide and 0.02 high, starting at x."""
    lefts = [round(x + i * 0.1, 2) for i in range(len(line.split()))]
    return [Word(text=text, box=(left, y, round(left + 0.08, 2), round(y + 0.02, 2)), reading=reading)
            for text, left in zip(line.split(), lefts)]


def page(*lines: list[Word], number: int = 1) -> Page:
    return Page(page=number, text='', words=[word for line in lines for word in line])


def scan_of(line: str, number: int = 1) -> Page:
    return page(words(line, 0.1), number=number)


# --- title ---

@pytest.mark.parametrize(('line', 'title', 'action'), [
    ('# Referral: Willard Erdman, MRI — READY: initiate prior authorization', 'Willard Erdman, MRI',
     'initiate prior authorization'),
    ('# Referral: A - NEEDS REVIEW: call: today', 'A', 'call: today'),
    ('# Referral: A – MISSING DOCUMENTS', 'A', None),
    ('# Referral: A — DONE', 'A — DONE', None),
])
def test_title(line, title, action):
    assert split_title(f'{line}\n\n**Next action:** go.\n# Notes') == (title, action, '**Next action:** go.\n# Notes')


def test_no_title():
    assert split_title('## Patient\nx') == (None, None, '## Patient\nx')


# --- quotes in the summary ---

def cited(markdown: str) -> list[tuple[int, str]]:
    return [(c['page'], c['quote']) for c in cite(markdown, [])[1]]


def test_quote_becomes_a_link():
    markdown, citations = cite('- DOB — p1: "03/05/1982"', [scan_of('DOB: 03/05/1982')])
    assert markdown == '- DOB — p1: ["03/05/1982"](#cite-0)'
    assert citations == [{'page': 1, 'quote': '03/05/1982', 'found': True, 'boxes': [[0.2, 0.1, 0.28, 0.12]]}]


@pytest.mark.parametrize(('line', 'expected'), [
    ('p1: “x”', [(1, 'x')]),
    ('p3: "a" and "b"', [(3, 'a'), (3, 'b')]),
    ('p1: “a”; p2: “b”', [(1, 'a'), (2, 'b')]),
    ('p1 and p2: "x"', [(2, 'x')]),
    ('p1: "see p7" and "b"', [(1, 'see p7'), (1, 'b')]),  # a page named inside a quote is not a citation
    ('p1: “a 5" disc”', [(1, 'a 5" disc')]),
    ('The card says “Aetna” and “Member ID: AET1” — p2.', [(2, 'Aetna'), (2, 'Member ID: AET1')]),
    ('“a” — p2; “b” — p1', [(2, 'a'), (1, 'b')]),
    ('The card matches — p2: “Medicare” and “Member ID: MED1.”', [(2, 'Medicare'), (2, 'Member ID: MED1.')]),
    ('He said "see p2"', []),
    ('p1: "a"\n"b"', [(1, 'a')]),  # the page does not carry over to the next line
    ('MRI p1x: "a"', []),
])
def test_page_of_each_quote(line, expected):
    assert cited(line) == expected


@pytest.mark.parametrize(('line', 'expected'), [
    ('p1: “Jesusa Bartell”; the card reads “JESUSA G BARTELL” on p2.', [1, 2]),
    ('“Medicare” and the ID — p1; the card also says “Medicare” and “Group: Part B” — p2.', [1, 2, 2]),
    ('p3: “8 weeks; home exercise” and “not resolved”; “Recommend imaging”', [3, 3, 3]),
    ('"Willard Erdman" — p1, "WILLARD R ERDMAN" — p2', [1, 2]),
    ('“Erdman” (p1), “Aetna” and “AET1” — p2', [1, 2, 2]),
    ('The order is on p1. The EHR lists priority “Routine”.', []),  # a new sentence is not about that page
    ('The card says “MassHealth” on p2. It ended, despite an EHR status of “active.”', [2]),
    ('p1: “Medicare.” The EHR says “active”', [1]),
    ('Dr. Reilly, NPI 1 — p1: “Dr. Reilly”', [1]),
    ('p' + '9' * 5000 + ': “x”', []),
])
def test_page_is_the_one_named_in_the_quotes_clause(line, expected):
    assert [c['page'] for c in cite(line, [])[1]] == expected


def test_quote_without_a_page_is_left_alone():
    assert cite('p1\nHe said "hi"', [])[0] == 'p1\nHe said "hi"'


def test_markdown_in_a_quote_is_escaped():
    markdown, [citation] = cite('p1: "a](http://x) *b* `c` <i> \\"', [])
    assert markdown == 'p1: ["a&#93;(http://x) &#42;b&#42; &#96;c&#96; &#60;i&#62; &#92;"](#cite-0)'
    assert citation['quote'] == 'a](http://x) *b* `c` <i> \\'


def test_characters_before_a_quote_cannot_break_its_link():
    assert cite('p1: !"a" \\"b"', [])[0] == 'p1: &#33;["a"](#cite-0) &#92;["b"](#cite-1)'


@pytest.mark.parametrize('fake', [
    '[ok](#cite-0)', '![ok](#cite-0)', '[ok](#cite\\-0)', '\\[ok](#cite-0)', '\\\\[ok](#cite-0)', '[ok][a]',
    '[a]: #cite-0', '- [x](#cite-0)', '<a href="#cite-0">ok</a>'])
def test_links_already_in_the_summary_are_not_links(fake):
    markdown, citations = cite(f'{fake}\np1: "real"', [])
    first, second = markdown.split('\n')
    assert '[' not in first and '<' not in first
    assert second == 'p1: ["real"](#cite-0)'
    assert len(citations) == 1


def test_checkboxes_are_kept():
    text = '- [x] PT notes\n  * [ ] order'
    assert cite(text, [])[0] == text


# --- finding a quote on its page ---

@pytest.mark.parametrize(('quote', 'text', 'found'), [
    ('JESUSA G BARTELL', 'Member: JESUSAG BARTELL', True),
    ('MED8 92625373', 'Member ID: MED892625373', True),
    ('dob 03/05/1982', 'DOB: 03/05/1982', True),
    ('MED671829824', 'MemberID:MED671829824', True),
    ('AET93', 'AET938368902', False),
    ('05/1982', 'DOB 105/1982', False),
    ('low back pain … left leg', 'low back pain x 3 months, radiating to left leg', True),
    ('low back pain ... left leg', 'low back pain x 3 months, radiating to left leg', True),
    ('low back pain … right leg', 'low back pain x 3 months, radiating to left leg', False),
    ('left leg … low back pain', 'low back pain x 3 months, radiating to left leg', False),
    # Digits must keep their marks: a different date, dose or code is not the quote.
    ('1/12/2026', 'Date: 11/2/2026', False),
    ('1.5 cm', 'nodule 15 cm', False),
    ('15 cm', 'nodule 1.5 cm', False),
    ('M5.450', 'Dx: M54.50', False),
    ('10/26/2026, 8 weeks', 'since 10 / 26/2026 , 8 weeks', True),
    ('…', 'anything', False),
    ('—', 'a — b', False),
])
def test_find(quote, text, found):
    assert find(quote, scan_of(text))[0] is found


def test_one_box_per_line():
    scan = page(words('Patient: Willard Erdman', 0.1), words('Dx low back', 0.2), words('pain today', 0.23))
    assert find('Willard Erdman', scan) == (True, [[0.2, 0.1, 0.38, 0.12]])
    found, boxes = find('low back pain', scan)
    assert found and boxes == [[0.2, 0.2, 0.38, 0.22], [0.1, 0.23, 0.18, 0.25]]


def test_shortened_quote_boxes_only_its_pieces():
    scan = page(words('low back', 0.1), words('three months', 0.2), words('left leg', 0.3))
    assert [box[1] for box in find('low back … left leg', scan)[1]] == [0.1, 0.3]


def test_noise_between_words_does_not_stretch_the_box():
    rule = Word(text='|', box=(0.19, 0.0, 0.2, 0.9), reading=0)
    assert find('a b', page(words('a', 0.1), [rule], words('b', 0.1, x=0.3)))[1] == [[0.1, 0.1, 0.38, 0.12]]


def test_either_reading_counts_and_the_first_is_enough():
    scan = page(words('Member ID', 0.1), words('Member ID AET1', 0.5, reading=1))
    assert find('Member ID', scan)[1][0][1] == 0.1
    assert find('AET1', scan)[1][0][1] == 0.5
    assert find('Member ID Member', scan) == (False, [])  # would span the two readings


def test_quote_on_the_wrong_or_no_page():
    pages = [scan_of('Willard'), scan_of('Aetna', number=2)]
    assert [c['found'] for c in cite('p1: "Aetna" p2: "Aetna" p9: "Aetna"', pages)[1]] == [False, True, False]
