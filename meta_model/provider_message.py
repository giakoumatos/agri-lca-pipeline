"""
The message to the data provider, at the top of the review's Verdict sheet.

What was corrected in the datasets and what is still needed from the data
provider, worded for them and ready to copy into an email.  It is rebuilt on
every run from the review itself -- the change log and the open Action_list
items -- so it always says where the datasets stand.

Written for someone who knows their data, not the review's checks: each open
point names its topic, says in plain words what was found -- with the
dataset's own figures where they make it clearer -- and what is needed: a
value, a confirmation or a choice.  No checklist rows, column ids or the
review's own vocabulary.  The datasets a point concerns are named when there
are a few, counted by crop when there are many.

Only what the provider can act on or should know is in it: the model's own
bookkeeping (a name it cannot check for want of a profile, a figure it could
not compare, wording the reviewer settles) stays in the review.  A kind of
finding with no wording here is still listed, from its note cleaned of the
review's vocabulary, so nothing is left out unnoticed.
"""

import collections
import re

import pandas as pd

import input_outputs as io_rules
import comment_checks as comments
from skill_checks import MANDATORY_PROPERTIES as MANDATORY

OWN_PRODUCTS = ('ReferenceProduct', 'ByProduct')

# Open findings that are the review's own business, not the provider's.
INTERNAL_KINDS = (
    'nomenclature',                         # no profile for the crop family yet
    'comment figures not checked',
    'house wording',                        # the reviewer rewords it
    'template instruction text left in a data cell',
    'not a dataset -- skipped',
    'property equations do not hold',       # Master Data's own values: for its maintainers
    *comments.INTERNAL_KINDS,               # spelling and repeats: the reviewer's to settle
)

# Changes Applied, as the provider reads them: (words in the logged issue or
# field, the sentence).  The first match wins; each sentence is said once.
DONE = (
    (('land occupation follows',),
     'Land occupation, and the land transformations computed with it, now follow the yield each '
     'dataset states.'),
    (('land transformation added',),
     'The missing land transformation was added, calculated as the ecoinvent review checklist '
     'does: 10,000 m2 divided by the yield (for a perennial crop, by the yield over the years of '
     'cultivation), from and to the land use occupied.'),
    (("occupation comment's yield",),
     'Yields read from the land occupation are back to the yield the occupation is computed with.'),
    (('property formula variables',),
     'Property formulas that used names defined nowhere (e.g. dry mass = WM - WWM) now have them '
     'as the variable names of the properties they stand for (wet mass, water in wet mass, dry '
     'mass).'),
    (('drip irrigation', 'irrigation technique named'),
     'The irrigation comments name the irrigation technique, and the water emissions follow '
     'its efficiency.'),
    (('applied without its emission', "project's emission model"),
     'Missing nitrogen and phosphorus emissions were added, and those off the emission factors of '
     'the other datasets corrected, with the factors the other datasets of the project use.'),
    (('enteric methane',),
     'The missing methane from the animals\' digestion was added, calculated from their feed '
     'intake as the WFLDB guidelines do.'),
    (('livestock water',),
     'The water the animals use now has its water output: 17 % of it released to surface water, '
     'the WFLDB default where no data are given (the other 83 % is consumed).'),
    (('diesel follows',),
     'The diesel of field operations whose amounts changed was recalculated with them.'),
    (("crop's name replaced",),
     "Other crops' names left in texts copied from other datasets were replaced by each "
     "dataset's own crop."),
    (('propert', 'ecoinvent defaults'),
     'Properties of purchased inputs were completed and aligned with the ecoinvent Master Data.'),
    (('allocation comment written',),
     'The allocation comment was written from the amounts and prices of the products, with the '
     'allocation factor of each.'),
    (('eur2005',), 'Prices were converted to EUR2005.'),
    (('zero',), 'Exchanges with a zero amount were removed.'),
    (('air', 'placement', 'compartment'),
     'Emissions were placed in the ecoinvent compartments.'),
    (('geograph',), 'Geographies were set to their ecoinvent codes.'),
    (('flow name', 'master data name', 'spelling', 'not in master data', 'product name'),
     'Flow names were corrected to their ecoinvent Master Data names.'),
    (('uncertainty', 'pedigree'),
     'Uncertainty and pedigree scores were completed following the Data Quality Guideline.'),
    (('yield', 'opening', 'normalisation', 'final stop', 'wording', 'empty --', 'sentence',
      'comment', 'period', 'dates'),
     'Metadata texts and exchange comments were harmonised to the standard wording.'),
)


