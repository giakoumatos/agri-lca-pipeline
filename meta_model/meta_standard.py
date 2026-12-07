"""
The metadata standard -- one for every project.

What each field of the `meta` sheet must hold, and the wording a field is
written in when the model builds it.  The same for every project and every
data provider; a project profile (meta_profile.py) adds only what really
varies between projects: the vocabulary of its activity names and the person
who enters its data.

    dataset_type()     what kind of dataset a meta row describes: an annual
                       crop, a permanent crop, grassland or livestock.  The
                       wording and the checks follow from it.
    FIELDS             every field of the meta sheet and the rule it follows
                       -- the coverage check (coverage()) reports a field
                       without one, and a field left empty that no rule filled.
    admin_findings()   the fixed values, the data entry, the publication and
                       the file attributes.
    isic()             the ISIC Rev.4 class of the crop or animal.
    *_comment(), ...   the standard wording of the comments, written as the
                       team writes them: taken from reviewed datasets, plain
                       sentences, nothing the dataset does not state.

Nothing here reads a dataset: the meta model passes in what it found (the
name's facts, the provider's facts, what the exchanges contain).

Author: Andreas Giakoumatos
"""

import re

import pandas as pd

import meta_spec as spec


# ── The kind of dataset ──────────────────────────────────────────────────────
ANNUAL, PERMANENT, GRASSLAND, LIVESTOCK = 'annual crop', 'permanent crop', 'grassland', 'livestock'

_PERMANENT_OCCUPATION = re.compile(r'^\s*Occupation,\s*permanent crop', re.I)
_GRASS_OCCUPATION = re.compile(r'^\s*Occupation,\s*(?:pasture|grassland|meadow)', re.I)

# The crops of each kind, as the activity names spell them.  One list each:
# the dataset type and the ISIC class (ISIC_REV4 below) are both read from it.
GRAPES = r'grapes?|vines?|vineyards?|wine'
CITRUS = (r'oranges?|lemons?|mandarins?|clementines?|citrus|grapefruits?|limes?|citrons?'
          r'|tangerines?')
OIL_FRUITS = r'olives?|oil palm|coconuts?'
POME_AND_STONE = r'apples?|pears?|quinces?|peach(?:es)?|apricots?|cherr(?:y|ies)|plums?|nectarines?'
NUTS = r'almonds?|walnuts?|hazelnuts?|pistachios?|chestnuts?|kiwis?'
BERRIES = r'strawberr(?:y|ies)|raspberr(?:y|ies)|blueberr(?:y|ies)|berr(?:y|ies)|figs?'
TROPICAL = r'bananas?|mangoes|mangos?|avocados?|pineapples?|papayas?|dates?'
BEVERAGE = r'coffee|tea|cocoa|cacao'
GRASS = (r'grass(?:es)?|alfalfa|lucerne|clover|fescue|ryegrass|wheatgrass|pastures?|meadows?'
         r'|forage|fodder|hay|silage')

# Crops that stand for years, so their datasets describe a year of an
# established plantation.  Berries, pineapples, papayas and dates share an ISIC
# class with them but are replanted often: their type comes from the land the
# inventory occupies, as every crop's does first.
_PERMANENT_NAME = re.compile(rf'\b(?:{GRAPES}|{CITRUS}|{OIL_FRUITS}|{POME_AND_STONE}|{NUTS}'
                             rf'|bananas?|mangoes|mangos?|avocados?|{BEVERAGE}|orchards?)\b', re.I)
_GRASS_NAME = re.compile(rf'\b(?:{GRASS})\b', re.I)


