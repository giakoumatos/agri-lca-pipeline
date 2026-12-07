"""
The review checklist's per-exchange checks, from the team's two review skills.

Ported from the checkdataset skill (run_all_checks.py, check_md_conformance.py,
check_pedigree_uncertainty.py, parse_xlsx_dataset.py) and the
livestock-ecoinvent-check skill (check_dataset.py, references/methodology.md),
so every meta model run -- and so every pipeline run -- answers these rows of
the internal review checklist for every dataset, instead of a reviewer
running the skills by hand afterwards:

  Uncertainty + pedigree present, scores 1-5, variance > 0   76-78 (Checks) / 17 (agri)
  Own products carry the 6 mandatory properties              103-109 (Checks) / 24 (agri)
  ... and a price                                             26 (agri)
  wet mass = dry mass + water in wet mass, water content
    = water in wet mass / dry mass                            25 (agri)
  Unit is the one Master Data defines for the flow            96 (Checks) / 20 (agri)
  Property values within 1 % of the Master Data default       96 (Checks) / 24 (agri)
  The same flow is not entered twice                          69-71 (Checks)
  No template instruction text left in a data cell            69-71 (Checks)
  Every variable a formula uses is defined                    73-74 (Checks)
  Property rows join an exchange                              127 (Checks) / 24 (agri)
  Agricultural air emissions in non-urban air (a decision,
    answered once for every dataset)                          18 (agri)
  Livestock: nitrate to ground water, herd structure,
    product names the ecoinvent markets link to               livestock methodology
  The amount agrees with the figure its comment states
    (passes, trees, litres per hectare, ...)                  69 (Checks) / 8 (agri)
  Every input has the outputs it implies: irrigation its
    water, fertiliser its emissions, a transformation its
    counterpart, ... (input_outputs.py)                       15, 22 (Checks) / 19, 21 (agri)

Where an error is found and the right value follows -- from the dataset's own
figures, Master Data, the Data Quality Guideline, a fixed rule -- the finding
states that value (its `expected`), and offers it as the proposed fix where
`yes` can write it: the amount the comment gives, the property the equations
leave, the amount in Master Data's unit, the variance of DQG Table 10.3.
Where the dataset leaves two readings open, both are offered as choices.

What the pipeline makes certain is not re-checked: the DQG pedigree formula
(Checks 76-78) is applied by spold_converter_new itself, from the scores
checked here, with the guideline's Table 10.5; flow names and compartments
against Master Data are check_exchange_names'; zero amounts are
drop_zero_exchanges'.

Every finding carries its checklist row, so the review workbook's
Checklist status shows these rows per dataset.
"""

import json
import math
import re

import collections
import pandas as pd

ROW_UNCERTAINTY = '76-78 (Checks) / 17 (agri)'
ROW_MANDATORY = '103-109 (Checks) / 24 (agri)'
ROW_PRICE = '26 (agri)'
ROW_EQUATIONS = '25 (agri)'
ROW_UNIT = '96 (Checks) / 20 (agri)'
ROW_PROPERTY_VALUES = '96 (Checks) / 24 (agri)'
ROW_EXCHANGES = '69-71 (Checks)'
ROW_FORMULA = '73-74 (Checks)'
ROW_AIR = '18 (agri)'
ROW_ORPHAN = '127 (Checks) / 24 (agri)'
ROW_LIVESTOCK = ''          # the livestock methodology has no checklist row
# Not in CHECKED_ROWS: agri 8 also asks that the passes be a round number that
# makes sense agronomically, which a matching comment does not answer, and 69
# is already covered by ROW_EXCHANGES.
ROW_COMMENT_AMOUNTS = '69 (Checks) / 8 (agri)'

# The rows above, for the review workbook's Checklist status; the input-output
# rules' are added where input_outputs is imported (it imports this module).
CHECKED_ROWS = (ROW_UNCERTAINTY, ROW_MANDATORY, ROW_PRICE, ROW_EQUATIONS, ROW_UNIT,
                ROW_PROPERTY_VALUES, ROW_EXCHANGES, ROW_FORMULA, ROW_AIR, ROW_ORPHAN)

# ── The same flow in the same place more than once: one row ───────────────
# ecoinvent takes one exchange per flow and place (group, compartment,
# subcompartment, activity link).  Rows the data give separately -- enteric
# and manure methane, direct and induced nitrous oxide -- are added up into
# one, and its comment keeps the breakdown: each part's amount and what it
# is, from the part's own comment.  A part whose comment does not say what it
# is stays a question (KIND_PART), answered "part 1: ...; part 2: ...".
KIND_DUPLICATE = 'flow entered more than once'
KIND_PART = 'part of a merged flow not described'
_DUPLICATE_KEY = ('activityName', 'group', 'name', 'compartment', 'subcompartment',
                  'activityLink_activityName', 'activityLink_geography')
_FORMULA_COLUMNS = ('mathematicalRelation', 'variableName', 'PV_mathematicalRelation',
                    'PV_variableName')
NOT_DESCRIBED = 'not described in the data'
# A sentence that only converts an amount ("Per kg of raw cashmere: 2420.37 kg
# for the herd's year, ..."): it says how much, not what the part is.
_CONVERSION_RE = re.compile(r'(?:^|(?<=[.;]\s))(?:per (?:kg|unit|ha|hectare)\b|converted\b)'
                            r'(?:[^.]|\.(?=\d))*(?:\.(?=\s|$)|$)', re.I)
_PART_LABEL_RE = re.compile(r'part\s*(\d+)\s*[:=]\s*([^;\n]+)', re.I)


def _place(row) -> str:
    return '/'.join(k for k in (_text(row.get('compartment')), _text(row.get('subcompartment')))
                    if k) or _text(row.get('group'))


def part_column(exchange_prefix: str, row) -> str:
    """The column a merged flow's parts are asked about: the flow and its place."""
    return f'{exchange_prefix}{_text(row.get("name"))} :: {_place(row)}'


def part_labels(answer) -> dict:
    """{part number: what it is} from "part 1: enteric fermentation; part 2: ..."."""
    return {int(n): text.strip().rstrip('.') for n, text in _PART_LABEL_RE.findall(str(answer or ''))
            if text.strip() and '«' not in text}


def _describe_part(comment: str) -> tuple:
    """(what the part is, the conversion note) from its comment."""
    conversion = ' '.join(m.group(0).strip() for m in _CONVERSION_RE.finditer(comment))
    what = _CONVERSION_RE.sub('', comment).strip(' .;')
    return what, conversion


def merge_duplicate_flows(sheets: dict, dataset: str, project: str, applied: dict, rejected,
                          Finding, exchange_prefix: str = 'exchange:', settled=None) -> list:
    """Each flow entered more than once in the same place made one row, its
    amount the sum and its comment the breakdown.  Rows with a formula or a
    variable name are left as they are and reported (a formula may read one
    of them).  `settled`: {(column, kind): answer}, the parts described in the
    review."""
    exchanges = sheets.get('exchanges')
    if exchanges is None or exchanges.empty or 'name' not in exchanges.columns:
        return []
    settled = settled or {}
    findings, groups = [], collections.OrderedDict()
    for idx, row in exchanges.iterrows():
        if _text(row.get('name')):
            groups.setdefault(tuple(_text(row.get(c)) for c in _DUPLICATE_KEY), []).append(idx)
    drop = []
    for key, indices in groups.items():
        if len(indices) < 2:
            continue
        rows = [exchanges.loc[i] for i in indices]
        first, name, activity = rows[0], key[2], key[0]
        unit = _text(first.get('unitName'))
        where = _place(first)
        amounts = [_number(r.get('amount')) or 0.0 for r in rows]
        listed = ', '.join(_text(r.get('amount')) for r in rows)
        column = exchange_prefix + name
        fix_key = f'{project}||{dataset}|{column}|{KIND_DUPLICATE}'
        formula = any(_text(r.get(c)) for r in rows for c in _FORMULA_COLUMNS if c in exchanges.columns)
        units = {_text(r.get('unitName')) for r in rows}
        # A fertiliser given once as N and once as P2O5: two nutrients, not
        # two parts of one amount (the multinutrient step names each).
        from config_new_datasets import declared_nutrient
        nutrients = {declared_nutrient(r.get('comment')) for r in rows} - {None}
        if formula or len(units) > 1 or len(nutrients) > 1 or rejected(fix_key):
            why = ('a formula or variable name refers to one of them' if formula else
                   f'they are in different units ({", ".join(sorted(units))})' if len(units) > 1
                   else f'their comments give different nutrients ({", ".join(sorted(nutrients))})'
                   if len(nutrients) > 1 else 'the merge is set to apply = no')
            findings.append(Finding(
                dataset, activity, column, f'{len(rows)} rows in {where} (amounts {listed})',
                f'one row of {sum(amounts):.6g} {unit}', KIND_DUPLICATE, False,
                'ACCEPTABLE_FOR_NOW',
                f'The same flow in the same place more than once; not added up, as {why}. '
                f'Say in the comment what each row is, then make them one row.',
                ROW_EXCHANGES, project, '', ()))
            continue
        labels = part_labels(settled.get((part_column(exchange_prefix, first), KIND_PART)))
        parts, undescribed = [], []
        for i, (row, amount) in enumerate(zip(rows, amounts), 1):
            what, conversion = _describe_part(_text(row.get('comment')))
            what = labels.get(i) or what
            if not what:
                what = NOT_DESCRIBED
                undescribed.append(f'part {i} ({amount:.6g} {unit})')
            parts.append(f'Part {i} ({amount:.6g} {unit}): {what}.'
                         + (f' {conversion}' if conversion else ''))
        total = sum(amounts)
        base = max(range(len(rows)), key=lambda i: abs(amounts[i]))
        keep = indices[base]
        comment = (f'The sum of {len(rows)} parts, {total:.6g} {unit} '
                   f'(the uncertainty is that of the largest, part {base + 1}). ' + ' '.join(parts))
        if exchanges['comment'].dtype != object:
            exchanges['comment'] = exchanges['comment'].astype(object)
        exchanges.at[keep, 'amount'] = total
        exchanges.at[keep, 'comment'] = comment
        drop += [i for i in indices if i != keep]
        applied[fix_key] = (f'{len(rows)} rows of {name} in {where} ({listed}) made one row of '
                            f'{total:.6g} {unit}, the breakdown in its comment', dataset)
        findings.append(Finding(
            dataset, activity, column, f'{len(rows)} rows in {where} (amounts {listed})',
            f'one row of {total:.6g} {unit}', KIND_DUPLICATE, True, 'WARNING',
            f'The same flow in the same place was entered {len(rows)} times; ecoinvent takes one '
            f'row per flow and place. Added up into one row of {total:.6g} {unit}, its comment '
            f'giving each part.', ROW_EXCHANGES, project, '', ()))
        if undescribed:
            findings.append(Finding(
                dataset, activity, part_column(exchange_prefix, first),
                f'{", ".join(undescribed)} {NOT_DESCRIBED}', 'what each part is, with its source',
                KIND_PART, False, 'ACCEPTABLE_FOR_NOW',
                f'{name} ({where}) was given as {len(rows)} separate rows, now added up into '
                f'one. The comment says what each part is, but the data do not say it for '
                f'{", ".join(undescribed)}: name it (for example enteric fermentation and manure '
                f'management, or direct and induced emissions) with its source.',
                ROW_EXCHANGES, project,
                '; '.join(f'part {i}: «what it is»' for i in range(1, len(rows) + 1)), ()))
    if drop:
        exchanges.drop(index=drop, inplace=True)
    return findings


