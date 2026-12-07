"""
The corrections made to a dataset, in a few plain sentences for the review
and the email: the dataset as it was received (input datasets/) set against
the dataset as it is now (output/), not the cell-by-cell history of the runs
-- a change made and undone again is no correction.

What is said, per dataset:
  - amounts given for the whole herd (or another basis) and divided by the
    reference production, in one sentence;
  - rows merged into one, removed, added (by kind), moved to another
    compartment, renamed to their ecoinvent names;
  - amounts corrected beyond that division, each with its old and new value;
  - comments written and uncertainty added, counted;
  - the metadata fields changed, the short ones with their new value.
Properties are not listed: completing them is routine.
"""

import collections
import os
import re

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE
while not os.path.isfile(os.path.join(ROOT, 'config_new_datasets.py')) and \
        os.path.dirname(ROOT) != ROOT:
    ROOT = os.path.dirname(ROOT)

# Metadata fields as a reader knows them; the short ones are quoted.
META_LABELS = {
    'activityName': 'activity name', 'geography': 'geography', 'startDate': 'start date',
    'endDate': 'end date', 'ISIC': 'ISIC class', 'technologyLevel': 'technology level',
    'generalComment': 'general comment', 'geographyComment': 'geography comment',
    'technologyComment': 'technology comment', 'timePeriodComment': 'time period comment',
    'allocationComment': 'allocation comment',
    'includedActivitiesStart': 'included activities (start)',
    'includedActivitiesEnd': 'included activities (end)',
    'modellingAndValidation_extrapolations': 'extrapolations',
    'modellingAndValidation_samplingProcedure': 'sampling procedure',
    'synonyms': 'synonyms', 'tags': 'tags',
}
SHORT_META = ('activityName', 'geography', 'startDate', 'endDate', 'ISIC', 'technologyLevel')
UNCERTAINTY = ('uncertainty type', 'variance', 'reliability', 'completeness',
               'temporalCorrelation', 'geographicalCorrelation', 'furtherTechnologyCorrelation')
_RENAME_RE = re.compile(r"'([^']+)'\s*->\s*'([^']+)'")
_EDIT_RENAME_RE = re.compile(r'^(.+?)\s*->\s*(.+)$')
_LAND_RE = re.compile(r'^(?:Occupation|Transformation),', re.I)