def _text(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    text = str(value).strip()
    return '' if text.lower() in ('nan', 'none', 'nat') else text


def crop_or_animal(row) -> str:
    """The crop or animal: the activity name's first segment, without
    'production' ("durum wheat production, conventional" -> "durum wheat")."""
    segments = spec.canonical_segments(row.get('activityName'))
    return re.sub(r'\s+production$', '', segments[0]).strip() if segments else ''


def _activity_names(row, exchanges) -> list:
    """The exchange names of this row's activity."""
    if exchanges is None or getattr(exchanges, 'empty', True) or 'name' not in exchanges.columns:
        return []
    rows = exchanges
    activity = _text(row.get('activityName'))
    if 'activityName' in rows.columns and activity:
        mine = rows[rows['activityName'].map(lambda v: spec.same_activity_name(v, activity))]
        rows = mine if not mine.empty else rows
    return [_text(n) for n in rows['name']]


def livestock(row) -> bool:
    """
    Animal production: ISIC class 014x.  A crop's ISIC (011x-013x) keeps it a
    crop, and so does a crop named first ("alfalfa-grass production, cattle
    grazing" is grass, with a yield per hectare); otherwise an animal in the
    name makes it livestock.  The one rule for the whole pipeline
    (skill_checks.is_livestock reads it).
    """
    isic = _text(row.get('ISIC'))
    if re.search(r'\b014\d', isic):
        return True
    if re.search(r'\b01[1-3]\d', isic) or _crop_class(crop_or_animal(row)):
        return False
    from skill_checks import LIVESTOCK_WORDS
    name = _text(row.get('activityName')).lower()
    return any(re.search(rf'\b{w}\b', name) for w in LIVESTOCK_WORDS)


def dataset_type(row, exchanges=None) -> str:
    """
    The kind of dataset a meta row describes, from the strongest evidence
    first: animal production (livestock()); the land the inventory occupies;
    the crop the name gives; the ISIC class only for a crop the lists do not
    know (the model fills the ISIC from the name, so for a known crop it would
    only repeat the name).  A crop that is none of the others is an annual crop.
    """
    if livestock(row):
        return LIVESTOCK
    names = _activity_names(row, exchanges)
    crop = crop_or_animal(row)
    if any(_PERMANENT_OCCUPATION.match(n) for n in names):
        return PERMANENT
    if any(_GRASS_OCCUPATION.match(n) for n in names) or _GRASS_NAME.search(crop):
        return GRASSLAND
    if _PERMANENT_NAME.search(crop):
        return PERMANENT
    if not _crop_class(crop) and re.match(r'012\d', _text(row.get('ISIC'))):
        return PERMANENT
    return ANNUAL


def is_crop(kind: str) -> bool:
    return kind != LIVESTOCK


# ── Every field and its rule ─────────────────────────────────────────────────
# The coverage check holds each meta sheet to this list: a field missing from
# the sheet, a field the list does not know, and a field left empty that no
# rule filled are reported.  Kinds of rule:
#   name        the activity name (canonical form, axes, evidence)
#   required    must be given; checked against the comments (the period)
#   fixed       one value for every agricultural dataset (FIXED)
#   vocabulary  one of the ecoSpold values (ALLOWED); a default fills a blank
#   entry       the project's data entry (its profile)
#   provider    the data provider's, as given; checked for placeholders
#   optional    may be empty; checked for form when given
#   isic        the ISIC Rev.4 class of the crop or animal
#   text        a comment: built in the standard wording when empty
#   allocation  stated only where a by-product is priced
#   identity    carried from an imported .spold, never changed
FIELDS = {
    'activityName': 'name',
    'geography': 'required',
    'specialActivityType': 'fixed',
    'startDate': 'required',
    'endDate': 'required',
    'technologyLevel': 'vocabulary',
    'synonyms': 'optional',
    'tags': 'optional',
    'includedActivitiesStart': 'text',
    'includedActivitiesEnd': 'text',
    'generalComment': 'text',
    'geographyComment': 'text',
    'allocationComment': 'allocation',
    'technologyComment': 'text',
    'timePeriodComment': 'text',
    'ISIC': 'isic',
    'dataEntryBy_isActiveAuthor': 'entry',
    'dataEntryBy_personName': 'entry',
    'dataGeneratorAndPublication_accessRestrictedTo': 'vocabulary',
    'dataGeneratorAndPublication_dataPublishedIn': 'provider',
    'dataGeneratorAndPublication_pageNumbers': 'optional',
    'dataGeneratorAndPublication_personName': 'provider',
    'dataGeneratorAndPublication_publishedSourceId': 'provider',
    'modellingAndValidation_extrapolations': 'text',
    'modellingAndValidation_percent': 'optional',
    'modellingAndValidation_samplingProcedure': 'text',
    'fileAttributes_majorRelease': 'optional',
    'fileAttributes_minorRelease': 'optional',
    'fileAttributes_majorRevision': 'optional',
    'fileAttributes_minorRevision': 'optional',
    'activityId': 'identity',
    'activityNameId': 'identity',
}
# The fields every meta sheet must have (the identities come only with a .spold).
SHEET_FIELDS = tuple(c for c, rule in FIELDS.items() if rule != 'identity')
# A field these rules leave empty only with a finding saying why.
MUST_HOLD = tuple(c for c, rule in FIELDS.items() if rule in ('name', 'required', 'fixed',
                                                               'isic', 'text'))

# One value for every agricultural production dataset.
FIXED = {'specialActivityType': 'ordinary transforming activity'}
# The ecoSpold vocabulary, and the value a blank is given.
ALLOWED = {
    'specialActivityType': ('ordinary transforming activity', 'market activity', 'IO activity',
                            'residual activity mix', 'production mix', 'import activity',
                            'supply mix', 'export activity', 're-export activity',
                            'correction activity', 'market group'),
    'technologyLevel': ('Undefined', 'New', 'Modern', 'Current', 'Old', 'Outdated'),
    'dataGeneratorAndPublication_accessRestrictedTo': ('Public', 'Licensees', 'Results only',
                                                       'Individuals'),
    'dataGeneratorAndPublication_dataPublishedIn': (
        'Data as such not published elsewhere',
        'The data of some unit processes or subsystems are published',
        'Data has been published entirely in'),
    'dataEntryBy_isActiveAuthor': ('True', 'False'),
}
DEFAULTS = {'technologyLevel': 'Current',
            'dataGeneratorAndPublication_accessRestrictedTo': 'Licensees'}
# The codes an ecoSpold file gives them by (the converter's maps, reversed).
_CODES = {
    'specialActivityType': {str(i): v for i, v in enumerate(ALLOWED['specialActivityType'])},
    'technologyLevel': {str(i): v for i, v in enumerate(ALLOWED['technologyLevel'])},
    'dataGeneratorAndPublication_dataPublishedIn': {
        str(i): v for i, v in enumerate(ALLOWED['dataGeneratorAndPublication_dataPublishedIn'])},
}
# Publication values that name a published source.
_PUBLISHED = {'data has been published entirely in',
              'the data of some unit processes or subsystems are published'}
NOT_PUBLISHED = 'Data as such not published elsewhere'

# A name left as the template had it: never a person.
_PLACEHOLDER = re.compile(r'^\s*(?:\[[^\]]*\]|<[^>]*>|current user|unknown|n/?a|tbd|xxx+|-+)\s*$',
                          re.I)
_UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)