def apply_part_labels(sheets: dict, column: str, value) -> tuple:
    """An answer naming the parts of a merged flow: written into its comment
    where the merge has already been made; otherwise the merge takes it."""
    labels = part_labels(value)
    if not labels:
        return False, f'{value!r}: answer "part 1: what it is; part 2: ..."'
    exchanges = sheets.get('exchanges')
    flow, _, where = column.split(':', 1)[1].partition(' :: ')
    done = []
    if exchanges is not None and not exchanges.empty:
        for idx, row in exchanges.iterrows():
            if _text(row.get('name')) != flow.strip() or _place(row) != where.strip():
                continue
            text = _text(row.get('comment'))
            for n, label in labels.items():
                text, hits = re.subn(rf'(Part {n} \([^)]*\): ){re.escape(NOT_DESCRIBED)}',
                                     lambda m: m.group(1) + label, text)
                if hits:
                    done.append(n)
            exchanges.at[idx, 'comment'] = text
    return True, (f'parts {", ".join(map(str, sorted(set(done))))} of {flow.strip()} described'
                  if done else 'taken when the parts are added up')


# Unit conversions an amount can take when its unit is not Master Data's:
# (from, to) -> factor.  Only exact ones; anything else is the wrong flow.
UNIT_FACTORS = {
    ('MJ', 'kWh'): 1 / 3.6, ('kWh', 'MJ'): 3.6, ('GJ', 'MJ'): 1000.0, ('MJ', 'GJ'): 0.001,
    ('kWh', 'MWh'): 0.001, ('MWh', 'kWh'): 1000.0,
    ('t', 'kg'): 1000.0, ('kg', 't'): 0.001, ('g', 'kg'): 0.001, ('kg', 'g'): 1000.0,
    ('mg', 'kg'): 1e-6, ('kg', 'mg'): 1e6,
    ('l', 'm3'): 0.001, ('m3', 'l'): 1000.0,
    ('ha', 'm2'): 10000.0, ('m2', 'ha'): 1e-4,
    ('ha*year', 'm2*year'): 10000.0, ('m2*year', 'ha*year'): 1e-4,
    ('ha_a', 'm2*year'): 10000.0, ('m2a', 'm2*year'): 1.0,
    ('kg*km', 'metric ton*km'): 0.001, ('metric ton*km', 'kg*km'): 1000.0,
    ('tkm', 'metric ton*km'): 1.0,
}


def unit_factor(old: str, new: str):
    """The factor an amount in `old` takes in `new` ('Ha_a' as 'ha_a'), or None."""
    lower = {(a.lower(), b.lower()): f for (a, b), f in UNIT_FACTORS.items()}
    return lower.get((str(old).strip().lower(), str(new).strip().lower()))

MANDATORY_PROPERTIES = ('wet mass', 'dry mass', 'water content', 'water in wet mass',
                        'carbon content, fossil', 'carbon content, non-fossil')
PEDIGREE = ('reliability', 'completeness', 'temporalCorrelation',
            'geographicalCorrelation', 'furtherTechnologyCorrelation')
# How many of an activity's exchanges must carry the same pedigree before it
# is the dataset's own and given to the exchanges that have none.
PEDIGREE_AGREEING = 3
OWN_PRODUCTS = ('ReferenceProduct', 'ByProduct', 'Products')
ELEMENTARY = ('ToEnvironment', 'FromEnvironment')

# ── Basic uncertainty: Data Quality Guideline, Table 10.3 ───────────────────
# The variance (sigma^2 of the underlying normal) of a lognormal exchange
# before the pedigree adds to it -- the converter adds the pedigree's share.
# Where the table has an agricultural column it is used (these are farm
# datasets); otherwise its process column.  Every value below is also what
# the existing crop datasets carry for the same flows.
BASIC_UNCERTAINTY_TYPE = 'lognormal'
HEAVY_METALS = ('arsenic', 'antimony', 'cadmium', 'chromium', 'cobalt', 'copper', 'lead',
                'mercury', 'molybdenum', 'nickel', 'selenium', 'thallium', 'tin', 'vanadium',
                'zinc', 'barium', 'beryllium', 'silver')
PAH_WORDS = ('pah', 'polycyclic aromatic', 'benzo(a)pyrene', 'hydrocarbons, aromatic')
TRANSPORT_UNITS = ('tkm', 'metric ton*km', 'ton kilometer', 'person*km', 'personkm',
                   'vehicle-km', 'km')


def dqg_basic_variance(row, pesticides=frozenset()) -> tuple:
    """(variance, what it is per DQG Table 10.3) of a non-product exchange."""
    group = _text(row.get('group'))
    name = _text(row.get('name'))
    low = name.lower()
    compartment = _text(row.get('compartment')).lower()
    unit = _text(row.get('unitName')).lower()
    metal = any(low == m or low.startswith(m + ' ') or low.startswith(m + ',')
                or low.startswith(m + ' ion') for m in HEAVY_METALS)
    pesticide = name in pesticides or low in pesticides
    if group in ('FromTechnosphere', 'ToTechnosphere'):
        if unit in TRANSPORT_UNITS or low.startswith(('transport', 'market for transport')):
            return 0.12, 'transport services'
        return 0.0006, 'demand of energy, materials, services or waste treatment'
    if group == 'FromEnvironment':
        if low.startswith('occupation'):
            return 0.002, 'land use, occupation (agricultural)'
        if low.startswith('transformation'):
            return 0.008, 'land use, transformation (agricultural)'
        return 0.0006, 'resource (water, carbon dioxide, energy carrier, metal, salt)'
    if compartment == 'air':
        if low.startswith('carbon dioxide') or low.startswith('sulfur dioxide'):
            return 0.0006, 'emission to air: CO2 / SO2'
        if low.startswith(('ammonia', 'methane')):
            return 0.008, 'agricultural emission to air: NH3, CH4'
        if low.startswith(('dinitrogen monoxide', 'nitrogen oxides')):
            return 0.03, 'agricultural emission to air: N2O, NOx'
        if low.startswith('nmvoc'):
            return 0.2, 'emission to air: NMVOC'
        if low.startswith('particulate matter, > 10'):
            return 0.04, 'emission to air: PM > 10'
        if low.startswith('particulate matter, > 2.5'):
            return 0.08, 'emission to air: PM 2.5-10'
        if low.startswith('particulate matter'):
            return 0.12, 'emission to air: PM < 2.5'
        if low.startswith('carbon monoxide') or metal:
            return 0.65, 'emission to air: CO, heavy metals'
        if any(w in low for w in PAH_WORDS):
            return 0.3, 'emission to air: PAH'
        return 0.04, 'emission to air: other (pesticides, inorganic)'
    if compartment == 'water':
        if metal:
            return 0.09, 'agricultural emission to water: heavy metals'
        if any(w in low for w in PAH_WORDS) or 'hydrocarbons' in low:
            return 0.3, 'emission to water: hydrocarbons, PAH'
        return 0.04, 'emission to water: NO3, PO4, pesticides, inorganic, BOD/COD'
    if compartment == 'soil':
        if pesticide:
            return 0.033, 'agricultural emission to soil: pesticides'
        return 0.04, 'emission to soil: heavy metals, oil, other'
    return 0.04, 'emission: other'


def _pesticide_set() -> frozenset:
    try:
        import sys
        from config_new_datasets import PIPELINE_DIR
        if PIPELINE_DIR not in sys.path:
            sys.path.insert(0, PIPELINE_DIR)
        import verify_output
        return frozenset(verify_output.pesticide_names())
    except Exception:
        return frozenset()