def _clean(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    return str(value).strip()


def _first_sentence(text: str) -> str:
    text = _clean(text).split('\n')[0]
    match = re.match(r'(.+?[.!?])(\s|$)', text)
    return (match.group(1) if match else text)[:300]


def _join(names, quote=True) -> str:
    names = [f'"{n}"' if quote else str(n) for n in names]
    if not names:
        return ''
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def _sentence(text: str) -> str:
    """One or more sentences, capitalised, ending in exactly one full stop."""
    text = _clean(text).rstrip('. ')
    return text[:1].upper() + text[1:] + '.' if text else ''


def _number(text):
    try:
        return float(str(text).replace(',', ''))
    except (TypeError, ValueError):
        return None


def _fig(value) -> str:
    """A figure as the message writes it: three significant digits."""
    value = _number(value) if not isinstance(value, (int, float)) else value
    if value is None:
        return ''
    return f'{value:,.0f}' if abs(value) >= 1000 else f'{value:.3g}'


# ── The datasets a point concerns ───────────────────────────────────────────

def _crop_of(name: str) -> str:
    """'grape' of 'grape production, chianti, ...'; the activity's first words."""
    first = str(name).split(',')[0].strip()
    return re.sub(r'\s+production$', '', first) or first


def _which(datasets: list, names: list, shown: list | None = None) -> str:
    """The datasets of a point: all of them, up to three by name, more counted
    by crop ('5 of the 12 grape datasets') -- the review workbook lists each.
    `shown`: every name a point can give, the activities of a workbook of
    several among them (names, when none has several)."""
    datasets = sorted(set(datasets))
    total = len(names)
    if total > 1 and set(names) <= set(datasets):
        return ('both datasets' if total == 2 else f'all {total} datasets' if total > 4
                else f'all {["", "", "", "three", "four"][total]} datasets')
    if len(datasets) <= 3:
        return '; '.join(datasets)
    crops = collections.Counter(_crop_of(n) for n in (shown or names))
    mine = collections.Counter(_crop_of(d) for d in datasets)
    parts = []
    for crop, n in sorted(mine.items(), key=lambda kv: (-kv[1], kv[0])):
        of = max(crops.get(crop, n), n)
        parts.append(f'all {of} {crop} datasets' if n == of and of > 1 else
                     f'the {crop} dataset' if n == of else f'{n} of the {of} {crop} datasets')
    return parts[0] if len(parts) == 1 else f'{len(datasets)} datasets: ' + '; '.join(parts)


def _overview(project: str, names: list) -> str:
    """The datasets reviewed, for the opening sentence."""
    if len(names) == 1:
        return f'the {project} dataset ({names[0]})'
    if len(names) <= 4:
        return f'the {len(names)} {project} datasets ({"; ".join(names)})'
    crops = collections.Counter(_crop_of(n) for n in names)
    return (f'the {len(names)} {project} datasets ('
            + ', '.join(f'{n} {crop}' for crop, n in sorted(crops.items(), key=lambda kv: (-kv[1], kv[0])))
            + ')')


# ── The review's words, as the provider reads them ──────────────────────────

FIELDS = {
    'activityName': 'Activity name', 'generalComment': 'General comment',
    'technologyComment': 'Technology comment', 'timePeriodComment': 'Time period comment',
    'geographyComment': 'Geography comment', 'includedActivitiesStart': 'Included activities start',
    'includedActivitiesEnd': 'Included activities end', 'allocationComment': 'Allocation comment',
    'samplingProcedure': 'Sampling procedure', 'modellingAndValidation_extrapolations': 'Extrapolations',
    'extrapolations': 'Extrapolations', 'PV_comment': 'Production volume comment',
    'startDate': 'Start date', 'endDate': 'End date', 'geography': 'Geography',
}
# A parenthesis or sentence that speaks to the reviewer, not the provider.
_INTERNAL_BITS_RE = re.compile(r'\s*\((?:checklist|methodology|livestock methodology|a shifted cell'
                               r'|see |as WFLDB)[^)]*\)', re.I)
_INTERNAL_SENTENCE_RE = re.compile(
    r'your_fix|\byes\b (?:sets|takes|converts|writes)|for you to|in this pass|meta_spec|config/|'
    r'\bthe model\b|not changed automatically|re-?run|mapping tool|\bCorrections\b|Action_list|'
    r'proposed fix|\bpick (?:one|it)\b', re.I)


def _flow(column) -> str:
    """The flow an exchange finding is filed under: 'urea' of 'exchange:urea'."""
    column = _clean(column)
    name = column.split(':', 1)[1] if column.startswith('exchange') and ':' in column else column
    return name.split(' :: ')[0].strip()


def _topic(column) -> str:
    """What a finding is about, named for the provider."""
    column = _clean(column)
    if column.startswith(comments.CELL_PREFIX):
        named = comments.describe(column)
        return named[:1].upper() + named[1:]
    if column.startswith('exchange') and ':' in column:
        return f'"{_flow(column)}"'
    if column in FIELDS:
        return FIELDS[column]
    if not column or column.startswith('('):
        return 'Metadata'
    words = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', column.split('_')[-1]).lower()
    return words[:1].upper() + words[1:]


def _readable(note) -> str:
    """A finding's note without the review's own vocabulary: its first two
    sentences that speak to the provider."""
    text = _INTERNAL_BITS_RE.sub('', _clean(note).split('\n')[0]).replace(' -- ', '; ')
    sentences = [s for s in re.split(r'(?<=[.!?])\s+', text)
                 if s.strip() and not _INTERNAL_SENTENCE_RE.search(s)]
    return _sentence(' '.join(sentences[:2]))


# ── What was done ───────────────────────────────────────────────────────────

def _done(history: pd.DataFrame, labels: dict, products: dict) -> list:
    lines, said = [], set()
    if history is None or history.empty:
        return lines
    rows = history.fillna('').astype(str)
    # A logged rename to a bare number was an answer misread (a price taken
    # for a name), undone since: not a correction to report.
    rows = rows[~rows['after'].str.contains(r"renamed to '[\d.,\s]+'", regex=True)]

    renamed = rows[(rows['field'] == 'activityName') & rows['after'].str.strip().ne('')]
    if not renamed.empty:
        names = sorted({labels.get(d, d) for d in renamed['dataset']})
        lines.append('Activity names now follow the ecoinvent pattern, e.g. '
                     + _join(names[:2]) + '.')
        said.add('names')

    # Own products renamed or given properties -- by an answer in the review
    # or an edit in the split Excel -- told as the datasets now have them.
    own = r'\[(?:ReferenceProduct|ByProduct)\]'
    renamed_to, filled = set(), set()
    for _, row in rows.iterrows():
        after = row['after']
        renamed_to |= set(re.findall(r'\[exchanges\] added: (.+?) ' + own, after))
        renamed_to |= set(re.findall(r"renamed to '(.+?)'", after)) \
            if row['field'].startswith('exchange:') else set()
        filled |= set(re.findall(r'\[properties\] added: (.+?) ' + own, after))
        if re.search('price missing|mandatory properties', row['issue']):
            filled.add(row['field'].split(':', 1)[-1])
    current = {n: props for d in products.values() for n, props in d.items()}
    names = sorted(n for n in renamed_to if n in current)
    if names:
        lines.append(('The product is now named ' if len(names) == 1
                      else 'The products are now named ') + _join(names) + '.')
    for name in sorted(n for n in filled if n in current):
        props, parts = current[name], []
        if all(p in props for p in MANDATORY):
            parts.append('its full set of properties')
        if 'price' in props:
            parts.append(f'a price of {props["price"]}')
        if parts:
            lines.append(f'"{name}" now has ' + ' and '.join(parts) + '.')

    other = 0
    for _, row in rows.iterrows():
        text = f'{row["issue"]} {row["field"]}'.lower()
        if 'activity name' in text or row['field'] == 'activityName' \
                or 'split excel' in text or 'price missing' in text \
                or 'mandatory properties' in text or 'could not be applied' in text \
                or 'answer undone' in text:
            continue
        sentence = next((s for words, s in DONE if any(w in text for w in words)), None)
        if sentence is None:
            other += 1
        elif sentence not in said:
            said.add(sentence)
            lines.append(sentence)
    if other:
        lines.append(f'{other} further {"correction" if other == 1 else "corrections"}, listed in '
                     f'the review workbook.')
    return lines


# ── What is still needed ────────────────────────────────────────────────────

def _period(text) -> str:
    """'2018 - 2018' -> '2018'."""
    match = re.fullmatch(r'\s*(\S+)\s*-\s*(\S+)\s*', _clean(text))
    return match.group(1) if match and match.group(1) == match.group(2) else _clean(text)


def _internal(kind) -> bool:
    return any(kind == k or kind.startswith(k) or kind.endswith(k) for k in INTERNAL_KINDS)


_CARBON_PART_RE = re.compile(r'(?P<name>[^;:]+?) (?P<amount>[\d.eE+-]+) kg x (?P<content>[\d.eE+-]+) C '
                             r'\((?P<source>[^)]*)\) x 44/12 = (?P<co2>[\d.eE+-]+) kg')
_KG_RE = re.compile(r'([-+]?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?)\s*kg\b')
_M2_RE = re.compile(r'([-+]?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?)\s*m2\b')
_M3_RE = re.compile(r'([-+]?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?)\s*m3\b')
_LAND_USE_RE = re.compile(r'occupies (?P<occupied>.+?) but transforms land to (?P<to>.+?):')


def _figure_in(text, pattern=_KG_RE, last=True):
    found = pattern.findall(_clean(text))
    return _number(found[-1 if last else 0]) if found else None


def _fossil_co2(f) -> str:
    """The CO2 the carbon of a fuel, urea or lime becomes, in the dataset's figures."""
    parts = [m.groupdict() for m in _CARBON_PART_RE.finditer(_clean(f.note))]
    fuels = [p for p in parts if io_rules._FUEL_RE.search(p['name'].strip())]
    applied = [p for p in parts if p not in fuels]
    names = list(dict.fromkeys(p['name'].strip() for p in parts))
    calc ='; '.join(f'{_fig(p["amount"])} kg' + (f' of {p["name"].strip()}' if len(parts) > 1 else '')
                     + f' × {_fig(p["content"])} kg carbon per kg × 44/12 (carbon to CO2) = '
                       f'{_fig(p["co2"])} kg CO2' for p in parts)
    if fuels and not applied:
        topic = ('Diesel' if all('diesel' in n.lower() for n in names) else 'Fuel') + ' and its CO2 emission'
        said = (f'the dataset uses {_join([f"{_fig(p["amount"])} kg of {p["name"].strip()}" for p in fuels], False)}. '
                f'When it is burned, its carbon is released as fossil CO2: {calc}.')
    elif applied and not fuels:
        topic = 'CO2 from urea and lime'
        said = (f'when {_join(names, False)} {"is" if len(names) == 1 else "are"} applied to the field, '
                f'the carbon {"it contains" if len(names) == 1 else "they contain"} is released as '
                f'fossil CO2 (IPCC 2006): {calc}.')
    else:
        topic = 'CO2 from fuel, urea and lime'
        said = (f'the carbon in {_join(names, False)} is released as fossil CO2 when they are burned '
                f'or applied: {calc}.')
    if not parts:
        said = _readable(f.note)[:1].lower() + _readable(f.note)[1:]
    present = None if _clean(f.found).startswith('no ') else _figure_in(f.found)
    expected = _figure_in(f.expected)
    text = (f'{topic} ({{where}}): {said} The dataset reports '
            + (f'{_fig(present)} kg of fossil CO2.' if present is not None else 'no fossil CO2.'))
    if expected:
        text += (f' We propose to set "Carbon dioxide, fossil" (to air) to {_fig(expected)} kg; please '
                 f'confirm, or tell us how your figure was calculated.')
    if fuels:
        # The ecoinvent product that is the fuel burned, its exhaust included.
        burned = ('"diesel, burned in agricultural machinery"'
                  if all('diesel' in p['name'].lower() for p in fuels) else
                  '"petrol, unleaded, burned in machinery"'
                  if all(re.match(r'petrol|gasoline', p['name'], re.I) for p in fuels) else '')
        text += (' Please also check that the other exhaust emissions of burning it (nitrogen oxides, '
                 'carbon monoxide, particulate matter and others) are included'
                 + (f', or enter the fuel as {burned} (in MJ), which includes them all.' if burned else '.'))
    return text


def _land(kind, f) -> str | None:
    """The land use and transformation points."""
    note, found = _clean(f.note), _clean(f.found)
    where = '{where}'
    if kind == io_rules.KIND_OCCUPATION:
        use = re.sub(r'(?i)^occupation,\s*', '', _flow(f.column))
        if io_rules.LAND_NO_YEARS in note:
            return (f'Land transformation ({where}): it is missing. For a perennial crop it is '
                    f'calculated as 10,000 m2 divided by the total yield over the life of the '
                    f'plantation (the yearly yield × the years of cultivation). Please tell us how '
                    f'many years the plantation is cultivated.')
        if io_rules.LAND_NO_YIELD in note:
            return (f'Land transformation ({where}): it is missing. It is calculated as 10,000 m2 '
                    f'divided by the yield, which the dataset does not state. Please give the yield '
                    f'in kg per hectare.')
        return (f'Land transformation ({where}): the dataset gives the land occupation ("{use}") but '
                f'no land transformation, and it cannot be calculated from the dataset. Please give '
                f'the area transformed per kg of product, and the land use before and after.')
    if kind == io_rules.KIND_LAND_BALANCE:
        areas = _M2_RE.findall(found)
        proposed = _figure_in(f.proposal, _M2_RE, last=False) if _clean(f.proposal) else None
        return (f'Land transformation ({where}): the area transformed from the previous land use '
                + (f'({_fig(areas[0])} m2) and the area transformed to the new one ({_fig(areas[1])} m2) '
                   if len(areas) == 2 else 'and the area transformed to the new one ')
                + 'differ, but they must be the same. '
                + (f'We propose {_fig(proposed)} m2 for both, the area that matches the land '
                   f'occupation; please confirm.' if proposed else 'Please tell us which one is right.'))
    if kind == io_rules.KIND_LAND_PAIR:
        if 'no Transformation, from' in found:
            return (f'Land transformation ({where}): the dataset has "{_flow(f.column)}" but no '
                    f'"Transformation, from" of the same area. Which land use was the land before (for '
                    f'example annual crop, permanent crop, pasture or forest)?')
        target = re.match(r'(Transformation, to (?!«).+?) [\d.eE+-]+ m2$', _clean(f.expected))
        return (f'Land transformation ({where}): the dataset has "{_flow(f.column)}" but no '
                f'"Transformation, to" of the same area. '
                + (f'We propose "{target.group(1)}", the land use the dataset occupies; please confirm.'
                   if target else 'Which land use is the land transformed to?'))
    if kind == io_rules.KIND_LAND_TYPE:
        match = _LAND_USE_RE.search(note)
        if match:
            return (f'Land use ({where}): the land is occupied as "{match["occupied"]}" but transformed '
                    f'to "{match["to"]}". Land is transformed to the use that then occupies it, so the '
                    f'two should be the same. Which one is right?')
    return None


def _water(kind, f) -> str | None:
    where = '{where}'
    if kind == io_rules.KIND_LIVESTOCK_WATER:
        return (f'Water balance ({where}): the dataset takes in water for the animals '
                f'("{_flow(f.column)}") but reports none leaving the farm. Where no data are given, '
                f'the WFLDB guidelines count 83 % of the water animals use as consumed and 17 % as '
                f'released. We propose to add the released 17 %, '
                f'{_fig(_figure_in(f.expected, _M3_RE))} m3, as water to surface water; please '
                f'confirm, or give the water that leaves the farm if you know it.')
    if kind == io_rules.KIND_WATER and 'cleaning water' in _clean(f.found):
        return (f'Water balance ({where}): the dataset takes in cleaning water ("{_flow(f.column)}") '
                f'but reports no water leaving the farm. Unlike the animals\' drinking water, it is '
                f'not consumed: it evaporates (to air) or drains away (to surface and ground water). '
                f'Please add the water outputs, or tell us where the water goes.')
    if kind == io_rules.KIND_WATER:
        return (f'Water balance ({where}): the dataset takes in water ("{_flow(f.column)}") but reports '
                f'no water leaving the field. Water taken in leaves again -- it evaporates (to air) or '
                f'drains away (to surface and ground water) -- unless it ends up in the product. '
                + ('We propose to treat it as the water the fertilisers and pesticides are sprayed '
                   'with, which evaporates (to air); please confirm.' if _clean(f.proposal) else
                   'Please add the water outputs, or tell us where the water goes.'))
    if kind == io_rules.KIND_IRRIGATION:
        ask = ('Which irrigation technique is used: drip, sprinkler or surface irrigation?'
               if f.options else
               'We have calculated them from the irrigation technique; please confirm, or send your '
               'own water balance.' if _clean(f.proposal) and io_rules.PLACEHOLDER not in f.proposal
               else 'Please give the irrigation technique (drip, sprinkler or surface) or its '
                    'efficiency, or your own water balance.')
        return (f'Irrigation water ({where}): the dataset uses irrigation water but reports no water '
                f'leaving the field. The water outputs follow from the irrigation efficiency: the '
                f'share the crop uses goes to air, the rest to surface and ground water. {ask}')
    if kind == io_rules.KIND_IRRIGATION_BALANCE:
        match = re.search(r'irrigation is ([\d.eE+-]+) m3 .*?add up to ([\d.eE+-]+) m3', _clean(f.note))
        return (f'Irrigation water ({where}): the water leaving the field '
                + (f'({_fig(match[2])} m3) does not add up to the irrigation water ({_fig(match[1])} m3)'
                   if match else 'does not add up to the irrigation water')
                + '. All irrigation water leaves the field, evaporated or drained, so the two should '
                  'be equal. Please check the water outputs.')
    if kind == io_rules.KIND_IRRIGATION_TECHNIQUE:
        return (f'Irrigation water ({where}): {_clean(f.found)}, which does not match the irrigation '
                f'technique. We propose the water outputs that follow from the technique; please '
                f'confirm, or tell us the irrigation efficiency you used.')
    return None


def _formulas(actions: list) -> list:
    """The undefined formula variables, one point per formula: [(text, datasets)]."""
    grouped: dict = {}
    for action in actions:
        f = action['finding']
        match = re.search(r'mathematicalRelation of (.+?) but is no', _clean(f.note))
        owners = match.group(1) if match else ''
        entry = grouped.setdefault((owners, tuple(sorted(action['datasets']))), [])
        if _clean(f.found) not in entry:
            entry.append(_clean(f.found))
    out = []
    for (owners, datasets), tokens in grouped.items():
        # Where each formula is, as the note says it: '"soybean seed, for
        # sowing"' (its exchange row), 'the dry mass property of "..."' (the
        # properties sheet), 'the parameters sheet'; '; '-separated.
        places = [p.strip() for p in owners.split('; ') if p.strip()]
        places = [f'"{p}"' if '"' not in p and not p.startswith('the ') else p for p in places]
        places = [p + ' (properties sheet)' if ' property of ' in p else p for p in places]
        what = ('a formula of the dataset uses' if not places else
                f'a formula in {places[0]} uses' if len(places) == 1 and places[0].endswith(' sheet') else
                f'the formula of {_join(places, False)} uses' if len(places) == 1 else
                f'the formulas of {_join(places, False)} use')
        one = len(tokens) == 1
        out.append((f'Formulas ({{where}}): {what} {_join(tokens)}, which {"is" if one else "are"} '
                    f'not defined in the dataset, so the amount cannot be calculated. Please define '
                    + ('it (as a parameter with its value), or write the value into the formula.'
                       if one else 'them (as parameters with their values), or write the values '
                                   'into the formula.'), list(datasets)))
    return out


def _citations(actions: list) -> list:
    """The short-form citations of every dataset, one point: [(text, datasets)]."""
    cited, datasets = [], []
    for action in actions:
        for c in re.findall(r"'([^']+)'", _clean(action['finding'].found)):
            c = c.strip(' ()[];,')
            if c.count('(') != c.count(')'):            # 'Ribaudo (2017', cut at its bracket
                c = re.sub(r'\s*[()]\s*', ' ', c).strip()
            if c and c not in cited:
                cited.append(c)
        datasets += [d for d in action['datasets'] if d not in datasets]
    listed = (_join(cited) if len(cited) <= 6 else
              ', '.join(f'"{c}"' for c in cited[:6]) + f' and {len(cited) - 6} more')
    return [('Sources ({where}): some sources are cited only in short form'
             + (f' ({listed})' if cited else '')
             + '. Please send the full reference of each: author, title, publisher or journal, '
               'year, and a URL or DOI.', datasets)]


def _packaging(actions: list) -> list:
    """The packaging of the fertilisers and pesticides, one point per set of
    datasets: [(text, datasets)]."""
    grouped: dict = {}
    for action in actions:
        what = 'pesticides' if 'pesticide' in _flow(action['finding'].column) else 'fertilisers'
        grouped.setdefault(tuple(sorted(action['datasets'])), set()).add(what)
    out = []
    for datasets, whats in grouped.items():
        what = ' and '.join(sorted(whats))
        per = ' or '.join(w[:-1] for w in sorted(whats))
        out.append((f'Packaging ({{where}}): the {what} applied come packaged, but the packaging is '
                    f'not in the dataset. Please give the packaging material (kg per kg of {per} '
                    f'applied).', list(datasets)))
    return out


_WATER_REGIME_RE = re.compile(r'the text says "(?P<said>[\w -]+)", but the inventory has (?P<has>an|no) '
                              r'irrigation exchange')


def _request(action: dict) -> str | None:
    """One action item as a request to the provider, '{where}' standing for
    its datasets; None when it is internal."""
    kind = action['issue']
    sample = f = action['finding']
    if getattr(f, 'origin', ''):
        # A decision put to the review: the provider's to answer only once it
        # is sent to them, and then in the words the decision gives.
        request = _clean(getattr(f, 'request', ''))
        topic = _clean(f.column).partition(':')[2].strip() or _clean(kind)
        return f'{topic[:1].upper() + topic[1:]} ({{where}}): {request}' if request else None
    if _internal(kind):
        return None
    where = '{where}'
    item = _topic(sample.column)
    found, expected, note = _clean(f.found), _clean(f.expected), _clean(f.note)
    found = re.sub(r' 00:00:00\b', '', found)
    if kind == 'price missing':
        return (f'{item} price ({where}): the dataset gives no price for this product, so the '
                f'economic allocation cannot be calculated. Please give its price, with the currency '
                f'and year.')
    if kind == 'mandatory properties missing':
        missing = _join(found.replace('missing: ', '').split(', '), quote=False)
        return (f'{item} properties ({where}): please give its {missing} (per kg of product). They '
                f'are needed for the mass and carbon balances of every dataset that uses it.')
    regime = _WATER_REGIME_RE.search(note)
    if regime:
        return (f'Water regime ({where}): the text says the crop is {regime["said"]}, but the '
                f'inventory has {"irrigation" if regime["has"] == "an" else "no irrigation"}. Is the '
                f'crop irrigated or rainfed? Please correct the text or the inventory.')
    if kind == 'property deviates from Master Data':
        return (f'{item} properties ({where}): some differ from the ecoinvent Master Data ({found}). '
                f'If they are measured values, please give their source; otherwise we will use the '
                f'Master Data values.')
    match = re.match(r'(\w+) opening not standard', kind)
    if match:
        field = FIELDS.get(match.group(1), match.group(1))
        example = ('"This activity starts after the harvest of the previous crop…"'
                   if 'Start' in match.group(1) else '"This activity ends with …"')
        return (f'"{field}" ({where}): this field should open in the standard way, e.g. '
                f'{example}. Please send a revised text.')
    if kind.startswith('the dates do not cover'):
        return (f'Time period ({where}): the dataset dates cover {found}, but the general comment '
                f'describes a different production period. Which period do the data represent?')
    if kind == 'the dates and timePeriodComment disagree':
        dates = re.sub(r'^dates\s+', '', found)
        said = re.sub(r'^timePeriodComment says\s+', '', expected)
        return (f'Time period ({where}): the dataset dates are {dates}, but the time period comment '
                f'says {said}. Which period do the data represent?')
    if kind == 'production volume source outside the dataset period':
        volume = [int(y) for y in re.findall(r'\b(?:19|20)\d\d\b', found)]
        period = [int(y) for y in re.findall(r'\b(?:19|20)\d\d\b', expected)]
        later = bool(volume and period) and min(volume) > max(period)
        return (f'Production volume ({where}): it refers to {_period(found)}, while the dataset '
                f'covers {_period(expected)}. '
                + ('Do you have a figure for the dataset period? Otherwise, please confirm that this '
                   'one represents it.' if later else
                   'Do you have a more recent figure? Otherwise, please confirm that it is the best '
                   'available.'))
    if kind == 'yield line missing':
        return (f'Yield ({where}): the yield is not stated. Please give it in kg per hectare: the '
                f'land occupation and transformation and the field operations per kg are calculated '
                f'from it.')
    if kind == 'herd size not stated':
        return (f'Herd size ({where}): the dataset does not say how many animals the herd has. '
                f'Please give the number of animals, by category if the herd has them (breeding '
                f'females, breeding males, young animals).')
    if kind == 'herd production not stated':
        produced = re.search(r'\]\s*(\S+) of (.+?) per year', expected)
        what = f'{produced.group(1)} of {produced.group(2)}' if produced else 'its reference product'
        return (f'Herd production ({where}): the dataset does not say how many {what} the herd '
                f'produces a year. Please give it: every input and emission per '
                f'{produced.group(1) if produced else "unit"} is the herd\'s yearly total divided by it.')
    if kind == 'years of production not stated':
        return (f'Years of production ({where}): the reference product is meat, but the dataset does '
                f'not give its total years of production. Please give them.')
    if kind == io_rules.KIND_FOSSIL_CO2:
        return _fossil_co2(f)
    if kind in (io_rules.KIND_OCCUPATION, io_rules.KIND_LAND_BALANCE, io_rules.KIND_LAND_PAIR,
                io_rules.KIND_LAND_TYPE):
        return _land(kind, f) or f'Land use ({where}): {_readable(note)}'
    if kind in (io_rules.KIND_WATER, io_rules.KIND_IRRIGATION, io_rules.KIND_IRRIGATION_BALANCE,
                io_rules.KIND_IRRIGATION_TECHNIQUE, io_rules.KIND_LIVESTOCK_WATER):
        return _water(kind, f)
    if kind in (io_rules.KIND_NITROGEN, io_rules.KIND_PHOSPHORUS):
        nutrient, symbol = (('nitrogen', 'N') if kind == io_rules.KIND_NITROGEN else ('phosphorus', 'P'))
        if 'content of' in note:
            return (f'{nutrient.capitalize()} emissions ({where}): they are missing. We can compute '
                    f'them with the same factors as your other datasets once we know the {nutrient} '
                    f'content of the manure applied. Please provide it (kg {symbol} per kg of manure).')
        return (f'{nutrient.capitalize()} emissions ({where}): they are missing. We propose to compute '
                f'them with the same factors as your other datasets. Please confirm.')
    if kind == io_rules.KIND_NUTRIENT_MODEL:
        return (f'Nutrient emissions ({where}): some nitrogen or phosphorus emissions do not follow '
                f'the emission factors of your other datasets (they seem computed from part of the '
                f'fertiliser applied, or with another rate). Please correct them, or explain why '
                f'these datasets differ.')
    if kind == io_rules.KIND_METALS:
        return (f'Heavy metals ({where}): the fertilisers and manure applied bring heavy metals '
                f'(cadmium, chromium, copper, lead, mercury, nickel, zinc) onto the field, but no heavy '
                f'metal emission to soil or water is reported. Please add them, for example '
                f'calculated with the SALCA heavy metal model.')
    if kind == io_rules.KIND_PESTICIDE:
        names = found.replace('no emission for: ', '')
        return (f'Pesticide emissions ({where}): no emission is reported for {names}. Every pesticide '
                f'applied ends up in the environment; unless you have better data, we will use the '
                f'ecoinvent default (all of it emitted to agricultural soil). Please confirm.')
    if kind == io_rules.KIND_PACKAGING:
        what = 'pesticides' if 'pesticide' in _flow(f.column) else 'fertilisers'
        return (f'Packaging ({where}): the {what} applied come packaged, but the packaging is not in '
                f'the dataset. Please give the packaging material (kg per kg of {what[:-1]} applied).')
    if kind == io_rules.KIND_CO2_UPTAKE:
        return (f'CO2 uptake ({where}): the CO2 the crop takes up from the air should equal the carbon '
                f'that leaves in the harvested products (and in biogenic emissions), i.e. '
                f'{_fig(_figure_in(expected))} kg of CO2, but the dataset gives '
                f'{_fig(_figure_in(found))} kg. Please check the "Carbon dioxide, in air" amount, or '
                f'the dry mass and carbon content of the product.')
    if kind == io_rules.KIND_LIVESTOCK:
        missing = found.replace('missing: ', '')
        return (f'Livestock emissions ({where}): the dataset has no {missing}. Animals emit methane '
                f'(from digestion and manure) and their manure emits ammonia, nitrous oxide, '
                f'nitrogen oxides and nitrate, whether it is stored or left on the pasture. Please '
                f'add them, calculated as the WFLDB guidelines do (we give each formula in the '
                f'review) or with your own method, and name the method in each comment. We need '
                f'the herd\'s feed intake, the nitrogen it excretes, how the manure is managed and '
                f'the climate.')
    if kind == io_rules.KIND_ENTERIC:
        return (f'Enteric methane ({where}): the dataset has no methane. Calculated from the '
                f'animals\' feed intake as the WFLDB guidelines do, the methane from digestion is '
                f'{_fig(_figure_in(expected))} kg. We propose to add it; please confirm, or give '
                f'your own figure.')
    if kind == io_rules.KIND_LIVESTOCK_CALC and 'Methane' in _flow(f.column):
        return (f'Enteric methane ({where}): the dataset gives {_fig(_figure_in(found))} kg. '
                f'Calculated from the animals\' feed intake as the WFLDB guidelines do, the '
                f'methane from digestion is {_fig(_figure_in(expected))} kg. Please check your '
                f'figure, or tell us the method it was calculated with.')
    if kind == io_rules.KIND_LIVESTOCK_CALC:
        return (f'Nitrogen oxides ({where}): the dataset gives {_fig(_figure_in(found))} kg. The '
                f'WFLDB guidelines take 40 % of the nitrogen lost from manure as gas to be nitrogen '
                f'oxides and 60 % ammonia; with the dataset\'s ammonia this gives '
                f'{_fig(_figure_in(expected))} kg. Does your ammonia figure stand for the ammonia '
                f'alone, or for all the nitrogen lost as gas (then we split it 60 % ammonia, 40 % '
                f'nitrogen oxides)? Please also tell us how the nitrogen oxides were calculated.')
    if kind == 'organic production with synthetic nitrogen fertiliser':
        used = re.search(r'the inventory has:\s*(.+?)\.?$', note)
        return (f'Organic production ({where}): the dataset is organic, but its inventory includes '
                f'synthetic nitrogen fertiliser{f" ({used.group(1)})" if used else ""}. Is the '
                f'fertiliser organic (manure, compost), or is the production not organic?')
    if kind == 'flow entered more than once':
        match = re.match(r'(\d+) rows in .*?\(amounts (.+)\)$', found)
        amounts = [_fig(a) for a in match.group(2).split(', ')] if match else []
        listed = ', '.join(amounts[:5]) + (', …' if len(amounts) > 5 else '')
        return (f'{item} ({where}): it is entered '
                + (f'{match.group(1)} times (amounts {listed})' if match else 'more than once')
                + '. If these are parts of one total, please say in the comment what each part is, '
                  'and we will merge them; otherwise, please tell us which one is right.')
    if kind.startswith('Short-form citations'):
        cited = re.findall(r"'([^']+)'", found)
        return (f'Sources ({where}): some sources are cited only in short form'
                + (f' ({_join(cited[:4])})' if cited else '')
                + '. Please send the full reference of each: author, title, publisher or journal, '
                  'year, and a URL or DOI.')
    if kind == 'unit differs from Master Data':
        match = re.search(r'defines "(.+?)" in (\S+), the dataset gives (\S+?)\.', note)
        if match:
            return (f'"{match[1]}" ({where}): it is given in {match[3]}, while ecoinvent measures it in '
                    f'{match[2]}. '
                    + ('We will convert it, amount and unit together, unless you tell us otherwise.'
                       if 'converts it' in note else
                       f'There is no fixed conversion between the two: please give the amount in '
                       f'{match[2]}, or tell us which flow was meant.'))
    if kind == 'exchange name is not an ecoinvent product':
        return (f'{item} ({where}): there is no ecoinvent product of this name, so it cannot be '
                f'linked to its supplier. Please tell us what it is, or which ecoinvent product it '
                f'corresponds to.')
    if kind == 'exchange name is not an ecoinvent elementary flow':
        return (f'{item} ({where}): there is no ecoinvent emission or resource of this name. Please '
                f'tell us which substance it is (its CAS number helps us match it).')
    if kind == 'allocation sources not named':
        return (f'Allocation ({where}): we wrote the allocation comment from the amounts and prices '
                f'of the products, but the dataset does not say where the yields and prices come '
                f'from, so the comment names you, the data provider, as their source. If they come '
                f'from a publication or from statistics, please send the reference of each: author, '
                f'title, year, and a URL or DOI.')
    if kind == 'empty':
        return (f'{item} ({where}): this field is empty, and its content cannot be taken from the '
                f'dataset. Please send the text.')
    if kind == 'uncertainty or pedigree missing':
        match = re.match(r'(\d+) exchange\(s\) without them: (.+?)\. ', note)
        names = re.findall(r'(?:^|; )([^;(]+?) \(', match.group(2)) if match else []
        return (f'Uncertainty ({where}): '
                + (f'{match.group(1)} exchanges' if match else 'some exchanges')
                + ' have no uncertainty information or pedigree scores'
                + (f' (e.g. {_join(names[:3])})' if names else '')
                + '. Please give them, or tell us the data source of each so that we can score them.')
    if kind == 'zero-amount exchanges':
        return (f'Zero amounts ({where}): {found} '
                f'{"has" if ";" not in found else "have"} an amount of 0. Shall we delete '
                f'{"it" if ";" not in found else "them"}, or are values missing?')
    if kind == 'geography is not a master-data shortname':
        options = expected.replace(' or ', ', ')
        return (f'Geography ({where}): "{found}" is not an ecoinvent geography. Which region do the '
                f'data represent' + (f': {options}?' if options else '?'))
    if kind == comments.KIND_CALCULATION:
        return (f'{item} ({where}): the calculation "{found}" comes out at {_fig(_number(expected))}. '
                f'Which figure is right? Please correct the comment or the amount.')
    if kind == comments.KIND_FIGURE:
        return (f'{item} ({where}): it gives {found.split(";")[0].replace(" in the comment", "")}, '
                f'but the amount is {found.split("amount ")[-1]}. Which one is right?')
    if kind == comments.KIND_ZERO:
        said, _, amount = found.partition('; amount ')
        return (f'{item} ({where}): it says {said}, but the amount is {amount}. Please correct the '
                f'comment, or the amount if it should be zero.')
    if kind == comments.KIND_SOURCE:
        return (f'{item} ({where}): it refers to {found} without naming it. Please give the full '
                f'reference: author(s), title, publisher, year, and a URL or DOI.')
    if kind == comments.KIND_NO_COMMENT:
        count, _, names = found.partition(': ')
        return (f'Exchange comments ({where}): {count} have no comment ({names}). Please say for '
                f'each how its amount was obtained: the source, or the calculation with its '
                f'figures.')
    if kind == 'amount contradicts its comment':
        return (f'{item} ({where}): {_first_sentence(note)} Please correct the amount '
                f'or the comment.')
    said = _readable(note) or _sentence(kind)
    # Lower case after the colon, as every other point -- not an acronym ('CO2').
    if len(said) > 1 and said[1].islower():
        said = said[0].lower() + said[1:]
    return f'{item} ({where}): {said}'


def _requests(actions: list, names: list) -> list:
    # The same request for several Action_list rows (one issue, different
    # current texts) is asked once, for all their datasets together.
    asked: dict = {}

    def ask(text, datasets):
        if text:
            asked.setdefault(text, [])
            asked[text] += [d for d in datasets if d not in asked[text]]
    products = [a for a in actions if a['issue'] == 'product name not an ecoinvent product']
    # A workbook of several activities: a point of one of them names it, not
    # the workbook (Olive,TN's olive_datasets_TN_new holds four).
    activities = collections.defaultdict(set)
    for action in actions:
        if len(action['datasets']) == 1 and _clean(action['finding'].activity):
            activities[action['datasets'][0]].add(_clean(action['finding'].activity))
    several = {label for label, acts in activities.items() if len(acts) > 1 and label not in acts}
    shown = [n for n in names if n not in several] + sorted(
        {a for label in several for a in activities[label]})
    actions = [{**a, 'datasets': [_clean(a['finding'].activity)]}
               if len(a['datasets']) == 1 and a['datasets'][0] in several
               and _clean(a['finding'].activity) else a for a in actions]
    # Kinds asked together, at the place of their first row: one formula's
    # variables, every dataset's short-form citations, the packaging.
    together = {'formula uses an undefined variable': _formulas,
                'Short-form citations': _citations,
                io_rules.KIND_PACKAGING: _packaging}

    def joined(action):
        return next((k for k in together if action['issue'].startswith(k)), None)
    rows = collections.defaultdict(list)
    for action in actions:
        if joined(action):
            rows[joined(action)].append(action)
    # The yield asked for once: its own point says the land needs it too.
    no_yield = {d for a in actions if a['issue'] == 'yield line missing' for d in a['datasets']}
    for action in actions:
        if action in products:
            continue
        kind = joined(action)
        if kind:
            if action is rows[kind][0]:
                for text, datasets in together[kind](rows[kind]):
                    ask(text, datasets)
            continue
        if action['issue'] == io_rules.KIND_OCCUPATION \
                and io_rules.LAND_NO_YIELD in _clean(action['finding'].note) \
                and set(action['datasets']) <= no_yield:
            continue
        ask(_request(action), action['datasets'])
    lines = [line.replace('{where}', _which(datasets, names, shown))
             for line, datasets in asked.items()]
    if products:
        flows = [_flow(a['finding'].column) for a in products]
        lines.append(f'Product names: {_join(flows)} '
                     f'{"is not an existing ecoinvent product" if len(flows) == 1 else "are not existing ecoinvent products"}. '
                     f'Please confirm they should be created as new products, or tell us which '
                     f'existing product they correspond to.')
    return lines


# ── The message ─────────────────────────────────────────────────────────────

def own_products(sheets: dict) -> dict:
    """{product name: {property: 'amount unit'}} of a dataset's own products."""
    exchanges, properties = sheets.get('exchanges'), sheets.get('properties')
    if exchanges is None or 'group' not in exchanges.columns:
        return {}
    names = [_clean(n) for n in exchanges.loc[exchanges['group'].isin(OWN_PRODUCTS), 'name']]
    found = {n: {} for n in names if n}
    if properties is not None and {'name', 'propertyName'} <= set(properties.columns):
        for _, p in properties.iterrows():
            name = _clean(p.get('name'))
            if name in found and _clean(p.get('amount')):
                try:
                    amount = f'{float(p.get("amount")):g}'
                except (TypeError, ValueError):
                    amount = _clean(p.get('amount'))
                found[name][_clean(p.get('propertyName')).lower()] = \
                    f'{amount} {_clean(p.get("unitName"))}'.strip()
    return found


def lines(project: str, actions: list, history: pd.DataFrame, labels: dict,
          products: dict) -> list:
    """The message, one paragraph per line, for the top of the Verdict sheet.

    actions   the Action_list rows: {'issue', 'severity', 'datasets' (names),
              'finding' (a member finding)}
    history   the change log (Changes Applied)
    labels    {dataset workbook: its name in the review}
    products  {dataset workbook: own_products(...)}
    """
    names = sorted(labels.values())
    done = _done(history, labels, products)
    needed = _requests(actions, names)
    out = [f'Subject: {project} datasets: corrections applied and open points', '',
           'Dear [Name],', '',
           f'We have reviewed {_overview(project, names)}. Below is a summary '
           + ('of what we corrected and what we still need from you.' if needed
              else 'of what we corrected.')]
    if done:
        out += ['', 'Corrections applied'] + [f'- {line}' for line in done]
    if needed:
        out += ['', 'Still needed from you'] + [f'{i}. {line}' for i, line in enumerate(needed, 1)]
        out += ['', 'The review workbook gives each point per dataset, with its figures. Once we '
                    'have these points, we can finalise the datasets.']
    else:
        out += ['', 'Nothing further is needed from you: the datasets are ready to be finalised.']
    out += ['', 'Best regards,', '[Your name]']
    return out