def _allowed(column: str, value: str) -> str | None:
    """The vocabulary's spelling of a value, or None when it is not one."""
    value = _CODES.get(column, {}).get(value, value)
    for allowed in ALLOWED[column]:
        if value.strip().lower() == allowed.lower():
            return allowed
    if column == 'dataEntryBy_isActiveAuthor' and value.strip().lower() in ('1', 'yes', '0', 'no'):
        return 'True' if value.strip().lower() in ('1', 'yes') else 'False'
    return None


def _whole_number(value: str) -> bool:
    try:
        number = float(value)
    except ValueError:
        return False
    return number >= 0 and number == int(number)


def admin_findings(row, entry: dict | None = None) -> list:
    """
    The fixed values, the data entry, the publication and the file attributes
    of one meta row: [dict(column, found, expected, kind, apply, severity,
    detail)].  `apply` marks a correction that is the only possible answer (a
    blank given its default, a value spelled as the vocabulary spells it, a
    placeholder taken out); the rest are for a person.  `entry` is the
    project's data entry ({'person', 'active_author'}, either may be absent).
    """
    entry = entry or {}
    out = []

    def finding(column, found, expected, kind, apply=False, severity='WARNING', detail=''):
        out.append({'column': column, 'found': found, 'expected': expected, 'kind': kind,
                    'apply': apply, 'severity': severity, 'detail': detail})

    def value(column):
        return _text(row.get(column)) if column in row.index else None

    # The fixed value, and the vocabularies with their defaults.
    for column in ('specialActivityType', 'technologyLevel',
                   'dataGeneratorAndPublication_accessRestrictedTo'):
        found = value(column)
        if found is None:
            continue
        standard = FIXED.get(column) or DEFAULTS.get(column)
        if not found:
            finding(column, found, standard, 'missing', True,
                    detail=f'Every agricultural dataset is "{standard}".' if column in FIXED else
                    f'The value ecoinvent gives an agricultural dataset: "{standard}".')
            continue
        spelled = _allowed(column, found)
        if spelled is None:
            finding(column, found, standard, 'not an ecoSpold value', False,
                    detail=f'"{found}" is not one of: {", ".join(ALLOWED[column])}.')
        elif spelled != found:
            finding(column, found, spelled, 'unexpected value', True,
                    detail='Written as the ecoSpold vocabulary writes it.')
        elif column in FIXED and spelled != FIXED[column]:
            finding(column, found, FIXED[column], 'unexpected value', False,
                    detail=f'An agricultural production dataset is an "{FIXED[column]}".')
        elif column == 'dataGeneratorAndPublication_accessRestrictedTo' and spelled != standard:
            finding(column, found, standard, 'unexpected value', False, 'ACCEPTABLE_FOR_NOW',
                    detail=f'ecoinvent datasets are open to "{standard}"; check that "{found}" '
                           f'is meant.')

    # The data entry: the project's person, never a placeholder.
    person = value('dataEntryBy_personName')
    if person is not None:
        own = _text(entry.get('person'))
        if person and _PLACEHOLDER.match(person):
            finding('dataEntryBy_personName', person, own, 'placeholder instead of a name', True,
                    detail=('The project\'s data entry person.' if own else
                            'Left as the template had it; the .spold is written with the '
                            'pipeline\'s data entry person.'))
        elif not person and own:
            finding('dataEntryBy_personName', person, own, 'missing', True,
                    detail='The project\'s data entry person.')
        elif person and own and person != own:
            finding('dataEntryBy_personName', person, own, 'unexpected value', False, 'INFO',
                    detail=f'The project\'s data entry person is {own}.')
    active = value('dataEntryBy_isActiveAuthor')
    if active is not None:
        own = _text(entry.get('active_author'))
        spelled = _allowed('dataEntryBy_isActiveAuthor', active) if active else None
        if not active and own:
            finding('dataEntryBy_isActiveAuthor', active, own, 'missing', True,
                    detail='As the project\'s data entry has it.')
        elif active and spelled is None:
            finding('dataEntryBy_isActiveAuthor', active, own or 'True', 'not an ecoSpold value',
                    False, detail='True or False.')
        elif active and spelled != active:
            finding('dataEntryBy_isActiveAuthor', active, spelled, 'unexpected value', True,
                    detail='True or False.')

    # The data generator and the publication: the provider's, as given.
    generator = value('dataGeneratorAndPublication_personName')
    if generator and _PLACEHOLDER.match(generator):
        finding('dataGeneratorAndPublication_personName', generator, '(the data generator)',
                'placeholder instead of a name', False, 'ACCEPTABLE_FOR_NOW',
                'Left as the template had it. Who generated the data?')
    published = value('dataGeneratorAndPublication_dataPublishedIn')
    source = value('dataGeneratorAndPublication_publishedSourceId')
    if published == '' and not source:
        finding('dataGeneratorAndPublication_dataPublishedIn', published, NOT_PUBLISHED, 'missing',
                True, detail='No published source is given, so the data are not published '
                             'elsewhere.')
    if published:
        spelled = _allowed('dataGeneratorAndPublication_dataPublishedIn', published)
        if spelled is None:
            finding('dataGeneratorAndPublication_dataPublishedIn', published, '',
                    'not an ecoSpold value', False,
                    detail='One of: ' + '; '.join(
                        ALLOWED['dataGeneratorAndPublication_dataPublishedIn']) + '.')
        elif spelled != published:
            finding('dataGeneratorAndPublication_dataPublishedIn', published, spelled,
                    'unexpected value', True, detail='Written as the ecoSpold vocabulary writes it.')
        if spelled and spelled.lower() in _PUBLISHED and not source:
            finding('dataGeneratorAndPublication_dataPublishedIn', published, NOT_PUBLISHED,
                    'published source not given', False, 'ACCEPTABLE_FOR_NOW',
                    f'The data are said to be published ("{spelled}"), but no published '
                    f'source is given. Give the source, or accept "{NOT_PUBLISHED}".')
    if source and not _UUID.match(source):
        finding('dataGeneratorAndPublication_publishedSourceId', source, '(a source id)',
                'not a source id', False, detail='The ecoinvent id of a source (a UUID).')

    # Optional numbers.
    percent = value('modellingAndValidation_percent')
    if percent:
        try:
            ok = 0 <= float(percent) <= 100
        except ValueError:
            ok = False
        if not ok:
            finding('modellingAndValidation_percent', percent, '0 to 100', 'not a percentage',
                    detail='The share of the market the data represent, in per cent.')
    for column in ('fileAttributes_majorRelease', 'fileAttributes_minorRelease',
                   'fileAttributes_majorRevision', 'fileAttributes_minorRevision'):
        number = value(column)
        if number and not _whole_number(number):
            finding(column, number, '(a whole number)', 'not a whole number',
                    detail='A release or revision number.')
    return out