def fill_dqg_uncertainty(exchanges, dataset: str, project: str, applied: dict,
                         rejected, report) -> None:
    """
    Every exchange but the reference product and by-products gets an
    uncertainty type and a basic variance (DQG Table 10.3) where it has
    none, and -- where the dataset makes it possible -- the pedigree scores
    the activity's other exchanges carry.  A valid value already there is
    never changed; a lognormal variance of 0 or less is no variance at all
    (the .spold cannot carry it) and is replaced like a missing one.  What
    is filled is listed, row by row, in the review.
    """
    from config_new_datasets import describe_row
    for column in ('uncertainty type', 'variance') + PEDIGREE:
        if column not in exchanges.columns:
            exchanges[column] = None
        if exchanges[column].dtype != object:
            exchanges[column] = exchanges[column].astype(object)
    named = exchanges['name'].map(lambda v: bool(_text(v)))
    groups = exchanges['group'].map(_text) if 'group' in exchanges.columns else ''
    rows = exchanges[named & ~groups.isin(OWN_PRODUCTS)]
    pesticides = _pesticide_set()

    # ── uncertainty type and basic variance
    key = f'{project}||{dataset}|exchanges.variance|basic uncertainty added (DQG Table 10.3)'
    filled = []
    if not rejected(key):
        for idx, row in rows.iterrows():
            kind = _text(row.get('uncertainty type')).lower()
            if kind and kind != BASIC_UNCERTAINTY_TYPE:
                continue                      # another distribution: its own parameters
            old = _number(row.get('variance'))
            if kind and old is not None and old > 0:
                continue
            variance, what = dqg_basic_variance(row, pesticides)
            if not kind:
                exchanges.at[idx, 'uncertainty type'] = BASIC_UNCERTAINTY_TYPE
            if old is None or old <= 0:
                exchanges.at[idx, 'variance'] = variance
                filled.append(f'{describe_row(row)}: {BASIC_UNCERTAINTY_TYPE}, variance {variance} '
                              f'({what})' + (f', replacing the invalid {old:g}' if old is not None
                                             else ''))
            else:
                filled.append(f'{describe_row(row)}: {BASIC_UNCERTAINTY_TYPE}, its variance {old:g}')
    if filled:
        applied[key] = (f'{len(filled)} exchange(s): ' + '; '.join(filled), dataset)
        report('exchanges.variance', f'{len(filled)} exchange(s) without uncertainty',
               'lognormal with the DQG Table 10.3 basic variance',
               'basic uncertainty added (DQG Table 10.3)', 'WARNING',
               '; '.join(filled), ROW_UNCERTAINTY, fixed=True)

    # ── pedigree: from the activity's other exchanges, where they agree on one
    key = f'{project}||{dataset}|exchanges.pedigree|pedigree taken from the dataset'
    if rejected(key):
        return
    complete = rows[rows[list(PEDIGREE)].apply(
        lambda r: all(_number(r[p]) in (1, 2, 3, 4, 5) for p in PEDIGREE), axis=1)]
    taken = []
    for idx, row in rows.iterrows():
        if all(_text(row.get(p)) for p in PEDIGREE):
            continue
        same = complete
        if 'activityName' in exchanges.columns:
            same = complete[complete['activityName'].map(_text) == _text(row.get('activityName'))]
        # The same kind of exchange first -- a technosphere input is scored
        # like the other inputs, an emission like the other emissions.
        elementary = _text(row.get('group')) in ELEMENTARY
        alike = same[same['group'].map(_text).isin(ELEMENTARY) == elementary] \
            if 'group' in same.columns else same
        source = alike if len(alike) else same
        if source.empty:
            continue
        sets = source[list(PEDIGREE)].apply(
            lambda r: tuple(int(_number(r[p])) for p in PEDIGREE), axis=1)
        scores, count = collections.Counter(sets).most_common(1)[0]
        # Agreement takes several exchanges: the one or two rows a model adds
        # (OLCApest's emissions, Multinutrient's nutrients) carry its own
        # default scores, not the dataset's.
        if count < PEDIGREE_AGREEING:
            continue
        for p, value in zip(PEDIGREE, scores):
            if not _text(row.get(p)):
                exchanges.at[idx, p] = value
        taken.append(f'{describe_row(row)}: pedigree {scores}, as on {count} other '
                     f'{"emission/resource" if elementary and len(alike) else "exchange"}(s) '
                     f'of the activity')
    if taken:
        applied[key] = (f'{len(taken)} exchange(s): ' + '; '.join(taken), dataset)
        report('exchanges.pedigree', f'{len(taken)} exchange(s) without pedigree',
               'the pedigree the activity\'s other exchanges carry',
               'pedigree taken from the dataset', 'WARNING',
               '; '.join(taken), ROW_UNCERTAINTY, fixed=True)


# Agricultural air emissions: ecoinvent's own crop and cattle datasets put
# them in non-urban air (checklist agri 18; livestock methodology §6).
AIR_AGRI = ('Ammonia', 'Dinitrogen monoxide', 'Nitrogen oxides', 'Methane, non-fossil',
            'NMVOC, non-methane volatile organic compounds, unspecified origin')
AIR_AGRI_SUB = 'non-urban air or from high stacks'

TEMPLATE_RESIDUE = ('leave empty',)

# Names in a mathematicalRelation that are functions or constants, not variables.
FORMULA_WORDS = frozenset({
    'abs', 'min', 'max', 'if', 'sqrt', 'ln', 'log', 'log10', 'exp', 'power', 'pow',
    'round', 'and', 'or', 'not', 'true', 'false', 'pi', 'e', 'sin', 'cos', 'tan',
    'sum', 'avg', 'mod', 'int', 'floor', 'ceil', 'ceiling', 'ref', 'yield'})

# The usual names a product's property formulas give its mass properties
# ('water content' = WWM / DM), and the kind of the correction defining them.
PROPERTY_VARIABLE_NAMES = {'wm': 'wet mass', 'wwm': 'water in wet mass', 'dm': 'dry mass',
                           'wc': 'water content'}
PROPERTY_VARIABLES_KIND = 'property formula variables defined'
_ARITHMETIC_RE = re.compile(r'^[\d.\s+\-*/()eE]+$')
_FORMULA_TOLERANCE = 1e-3


def _evaluate(formula: str, values: dict):
    """A formula of numbers, + - * / and brackets, its names replaced by
    `values` ({lower-case name: amount}); None for anything else."""
    names = set(re.findall(r'[A-Za-z_][A-Za-z0-9_]*', formula))
    if any(n.lower() not in values for n in names):
        return None
    text = re.sub(r'[A-Za-z_][A-Za-z0-9_]*', lambda m: f'({values[m.group(0).lower()]!r})', formula)
    if not _ARITHMETIC_RE.match(text):
        return None
    try:
        return float(eval(text, {'__builtins__': {}}, {}))      # digits and operators only
    except (ArithmeticError, SyntaxError, TypeError, ValueError):
        return None


def _property_variables(sheets: dict, uses: dict) -> dict:
    """{(activity, product, group): {name: the property row it is the
    variable of}} for the undefined names that are the usual names of a
    product's mass properties (PROPERTY_VARIABLE_NAMES), used only in the
    formulas of that product's properties.  Only where the product has each
    such property once, without a variable of its own, and every formula of
    its properties then gives the amount it states."""
    properties = sheets.get('properties')
    if properties is None or properties.empty or 'propertyName' not in properties.columns:
        return {}
    own_variable = (lambda label: _text(properties.at[label, 'variableName'])) \
        if 'variableName' in properties.columns else (lambda label: '')

    def owner(row):
        return (_text(row.get('activityName')), _text(row.get('name')), _text(row.get('group')))
    found = collections.defaultdict(dict)
    for token, places in uses.items():
        wanted = PROPERTY_VARIABLE_NAMES.get(token.lower())
        owners = {owner(r) for sheet, _l, r in places if sheet == 'properties'}
        if not wanted or len(owners) != 1 or any(sheet != 'properties' for sheet, _l, _r in places):
            continue
        mine = next(iter(owners))
        rows = [label for label, r in properties.iterrows()
                if owner(r) == mine and _text(r.get('propertyName')).lower() == wanted]
        if len(rows) == 1 and not own_variable(rows[0]):
            found[mine][token] = rows[0]
    out = {}
    for mine, tokens in found.items():
        values = {t.lower(): _number(properties.at[label, 'amount']) for t, label in tokens.items()}
        if any(v is None for v in values.values()):
            continue
        formulas = [(_text(r.get('mathematicalRelation')), _number(r.get('amount')))
                    for _l, r in properties.iterrows()
                    if owner(r) == mine and _text(r.get('mathematicalRelation'))]
        results = [(_evaluate(f, values), amount) for f, amount in formulas]
        if formulas and all(got is not None and amount is not None
                            and abs(got - amount) <= _FORMULA_TOLERANCE * max(abs(amount), 1e-9)
                            for got, amount in results):
            out[mine] = tokens
    return out

LIVESTOCK_WORDS = ('cattle', 'cow', 'dairy', 'calf', 'calves', 'heifer', 'bull', 'suckler',
                   'goat', 'sheep', 'lamb', 'pig', 'swine', 'sow', 'piglet', 'poultry',
                   'chicken', 'broiler', 'hen', 'laying', 'turkey', 'duck', 'herd',
                   'cashmere', 'livestock', 'buffalo', 'horse')

_INDEX = None


def master_data() -> dict:
    """The Master Data flow index (build_master_data_index.py), or {}."""
    global _INDEX
    if _INDEX is None:
        from config_new_datasets import MASTER_DATA_FLOW_INDEX_FILE
        try:
            with open(MASTER_DATA_FLOW_INDEX_FILE, encoding='utf-8') as fh:
                _INDEX = json.load(fh)
        except Exception:
            _INDEX = {}
    return _INDEX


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


def is_livestock(sheets: dict) -> bool:
    """A livestock dataset: ISIC class 014x (animal production), or -- with no
    ISIC saying otherwise -- an animal in the name.  A crop's ISIC (011x-013x)
    keeps it a crop whatever animal its name has: grass grazed by cattle is
    grass, with a yield per hectare."""
    meta = sheets.get('meta')
    if meta is None or meta.empty:
        return False
    isic = ' '.join(_text(v) for v in meta.get('ISIC', pd.Series(dtype=object)))
    if re.search(r'\b014\d', isic):
        return True
    if re.search(r'\b01[1-3]\d', isic):
        return False
    names = ' '.join(_text(v).lower() for v in meta.get('activityName', pd.Series(dtype=object)))
    return any(re.search(rf'\b{w}\b', names) for w in LIVESTOCK_WORDS)


