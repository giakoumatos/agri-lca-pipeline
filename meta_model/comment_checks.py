"""
Every comment of a dataset, read the way a reviewer reads it.

The cells: the meta sheet's prose (generalComment, the technology, time,
geography, allocation and sampling texts, the included activities), and the
comments of the exchanges (with their uncertainty and production volume
comments), the properties and the parameters.

  text repeated in a comment          a sentence written twice in one cell --
                                      the repeat removed and logged
  text repeated in other words        a sentence saying nothing another
                                      sentence of the cell does not ("the
                                      SALCA heavy metals model is followed"
                                      after the sentence citing it) --
                                      removed and logged
  text repeated in another comment    the same across the meta sheet's fields
                                      (the included activities aside): taken
                                      out of the general comment, else of the
                                      later field, and logged
  possible misspelling in a comment   a word in no dictionary (English, the
                                      Master Data's names, the dataset's own
                                      names, config/spelling_words.txt), or a
                                      word written twice ("the the")
  calculation in a comment does       "a x b = c" in a comment that does not
  not add up                          come out at c
  figure in the comment differs       a figure in the exchange's own unit a little
  from the amount                     off its amount: beyond its rounding,
                                      within 10 %
  comment says zero, the amount       "no N2O", "is zero" for a flow whose
  is not                              amount is not 0
  comment cites a source it does      "the report", "the study" with no author
  not name                            and year, and no published source
  exchange without a comment          an exchange whose amount nothing explains
                                      (checklist 75: the comment explains how
                                      the amount was obtained)

A comment is addressed by its cell (CELL_PREFIX): the sheet and column, and
the row by its flow -- exchanges by name and compartment, properties by
product and property, parameters by name.  An answer is one replacement per
pair, "old -> new; old -> new", made in that cell only (whole words or whole
figures), the whole new text, or "keep".  It is kept in the review workbook
and made again on every run: a replacement whose old text is no longer there
is done already.
"""

import os
import re
import functools

import pandas as pd

KIND_REPEATED = 'text repeated in a comment'
KIND_RESTATED = 'text repeated in other words'
KIND_RESTATED_ACROSS = 'text repeated in another comment'
KIND_GARBLED = 'garbled characters in a comment'
KIND_FULL_STOP = 'prose without a final full stop'
KIND_SPELLING = 'possible misspelling in a comment'
KIND_CALCULATION = 'calculation in a comment does not add up'
KIND_FIGURE = 'figure in the comment differs from the amount'
KIND_ZERO = 'comment says zero, the amount is not'
KIND_SOURCE = 'comment cites a source it does not name'
KIND_NO_COMMENT = 'exchange without a comment'

# Answered by a replacement in the cell, kept and made again on every run.
ANSWER_KINDS = (KIND_SPELLING, KIND_CALCULATION, KIND_FIGURE, KIND_ZERO, KIND_SOURCE)
# The reviewer's to settle, not the data provider's.
INTERNAL_KINDS = (KIND_REPEATED, KIND_RESTATED, KIND_RESTATED_ACROSS, KIND_GARBLED,
                  KIND_FULL_STOP, KIND_SPELLING)

ROW_FIGURES = '69 (Checks)'                  # the amount justified in the comment
ROW_COMMENT = '75 (Checks) / 16 (agri)'      # the comment explains the amount
ROW_SOURCE = '57 (Checks) / 80 (Checks)'     # the literature source cited

CELL_PREFIX = 'comment cell:'
# A part's figure in the comment of a flow merged from several rows.
_PART_FIGURE_RE = re.compile(r'\bPart \d+ \([^)]*\)'
                             # The value a correction replaced, as its comment keeps it
                             # ("Master Data value (the dataset had 0.84 kg)").
                             r'|\(the dataset had [^)]*\)')
_SEP = ' :: '
KEEP = 'keep'

HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = HERE
while not os.path.isfile(os.path.join(_ROOT, 'config_new_datasets.py')) and \
        os.path.dirname(_ROOT) != _ROOT:
    _ROOT = os.path.dirname(_ROOT)
# Words the spelling check accepts beyond the dictionary: terms of the trade
# and of ecoinvent ("ecoinvent", "rainfed", "fertigation").  One per line;
# extend it when a correct word is flagged.
WORDS_FILE = os.path.join(_ROOT, 'config', 'spelling_words.txt')

# The meta sheet's prose columns.
META_TEXT_COLUMNS = ('includedActivitiesStart', 'includedActivitiesEnd', 'generalComment',
                     'geographyComment', 'technologyComment', 'timePeriodComment',
                     'allocationComment', 'modellingAndValidation_samplingProcedure',
                     'modellingAndValidation_extrapolations')
COMMENT_COLUMNS = {'exchanges': ('comment', 'uncertainty comment', 'PV_comment'),
                   'properties': ('comment',),
                   'parameters': ('comment',)}