# ── ISIC Rev.4 ───────────────────────────────────────────────────────────────
# Division 01, matched on whole words of the crop or animal, specific classes
# first (grass before the cereals: "oat hay" is fodder).
ISIC_REV4 = (
    (GRAPES, '0121:Growing of grapes'),
    (CITRUS, '0123:Growing of citrus fruits'),
    (OIL_FRUITS, '0126:Growing of oleaginous fruits'),
    (POME_AND_STONE, '0124:Growing of pome fruits and stone fruits'),
    (f'{NUTS}|{BERRIES}', '0125:Growing of other tree and bush fruits and nuts'),
    (TROPICAL, '0122:Growing of tropical and subtropical fruits'),
    (BEVERAGE, '0127:Growing of beverage crops'),
    (GRASS, '0119:Growing of other non-perennial crops'),
    (r'rice', '0112:Growing of rice'),
    (r'wheat|barley|maize|corn|oats?|rye|sorghum|millet|triticale|soybeans?|soya|rapeseed'
     r'|sunflower|chickpeas?|lentils?|beans?|peas?|lupins?|faba',
     '0111:Growing of cereals (except rice), leguminous crops and oil seeds'),
    (r'potato(?:es)?|carrots?|onions?|tomato(?:es)?|lettuce|cabbages?|melons?|vegetables?'
     r'|garlic|peppers?|artichokes?|spinach|zucchini|courgettes?|cucumbers?|beets?',
     '0113:Growing of vegetables and melons, roots and tubers'),
    (r'sugar ?cane', '0114:Growing of sugar cane'),
    (r'tobacco', '0115:Growing of tobacco'),
    (r'cotton|flax|hemp|jute', '0116:Growing of fibre crops'),
    (r'cattle|cows?|dairy|beef|buffalo(?:es)?|calves|calf', '0141:Raising of cattle and buffaloes'),
    (r'horses?', '0142:Raising of horses and other equines'),
    (r'camels?', '0143:Raising of camels and camelids'),
    (r'sheep|goats?|cashmere|wool|lambs?', '0144:Raising of sheep and goats'),
    (r'pigs?|swine|hogs?', '0145:Raising of swine/pigs'),
    (r'chickens?|poultry|broilers?|eggs?|turkeys?|ducks?', '0146:Raising of poultry'),
    (r'seedlings?|nursery', '0130:Plant propagation'),
)
ISIC_CODE_RE = re.compile(r'^\s*(\d{4})\b')