def derive_mandatory(known: dict, unit: str) -> dict:
    """
    The mandatory properties of an own product that follow from the ones it
    has: {property: value} for those not in `known`.  1 kg of a product
    weighs 1 kg; a farm product carries no fossil carbon; the rest is the two
    equations (wet = dry + water, content = water / dry).  The non-fossil
    carbon content is the product's own and never derived.
    """
    values = {k: v for k, v in known.items() if v is not None}
    derived = {}

    def put(prop, value):
        if prop not in values and value is not None and value >= 0:
            values[prop] = derived[prop] = value

    if unit == 'kg':
        put('wet mass', 1.0)
    put('carbon content, fossil', 0.0)
    for _ in range(3):
        wet, dry = values.get('wet mass'), values.get('dry mass')
        water, content = values.get('water in wet mass'), values.get('water content')
        if wet is not None and dry is not None:
            put('water in wet mass', wet - dry)
        if wet is not None and water is not None:
            put('dry mass', wet - water)
        if dry is not None and water is not None:
            put('wet mass', dry + water)
            if dry:
                put('water content', water / dry)
        if content is not None and dry is not None:
            put('water in wet mass', content * dry)
        if content is not None and wet is not None and 'dry mass' not in values:
            put('dry mass', wet / (1 + content))
    return derived


def equation_repairs(wet, dry, water, content, unit, tolerance=0.01) -> tuple:
    """
    How the four mass properties can be made consistent: ([(label,
    {property: value})], why).  One repair when one equation still holds --
    the other three values agree, so the fourth is the one off -- else the
    repairs that keep the wet mass and one other value, for a human to pick.
    """
    def close(a, b):
        return abs(a - b) <= tolerance * max(abs(a), abs(b), 1e-12)

    holds_mass = close(wet, dry + water)
    holds_content = bool(dry) and close(content, water / dry)
    if holds_mass and not holds_content and dry:
        return ([('water content = water in wet mass / dry mass',
                  {'water content': water / dry})],
                'wet mass = dry mass + water in wet mass holds, so the water content is the '
                'value off')
    if holds_content and not holds_mass:
        if unit == 'kg' and close(wet, 1.0):
            # 1 kg of product weighs 1 kg: the dry mass and water are scaled wrong.
            new_dry = wet / (1 + content)
            return ([('dry mass and water in wet mass from the water content',
                      {'dry mass': new_dry, 'water in wet mass': wet - new_dry})],
                     '1 kg of the product weighs 1 kg, and the water content agrees with the '
                     'ratio of water to dry mass, so the two are scaled wrong')
        return ([('wet mass = dry mass + water in wet mass', {'wet mass': dry + water})],
                'the water content agrees with water in wet mass / dry mass, so the wet mass '
                'is the value off')
    repairs = []
    if dry and wet > dry:
        repairs.append(('keep wet and dry mass', {'water in wet mass': wet - dry,
                                                  'water content': (wet - dry) / dry}))
    if wet > water > 0:
        repairs.append(('keep wet mass and water in wet mass', {
            'dry mass': wet - water, 'water content': water / (wet - water)}))
    if content > 0:
        new_dry = wet / (1 + content)
        repairs.append(('keep wet mass and water content', {
            'dry mass': new_dry, 'water in wet mass': wet - new_dry}))
    if 0 < content < 1:
        # A water content below 1 is often the water's share of the WET mass;
        # ecoinvent's water content is water / dry mass.
        new_water = content * wet
        if wet > new_water:
            repairs.append((f'read {content:g} as the water share of the wet mass', {
                'water in wet mass': new_water, 'dry mass': wet - new_water,
                'water content': new_water / (wet - new_water)}))
    unique, seen = [], set()
    for label, repair in repairs:
        key = tuple(sorted((k, round(v, 9)) for k, v in repair.items()))
        if key not in seen:
            seen.add(key)
            unique.append((label, repair))
    return unique, 'neither equation holds, so more than one value is off'