def _text(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    return str(value).strip()


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


def _fig(value) -> str:
    """A figure as a reader writes it: 4 significant digits, no exponent
    below 1e-4."""
    if value is None:
        return ''
    if value == 0:
        return '0'
    if abs(value) >= 1000:
        return f'{value:,.0f}'
    if abs(value) < 1e-4:
        return f'{value:.3g}'
    return f'{value:.4g}'


def _group(value) -> str:
    low = re.sub(r'[^a-z]', '', _text(value).lower())
    for prefix, name in (('fromenv', 'FromEnvironment'), ('toenv', 'ToEnvironment'),
                         ('fromtech', 'FromTechnosphere'), ('totech', 'ToTechnosphere'),
                         ('reference', 'ReferenceProduct'), ('byproduct', 'ByProduct')):
        if low.startswith(prefix):
            return name
    return _text(value)


def _place(row) -> str:
    compartment = re.sub(r'\s*\(input of\)', '', _text(row.get('compartment')))
    sub = _text(row.get('subcompartment'))
    if sub in ('ReferenceProduct', 'ByProduct'):
        sub = ''
    return ' / '.join(p for p in (compartment, sub) if p)


def _activity_key(name) -> tuple:
    return tuple(p.strip().lower() for p in _text(name).split(',') if p.strip()
                 and p.strip().lower() not in ('rainfed', 'irrigated'))


def input_workbook(project: str, dataset: str) -> str | None:
    """The input file a dataset of output/ was made from: the same name, or
    the one holding the same activity."""
    folder = os.path.join(ROOT, 'input datasets', project)
    if not os.path.isdir(folder):
        return None
    same = os.path.join(folder, dataset)
    if os.path.isfile(same):
        return same
    out = os.path.join(ROOT, 'output', project, dataset)
    wanted = _activities(out)
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name.lower().endswith('.xlsx') and not name.startswith('~') and \
                wanted & _activities(path):
            return path
    return None


def _activities(path: str) -> set:
    try:
        meta = pd.read_excel(path, sheet_name='meta')
    except Exception:
        return set()
    return {_activity_key(a) for a in meta.get('activityName', pd.Series(dtype=object)).dropna()}


def _read(path: str) -> dict:
    sheets = pd.read_excel(path, sheet_name=None, dtype=object)
    exchanges = sheets.get('exchanges', pd.DataFrame())
    meta = sheets.get('meta', pd.DataFrame())
    # Template rows: no flow, or the template's own placeholders.
    if not exchanges.empty and 'name' in exchanges.columns:
        exchanges = exchanges[exchanges['name'].map(lambda v: bool(_text(v)) and
                                                     not _text(v).startswith('['))]
    if not meta.empty and 'activityName' in meta.columns:
        meta = meta[meta['activityName'].map(lambda v: bool(_text(v)) and
                                             not _text(v).startswith('['))]
    return {'exchanges': exchanges.reset_index(drop=True), 'meta': meta.reset_index(drop=True)}


def _renames(history: pd.DataFrame, dataset: str) -> dict:
    """{name as received: name now} from the change log of one dataset."""
    names = {}
    if history is None or history.empty:
        return names
    rows = history[history['dataset'].astype(str) == dataset]
    for _, r in rows.iterrows():
        field, after = _text(r.get('field')), _text(r.get('after'))
        for old, new in _RENAME_RE.findall(after):
            if not re.search(r'compartment|group', field):
                names[old] = new
        renamed = re.search(r"renamed to '([^']+)'", after)
        if renamed and field.startswith('decision rename:'):
            names[field.split(':', 1)[1].strip()] = renamed.group(1)
        if re.search(r':\s*name$', field):
            edit = _EDIT_RENAME_RE.match(after)
            if edit:
                names[edit.group(1).strip()] = edit.group(2).strip()
    # Followed to the end: A -> B -> C reads A -> C.
    for old in list(names):
        seen, new = {old}, names[old]
        while new in names and new not in seen:
            seen.add(new)
            new = names[new]
        names[old] = new
    return names


def _rows(exchanges: pd.DataFrame, activity: str, names: dict | None = None) -> list:
    out = []
    if exchanges.empty:
        return out
    own = exchanges
    if activity and 'activityName' in exchanges.columns:
        mine = exchanges[exchanges['activityName'].map(lambda a: _activity_key(a) == activity)]
        own = mine if not mine.empty else exchanges
    for _, row in own.iterrows():
        name = _text(row.get('name'))
        out.append({'group': _group(row.get('group')),
                    'name': (names or {}).get(name, name), 'received': name,
                    'place': _place(row), 'unit': _text(row.get('unitName')),
                    'amount': _number(row.get('amount')), 'comment': _text(row.get('comment')),
                    'uncertain': any(_text(row.get(c)) for c in UNCERTAINTY)})
    return out


def _places(places) -> str:
    """'air / non-urban air ..., soil / agricultural' as a reader says them:
    'air and agricultural soil'."""
    from comment_checks import place_words
    return _listed([place_words(p).removeprefix('to ') or p for p in places])


def _listed(names) -> str:
    names = list(dict.fromkeys(names))
    if len(names) <= 2:
        return ' and '.join(names)
    return ', '.join(names[:-1]) + ' and ' + names[-1]


# Why an amount changed, in a reader's words: only reasons the log states
# plainly (an issue of the review, matched here) are given.
REASONS = (
    (r'litres', 'given in litres, converted to kg'),
    (r"not as the report's method", "recalculated with the study's method"),
    (r'soil quality index', 'given as area x soil quality index, replaced by the area occupied'),
    (r'NPK nutrient', 'NPK nutrients had been entered as another fertiliser'),
    (r'water not split by source', 'split by source as in the study'),
    (r'without its (?:release|water output)', 'part of the water withdrawn is now released'),
)


def _reason(history: pd.DataFrame, dataset: str, flow: str) -> str:
    """Why a flow's amount changed, when the log states it plainly."""
    if history is None or history.empty:
        return ''
    rows = history[(history['dataset'].astype(str) == dataset)
                   & history['field'].astype(str).str.contains(re.escape(flow), regex=True)]
    for _, r in rows.iloc[::-1].iterrows():
        issue = _text(r.get('issue'))
        for pattern, reason in REASONS:
            if re.search(pattern, issue, re.I):
                return reason
    return ''


def _date(text: str) -> str:
    """A date without its midnight time."""
    return text[:-9] if text.endswith(' 00:00:00') else text


def _base(name: str) -> str:
    """A SimaPro name's flow ('Urea {CN}| urea production | Cut-off, S' ->
    'urea'), lowercased, to match it with its ecoinvent name."""
    return re.split(r'\s*\{', _text(name))[0].strip().lower()


def corrections(project: str, dataset: str, history: pd.DataFrame | None = None) -> list:
    """The corrections made to one dataset workbook, as plain sentences."""
    return [text for _key, text in corrections_keyed(project, dataset, history)]


def corrections_keyed(project: str, dataset: str, history: pd.DataFrame | None = None) -> list:
    """[(key, sentence)]: the corrections of one dataset, each under a key
    that stays the same from run to run (the review keeps an edited one)."""
    received = input_workbook(project, dataset)
    now_path = os.path.join(ROOT, 'output', project, dataset)
    if not received or not os.path.isfile(now_path):
        return []
    before, after = _read(received), _read(now_path)
    names = _renames(history, dataset)
    meta_now = after['meta'].iloc[0] if not after['meta'].empty else pd.Series(dtype=object)
    meta_before = before['meta'].iloc[0] if not before['meta'].empty else pd.Series(dtype=object)
    activity = _activity_key(meta_now.get('activityName'))
    old = _rows(before['exchanges'], activity, names)
    new = _rows(after['exchanges'], activity)
    lines = []

    def key(r):
        return (r['group'], r['name'])
    old_by, new_by = collections.defaultdict(list), collections.defaultdict(list)
    for r in old:
        old_by[key(r)].append(r)
    for r in new:
        new_by[key(r)].append(r)
    # A SimaPro name the log does not rename ('Electricity, low voltage {CN}|
    # ...'): the same flow as the ecoinvent one of the same group now.
    for k in list(set(old_by) - set(new_by)):
        twin = next((n for n in set(new_by) - set(old_by)
                     if n[0] == k[0] and n[1].lower() == _base(k[1])), None)
        if twin:
            for r in old_by.pop(k):
                r['name'] = twin[1]
                old_by[twin].append(r)
    product = next((r for r in new if r['group'] == 'ReferenceProduct'), None)
    unit_of = f'{product["unit"]} of {product["name"]}' if product else 'unit of product'

    # The basis: most amounts divided by the same figure.
    exact = []
    for k in set(old_by) & set(new_by):
        a = sum(r['amount'] or 0 for r in old_by[k])
        b = sum(r['amount'] or 0 for r in new_by[k])
        if a and b and k[0] not in ('ReferenceProduct', 'ByProduct'):
            exact.append(b / a)
    factor = None
    if exact:
        common, count = collections.Counter(float(f'{x:.3g}') for x in exact).most_common(1)[0]
        near = [x for x in exact if abs(x / common - 1) < 0.005]
        if count >= 3 and abs(common - 1) > 0.01:
            factor = sum(near) / len(near)
            lines.append(('basis', f"Inputs and emissions were given for the herd's year: each "
                                   f"was divided by its yearly production, {_fig(1 / factor)} "
                                   f"{unit_of}, to give the amounts per {unit_of}."))

    # Renamed to the ecoinvent names.
    renamed = list(dict.fromkeys((r['received'], r['name']) for rows in old_by.values()
                                 for r in rows if r['received'] != r['name']))
    if renamed:
        example = '; '.join(f'"{a}" -> "{b}"' for a, b in renamed[:2])
        lines.append(('renamed', f'{len(renamed)} flow name{"s" if len(renamed) > 1 else ""} '
                                 f'changed to the ecoinvent name{"s" if len(renamed) > 1 else ""} '
                                 f'(e.g. {example}).'))

    # Merged, moved, removed, added.
    merged = [k for k in set(old_by) & set(new_by) if len(old_by[k]) > 1 and len(new_by[k]) == 1]
    for k in sorted(merged, key=lambda k: k[1]):
        parts = new_by[k][0]['comment'].startswith('The sum of')
        lines.append((f'merged:{k[1]}', f'{k[1]}: the {len(old_by[k])} rows given were combined '
                                        f'into one' + ('; its comment gives each part.' if parts
                                                       else '.')))
    moved = [k for k in set(old_by) & set(new_by)
             if {r['place'] for r in old_by[k]} != {r['place'] for r in new_by[k]}
             and k[0] in ('ToEnvironment', 'FromEnvironment') and k not in merged]
    # The pesticides' emissions, moved or added: one line, not one per
    # substance -- OLCA-Pest splits every one of them.
    from skill_checks import _pesticide_set
    pesticides = {p.lower() for p in _pesticide_set()}
    if any(k[1].lower() in pesticides for k in moved) or any(
            k[0] == 'ToEnvironment' and k[1].lower() in pesticides for k in set(new_by) - set(old_by)):
        lines.append(('pesticides', 'All pesticide emissions split into air, soil and water with '
                                    'OLCA-Pest.'))
    moved = [k for k in moved if k[1].lower() not in pesticides]
    # Flows moved the same way: one line, as a reviewer writes it.
    ways = collections.defaultdict(list)
    for k in sorted(moved, key=lambda k: k[1]):
        ways[(_places(sorted({r['place'] for r in old_by[k]})),
              _places(sorted({r['place'] for r in new_by[k]})))].append(k[1])
    for (before, now), names in ways.items():
        if len(names) == 1:
            lines.append((f'moved:{names[0]}', f'{names[0]}: moved from {before} to {now}.'))
        else:
            lines.append((f'moved:{before}>{now}', f'{len(names)} emissions moved from {before} '
                                                   f'to {now}: {_listed(names)}.'))
    # Flows removed, renamed or added in their place: one line, not each flow.
    removed = sorted({k[1] for k in set(old_by) - set(new_by)})
    added = collections.defaultdict(list)
    for k in sorted(set(new_by) - set(old_by), key=lambda k: k[1]):
        if k[0] == 'ToEnvironment' and k[1].lower() in pesticides:
            continue                            # said with the pesticides
        rows = new_by[k]
        places = sorted({r['place'] for r in rows})
        label = k[1] + (f' (to {_places(places)})' if k[0] == 'ToEnvironment'
                        and (len(places) > 1 or k[1] == 'Water') else '')
        kind = ('land' if _LAND_RE.match(k[1]) else 'emissions' if k[0] == 'ToEnvironment'
                else 'resources' if k[0] == 'FromEnvironment'
                else 'reference' if k[0] == 'ReferenceProduct'
                else 'byproducts' if k[0] == 'ByProduct' else 'inputs')
        added[kind].append(label)
    if removed or added['inputs'] or added['resources']:
        lines.append(('nomenclature', 'Flows updated to meet the ecoinvent nomenclature.'))
    for kind, text in (('reference', 'Reference product added'),
                       ('byproducts', 'By-products added'), ('emissions', 'Emissions added'),
                       ('land', 'Land use added')):
        if kind == 'emissions' and len(added[kind]) == 1:
            name, _, places = added[kind][0].partition(' (')
            lines.append((f'added:{kind}', f'{name} added as an emission'
                                           + (f' {places.rstrip(")")}' if places else '') + '.'))
        elif added[kind]:
            lines.append((f'added:{kind}', f'{text}: {_listed(added[kind])}.'))

    # Amounts corrected beyond the basis.
    for k in sorted(set(old_by) & set(new_by), key=lambda k: k[1]):
        a = sum(r['amount'] or 0 for r in old_by[k])
        b = sum(r['amount'] or 0 for r in new_by[k])
        if not a and not b:
            continue
        expected = a * (factor if factor and k[0] not in ('ReferenceProduct', 'ByProduct') else 1)
        if expected and b and abs(b / expected - 1) <= 0.01:
            continue
        why = _reason(history, dataset, k[1])
        lines.append((f'amount:{k[1]}', f'{k[1]}: corrected from {_fig(expected)} to {_fig(b)} '
                                        f'{new_by[k][0]["unit"]} per {unit_of}'
                                        + (f' ({why})' if why else '') + '.'))

    # Comments and uncertainty, counted.
    commented = sum(1 for k, rows in new_by.items()
                    if any(r['comment'] for r in rows)
                    and {r['comment'] for r in rows} != {r['comment'] for r in old_by.get(k, [])})
    if commented:
        lines.append(('comments', f'{commented} exchange '
                                  f'{"comment" if commented == 1 else "comments"} completed with '
                                  f'the calculation and source.'))
    uncertain = sum(1 for k, rows in new_by.items()
                    if any(r['uncertain'] for r in rows)
                    and not any(r['uncertain'] for r in old_by.get(k, [])))
    if uncertain:
        lines.append(('uncertainty', f'Uncertainty added to {uncertain} '
                                     f'{"exchange" if uncertain == 1 else "exchanges"}.'))

    # The metadata.
    changed = [f for f in META_LABELS
               if _text(meta_now.get(f)) and _text(meta_now.get(f)) != _text(meta_before.get(f))]
    short = [f'{META_LABELS[f]} "{_date(_text(meta_now.get(f)))[:60]}"'
             for f in changed if f in SHORT_META]
    long_ = [META_LABELS[f] for f in changed if f not in SHORT_META]
    if short:
        lines.append(('meta', f'Metadata set: {_listed(short)}.'))
    if long_:
        texts = _listed(long_)
        lines.append(('meta-texts', f'{texts[:1].upper() + texts[1:]} completed.'))
    return lines