def _crop_class(head: str) -> str | None:
    """The ISIC class of a plant the name starts with; None for an animal."""
    for pattern, code in ISIC_REV4:
        if re.search(rf'\b(?:{pattern})\b', head.lower()):
            return None if code.startswith('014') else code
    return None


def isic(row, kind: str = '') -> str | None:
    """The ISIC Rev.4 class of the crop or animal the activity name gives."""
    head = crop_or_animal(row).lower()
    for pattern, code in ISIC_REV4:
        if kind == LIVESTOCK and not code.startswith('014'):
            continue
        if re.search(rf'\b(?:{pattern})\b', head):
            return code
    return None


def join_words(items) -> str:
    """'a, b and c' -- or 'a; b and c' when an item carries its own commas,
    as field operations do ("tillage, harrowing, by tandem disk")."""
    items = list(dict.fromkeys(i for i in items if i))
    if len(items) <= 1:
        return ''.join(items)
    separator = '; ' if any(',' in i for i in items) else ', '
    return separator.join(items[:-1]) + ' and ' + items[-1]


# ── The standard wording ─────────────────────────────────────────────────────
# Written as the team writes these comments: the sentences of reviewed
# datasets, each saying one thing the dataset states.  A fact the dataset does
# not give leaves its sentence out; nothing is said in general terms to fill
# the gap.

def subject(kind: str, facts: dict) -> str:
    """What the data are about: 'conventional durum wheat cultivation',
    'cashmere goat husbandry'."""
    thing = facts.get('crop') or ('the herd' if kind == LIVESTOCK else 'the crop')
    if kind == LIVESTOCK:
        return f'{thing} husbandry'
    system = facts.get('production_system')
    return f'{system + " " if system else ""}{thing} cultivation'


# A bracket holding a letter outside the Latin alphabets (Chinese, Cyrillic...):
# the local name, as in "China, Inner Mongol (\u5185\u8499\u53e4)".
_LOCAL_NAME = re.compile(r'\s*\([^)]*[^\u0000-\u024f][^)]*\)')