def run(sheets: dict, dataset: str, activity: str, project: str, applied: dict,
        Finding, exchange_prefix: str = 'exchange:', placement_column=None,
        rejected=None, yield_of=None, nutrient_model=None) -> list:
    """
    Run every check on one dataset's sheets.  Returns Findings.

    Corrects in place only what has exactly one right answer (template
    residue blanked), recording it in `applied`; everything else is
    reported.  `placement_column(name, compartment, subcompartment)` keys a
    placement decision the way the model's apply_fix moves rows;
    `rejected(key)` is True for a correction set to apply = no.  `yield_of(activityName)`
    is the activity's yield in kg/ha, or None -- what turns a comment's
    per-hectare figure into the per-kg amount it should match.  `nutrient_model`
    is the project's input_outputs.nutrient_model(): the emission factors the
    other datasets are computed with.
    """
    rejected = rejected or (lambda key: False)    # apply = no in the Corrections sheet
    exchanges = sheets.get('exchanges')
    if exchanges is None or exchanges.empty or 'name' not in exchanges.columns:
        return []
    properties = sheets.get('properties')
    if properties is None:
        properties = pd.DataFrame()
    findings: list = []

    def report(column, found, expected, kind, severity, note, row=ROW_EXCHANGES,
               fixed=False, proposal='', options=(), activity=None):
        # `activity`: the one the finding is about, in a workbook of several,
        # so its answer is keyed to it and reaches its rows.
        findings.append(Finding(dataset, activity or first_activity, column, found, expected,
                                kind, fixed, severity, note, row, project, proposal, options))

    first_activity = activity

    def group_of(row):
        return _text(row.get('group'))

    # ── Uncertainty filled where the Data Quality Guideline decides it: the
    # type and basic variance always, the pedigree where the dataset has it.
    fill_dqg_uncertainty(exchanges, dataset, project, applied, rejected, report)

    rows = [(idx, row) for idx, row in exchanges.iterrows() if _text(row.get('name'))]

    # ── Uncertainty: present and valid on every exchange but the reference
    # product and by-products (checklist 76-78 / agri 17).  The DQG formula itself is applied
    # by the converter from these scores, so presence and validity are what
    # decide whether the .spold carries the right uncertainty.
    missing_unc, bad_scores, bad_variance = {}, {}, {}
    for idx, row in rows:
        if group_of(row) in OWN_PRODUCTS:
            continue
        name = _text(row['name'])
        kind = _text(row.get('uncertainty type')).lower()
        variance = _number(row.get('variance'))
        scores = {p: _text(row.get(p)) for p in PEDIGREE}
        absent = [p for p, v in scores.items() if not v]
        if not kind or (kind == 'lognormal' and variance is None) or absent:
            what = []
            if not kind:
                what.append('uncertainty type')
            elif kind == 'lognormal' and variance is None:
                what.append('variance')
            if absent:
                what.append('pedigree scores' if len(absent) == len(PEDIGREE)
                            else 'pedigree ' + ', '.join(absent))
            missing_unc.setdefault(name, set()).update(what)
            continue
        wrong = [f'{p}={v}' for p, v in scores.items()
                 if _number(v) is None or _number(v) not in (1, 2, 3, 4, 5)]
        if wrong:
            bad_scores.setdefault(name, set()).update(wrong)
        if kind == 'lognormal' and variance is not None and variance <= 0:
            bad_variance.setdefault(name, set()).add(str(row.get('variance')))
    if missing_unc:
        # One error, however many flows: the answer is the same -- score the
        # uncertainty -- so it is one row, grouped across datasets, with the
        # flows listed in the note rather than one row per flow.
        listed = '; '.join(f'{name} ({" and ".join(sorted(what))})'
                           for name, what in sorted(missing_unc.items()))
        report('exchanges (uncertainty)', 'uncertainty or pedigree scores missing',
               'uncertainty type, variance and the 5 pedigree scores on every exchange '
               'but the reference product and by-products', 'uncertainty or pedigree missing',
               'ACCEPTABLE_FOR_NOW',
               f'{len(missing_unc)} exchange(s) without them: {listed}. The type and basic '
               f'variance are filled from the Data Quality Guideline wherever the exchange '
               f'is lognormal; the pedigree only where the activity\'s other exchanges '
               f'carry one to take -- score the rest (DQG pedigree matrix).', ROW_UNCERTAINTY)
    # What the activity's valid exchanges score, most often: the pedigree a
    # wrong score most likely meant.
    valid = [tuple(int(_number(row.get(p))) for p in PEDIGREE) for _, row in rows
             if group_of(row) not in OWN_PRODUCTS
             and all(_number(row.get(p)) in (1, 2, 3, 4, 5) for p in PEDIGREE)]
    common = collections.Counter(valid).most_common(1)[0][0] if valid else None
    for name, wrong in bad_scores.items():
        report(exchange_prefix + name, ', '.join(sorted(wrong)),
               'scores 1 to 5' + (' -- the activity\'s other exchanges score '
                                  + ', '.join(f'{p}={s}' for p, s in zip(PEDIGREE, common))
                                  if common else ''),
               'pedigree score outside 1-5', 'BLOCKING',
               'A pedigree score must be a whole number from 1 to 5; anything else adds '
               'nothing to the variance in the .spold, so its uncertainty is understated.',
               ROW_UNCERTAINTY)
    pesticides = _pesticide_set() if bad_variance else frozenset()
    for name, values in bad_variance.items():
        row = next(r for _, r in rows if _text(r['name']) == name)
        variance, what = dqg_basic_variance(row, pesticides)
        report(exchange_prefix + name, ', '.join(sorted(values)),
               f'{variance} (DQG Table 10.3: {what})',
               'lognormal variance not positive', 'BLOCKING',
               f'A lognormal basic variance must be greater than 0; the Data Quality Guideline '
               f'gives {variance} for {what}. It is filled in automatically unless that '
               f'correction is set to apply = no.', ROW_UNCERTAINTY)

    # ── Own products: the 6 mandatory properties and a price (103-109 / agri
    # 24 / agri 26), and their equations (agri 25).  Purchased inputs get
    # theirs from ecoinvent (fill_properties_from_ecoinvent); a dataset's own
    # products are new, so only the data provider can give them.
    if not properties.empty and {'name', 'propertyName'} <= set(properties.columns):
        props = {}
        for _, p in properties.iterrows():
            key = (_text(p.get('name')), _text(p.get('group')))
            props.setdefault(key, {})[_text(p.get('propertyName')).lower()] = p
    else:
        props = {}
    seen_products = set()
    for _idx, row in rows:
        group = group_of(row)
        name = _text(row['name'])
        if group not in OWN_PRODUCTS or (name, group) in seen_products:
            continue
        seen_products.add((name, group))
        mine = props.get((name, group), {})
        valued = {k for k, p in mine.items()
                  if _number(p.get('amount')) is not None or _text(p.get('mathematicalRelation'))}
        missing = [m for m in MANDATORY_PROPERTIES if m not in valued]
        if missing:
            known = {k: _number(mine[k].get('amount')) for k in valued if k in mine}
            derived = derive_mandatory(known, _text(row.get('unitName')))
            pairs = [f'{m} = {derived[m]:.6g}' if m in derived else f'{m} = «value»'
                     for m in missing]
            how = '; '.join(f'{m} = {derived[m]:.6g}' for m in missing if m in derived)
            still = [m for m in missing if m not in derived]
            report(exchange_prefix + name, 'missing: ' + ', '.join(missing),
                   (f'{how}' if how else 'all 6 mandatory properties with a value')
                   + (f' -- still to be given: {", ".join(still)}' if how and still else ''),
                   'mandatory properties missing', 'BLOCKING',
                   f'{group} "{name}" needs wet mass, dry mass, water content, water in wet '
                   f'mass and both carbon contents; without them the mass and carbon '
                   f'balances of every dataset using it break.'
                   + (f' Derived from what the product has (wet mass = dry mass + water in wet '
                      f'mass, water content = water in wet mass / dry mass, 1 kg of product '
                      f'weighs 1 kg, a farm product carries no fossil carbon): {how}.'
                      if how else ''),
                   ROW_MANDATORY, proposal='; '.join(pairs))
        if 'price' not in valued:
            report(exchange_prefix + name, 'no price', 'a price in EUR2005',
                   'price missing', 'BLOCKING',
                   f'{group} "{name}" has no price: economic allocation (cut-off, APOS) '
                   f'cannot run. Give the price, currency and year; the model converts '
                   f'it to EUR2005.', ROW_PRICE)

    # Property rows that join no exchange (127 / agri 24): the product is
    # usually named differently on the two sheets, and it would import with
    # no properties at all.
    exchange_keys = {(_text(r['name']), group_of(r)) for _, r in rows}
    for (name, group), mine in props.items():
        if name and (name, group) not in exchange_keys:
            near = sorted(n for n, g in exchange_keys if g == group)
            report(exchange_prefix + name, f'{len(mine)} property row(s) for "{name}" ({group})',
                   'a property name + group identical to an exchange row',
                   'properties match no exchange', 'BLOCKING',
                   f'The properties sheet lists "{name}" under {group}, but no exchange has that '
                   f'name and group, so the product imports with none of its properties. '
                   + (f'The {group} exchange is "{near[0]}" -- rename one to match the other.'
                      if len(near) == 1 else 'Rename one sheet to match the other.'),
                   ROW_ORPHAN, proposal=near[0] if len(near) == 1 else '')

    # Property equations, on every exchange that states all four.
    md_props = master_data().get('properties', {})
    units = {(_text(r['name']), group_of(r)): _text(r.get('unitName')) for _, r in rows}
    for (name, group), mine in props.items():
        values = {k: _number(mine[k].get('amount')) for k in
                  ('wet mass', 'dry mass', 'water in wet mass', 'water content') if k in mine}
        if len(values) < 4 or None in values.values():
            continue
        wet, dry, water, content = (values['wet mass'], values['dry mass'],
                                    values['water in wet mass'], values['water content'])
        problems = []
        if abs(wet - (dry + water)) > 0.01 * max(abs(wet), 1e-9):
            problems.append(f'wet mass {wet:g} != dry mass {dry:g} + water in wet mass {water:g}')
        if dry and abs(content - water / dry) > 0.01 * max(abs(content), 1e-9):
            problems.append(f'water content {content:g} != water in wet mass / dry mass '
                            f'= {water / dry:g}')
        if not problems:
            continue
        # A bought input carrying Master Data's own values: the inconsistency
        # is Master Data's, and there is nothing in the dataset to correct.
        md = md_props.get(name) or {}
        if group not in OWN_PRODUCTS and md and all(
                k in md and abs(v - md[k]['amount']) <= 0.01 * max(abs(md[k]['amount']), 1e-12)
                for k, v in values.items()):
            report(exchange_prefix + name, '; '.join(problems), 'Master Data\'s values, as they are',
                   'property equations do not hold in Master Data', 'INFO',
                   f'These are Master Data\'s own values for "{name}", which do not satisfy the '
                   f'equations themselves; the dataset follows Master Data, as it must, so there '
                   f'is nothing to correct here. Worth reporting to the Master Data maintainers.',
                   ROW_EQUATIONS)
            continue
        repairs, why = equation_repairs(wet, dry, water, content, units.get((name, group), ''))

        def answer(repair):
            return '; '.join(f'{k} = {v:.6g}' for k, v in repair.items())

        expected = ('\n'.join(f'{label}: {answer(r)}' for label, r in repairs)
                    if len(repairs) > 1 else answer(repairs[0][1]) if repairs
                    else 'consistent properties')
        report(exchange_prefix + name, '; '.join(problems), expected,
               'property equations do not hold', 'BLOCKING',
               f'wet mass = dry mass + water in wet mass, and water content = water in wet '
               f'mass / dry mass: {why}.'
               + (' The corrected value is proposed.' if len(repairs) == 1 else
                  ' Each reading of which values are right is offered: pick the one the '
                  'data support.' if repairs else ''),
               ROW_EQUATIONS, proposal=answer(repairs[0][1]) if len(repairs) == 1 else '',
               options=[(label, answer(r)) for label, r in repairs] if len(repairs) > 1 else ())

    # ── Against Master Data: unit, and property values (96 / agri 20, 24).
    index = master_data()
    md_inter = index.get('intermediate', {})
    md_elem = index.get('elementary', {})
    md_props = index.get('properties', {})
    # A blank unit, where the flow settles it: Master Data defines the unit of
    # every flow, so it is filled from there.  Left blank, the converter made a
    # unit id up and the database import rejected the dataset.
    for idx, row in rows:
        name, group = _text(row['name']), group_of(row)
        if _text(row.get('unitName')) or 'unitName' not in exchanges.columns:
            continue
        if group in ELEMENTARY:
            unit = md_elem.get(f"{name}|{_text(row.get('compartment'))}|{_text(row.get('subcompartment'))}")
            if not unit:                    # one unit for the flow wherever it sits
                units = {u for k, u in md_elem.items() if k.split('|', 1)[0] == name}
                unit = next(iter(units)) if len(units) == 1 else None
        else:
            unit = (md_inter.get(name) or {}).get('unitName')
        key = f'{project}||{dataset}|{exchange_prefix}{name}|unit missing'
        if unit and not rejected(key):
            if exchanges['unitName'].dtype != object:
                exchanges['unitName'] = exchanges['unitName'].astype(object)
            exchanges.at[idx, 'unitName'] = unit
            row['unitName'] = unit
            applied[key] = (f'{name!r}: no unit -> {unit!r}, as Master Data defines it', dataset)
            report(exchange_prefix + name, '(no unit)', unit, 'unit missing', 'WARNING',
                   f'The unit was blank; Master Data defines {name!r} in {unit}, so it is '
                   f'filled in.', ROW_UNIT, fixed=True, proposal=unit)
        else:
            report(exchange_prefix + name, '(no unit)', 'a unit', 'unit missing', 'BLOCKING',
                   'The unit is blank and Master Data does not settle it; without one the '
                   '.spold carries a made-up unit id that the database import rejects.',
                   ROW_UNIT)

    unit_seen = set()
    for idx, row in rows:
        name, group, unit = _text(row['name']), group_of(row), _text(row.get('unitName'))
        if not unit or (name, group) in unit_seen:
            continue
        unit_seen.add((name, group))
        if group in ELEMENTARY:
            key = f"{name}|{_text(row.get('compartment'))}|{_text(row.get('subcompartment'))}"
            expected = md_elem.get(key)
        elif group not in OWN_PRODUCTS:
            expected = (md_inter.get(name) or {}).get('unitName')
        else:
            expected = None             # the dataset's own product: new, its own unit
        if expected and expected != unit:
            factor = unit_factor(unit, expected)
            amounts = [_number(r.get('amount')) for _, r in rows
                       if _text(r['name']) == name and group_of(r) == group]
            converted = '; '.join(f'{a:g} {unit} = {a * factor:.6g} {expected}'
                                  for a in amounts if a is not None) if factor else ''
            report(exchange_prefix + name, unit, converted or expected,
                   'unit differs from Master Data', 'BLOCKING',
                   f'Master Data defines "{name}" in {expected}, the dataset gives {unit}. '
                   + (f'In {expected} the amount is {factor:.6g} times the one in {unit}: yes '
                      f'converts it, unit and amount together.' if factor else
                      f'There is no conversion from {unit} to {expected}: the wrong flow was '
                      f'chosen, or the amount must be recalculated by hand -- not changed '
                      f'automatically.'),
                   ROW_UNIT, proposal=expected if factor else '')

    if props and md_props:
        for (name, group), mine in props.items():
            if group in OWN_PRODUCTS or group in ELEMENTARY or name not in md_props:
                continue
            deviations, defaults = [], []
            for prop, p in mine.items():
                if prop == 'price' or prop not in md_props[name]:
                    continue
                actual, default = _number(p.get('amount')), md_props[name][prop]['amount']
                if actual is None:
                    continue
                off = (abs(actual) > 1e-9) if default == 0 else \
                    abs(actual - default) / abs(default) > 0.01
                if off and not _text(p.get('comment')):
                    deviations.append(f'{prop}: {actual:g} (Master Data {default:g})')
                    defaults.append(f'{prop} = {default:.6g} {md_props[name][prop]["unitName"]}')
            if deviations:
                report(exchange_prefix + name, '; '.join(deviations), '; '.join(defaults),
                       'property deviates from Master Data', 'ACCEPTABLE_FOR_NOW',
                       'A property more than 1 % off its Master Data default needs a comment '
                       'explaining the deviation (a measured value is legitimate), or the '
                       'default -- yes sets the Master Data values. Not overwritten on its own: '
                       'it may be real data.', ROW_PROPERTY_VALUES, proposal='; '.join(defaults))

    # ── The same flow entered twice (69-71): made one row before the checks
    # (merge_duplicate_flows), or reported there when it could not be.

    # ── Template instruction text left in a data cell: blanked (one answer).
    for sheet_name in ('exchanges', 'properties', 'parameters', 'meta'):
        frame = sheets.get(sheet_name)
        if frame is None or frame.empty:
            continue
        for column in frame.columns:
            # Text comes back as object or, in newer pandas, as a str dtype.
            if not (pd.api.types.is_object_dtype(frame[column])
                    or pd.api.types.is_string_dtype(frame[column])):
                continue
            mask = frame[column].map(lambda v: isinstance(v, str)
                                     and v.strip().lower() in TEMPLATE_RESIDUE)
            key = f'{project}||{dataset}|{sheet_name}.{column}|template text removed'
            if mask.any() and not rejected(key):
                from config_new_datasets import describe_cell, deleted_note
                cells = [describe_cell(r, column) for _, r in frame.loc[mask].iterrows()]
                frame.loc[mask, column] = None
                applied[key] = (
                    f'{int(mask.sum())} cell(s) held "leave empty" -- emptied. '
                    + deleted_note(cells), dataset)
                report(f'{sheet_name}.{column}', 'leave empty', '(empty)',
                       'template instruction text left in a data cell', 'WARNING',
                       f'{int(mask.sum())} cell(s) of {sheet_name}.{column} still said '
                       f'"leave empty" -- emptied.', ROW_EXCHANGES, fixed=True)

    # ── Every variable a formula uses is defined (73-74).
    defined = set()
    for sheet_name in ('exchanges', 'properties', 'parameters'):
        frame = sheets.get(sheet_name)
        if frame is not None and not frame.empty:
            for column in ('variableName', 'PV_variableName'):
                if column in frame.columns:
                    defined |= {_text(v).lower() for v in frame[column] if _text(v)}
    undefined = {}
    uses = collections.defaultdict(list)          # token -> [(sheet, row label, row)]
    for sheet_name in ('exchanges', 'properties', 'parameters'):
        frame = sheets.get(sheet_name)
        if frame is None or frame.empty or 'mathematicalRelation' not in frame.columns:
            continue
        for label, row in frame.iterrows():
            formula = _text(row.get('mathematicalRelation'))
            if not formula:
                continue
            stripped = re.sub(r'"[^"]*"|\'[^\']*\'', ' ', formula)
            for token in re.findall(r'[A-Za-z_][A-Za-z0-9_]*', stripped):
                if token.lower() not in defined and token.lower() not in FORMULA_WORDS:
                    # Where it is, as the provider finds it: the property row
                    # of a product, not the product's exchange row.
                    where = _text(row.get('name')) or sheet_name
                    if sheet_name == 'properties' and _text(row.get('propertyName')):
                        where = f'the {_text(row.get("propertyName"))} property of "{where}"'
                    elif sheet_name != 'exchanges' or not _text(row.get('name')):
                        where = f'the {sheet_name} sheet' if where == sheet_name else f'"{where}"'
                    else:
                        where = f'"{where}"'
                    undefined.setdefault(token, set()).add(where)
                    uses[token].append((sheet_name, label, row))
    # A property's formula written with the mass properties' usual names ('WM-
    # WWM' for the dry mass) needs those names as the variables of the same
    # product's properties -- the checklist's own rule (74).  Given them where
    # the product has each property once and its formulas then give exactly
    # the amounts it states; anything else is left to the review.
    for owner, tokens in _property_variables(sheets, uses).items():
        name = owner[1]
        key = f'{project}||{dataset}|{exchange_prefix}{name}|{PROPERTY_VARIABLES_KIND}'
        if rejected(key):
            continue
        properties = sheets['properties']
        if 'variableName' not in properties.columns:
            properties['variableName'] = None
        if properties['variableName'].dtype != object:
            properties['variableName'] = properties['variableName'].astype(object)
        for token, label in tokens.items():
            properties.at[label, 'variableName'] = token
            undefined.pop(token, None)
        said = '; '.join(f'{token} on its {_text(properties.at[label, "propertyName"])}'
                         for token, label in tokens.items())
        applied[key] = (f'{name!r}: variableName {said} -- the names its property formulas use', dataset)
        report(exchange_prefix + name, f'formulas use {", ".join(tokens)}, defined nowhere', said,
               PROPERTY_VARIABLES_KIND, 'WARNING',
               f'The property formulas of "{name}" use {", ".join(tokens)}, the usual names of its '
               f'mass properties, which no row defined. Each is now the variableName of that '
               f'property; the formulas give the amounts the properties state.', ROW_FORMULA,
               fixed=True)
    import difflib
    for token, where in undefined.items():
        near = difflib.get_close_matches(token.lower(), sorted(defined), n=1, cutoff=0.8)
        report(f'formula variable:{token}', token,
               f'{near[0]} (the defined variable closest to it)' if near else 'a defined variableName',
               'formula uses an undefined variable', 'BLOCKING',
               f'"{token}" is used in the mathematicalRelation of {"; ".join(sorted(where)[:5])} '
               f'but is no variableName or parameter of this dataset, so the formula cannot '
               f'be evaluated (a shifted cell often lands text here).', ROW_FORMULA)

    # ── Agricultural air emissions in non-urban air (agri 18), always: as in
    # ecoinvent's own crop and livestock datasets.  Moved like a placement
    # answer (apply_fix), so a flow already in non-urban air takes the amount
    # into its row, and the move is flagged in the comment; apply = no in
    # Corrections keeps a dataset's placement.
    if placement_column and {'compartment', 'subcompartment', 'group'} <= set(exchanges.columns):
        import meta_model_new as model
        target = f'air / {AIR_AGRI_SUB}'
        kind = 'agricultural air emission not in non-urban air'
        pairs = {(_text(r['name']), _text(r.get('subcompartment'))) for _, r in rows
                 if _text(r['name']) in AIR_AGRI and _text(r.get('compartment')) == 'air'}
        for name, sub in sorted(pairs):
            if sub == AIR_AGRI_SUB or f'{name}|air|{AIR_AGRI_SUB}' not in md_elem:
                continue
            column = placement_column(name, 'air', sub)
            found = f'{name} in air / {sub}'
            key = f'{project}||{dataset}|{column}|{kind}'
            if rejected(key):
                continue                    # apply = no: this dataset keeps it
            ok, description = model.apply_fix(sheets, column, kind, target)
            if ok:
                applied[key] = (description, dataset)
                report(column, found, target, kind, 'WARNING',
                       f'{description}. Agricultural air emissions (NH3, N2O, NOx, CH4, NMVOC) '
                       f'go to non-urban air, as in ecoinvent\'s own crop and livestock datasets '
                       f'(checklist agri 18; livestock methodology section 6).',
                       ROW_AIR, fixed=True, proposal=target)
            else:
                report(column, found, target, kind, 'BLOCKING',
                       f'Could not be moved to {target}: {description}.', ROW_AIR,
                       proposal=target)
        exchanges = sheets['exchanges']     # a merge replaces the sheet

    # ── The amount agrees with the figure its comment states (69 / agri 8).
    _comment_amounts(exchanges, yield_of, exchange_prefix, report)

    # ── Every input with the outputs it implies, the correct amounts with it.
    import input_outputs
    livestock = is_livestock(sheets)
    input_outputs.check(sheets, report, exchange_prefix, livestock, _pesticide_set(),
                        nutrient_model, input_outputs.emission_settings(project))

    if livestock:
        findings.extend(_livestock(sheets, rows, dataset, activity, project, Finding,
                                   exchange_prefix, md_inter, placement_column))
    return findings