def _text(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    text = str(value).strip()
    return '' if text.lower() == 'nan' else text


def _number(value):
    try:
        number = float(str(value).replace(',', '.'))
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


# ── Cells ───────────────────────────────────────────────────────────────────

class Cell:
    """One comment or prose cell: where it is, and its text."""
    __slots__ = ('address', 'sheet', 'index', 'column', 'text', 'activity', 'row')

    def __init__(self, address, sheet, index, column, text, activity, row):
        self.address, self.sheet, self.index, self.column = address, sheet, index, column
        self.text, self.activity, self.row = text, activity, row


def _placement(row) -> str:
    compartment = _text(row.get('compartment'))
    return f'{compartment} / {_text(row.get("subcompartment"))}' if compartment else ''


def _row_key(sheet: str, row) -> str:
    """The row a comment belongs to, as the address names it."""
    if sheet == 'exchanges':
        place = _placement(row)
        return _text(row.get('name')) + (_SEP + place if place else '')
    if sheet == 'properties':
        return _text(row.get('name')) + _SEP + _text(row.get('propertyName'))
    return _text(row.get('variableName')) or _text(row.get('name'))


def cells(sheets: dict, first_activity: str = '') -> list:
    """Every comment and prose cell with text, in sheet order."""
    found = []
    meta = sheets.get('meta')
    if meta is not None and not meta.empty:
        for index, row in meta.iterrows():
            activity = _text(row.get('activityName')) or first_activity
            for column in META_TEXT_COLUMNS:
                text = _text(row.get(column)) if column in meta.columns else ''
                if text:
                    found.append(Cell(f'{CELL_PREFIX}meta.{column}', 'meta', index, column,
                                      text, activity, row))
    for sheet, columns in COMMENT_COLUMNS.items():
        frame = sheets.get(sheet)
        if frame is None or frame.empty or 'name' not in frame.columns and sheet != 'parameters':
            continue
        seen: dict = {}
        for index, row in frame.iterrows():
            key = _row_key(sheet, row)
            if not key:
                continue
            activity = _text(row.get('activityName')) or first_activity
            seen[(activity, key)] = seen.get((activity, key), 0) + 1
            nth = seen[(activity, key)]
            for column in columns:
                text = _text(row.get(column)) if column in frame.columns else ''
                if text:
                    found.append(Cell(f'{CELL_PREFIX}{sheet}.{column}{_SEP}{key}', sheet, index,
                                      column, text, activity, row))
                    found[-1].address += f' #{nth}' if nth > 1 else ''
        # The first of several rows of one name is "#1" once the others are known.
        repeated = {k for k, n in seen.items() if n > 1}
        for cell in found:
            if cell.sheet == sheet and (cell.activity, _row_key(sheet, cell.row)) in repeated \
                    and not re.search(r' #\d+$', cell.address):
                cell.address += ' #1'
    return found


def parse_address(column: str) -> tuple | None:
    """(sheet, column, row key, nth) of a comment cell's address, or None."""
    if not str(column).startswith(CELL_PREFIX):
        return None
    rest = str(column)[len(CELL_PREFIX):]
    nth = None
    match = re.search(r' #(\d+)$', rest)
    if match:
        nth, rest = int(match.group(1)), rest[:match.start()]
    where, _, key = rest.partition(_SEP)
    sheet, _, cell_column = where.partition('.')
    return sheet, cell_column, key, nth


def describe(column: str) -> str:
    """A comment cell as a reader names it: 'the comment on "Nitrate" to
    ground water'."""
    parsed = parse_address(column)
    if not parsed:
        return str(column)
    sheet, cell_column, key, _nth = parsed
    if sheet == 'meta':
        words = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', cell_column.split('_')[-1]).lower()
        return f'the {words}'
    what = 'comment' if cell_column == 'comment' else cell_column.lower()
    if sheet == 'exchanges':
        name, _, place = key.partition(_SEP)
        return f'the {what} on "{name}"' + (f' {place_words(place)}' if place else '')
    if sheet == 'properties':
        name, _, prop = key.partition(_SEP)
        return f'the {what} on the {prop} of "{name}"'
    return f'the {what} on the parameter "{key}"'


# Subcompartments that add nothing a reader needs to the compartment.
_PLAIN_AIR = ('non-urban air or from high stacks', 'urban air close to ground', 'unspecified',
              'lower stratosphere + upper troposphere', 'indoor')


def place_words(place: str) -> str:
    """'water / ground-' as a reader says it: 'to ground water'; '' for a
    resource or a place that does not read."""
    compartment, _, sub = (p.strip() for p in str(place).partition('/'))
    if not compartment or compartment == 'natural resource':
        return ''
    if compartment == 'air' or not sub or sub in _PLAIN_AIR:
        return f'to {compartment}'
    if sub.startswith('ground-'):
        return 'to ground water' + (' (long-term)' if 'long-term' in sub else '')
    if compartment == 'soil':
        return 'to ' + {'agricultural': 'agricultural soil', 'forestry': 'forest soil',
                        'industrial': 'industrial soil'}.get(sub, f'soil ({sub})')
    return f'to {sub}'


def _targets(sheets: dict, column: str, activity: str = '') -> list:
    """[(frame, index, column)] of the cells an address names."""
    parsed = parse_address(column)
    if not parsed:
        return []
    sheet, cell_column, key, nth = parsed
    frame = sheets.get(sheet)
    if frame is None or frame.empty or cell_column not in frame.columns:
        return []
    if sheet == 'meta':
        rows = [i for i, r in frame.iterrows()
                if not activity or _text(r.get('activityName')) in ('', activity)]
        return [(frame, rows[0], cell_column)] if rows else []
    rows = [i for i, r in frame.iterrows()
            if _row_key(sheet, r) == key
            and (not activity or 'activityName' not in frame.columns
                 or _text(r.get('activityName')) == activity)]
    if not rows and activity:
        rows = [i for i, r in frame.iterrows() if _row_key(sheet, r) == key]
    if nth is not None:
        rows = rows[nth - 1:nth]
    return [(frame, i, cell_column) for i in rows]


def _replace(text: str, old: str, new: str) -> str:
    """`old` replaced by `new` where it stands on its own -- a whole word, a
    whole figure -- never inside another word or number."""
    pattern = r'(?<![\w.])' + re.escape(old) + r'(?![\w])'
    if re.match(r'[\d.]', old[-1:] or ''):
        pattern = r'(?<![\w.])' + re.escape(old) + r'(?![\w]|\.\d)'
    return re.sub(pattern, lambda _m: new, text)


def replacements(answer: str):
    """[(old, new)] of an answer of "old -> new" pairs; None when it has no
    arrow (it is then the whole new text), [] when its pairs do not read.
    Pairs are separated by a line break or by the last ";" before the next
    "old" -- the old text of a single pair may hold ";" itself ("p. 38;")."""
    if not re.search(r'->|→', answer):
        return None
    parts = re.split(r'\s*(?:->|→)\s*', answer)
    olds, news = [parts[0]], []
    for middle in parts[1:-1]:
        cut = max(middle.rfind('\n'), middle.rfind(';'))
        if cut < 0:
            return []
        news.append(middle[:cut])
        olds.append(middle[cut + 1:])
    news.append(parts[-1])
    pairs = [(o.strip(), n.strip()) for o, n in zip(olds, news)]
    return [] if any(not old for old, _new in pairs) else pairs


def apply_answer(sheets: dict, column: str, value, activity: str = '') -> tuple:
    """An answer to a comment finding: "old -> new; ...", the new text, or keep."""
    answer = str(value).strip()
    targets = _targets(sheets, column, activity)
    if not targets:
        return False, f'no {describe(column)} any more'
    if answer.lower() in (KEEP, 'keep as entered', 'keep the text as it is'):
        return True, f'{describe(column)} kept as it is'
    pairs = replacements(answer)
    if pairs == []:
        return False, (f'{answer!r}: type "old -> new", one pair per line or separated by ";", '
                       f'the new text, or keep')
    done = []
    for frame, index, cell_column in targets:
        if frame[cell_column].dtype != object:
            frame[cell_column] = frame[cell_column].astype(object)
        before = _text(frame.at[index, cell_column])
        if pairs:
            after = before
            for old, new in pairs:
                after = _replace(after, old, new)
        else:
            after = answer                        # the whole new text
        if after != before:
            frame.at[index, cell_column] = after
            done.append(index)
    if not done:
        return True, f'{describe(column)} reads as answered already'
    return True, (f'{describe(column)}: ' + ('; '.join(f'{o} -> {n}' for o, n in pairs)
                                             if pairs else 'text replaced'))


# ── Repeated text ───────────────────────────────────────────────────────────

def _sentences(line: str) -> list:
    import meta_spec
    return meta_spec.split_sentences(line)


def without_repeats(text: str) -> tuple:
    """(text, repeats): every sentence written a second time in the cell
    taken out, and an item a list names twice ("manure management, water
    consumption, manure management"), the lines kept as they were."""
    seen, lines, repeats = set(), [], 0
    for line in str(text).split('\n'):
        kept = []
        for sentence in _sentences(line) or ([line] if line.strip() else []):
            key = ' '.join(sentence.lower().split())
            if len(key) >= 20 and key in seen:
                repeats += 1
                continue
            seen.add(key)
            sentence, twice = _without_repeated_items(sentence)
            repeats += twice
            kept.append(sentence)
        if kept or not line.strip():
            lines.append(' '.join(kept) if kept else line)
    return ('\n'.join(lines).strip() if repeats else text), repeats


# Words that say nothing of their own: what is left of a sentence without
# them is what it states.
_FILLER = frozenset('''a an the and or of in on at to by as be is are was were has have had been
being with from that this these those which what who its their there here into onto upon also
however therefore consequently thus then than but not nor any all each such both either per via
other others same according indicated follow follows followed use uses used using apply applied
considered adopted taken based derived given carried out made done it data value values for about
between during while where when can may will would should very only'''.split())
# A run-on "sentence" of a whole paragraph holds most words of any other.
_RESTATE_MAX_WORDS = 40
# Fewer words than this is a fragment ("minor citrus fruit."), not a statement.
_RESTATE_MIN_WORDS = 4
# A reference list ("References:", "Here below are the references cited:")
# and its entries: a full reference stays wherever it is cited.
_REFERENCE_LIST_RE = re.compile(r'\b(?:references?|referenecs|bibliography)\b[^.:]*:', re.I)
_REFERENCE_RE = re.compile(r'https?://|www\.|\[(?:accessed|online)\b|\bavailable (?:from|at)\b'
                           r'|\bdoi\b', re.I)
# The meta prose the comparison across comments leaves alone: the
# included activities have a form of their own ("This activity starts ...").
ACROSS_COLUMNS = tuple(c for c in META_TEXT_COLUMNS if not c.startswith('includedActivities'))


def _stem(word: str) -> str:
    """A word cut to its first five letters, a plural's s off first:
    "estimation", "estimated": "estim"; "zones", "zone": "zone"."""
    word = word.lower()
    if len(word) > 3 and word.endswith('s') and not word.endswith('ss'):
        word = word[:-1]
    return word[:5]


def _gist(sentence: str) -> tuple:
    """(words, figures) a sentence states: its words but the filler, each
    stemmed, symbols and formulas kept ("Cd", "P2O5")."""
    words = {_stem(w) for w in re.findall(r'[A-Za-z][A-Za-z0-9]*', sentence)
             if (len(w) >= 3 or not w.islower()) and w.lower() not in _FILLER}
    return frozenset(words), frozenset(re.findall(r'\d+(?:[.,]\d+)?', sentence))


def _restates(gist: tuple, other: tuple) -> bool:
    """A sentence states nothing the other does not: every word and figure of
    it is the other's."""
    (words, figures), (other_words, other_figures) = gist, other
    return (len(words) >= _RESTATE_MIN_WORDS and len(other_words) <= _RESTATE_MAX_WORDS
            and words <= other_words and figures <= other_figures)


def _house_sentence(column: str, sentence: str) -> bool:
    """A sentence the model writes itself and would write again: the general
    comment's opening and yield, the pesticide emissions' method."""
    import meta_spec
    return ((column == 'generalComment' and sentence.startswith(('This dataset represents',
                                                                 'Yield:')))
            or meta_spec.is_pesticide_emission_sentence(sentence))


def _restated_in(texts: list, across: bool = False) -> tuple:
    """The sentences of [(column, text)] that only say again what another
    sentence of them says, in other words or the same -- `across`, only what
    a sentence of another text says.  Returns ([text with them taken out],
    [[(sentence taken out, the sentence that says it, its column)] per
    text]).  Of two that say the same, the one in the general comment goes --
    the summary, the other field says it where it belongs -- else the later
    one.  A reference, a sentence the model writes itself and the last
    sentence of a text are never taken out."""
    # (text no, line no, sentence, compared at all, may be taken out)
    items = []
    for t, (column, text) in enumerate(texts):
        listed = False
        for n, line in enumerate(str(text).split('\n')):
            for sentence in _sentences(line) or ([line] if line.strip() else []):
                listed = listed or bool(_REFERENCE_LIST_RE.search(sentence))
                compared = not listed and not _REFERENCE_RE.search(sentence)
                items.append((t, n, sentence, compared,
                              compared and not _house_sentence(column, sentence)))
    gists = [_gist(item[2]) for item in items]

    def goes_first(j, i) -> bool:
        """j, not i, goes of two that say the same."""
        (tj, *_), (ti, *_) = items[j], items[i]
        if tj == ti:
            return j > i
        general = [texts[tj][0] == 'generalComment', texts[ti][0] == 'generalComment']
        return general[0] if any(general) else tj > ti

    def sayers(j):
        """The sentences left that say all j says."""
        tj, _n, sentence, _c, _r = items[j]
        return [i for i, (ti, _m, other, compared, _r) in enumerate(items)
                if i != j and i not in out and compared
                and not (ti == tj and (across or other == sentence))
                and _restates(gists[j], gists[i])]

    out = set()
    for j, item in enumerate(items):
        if item[4] and any(not _restates(gists[i], gists[j]) or goes_first(j, i)
                           or not items[i][4] for i in sayers(j)):
            out.add(j)
    while True:
        before = set(out)
        # A text is never emptied; nothing goes that is said nowhere else now.
        for t in range(len(texts)):
            mine = {k for k, item in enumerate(items) if item[0] == t}
            if mine and mine <= out:
                out -= mine
        out = {j for j in out if sayers(j)}
        if out == before:
            break

    new_texts, dropped = [], []
    for t, (column, text) in enumerate(texts):
        found = []
        for j in sorted(k for k in out if items[k][0] == t):
            i = sayers(j)[0]
            found.append((items[j][2], items[i][2], texts[items[i][0]][0]))
        dropped.append(found)
        if not found:
            new_texts.append(text)
            continue
        kept = []
        for n, line in enumerate(str(text).split('\n')):
            left = [s for k, (tk, nk, s, _c, _r) in enumerate(items)
                    if tk == t and nk == n and k not in out]
            if left or not line.strip():
                kept.append(' '.join(left) if left else line)
        new_texts.append('\n'.join(kept).strip())
    return new_texts, dropped


def restated(text: str) -> tuple:
    """(text, [(sentence taken out, the sentence that says it)]): every
    sentence that only says again, in other words, what another sentence of
    the cell says -- "For the estimation of heavy metals, the SALCA heavy
    metals model is followed." after "Emissions of heavy metals are estimated
    according to ... the SALCA heavy metals model (Freiermuth, 2006) ..."."""
    (new,), (dropped,) = _restated_in([('', text)])
    return (new if dropped else text), [(gone, there) for gone, there, _c in dropped]


def restated_across(row) -> dict:
    """{column: (text, [(sentence taken out, the sentence that says it, its
    column)])} of the meta prose of one activity: a sentence of one field
    that only says again what a sentence of another field says.  Only the
    fields that change."""
    columns = [c for c in ACROSS_COLUMNS if _text(row.get(c))]
    texts = [(c, _text(row.get(c))) for c in columns]
    new, dropped = _restated_in(texts, across=True)
    changed = {}
    for (column, _text_), text, found in zip(texts, new, dropped):
        if found:
            changed[column] = (text, found)
    return changed


def _without_repeated_items(sentence: str) -> tuple:
    """A sentence that is a list of short items ("Herd management, grazing,
    manure management.") with an item named twice: the second one out."""
    body, stop = (sentence[:-1], sentence[-1]) if sentence.endswith('.') else (sentence, '')
    items = [i.strip() for i in body.split(',')]
    if len(items) < 3 or any(len(i.split()) > 4 or not i for i in items):
        return sentence, 0
    unique = list(dict.fromkeys(i for i in items))
    lowered = list(dict.fromkeys(i.lower() for i in items))
    if len(lowered) == len(items):
        return sentence, 0
    once = []
    for item in unique:
        if item.lower() not in [o.lower() for o in once]:
            once.append(item)
    return ', '.join(once) + stop, len(items) - len(once)


# Text read in the wrong encoding: UTF-8 shown as Windows-1252 ("â€“" for "–",
# "Ã¶" for "ö").
_MOJIBAKE_RE = re.compile('[ÂÃ][\u0080-¿]|â€[\u0080-¿‘-„†-™œž]')


def garbled_fixed(text: str) -> str:
    """Characters garbled by a wrong encoding read back as they were written,
    or the text unchanged when that is not what happened."""
    if not _MOJIBAKE_RE.search(text):
        return text

    def back(match):
        try:
            return match.group(0).encode('cp1252').decode('utf-8')
        except (UnicodeEncodeError, UnicodeDecodeError):
            return match.group(0)
    # Each garbled run on its own: the rest of the text may hold characters
    # cp1252 cannot encode.
    return re.sub(r'(?:[ÂÃâ][\u0080-¿‘-„†-™œž€]+)+',
                  back, text)


# ── Spelling ────────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=None)
def _speller():
    try:
        from spellchecker import SpellChecker
    except ImportError:                      # pyspellchecker not installed: no spelling check
        return None
    return SpellChecker(distance=2)


@functools.lru_cache(maxsize=None)
def _md_word_counts() -> dict:
    """How often each word occurs in the Master Data's names."""
    import collections
    import skill_checks
    counts = collections.Counter()
    md = skill_checks.master_data()
    for section in ('elementary', 'intermediate'):
        for key in md.get(section, {}):
            counts.update(re.findall(r'[a-z]+', key.split('|')[0].lower()))
    return dict(counts)


def _correction(word: str):
    """The spelling checker's correction, a word of the trade first: of the
    candidates, the one the Master Data uses most ("cupper": copper, not
    upper), else the most frequent English word."""
    speller = _speller()
    candidates = speller.candidates(word) or set()
    counts = _md_word_counts()
    trade = sorted((c for c in candidates if counts.get(c)), key=lambda c: (-counts[c], c))
    return trade[0] if trade else speller.correction(word)


def _words_of(text) -> set:
    return {w.lower() for w in re.findall(r'[A-Za-zÀ-ÿ]+', str(text or ''))}


@functools.lru_cache(maxsize=None)
def _base_vocabulary() -> frozenset:
    """The Master Data's names and properties, the house wording, and the
    trade's own words (WORDS_FILE)."""
    import skill_checks
    import meta_spec
    words = set()
    md = skill_checks.master_data()
    for section in ('elementary', 'intermediate'):
        for key in md.get(section, {}):
            words |= _words_of(key)
    for props in md.get('properties', {}).values():
        for prop in props or ():
            words |= _words_of(prop)
    for word in meta_spec.WORDING.values():
        words |= _words_of(word)
    if os.path.isfile(WORDS_FILE):
        with open(WORDS_FILE, encoding='utf-8') as fh:
            for line in fh:
                if not line.lstrip().startswith('#'):
                    words |= _words_of(line)
    return frozenset(words)


def dataset_vocabulary(sheets: dict) -> frozenset:
    """The words of the dataset's own names: its activities, flows, products,
    geographies and properties -- a grape variety is no misspelling."""
    words = set()
    for sheet, columns in (('meta', ('activityName', 'geography')),
                           ('exchanges', ('activityName', 'name', 'activityLink_activityName')),
                           ('properties', ('name', 'propertyName')),
                           ('parameters', ('variableName', 'name'))):
        frame = sheets.get(sheet)
        if frame is None or frame.empty:
            continue
        for column in columns:
            if column in frame.columns:
                for value in frame[column].dropna().unique():
                    words |= _words_of(value)
    return frozenset(words)


# British house spelling (meta_spec.WORDING): a word is known when its
# American form is.
_BRITISH = (('isation', 'ization'), ('ised', 'ized'), ('ising', 'izing'), ('ise', 'ize'),
            ('ises', 'izes'), ('our', 'or'), ('lled', 'led'), ('lling', 'ling'), ('tre', 'ter'),
            ('yse', 'yze'), ('ogue', 'og'), ('ence', 'ense'), ('mme', 'm'), ('ould', 'old'))


def _known(word: str, vocabulary) -> bool:
    speller = _speller()
    if word in vocabulary or speller is None or speller.known([word]):
        return True
    for british, american in _BRITISH:
        if british in word and speller.known([word.replace(british, american)]):
            return True
    for ending in ("s", "es", "'s"):
        stem = word[:-len(ending)]
        if word.endswith(ending) and (stem in vocabulary or speller.known([stem])):
            return True
    return False


# Spans that are not prose: links, e-mail addresses, file names, domains.
_NOT_PROSE_RE = re.compile(r'\S+://\S+|www\.\S+|\S+@\S+|\S+\.(?:xlsx?|csv|pdf|html?|php)\b'
                           r'|\b[\w-]+(?:\.[\w-]+)+\.(?:org|com|net|edu|gov|int|eu|it|de|fr|ch'
                           r'|uk|be|es|at|nl)\b\S*', re.I)
_WORD_RE = re.compile(r"(?<![\w'’-])([A-Za-z][a-z]+)(?![\w’-]|'\w)")
_DOUBLED_RE = re.compile(r'\b([A-Za-z]{2,})\s+(\1)\b', re.I)


def misspellings(text: str, vocabulary) -> list:
    """[(word, correction)] of the words of a text no dictionary knows and
    the spelling checker has a correction for.  Proper nouns (capitalised
    inside a sentence), Latin names after a genus, foreign-language
    sentences, links and file names are left alone."""
    speller = _speller()
    if speller is None:
        return []
    prose = _NOT_PROSE_RE.sub(lambda m: ' ' * len(m.group(0)), str(text))
    found = []
    for sentence in re.split(r'(?<=[.!?])\s+|\n', prose):
        words = list(_WORD_RE.finditer(sentence))
        lower = [m.group(1).lower() for m in words if len(m.group(1)) >= 4]
        unknown = [w for w in lower if not _known(w, vocabulary)]
        # A title or a sentence in another language: most of its words unknown.
        if len(unknown) >= 3 and len(unknown) > 0.3 * len(lower):
            continue
        previous_capital_unknown = False
        for position, match in enumerate(words):
            word = match.group(1)
            lowered = word.lower()
            capital = word[0].isupper()
            first = position == 0 and not sentence[:match.start()].strip(' "“(')
            genus_species = previous_capital_unknown and not capital
            previous_capital_unknown = capital and not _known(lowered, vocabulary)
            if len(word) < 4 or (capital and not first) or genus_species:
                continue
            if _known(lowered, vocabulary):
                continue
            correction = _correction(lowered)
            if not correction or correction == lowered or not _known(correction, ()):
                continue
            if capital:
                correction = correction[:1].upper() + correction[1:]
            found.append((word, correction))
    return list(dict.fromkeys(found))


def doubled_words(text: str) -> list:
    """[(doubled, single)]: "the the" -> "the"."""
    return list(dict.fromkeys((m.group(0), m.group(1))
                              for m in _DOUBLED_RE.finditer(_NOT_PROSE_RE.sub(' ', str(text)))
                              if not m.group(1).isdigit()))


# ── Figures ─────────────────────────────────────────────────────────────────

# A figure as written: "1,234.5" (thousands), "6,64" or "6.64" (decimals),
# "1.5E-07".  A comma before exactly three digits and nothing else could be
# either, and such a figure is not read.
_FIGURE = r'\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?'


def read_figure(text: str):
    """(value, relative rounding) of a written figure, or None when it is
    ambiguous (a comma before exactly three digits)."""
    text = text.strip()
    if re.fullmatch(r'\d{1,3}(?:,\d{3})+', text) and '.' not in text and text.count(',') == 1:
        return None
    if re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?', text) and (text.count(',') > 1 or '.' in text):
        clean = text.replace(',', '')
    else:
        clean = text.replace(',', '.')
    try:
        value = float(clean)
    except ValueError:
        return None
    mantissa, _, exponent = clean.lower().partition('e')
    decimals = len(mantissa.partition('.')[2])
    if not decimals and not exponent:
        return value, 0.0                         # a count: 2 passes, 400 trees
    half = 0.5 * 10 ** (-decimals) * 10 ** int(exponent or 0)
    return value, (half / abs(value) if value else 0.0)


def _unit_pattern(unit: str) -> str:
    variants = {'m3': r'm3|m³', 'm2': r'm2|m²', 'm2*year': r'm2\*?(?:year|a)\b|m²\*?(?:year|a)\b',
                'kWh': r'kWh', 'metric ton*km': r't\*?km|tkm|metric ton\*km'}
    return variants.get(unit, re.escape(unit))


def figures_in_unit(text: str, unit: str) -> list:
    """[(written figure, value, rounding)] of the figures given in `unit` --
    not per something else ("kg/ha", "kg per hectare")."""
    if not unit:
        return []
    found = []
    pattern = (r'(?<![\w.,])(' + _FIGURE + r')\s*(?:' + _unit_pattern(unit) + r')'
               r'(?![\w/²³*])(?!\s*(?:/|per\b|of\s+\w+\s+per\b))')
    for match in re.finditer(pattern, text):
        read = read_figure(match.group(1))
        if read:
            found.append((match.group(1),) + read)
    return found


# A figure standing on its own -- not the 2 of "N2O" or the 4 of "EF4" -- with
# a percent sign read as /100; an operator: " x ", "×", "*", "/" before a
# figure, "+".
_TOKEN_RE = re.compile(r'(?<![A-Za-z\d.,])(?P<num>' + _FIGURE + r')(?![A-Za-z\d])(?:\s*(?P<pct>%))?'
                       r'|(?P<op>\s[xX]\s|×|\*|/(?=\s*[\d(])|\+|\s[-−–]\s)')
# Units with a digit ("m3", "CO2") between a figure and its operator.
_UNIT_WITH_DIGIT_RE = re.compile(r'[A-Za-z]+\d+|[²³]')


def calculations(text: str) -> list:
    """[(written calculation, computed, stated, tolerance)] of every "a op b
    ... = c" in a text whose figures all read.  The tolerance is the
    rounding of every figure in it, at least 0.5 %."""
    found = []
    for equals in re.finditer(r'=\s*(?:approx\.?\s*|about\s*|~\s*)?(' + _FIGURE + r')', text):
        stated = read_figure(equals.group(1))
        if not stated:
            continue
        # The calculation: back to the last boundary before the "=".
        left = text[:equals.start()]
        cut = max([left.rfind(c) for c in ('=', ';', ':', '\n', '(')]
                  + [left.rfind('. ') + 1 if '. ' in left else -1])
        left = left[cut + 1:]
        if ')' in left:
            continue
        # Back from the "=": figure, operator, figure ...  A unit may stand
        # after a figure ("0.6 ha x"); after an operator only the next figure
        # -- a symbol there ("x EF4") makes it a calculation with unknowns.
        chain, end, unknowns = [], len(left), False
        for token in reversed(list(_TOKEN_RE.finditer(left))):
            gap = left[token.end():end]
            kind = 'num' if token.group('num') else 'op'
            if kind == 'op' and gap.strip():
                unknowns = True
                break
            if (chain and chain[0][0] == kind) or (not chain and kind == 'op') \
                    or re.search(r'\d', _UNIT_WITH_DIGIT_RE.sub('', gap)):
                break
            chain.insert(0, (kind, token))
            end = token.start()
        # An operator before the first figure: its left operand is no figure
        # ("Nex x 0.197").
        if unknowns or not chain or re.search(r'(?:\s[xX]|×|\*|/|\+|\s[-−–])\s*$',
                                               left[:chain[0][1].start()]):
            continue
        if sum(kind == 'num' for kind, _t in chain) < 2:
            continue
        # "2023 - 2024" is a period, not a subtraction.
        if re.search(r'\b(?:19|20)\d\d\s[-−–]\s(?:19|20)\d\d\b', left[chain[0][1].start():]):
            continue
        values, roundings = [], [stated[1]]
        for kind, token in chain:
            if kind == 'op':
                values.append(token.group('op').strip().lower())
                continue
            read = read_figure(token.group('num'))
            if not read:
                values = []
                break
            values.append(read[0] / 100 if token.group('pct') else read[0])
            roundings.append(read[1])
        computed = _evaluate(values) if values else None
        if computed is None:
            continue
        written = left[chain[0][1].start():].strip() + ' = ' + equals.group(1)
        found.append((written, computed, stated[0], max(0.005, sum(roundings))))
    return found


def _evaluate(items: list):
    """a op b op c ..., multiplication and division before addition and
    subtraction."""
    terms, current = [], items[0]
    for op, value in zip(items[1::2], items[2::2]):
        if op in ('x', '×', '*'):
            current *= value
        elif op == '/':
            if not value:
                return None
            current /= value
        else:                                     # '+', '-'
            terms.append(current)
            current = -value if op in ('-', '−', '–') else value
    return sum(terms) + current


# ── "Zero" said of a flow with an amount ────────────────────────────────────

# How comments name the common agricultural emissions besides their
# ecoinvent names.
FORMULAS = {'dinitrogen monoxide': ('N2O', 'nitrous oxide'), 'ammonia': ('NH3',),
            'nitrogen oxides': ('NOx', 'NO2'), 'nitrate': ('NO3',), 'methane': ('CH4',),
            'carbon dioxide': ('CO2',), 'phosphate': ('PO4',), 'phosphorus': ('P',),
            'carbon monoxide': ('CO',), 'sulfur dioxide': ('SO2',)}


def zero_claims(name: str, text: str) -> list:
    """The phrases of a comment saying its own flow is zero or absent."""
    # The model's own note on a row it moved: "the master data has no X there".
    text = re.sub(r'[^.]*\bmoved from\b[^.]*\bhas no\b[^.]*\.?', '', text)
    base = name.split(',')[0].strip().lower()
    names = [re.escape(n) for n in (name, base, *FORMULAS.get(base, ())) if n]
    flow = r'(?:' + '|'.join(sorted(set(names), key=len, reverse=True)) + r')'
    qualifier = r'(?:(?:direct|indirect|additional|further|any)\s+)?'
    # "is 0" but not "is 0.21 kg"
    patterns = (r'\bno\s+' + qualifier + flow + r'\b[^.;]*',
                r'\b' + flow + r'\b[^.;]{0,40}?\b(?:is|are|was|were|=)\s*(?:zero|nil|0)(?![\d.,])',
                r'\bzero\s+' + qualifier + flow + r'\b')
    return [m.group(0).strip() for p in patterns for m in re.finditer(p, text, re.I)]


# ── Sources named ───────────────────────────────────────────────────────────

# Someone else's work referred to without its name -- not "this study" or
# "the survey", which are the provider's own.
_VAGUE_SOURCE_RE = re.compile(r'\b(?:the|same)\s+(?:LCA\s+|original\s+|above\s+)?'
                              r'(?:report|paper|publication)\b|\bLCA report\b', re.I)


def vague_sources(text: str) -> list:
    """"the report", "the study"... in a text that names no author and year."""
    from generate_metadata import find_short_form_citations
    if find_short_form_citations(text):
        return []
    return list(dict.fromkeys(m.group(0) for m in _VAGUE_SOURCE_RE.finditer(text)))


def _published_source(sheets: dict) -> bool:
    meta = sheets.get('meta')
    if meta is None or meta.empty:
        return False
    return any(_text(v) for c in meta.columns if 'publishedSource' in c for v in meta[c])


# ── The checks ──────────────────────────────────────────────────────────────

def _fmt_like(value: float, written: str) -> str:
    """`value` written as `written` is: as many decimals, the same notation."""
    mantissa, e, _exponent = written.replace(',', '.').partition('e' if 'e' in written else 'E')
    decimals = len(mantissa.partition('.')[2])
    if e:
        return f'{value:.{decimals}{"e" if e == "e" else "E"}}'
    return f'{value:.{decimals}f}' if decimals else f'{value:.0f}'


def _last_place(written: str) -> float:
    """The value of the last digit of a written figure: 0.001 for "0.209"."""
    mantissa, _, exponent = written.replace(',', '.').lower().partition('e')
    return 10.0 ** (int(exponent or 0) - len(mantissa.partition('.')[2]))


# A figure and an amount differ when they do at the coarser precision of the
# two -- by more than one in its last place -- and by more than this.
_FIGURE_FLOOR = 0.001


def run(sheets: dict, dataset: str, activity: str, project: str, applied: dict, Finding,
        rejected=None, settled=None) -> list:
    """Every check above on one dataset's sheets.  Returns Findings; the only
    correction made here is a repeated sentence taken out (logged in
    `applied`)."""
    rejected = rejected or (lambda key: False)
    settled = settled or {}
    findings = []

    def report(cell_or_column, found, expected, kind, severity, note, row,
               fixed=False, proposal='', options=(), on=None):
        column = getattr(cell_or_column, 'address', cell_or_column)
        findings.append(Finding(dataset, on or getattr(cell_or_column, 'activity', '') or activity,
                                column, found, expected, kind, fixed, severity, note, row,
                                project, proposal, options))

    def kept(cell, kind) -> bool:
        return str(settled.get((cell.address, kind), '')).strip().lower() == KEEP

    vocabulary = _base_vocabulary() | dataset_vocabulary(sheets)
    published = _published_source(sheets)

    # What one field of the meta sheet says again of another: out of the
    # general comment, else of the later field.
    meta = sheets.get('meta')
    for index, row in (meta.iterrows() if meta is not None else ()):
        on = _text(row.get('activityName')) or activity
        for column, (new, found) in restated_across(row).items():
            address = f'{CELL_PREFIX}meta.{column}'
            key = f'{project}||{dataset}|{address}|{KIND_RESTATED_ACROSS}'
            if rejected(key):
                continue
            if meta[column].dtype != object:
                meta[column] = meta[column].astype(object)
            meta.at[index, column] = new
            said = '; '.join(f'"{gone}" only repeats what is already said in '
                             f'{describe(CELL_PREFIX + "meta." + where)} ("{there}")'
                             for gone, there, where in found)
            applied[key] = (f'{describe(address)}: {len(found)} sentence(s) said in another '
                            f'comment taken out', dataset)
            report(address, '; '.join(gone for gone, _t, _w in found), 'each statement once',
                   KIND_RESTATED_ACROSS, 'WARNING', f'In {describe(address)}, {said}; '
                   + ('it was' if len(found) == 1 else 'they were') + ' taken out.', '',
                   fixed=True, on=on)

    for cell in cells(sheets, activity):
        frame = sheets[cell.sheet]
        text = cell.text

        def correct(kind, new, found, expected, done, note):
            # One right answer: made here, logged, unless set to apply = no.
            nonlocal text
            key = f'{project}||{dataset}|{cell.address}|{kind}'
            if new == text or rejected(key):
                return
            if frame[cell.column].dtype != object:
                frame[cell.column] = frame[cell.column].astype(object)
            frame.at[cell.index, cell.column] = new
            applied[key] = (f'{describe(cell.address)}: {done}', dataset)
            report(cell, found, expected, kind, 'WARNING', note, '', fixed=True)
            text = new

        # Characters garbled by a wrong encoding ("â€“" for "–"): read back.
        garbled = _MOJIBAKE_RE.findall(text)
        correct(KIND_GARBLED, garbled_fixed(text), ', '.join(dict.fromkeys(garbled)),
                'the characters as written', 'garbled characters read back',
                f'{describe(cell.address)[:1].upper() + describe(cell.address)[1:]} had characters '
                f'garbled by a wrong text encoding ({", ".join(dict.fromkeys(garbled))}); they were '
                f'read back as written.')

        # A sentence written twice, an item a list names twice: the repeat goes.
        clean, repeats = without_repeats(text)
        if repeats:
            correct(KIND_REPEATED, clean, f'{repeats} repeat(s)', 'each sentence and item once',
                    f'{repeats} repeat(s) taken out',
                    f'The same sentence or list item stood more than once in '
                    f'{describe(cell.address)}; the repeats were taken out.')

        # A sentence that only says again, in other words, what another says.
        clean, dropped = restated(text)
        if dropped:
            said = '; '.join(f'"{gone}" repeats "{there}"' if len(dropped) > 1 else
                            f'"{gone}" only repeats what "{there}" already says'
                            for gone, there in dropped)
            correct(KIND_RESTATED, clean, '; '.join(gone for gone, _ in dropped),
                    'each statement once', f'{len(dropped)} sentence(s) saying the same '
                    f'again taken out',
                    f'In {describe(cell.address)}, {said}; '
                    + ('it was' if len(dropped) == 1 else 'they were') + ' taken out.')

        # The meta sheet's prose ends with a full stop.
        if cell.sheet == 'meta' and re.search(r'[\w)\]"”]$', text):
            correct(KIND_FULL_STOP, text + '.', 'no full stop at the end', 'a full stop',
                    'full stop added', f'{describe(cell.address)[:1].upper()}'
                    f'{describe(cell.address)[1:]} ended without a full stop; one was added.')

        # Spelling: words no dictionary knows, and words written twice.
        if not kept(cell, KIND_SPELLING):
            pairs = misspellings(text, vocabulary) + doubled_words(text)
            if pairs:
                proposal = '; '.join(f'{old} -> {new}' for old, new in pairs)
                report(cell, ', '.join(old for old, _ in pairs), proposal, KIND_SPELLING, 'INFO',
                       f'In {describe(cell.address)}: '
                       + '; '.join(f'"{old}" (not in the dictionary, the Master Data or the '
                                   f'dataset\'s names -- "{new}"?)' if ' ' not in old else
                                   f'"{old}" (a word written twice)' for old, new in pairs)
                       + '. yes makes the corrections proposed; keep leaves the text as it is; '
                         'or type your own "old -> new". A correct word the check does not know '
                         'goes into config/spelling_words.txt.',
                       '', proposal=proposal,
                       options=(('Correct as proposed', proposal),
                                ('Keep the text as it is', KEEP)))

        # The calculations a comment writes out.
        if not kept(cell, KIND_CALCULATION):
            for written, computed, stated, tolerance in calculations(text):
                if stated and abs(computed / stated - 1) > tolerance:
                    result = written.rsplit('=', 1)[1].strip()
                    right = _fmt_like(computed, result) if abs(computed) >= 0.01 \
                        else f'{computed:.3g}'
                    proposal = f'{result} -> {right}'
                    report(cell, written, f'{computed:.6g}', KIND_CALCULATION, 'WARNING',
                           f'In {describe(cell.address)}, "{written}" comes out at {computed:.6g}, '
                           f'not {result}. Whether a figure or the result is wrong is not '
                           f'derivable: yes sets the result to {right}; or correct a figure.',
                           ROW_FIGURES, proposal=proposal,
                           options=(('Correct the result', proposal), ('Keep the text', KEEP)))

        if cell.sheet in ('exchanges', 'properties') and cell.column == 'comment':
            amount = _number(cell.row.get('amount'))
            unit = _text(cell.row.get('unitName'))
            # A figure in the row's own unit a little off its amount.
            if amount and not kept(cell, KIND_FIGURE):
                # The parts of a flow added up into one row (skill_checks.
                # merge_duplicate_flows) are not its amount: "Part 2 (0.17 kg)".
                for written, value, _rounding in figures_in_unit(_PART_FIGURE_RE.sub('', text),
                                                                 unit):
                    off = abs(value / amount - 1)
                    place = max(_last_place(written), _last_place(repr(float(amount))))
                    if abs(value - amount) > place * 1.0001 and _FIGURE_FLOOR < off <= 0.10:
                        right = _fmt_like(amount, written)
                        if right == written.replace(',', '.') or read_figure(right) is None:
                            continue
                        proposal = f'{written} -> {right}'
                        report(cell, f'{written} {unit} in the comment; amount {amount:.6g} {unit}',
                               f'{right} {unit}', KIND_FIGURE, 'INFO',
                               f'{describe(cell.address)[:1].upper() + describe(cell.address)[1:]} '
                               f'gives {written} {unit}, {off:.1%} off the amount '
                               f'({amount:.6g} {unit}) -- more than the rounding of the figure. '
                               f'yes writes the amount into the comment; or correct the amount '
                               f'if the comment\'s figure is the right one.',
                               ROW_FIGURES, proposal=proposal,
                               options=(('The comment follows the amount', proposal),
                                        ('Keep the text', KEEP)))
            # "No N2O" on a row of N2O that has an amount.
            if cell.sheet == 'exchanges' and amount and not kept(cell, KIND_ZERO):
                claims = zero_claims(_text(cell.row.get('name')), text)
                if claims:
                    report(cell, f'"{claims[0]}"; amount {amount:.6g} {unit}', 'a comment that '
                           'fits the amount', KIND_ZERO, 'INFO',
                           f'{describe(cell.address)[:1].upper() + describe(cell.address)[1:]} '
                           f'says "{claims[0]}", but its amount is {amount:.6g} {unit}. If the '
                           f'sentence is about another row (one with no amount), move it there; '
                           f'otherwise correct the comment or the amount.', ROW_FIGURES)

        # "The report" with no author and year, and no published source.
        if not published and not kept(cell, KIND_SOURCE):
            vague = vague_sources(text)
            if vague:
                report(cell, ', '.join(f'"{v}"' for v in vague), 'the source named: author(s), '
                       'year', KIND_SOURCE, 'ACCEPTABLE_FOR_NOW',
                       f'{describe(cell.address)[:1].upper() + describe(cell.address)[1:]} '
                       f'refers to {vague[0]!r} without naming it, and the dataset has no '
                       f'published source. Name it as "Author et al. (year)" with its full '
                       f'reference in the dataset.', ROW_SOURCE)

    # Exchanges whose amount no comment explains.
    exchanges = sheets.get('exchanges')
    if exchanges is not None and not exchanges.empty and 'name' in exchanges.columns:
        groups = exchanges['activityName'].map(_text) if 'activityName' in exchanges.columns \
            else pd.Series(activity, index=exchanges.index)
        for name_of_activity, rows in exchanges.groupby(groups, sort=False):
            rows = rows[rows['name'].map(_text) != '']
            if 'group' in rows.columns:
                rows = rows[~rows['group'].map(_text).isin(('ReferenceProduct', ''))]
            bare = [r for _, r in rows.iterrows() if not _text(r.get('comment'))]
            if not bare:
                continue
            names = list(dict.fromkeys(_text(r['name']) + (f' ({_placement(r)})' if _placement(r)
                                                           else '') for r in bare))
            shown = '; '.join(names[:8]) + (f'; and {len(names) - 8} more' if len(names) > 8 else '')
            report('exchanges (comments)', f'{len(bare)} of {len(rows)} exchanges: {shown}',
                   'a comment on each: how the amount was obtained', KIND_NO_COMMENT,
                   'ACCEPTABLE_FOR_NOW',
                   f'{len(bare)} exchange(s) have no comment, so nothing says how their amount '
                   f'was obtained (checklist 75: the source, or the calculation with its '
                   f'figures): {shown}.', ROW_COMMENT,
                   on=name_of_activity or activity)
    return findings