def prose_place(name: str) -> str:
    """
    A Master Data geography name as a sentence says it: "Congo, Democratic
    Republic of the" -> "the Democratic Republic of the Congo"; "China, Inner
    Mongol" -> "Inner Mongol, China"; the local name in brackets left out.
    """
    name = _LOCAL_NAME.sub('', _text(name)).strip()
    match = re.match(r'^(.+?),\s*(.+?)\s+of(\s+the)?$', name)
    if match:
        return f'the {match.group(2)} of{match.group(3) or ""} {match.group(1)}'
    country, _, part = name.partition(', ')
    if part and country in spec.COUNTRY_NAMES.values():
        return f'{part}, {country}'
    return name


def place(facts: dict, geography_name: str, country: str = '') -> str:
    """Where: the region the name gives, else the dataset's geography."""
    region = facts.get('region')
    if region:
        return spec.region_phrase(region, country or None)
    return prose_place(geography_name)


def geography_comment(kind: str, facts: dict, where: str, percent=None, detail=None,
                      about=None) -> str:
    """'Data on conventional durum wheat cultivation are representative of
    the south of Italy (35% of national production considered).'  `about`:
    what the data are about, where the comment names it in its own words."""
    if not where:
        return ''
    share = f' ({percent}% of national production considered)' if percent else ''
    text = f'Data on {about or subject(kind, facts)} are representative of {where}{share}.'
    detail = _text(detail).rstrip('.')
    if detail:
        text += (f' Data on fuel, lubricating oil, anti-cryptogamics, herbicides and applied '
                 f'technologies refer to {detail}.' if is_crop(kind) else
                 f' The farms surveyed are in {detail}.')
    return text


def time_period_comment(kind: str, facts: dict, start: int, end: int, source: str,
                        seasons: int, average_years=None) -> str:
    """The period, how it was covered, and why it is an average.  `source`
    is how the data were obtained (field, statistical, literature or '');
    a source the dataset does not state is not named."""
    import generate_metadata as gen
    period = f'{start} - {end}' if start != end else f'{start}'
    if source not in ('field', 'statistical') and (kind == LIVESTOCK or not average_years):
        if seasons > 1:
            return f'The data cover the period {period} and represent an average over that period.'
        return (f'The data cover one production year of the herd ({period}).' if kind == LIVESTOCK
                else f'The data cover one agricultural season ({period}).')
    field = source == 'field'
    if is_crop(kind):
        return gen.generate_time_period_comment(
            start_year=start, end_year=end, crop_name=facts.get('crop'),
            field_collected=field, n_years=seasons, average_years=average_years)
    years = gen._year_count_word(seasons)
    if field:
        if seasons > 1:
            return (f'Data were collected on the farms for {period}. The herd\'s production is '
                    f'the average of these {years} years, to take into account its yearly '
                    f'fluctuations.')
        return f'Data were collected on the farms for {period}, one production year of the herd.'
    span = f'a {years}-year time period' if seasons > 1 else 'one production year'
    return (f'The statistical analysis is conducted over {span} ({period}), so as to consider '
            f'average values that take into account changes in the herd\'s production.')


def sampling_procedure(kind: str, facts: dict, where: str, data_source: str = '',
                       start=None, end=None, farms=None, reference=None,
                       average=True) -> str:
    """How the data behind the dataset were obtained, and over what period
    (`average`: and that the data are its average)."""
    import generate_metadata as gen
    source = gen.SAMPLING_SOURCES.get(data_source, data_source)
    about = f'Data on {subject(kind, facts)}{" in " + where if where else ""}'
    sentences = [f'{about} are based on {source}.' if source else
                 f'{about} are based on the sources named in the technology comment.']
    if farms:
        sentences.append(f'The sample comprises {farms} farms.')
    if reference:
        sentences.append(f'Source: {str(reference).strip().rstrip(".")}.')
    if start and end:
        sentences.append(f'The data cover the year {start}.' if start == end else
                         f'The data cover the period {start} - {end} and represent an average '
                         f'over that period.' if average else
                         f'The data cover the period {start} - {end}.')
    return ' '.join(sentences)


# How the data were obtained, as the technology comments of reviewed datasets
# say it.
TECHNOLOGY_SOURCES = {'field': 'data collected on field',
                      'statistical': 'data collected from statistical sources',
                      'literature': 'literature data'}