# ── Comment figures against amounts ─────────────────────────────────────────
# Each family is a way the data providers' comments state the figure an
# amount was computed from.  Only these are read: a number in a comment is
# as often a source year, a distance or a reference value as the amount, so a
# number is compared only where the wording says what it is.
_NUM = r'(\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?)'
_PASSES_RE = re.compile(r'corresponds to\s+' + _NUM + r'\s+applications?\b', re.I)
_TREES_RE = re.compile(_NUM + r'\s+of trees per ha divided by the lifetime years of the '
                       r'orchard\s*\(\s*' + _NUM, re.I)
_PLANTING_RE = re.compile(r'planting (?:of )?' + _NUM + r'\s+trees per hectare.*?lifespan of\s+'
                          + _NUM + r'\s+years(?:,? with the first (\w+) years? unproductive)?',
                          re.I | re.S)
_DIESEL_PASS_RE = re.compile(r'diesel consumption of this field operation is\s+' + _NUM
                             + r'\s*kg per hectare', re.I)
_DIESEL_MJ_RE = re.compile(_NUM + r'\s*kg of diesel per hectare', re.I)
_LCV_RE = re.compile(_NUM + r'\s*MJ/kg', re.I)
_WATER_RE = re.compile(_NUM + r'\s*m(?:3|³)\s+of water', re.I)
_KWH_RE = re.compile(_NUM + r'\s*kWh\b', re.I)
# 'Deltamethrin (6,64E-07 kg); Mineral Oil (3,93E-04)': the parts of the amount.
_PART_RE = re.compile(r'[A-Za-z][\w\- ]*?\(\s*' + _NUM + r'\s*(?:kg)?\s*\)')
_SPLIT_RE = re.compile(r'air \((\d+(?:\.\d+)?)%\), water \((\d+(?:\.\d+)?)%\) and soil '
                       r'\((\d+(?:\.\d+)?)%\)', re.I)
_WORD_NUMBERS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
                 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
_COMMENT_TOLERANCE = 0.02           # beyond the rounding of the stated figure
_APPROXIMATE_TOLERANCE = 0.10       # 'approximately 30 m3'


def _figure(text: str) -> float:
    return float(text.replace(',', '.'))


def _tolerance(text: str, comment: str) -> float:
    """The relative difference a figure written as `text` allows: its own
    rounding (half its last decimal), at least _COMMENT_TOLERANCE.  A whole
    number -- 2 applications, 400 trees -- is a count, not a rounding."""
    mantissa, _, exponent = text.replace(',', '.').lower().partition('e')
    rounding = 0.0
    if '.' in mantissa or exponent:
        decimals = len(mantissa.partition('.')[2])
        half = 0.5 * 10 ** (-decimals) * 10 ** int(exponent or 0)
        value = abs(_figure(text))
        rounding = half / value if value else 0.0
    floor = _APPROXIMATE_TOLERANCE if re.search(r'approx|around|about|~', comment, re.I) \
        else _COMMENT_TOLERANCE
    return max(floor, rounding)


def _is_year(text: str) -> bool:
    return re.fullmatch(r'(?:19|20)\d\d', text) is not None


def _count_behind(ratio: float, comment: str):
    """The other number of the comment the amount is the stated figure times
    (55 interventions, 2 passes), or None."""
    for text in re.findall(_NUM, comment):
        number = _figure(text)
        if number > 1 and not _is_year(text) and abs(ratio / number - 1) < 0.02:
            return number
    return None


def _explain_ratio(ratio: float, comment: str) -> str:
    """When the amount is the stated figure times another number the comment
    names, say so: it is then usually the comment's 'total' that is per
    intervention."""
    number = _count_behind(ratio, comment)
    return (f' The amount is {number:g} times the stated figure, and {number:g} is '
            f'another number in the comment -- the figure may be per '
            f'operation rather than the total.') if number else ''


def _comment_amounts(exchanges, yield_of, prefix, report) -> None:
    """Report every exchange whose amount contradicts a figure its comment states."""
    if 'comment' not in exchanges.columns or 'amount' not in exchanges.columns:
        return
    if 'activityName' in exchanges.columns:
        activities = exchanges.groupby(exchanges['activityName'].map(_text), sort=False)
    else:
        activities = [('', exchanges)]
    unchecked = set()
    for activity_name, rows in activities:
        yield_kg_ha = yield_of(activity_name) if yield_of else None
        reference = rows[rows['group'].map(_text) == 'ReferenceProduct'] \
            if 'group' in rows.columns else rows.iloc[0:0]
        product = next((a for a in map(_number, reference['amount']) if a), 1.0)
        # Per hectare = amount x yield / the reference amount it is given for.
        per_ha = (lambda amount: amount * yield_kg_ha / product) if yield_kg_ha else None
        operations = {_text(r['name']).lower(): _number(r['amount'])
                      for _, r in rows.iterrows() if _text(r.get('unitName')) == 'ha'}

        mismatches, per_ha_claims = [], 0
        for _, row in rows.iterrows():
            comment = _text(row.get('comment'))
            amount = _number(row.get('amount'))
            if not comment or amount is None or not re.search(r'\d', comment):
                continue
            name, unit = _text(row.get('name')), _text(row.get('unitName'))
            claims = _claims(name, unit, amount, comment, per_ha, product, operations)
            if claims is None:
                unchecked.add(name)
                continue
            per_ha_claims += sum(claim[4] == 'per ha' for claim in claims)
            mismatches += [(name, unit, amount, comment) + claim for claim in claims
                           if claim[0] and abs(claim[1] / claim[0] - 1) > claim[2]]

        # Every per-hectare figure off by one factor: the amounts were
        # computed with another yield than the land occupation gives.
        factors = [actual / stated for *_, stated, actual, _t, _w, basis in mismatches
                   if basis == 'per ha']
        common = ''
        if 1 < len(factors) == per_ha_claims and max(factors) / min(factors) < 1.01:
            factor = sum(factors) / len(factors)
            every = 'Both' if len(factors) == 2 else f'All {len(factors)}'
            common = (f' {every} per-hectare figures of this activity are off by the '
                      f'same factor {factor:.3g}: the amounts look computed with a yield of '
                      f'{yield_kg_ha / factor:.6g} kg/ha, not the {yield_kg_ha:.6g} kg/ha of the '
                      f'dataset. The amounts follow the dataset\'s yield; if that yield is the '
                      f'wrong one, correct the yield instead.')
        for name, unit, amount, comment, stated, actual, _t, what, basis in mismatches:
            ratio = actual / stated
            off = f'{ratio:.3g} times the stated figure' if ratio > 2 or ratio < 0.5 \
                else f'{abs(ratio - 1):.0%} off'
            # The amount the comment gives: a per-hectare figure back to per
            # unit of product at the activity's yield.
            right = stated * product / yield_kg_ha if basis == 'per ha' else stated
            # One yield behind every figure: the amounts follow the dataset's
            # yield, so the one for it is proposed (a field operation's is
            # recomputed by the diesel model instead).  A figure per operation
            # (the amount is it times another number of the comment): the
            # amount is most likely right and the comment's "total" is per
            # operation -- kept, with the total per hectare added to the
            # comment, is proposed; the amount the comment gives is the other
            # choice.
            yield_suspect = bool(common) and basis == 'per ha'
            # A field operation's amount is the diesel model's (its passes
            # over the yield): run again with the yield, it recomputes it --
            # its passes included, which a typed amount would take on trust.
            recompute = yield_suspect and unit == 'ha'
            per_operation = '' if yield_suspect else _explain_ratio(ratio, comment)
            count = _count_behind(ratio, comment) if per_operation else None
            unit_word = 'm3 of water' if unit == 'm3' else unit
            keep = (f'{name} = {amount:g} {unit} -- In total {actual:.4g} {unit_word} per hectare '
                    f'({count:g} x {stated:g}).'
                    if count and basis == 'per ha' and unit in ('m3', 'kWh') else '')
            options = ((f'Keep the amount: {stated:g} is per operation, {count:g} operations',
                        keep), ('The amount the comment states', f'{right:.6g}')) if keep else ()
            report(prefix + name, f'{amount:g} {unit}: {basis} {actual:.4g}',
                   f'{right:.6g} {unit} -- the amount for {stated:.4g} {basis}, as the comment '
                   f'states ({what})'
                   + ('; or keep the amount and say in the comment the figure is per operation'
                      if per_operation else ''),
                   'amount contradicts its comment', 'BLOCKING',
                   f'The comment says {what}, but the amount gives {actual:.4g} '
                   f'({basis}{f" at a yield of {yield_kg_ha:.6g} kg/ha" if basis == "per ha" else ""}), '
                   f'{off}. The amount that matches the comment is {right:.6g} {unit}.'
                   + (common if yield_suspect else per_operation)
                   + (' The field operations are the diesel model\'s: run the full pipeline and it '
                      'computes them again with the dataset\'s yield.' if recompute else
                      ' yes sets the amount for it.' if yield_suspect else
                      ' Proposed: keep the amount and add the total per hectare to the comment; '
                      'or take the amount the comment states.' if keep else
                      ' Which of the two is wrong is not derivable: correct the amount or the '
                      'comment.' if per_operation else
                      ' Which of the two is wrong is not derivable: yes sets the amount the '
                      'comment gives, or correct the comment.'),
                   ROW_COMMENT_AMOUNTS,
                   proposal=keep or ('' if per_operation or recompute else f'{right:.6g}'),
                   options=options, activity=activity_name or None)
        _check_splits(rows, prefix, report, activity_name)
    if unchecked:
        report('exchanges (comment figures)', ', '.join(sorted(unchecked)),
               'a yield, to compare per-hectare figures with', 'comment figures not checked',
               'INFO',
               f'The comments of {len(unchecked)} exchange(s) state a per-hectare figure, but '
               f'no plausible yield follows from the land occupation (there is none, or the '
               f'one it gives is implausible), so they were not compared with '
               f'the amounts: '
               f'{", ".join(sorted(unchecked))}.', ROW_COMMENT_AMOUNTS)