def technology_comment(kind: str, facts: dict, where: str, data_source: str,
                       operations: list, inputs: list) -> str:
    """The technology the inventory describes: the field operations and the
    inputs its exchanges hold."""
    thing = facts.get('crop') or ''
    if not thing or not (operations or inputs):
        return ''
    sentences = []
    source = TECHNOLOGY_SOURCES.get(data_source)
    if source:
        sentences.append(f'The reference technology is evaluated using {source}.')
    on = f' in {where}' if where else ''
    if kind == LIVESTOCK:
        sentences.append(f'The process describes {thing} husbandry{on}, over one year of the herd.')
    elif kind == PERMANENT:
        sentences.append(f'The process describes the management of one hectare of '
                         f'{plantation(thing)}{on}.')
    else:
        sentences.append(f'The process describes the cultivation of one hectare of {thing}{on}.')
    if operations:
        sentences.append(f'The field operations considered are {join_words(operations)}.')
    if inputs:
        sentences.append(f'The inputs considered are {join_words(inputs)}.')
    return ' '.join(sentences)


def plantation(thing: str) -> str:
    """A permanent crop's stand as the datasets name it: a vineyard, an olive
    or citrus grove, else an orchard or a plantation."""
    if re.search(rf'\b(?:{GRAPES})\b', thing, re.I):
        return 'vineyard'
    if re.search(rf'\b(?:{CITRUS}|olives?)\b', thing, re.I):
        return f'{thing} grove'
    if re.search(rf'\b(?:{BEVERAGE}|oil palm|bananas?)\b', thing, re.I):
        return f'{thing} plantation'
    return f'{thing} orchard'


def included_start(kind: str, facts: dict, contents: dict) -> str:
    """The first sentence of includedActivitiesStart: where the activity
    starts (checklist rows 35-36)."""
    thing = facts.get('crop') or ('the herd' if kind == LIVESTOCK else 'the crop')
    if kind == LIVESTOCK:
        return 'This activity starts with the reception of the inputs at the farm.'
    if kind == PERMANENT and contents.get('establishment'):
        return ('This activity starts with the fruit tree seedling, planting a tree and '
                'establishing an orchard.')
    if kind == PERMANENT:
        return f'This activity starts with the first field operation of the year in the {plantation(thing)}.'
    if contents.get('soil_start'):
        return f'This activity starts with soil preparation before sowing the {thing}.'
    if contents.get('operations'):
        return f'This activity starts with the first field operation for the {thing}.'
    return 'This activity starts with the reception of the inputs at the farm.'


_HARVEST = re.compile(r'harvest|mowing|baling|swath|silage|chopping', re.I)


def included_end(kind: str, facts: dict, contents: dict) -> str:
    """The first sentence of includedActivitiesEnd: the last activity or the
    point of delivery (checklist rows 37-38)."""
    thing = facts.get('crop') or ('the herd' if kind == LIVESTOCK else 'the crop')
    operations = contents.get('operations') or []
    if kind == LIVESTOCK or not operations:
        return f'This activity ends with the delivery of the {thing} products at the farm gate.'
    if kind == GRASSLAND and not any(_HARVEST.search(o) for o in operations):
        return f'This activity ends with the grazing of the {thing} on the field.'
    return f'This activity ends after the harvesting of the {thing}.'


INCLUDED_END_EXCLUSION = ('All activities after the farm gate, including transport, processing, '
                          'storage and use of the products, are not included.')


# ── A comment written another way ────────────────────────────────────────────
# A comment the provider wrote in a form of their own is put into the standard
# wording, sentence by sentence.  A sentence is replaced only when one of the
# forms below reads ALL of it, so every place, figure and citation in it goes
# into the standard sentence.  Every sentence no form reads is kept word for
# word, after the standard ones.  A comment that already opens in the standard
# form is left as it is.
_THE_DATA = r'(?:the )?(?:inventory|inventories|data ?set|data)'
_YEAR = r'(?:19|20)\d\d'
_SPAN = rf'(?P<start>{_YEAR})\s*[-–]\s*(?P<end>{_YEAR})'

STANDARD_OPENING = {
    # "The inventory is modelled for Switzerland, plain region" is ecoinvent's
    # own form (the Agroscope CH datasets), so it is standard too.
    'geographyComment': re.compile(r'^(?:Data (?:on|for) .+? (?:are representative of|represents?) '
                                   r'|The inventory is modell?ed for )'),
    'timePeriodComment': re.compile(r'^(?:The statistical analysis is conducted|Data were collected'
                                    r'|The data (?:refer to|cover))\b'),
    'modellingAndValidation_samplingProcedure': re.compile(r'^Data on .+? (?:are|is) based on '),
}