def _claims(name, unit, amount, comment, per_ha, product, operations):
    """[(stated, actual, tolerance, what the comment says, basis)] for one
    exchange; None when its comment states a per-hectare figure and there is
    no yield to compare it with."""
    claims = []

    def per_hectare(stated, text, what):
        if per_ha is None:
            raise LookupError
        claims.append((stated, per_ha(amount), _tolerance(text, comment), what, 'per ha'))

    try:
        match = _DIESEL_PASS_RE.search(comment)
        if match and unit == 'kg':
            # The diesel of one pass, times the passes of its field operation:
            # no yield needed, the operation's amount is per kg already.
            operation = re.sub(r'^diesel used in\s+', '', name, flags=re.I).lower()
            passes = operations.get(operation)
            if passes:
                stated = _figure(match.group(1)) * passes
                claims.append((stated, amount, _tolerance(match.group(1), comment),
                               f'{match.group(1)} kg of diesel per hectare and pass, '
                               f'times the {passes:g} ha/kg of "{operation}"', 'per kg'))
            return claims

        match = _PASSES_RE.search(comment)
        if match and unit == 'ha':
            per_hectare(_figure(match.group(1)), match.group(1),
                        f'{match.group(1)} application(s)')
            return claims

        match = _TREES_RE.search(comment)
        if match and unit == 'unit':
            trees, years = _figure(match.group(1)), _figure(match.group(2))
            per_hectare(trees / years, match.group(1),
                        f'{match.group(1)} trees per ha over {match.group(2)} years')
            return claims

        match = _PLANTING_RE.search(comment)
        if match and unit == 'unit':
            trees, years = _figure(match.group(1)), _figure(match.group(2))
            idle = match.group(3)
            idle = _WORD_NUMBERS.get(idle.lower()) if idle and not idle.isdigit() else \
                (int(idle) if idle else 0)
            if per_ha is None:
                raise LookupError
            actual = per_ha(amount)
            tolerance = _tolerance(match.group(1), comment)
            # The FO sheet divides by the lifespan; most comments mean the
            # productive years.  Either reading of the comment is consistent.
            readings = [trees / years] + ([trees / (years - idle)] if idle and years > idle else [])
            if all(abs(actual / r - 1) > tolerance for r in readings):
                claims.append((readings[-1], actual, tolerance,
                               f'{match.group(1)} trees per hectare over a lifespan of '
                               f'{match.group(2)} years' + (f', {idle} of them unproductive'
                                                            if idle else ''), 'per ha'))
            return claims

        match = _DIESEL_MJ_RE.search(comment)
        lcv = _LCV_RE.search(comment)
        if match and lcv and unit == 'MJ':
            per_hectare(_figure(match.group(1)) * _figure(lcv.group(1)), match.group(1),
                        f'{match.group(1)} kg of diesel per hectare at {lcv.group(1)} MJ/kg')
            return claims

        # Of several figures ("30 m3 of water" per intervention, "in total
        # 1653 m3 of water per hectare") the one that matches the amount.
        def closest(matches):
            if per_ha is None:
                raise LookupError
            actual = per_ha(amount)
            return min(matches, key=lambda m: abs(math.log(max(_figure(m.group(1)), 1e-12)
                                                          / max(actual, 1e-12))))

        water, kwh = list(_WATER_RE.finditer(comment)), list(_KWH_RE.finditer(comment))
        if unit == 'm3' and water:
            figure = closest(water).group(1)
            per_hectare(_figure(figure), figure, f'{figure} m3 of water per hectare')
            return claims
        if unit == 'kWh' and kwh and water:
            figure = closest(kwh).group(1)
            per_hectare(_figure(figure), figure, f'{figure} kWh per hectare')
            return claims
    except LookupError:
        return None

    # The amount listed by its parts -- 'Abamectine (1,5E-07); Mineral Oil
    # (8,9E-04)' -- in the exchange's own unit, so the parts sum to it.
    if unit == 'kg' and not re.search(r'%|per (?:ha|hectare)|/ha\b', comment, re.I):
        parts = [p for p in _PART_RE.findall(comment) if not _is_year(p)]
        if parts:
            stated = sum(_figure(p) for p in parts)
            tolerance = max(_tolerance(p, comment) for p in parts)
            claims.append((stated, amount, tolerance,
                           ('parts summing to ' if len(parts) > 1 else '') + f'{stated:.4g} kg',
                           'per kg'))
    return claims


def _check_splits(rows, prefix, report, activity_name='') -> None:
    """'emissions of a.i. in air (9%), water (1%) and soil (90%)': each
    compartment's row is that share of the substance's emissions."""
    if 'compartment' not in rows.columns:
        return
    groups = {}
    for _, row in rows.iterrows():
        comment = _text(row.get('comment'))
        match = _SPLIT_RE.search(comment)
        # A row the model moved between compartments says so ('Includes ...
        # moved from'), and its share no longer is the stated one.
        if not match or 'moved from' in comment:
            continue
        key = (_text(row.get('name')), match.groups())
        groups.setdefault(key, []).append(row)
    for (name, shares), members in groups.items():
        stated = dict(zip(('air', 'water', 'soil'), map(float, shares)))
        amounts = {}
        for row in members:
            compartment = _text(row.get('compartment')).lower()
            amounts[compartment] = amounts.get(compartment, 0.0) + (_number(row.get('amount')) or 0)
        expected = {c for c, s in stated.items() if s > 0}
        if set(amounts) != expected:
            continue                    # a compartment absent: the shares cannot be read
        total = sum(amounts.values())
        if not total:
            continue
        actual = {c: 100 * a / total for c, a in amounts.items()}
        off = [f'{c} {actual[c]:.1f}% (stated {stated[c]:g}%)' for c in sorted(actual)
               if abs(actual[c] - stated[c]) > 1.0]
        if off:
            # The total kept, shared out as the comment says.
            right = {c: total * stated[c] / 100 for c in amounts}
            places = {}
            for row in members:
                places.setdefault(_text(row.get('compartment')).lower(), []).append(row)
            lines = [f"{name} ({_text(r.get('compartment'))} / {_text(r.get('subcompartment'))}) = "
                     f"{right[c]:.6g} {_text(r.get('unitName'))}"
                     for c, (r, *more) in places.items() if not more]
            report(prefix + name, '; '.join(off),
                   ', '.join(f'{c} {s:g}% = {right[c]:.6g}' for c, s in stated.items() if c in right)
                   + f' (of the {total:.6g} emitted in all)',
                   'amount contradicts its comment', 'BLOCKING',
                   f'The comment splits the emissions of {name} into air, water and soil '
                   f'shares that the amounts do not follow. Which is wrong is not derivable, '
                   f'so neither is changed: yes shares the total out as the comment states, or '
                   f'correct the comment.',
                   ROW_COMMENT_AMOUNTS,
                   proposal='\n'.join(lines) if len(lines) == len(places) else '',
                   activity=activity_name or None)


def _livestock(sheets, rows, dataset, activity, project, Finding, prefix, md_inter,
               placement_column=None) -> list:
    """The livestock skill's structure and naming checks (methodology §1-§6)."""
    findings = []

    def report(column, found, expected, kind, severity, note, proposal='', options=()):
        findings.append(Finding(dataset, activity, column, found, expected, kind, False,
                                severity, note, ROW_LIVESTOCK, project, proposal, options))

    outputs = [(_text(r['name']), _text(r.get('group'))) for _, r in rows
               if _text(r.get('group')) in OWN_PRODUCTS]
    names = [_text(r['name']).lower() for _, r in rows]
    meta = sheets.get('meta')
    act = ' '.join(_text(v).lower() for v in meta.get('activityName', [])) if meta is not None else ''

    # Nitrate leaches to ground water (§6).  A placement, so yes moves the row
    # (a flow-name answer would have renamed Nitrate to 'water/ground-').
    for _, r in rows:
        place = (_text(r.get('compartment')), _text(r.get('subcompartment')))
        if _text(r['name']) == 'Nitrate' and place != ('water', 'ground-'):
            column = placement_column('Nitrate', *place) if placement_column else prefix + 'Nitrate'
            report(column, f'{place[0]} / {place[1]}', 'water / ground-',
                   'nitrate not to ground water', 'BLOCKING',
                   'In a livestock dataset nitrate leaching goes to water / ground- '
                   '(livestock methodology §6).',
                   proposal='water / ground-' if placement_column else '')
            break

    # Herd structure (§1-§2) -- cattle.
    cattle = any(w in act for w in ('cattle', 'cow', 'suckler', 'calf', 'calves', 'heifer', 'bull'))
    if cattle:
        if 'bull' in act and 'production' in act and 'suckler' not in act:
            report('activityName', act, 'the bull embedded in the suckler herd',
                   'standalone bull activity', 'WARNING',
                   'ecoinvent has no bull product to link to; embed the bull in the herd '
                   '(livestock methodology §2).')
        if any('bull for breeding' in n for n in names):
            report(prefix + 'bull for breeding', 'standalone bull input',
                   'the bull embedded in the herd', 'standalone bull input retained', 'INFO',
                   'Check the mature bull\'s feed, methane and manure are in the herd once, '
                   'and the amount is per kg of calf, not per calf (off by ~180-220x) '
                   '(methodology §2).')
        if 'suckler' in act or any('suckler' in n for n in names):
            if not any('cull' in n and 'cow' in n for n in names):
                report('exchanges', 'no culled cow', 'a culled-cow by-product',
                       'culled cow missing from a suckler herd', 'WARNING',
                       'The breeding herd outputs a culled cow (methodology §1).')
            if not any('cull' in n and 'bull' in n for n in names) and \
                    not any('cattle for slaughtering' in n for n in names):
                report('exchanges', 'no culled bull', 'a culled bull, or "cattle for '
                       'slaughtering, live weight"', 'culled bull missing from a suckler herd',
                       'WARNING', 'Without a culled bull the sire is understated '
                       '(methodology §2).')

    # Manure as a by-product in a grazing system (§4).
    if any(w in act for w in ('grazing', 'grassland', 'pasture', 'extensive', 'nomadic')):
        for name, group in outputs:
            if 'manure' in name.lower():
                report(prefix + name, f'{name} ({group})', 'field emissions instead',
                       'manure as a by-product in a grazing system', 'ACCEPTABLE_FOR_NOW',
                       'In continuous grazing manure is deposited in situ: capture it as '
                       'field emissions, not as a by-product (methodology §4).')

    # Product names the ecoinvent markets link to (§5).
    exact = {k.lower(): k for k in md_inter}
    squash = {re.sub(r'[\s,]+', ' ', k.lower()).strip(): k for k in md_inter}
    for name, group in outputs:
        if name in md_inter:
            continue
        near = exact.get(name.lower()) or squash.get(re.sub(r'[\s,]+', ' ', name.lower()).strip())
        report(prefix + name, name, near or 'an ecoinvent product name',
               'product name not an ecoinvent product', 'ACCEPTABLE_FOR_NOW' if near else 'INFO',
               (f'Near-match to ecoinvent "{near}" -- likely a format slip; the exact string '
                f'lets the product link into the existing markets (methodology §5).' if near else
                'Not an ecoinvent product: a new product, or it should use an existing name '
                '(e.g. "cow milk", "cattle for slaughtering, live weight") so it links into '
                'the markets (methodology §5).'),
               proposal=near or '')
    return findings