READ_FORMS = {
    'geographyComment': (
        # "The inventory is representative for Austria."
        # "The data are representative for the production in Córdoba part of La Pampa Region."
        re.compile(rf'^{_THE_DATA} (?:is|are) (?:modell?ed|representative) (?:for|of) '
                   r'(?:the (?:production|cultivation) in )?(?P<place>[^;]+?)\.?$', re.I),
        # "Data represent integrated olive cultivation from single-cone trees in
        # the regions of Lazio, Marche, Tuscany (Italy)."
        re.compile(r'^Data represents? (?P<about>[a-z][^;]*?) in (?P<place>the regions? of [^;]+?'
                   r'|[A-Z][^;]+?)\.?$'),
    ),
    'timePeriodComment': (
        # "2022-2023."
        re.compile(rf'^{_SPAN}\.?$'),
    ),
    'modellingAndValidation_samplingProcedure': (
        # "The data set is based on surveys conducted using the FarmLife tool
        # (Herndl, 2016) with 43 farms over the years 2013-2024."
        # "The inventories were generated based on literature, statistics, ..."
        re.compile(rf'^{_THE_DATA} (?:is|are|were) (?:generated )?based on (?P<source>[^;]+?)'
                   r'(?: with (?P<farms>\d+) (?:farms|farmers|holdings|households))?'
                   rf'(?: (?:over|for|in) the (?:years|period) {_SPAN})?\.?$', re.I),
    ),
}


def comment_sentences(text) -> list:
    """The sentences of a comment, a missing space after a full stop allowed
    ("expert statements.Production data ...")."""
    return [part for sentence in spec.split_sentences(text)
            for part in re.split(r'(?<=[a-z]{2}\.)(?=[A-Z][a-z])', sentence)]


def read_comment(column: str, text) -> tuple:
    """
    (read, kept): {slot: value} that a form of `column` reads from the first
    sentence it can read, and the other sentences, word for word.  A sentence
    is read whole, or its first clause before a semicolon (the rest of it is
    then kept as a sentence of its own).  ({}, []) for a comment already in
    the standard form, or one no form can read.
    """
    text = _text(text)
    forms = READ_FORMS.get(column, ())
    if not text or not forms or STANDARD_OPENING[column].match(text):
        return {}, []
    read, kept = {}, []
    for sentence in comment_sentences(text):
        if not read:
            first, _, rest = sentence.partition('; ')
            for part, remainder in ((sentence, ''), (first, rest)):
                match = next((m for m in (form.match(part) for form in forms) if m), None)
                if match:
                    read = {slot: value for slot, value in match.groupdict().items() if value}
                    if remainder:
                        kept.append(remainder[:1].upper() + remainder[1:])
                    break
            if read:
                continue
        kept.append(sentence)
    return (read, kept) if read else ({}, [])


# ── Coverage ─────────────────────────────────────────────────────────────────
def coverage(row, reported: set) -> list:
    """
    What the rules left uncovered in one meta row: [(column, found, expected,
    kind, severity, detail)].  A field of the standard missing from the sheet;
    a field the standard does not know; and a field that must hold a value,
    left empty with no finding about it -- so no field is ever passed over
    without a rule having looked at it.
    """
    out = []
    for column in SHEET_FIELDS:
        if column not in row.index and column not in reported:
            out.append((column, '(no such column)', column, 'field missing from the meta sheet',
                        'WARNING', 'The meta sheet has no column for this field, so the .spold '
                        'is written without it. Add the column (dataset_input_template.xlsx).'))
    for column in row.index:
        if str(column) not in FIELDS and not str(column).startswith('Unnamed'):
            out.append((column, _text(row.get(column)) or '(empty)', '',
                        'field not in the standard', 'INFO',
                        'The .spold converter does not read this column, so what it holds is not '
                        'in the dataset. Is it a misspelt field name?'))
    for column in MUST_HOLD:
        if column in row.index and not _text(row.get(column)) and column not in reported:
            out.append((column, '(empty)', '(a value)', 'empty -- nothing to build it from',
                        'BLOCKING' if column in ('generalComment', 'activityName', 'geography',
                                                 'startDate', 'endDate') else 'ACCEPTABLE_FOR_NOW',
                        'The dataset holds nothing this field could be built from, so it has '
                        'to be given.'))
    return out
