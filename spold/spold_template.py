"""
.spold output that starts from the provider's own .spold

A dataset that came in as a .spold already has a file ecoEditor opens: its
exchange ids, Master Data references, classifications, company and activity
index entry are ones ecoEditor accepts.  Writing the output from scratch threw
all of that away -- new exchange ids, the company and the activity index entry
dropped, the activity name changed under the provider's activityNameId -- and
the files no longer opened.

So for such a dataset the output is the provider's file, changed only where
the corrected workbook differs from it.  The converter's own XML (built from
the workbook) says what every value should be; the provider's element is kept
wherever it says the same thing, and updated or replaced where it does not:

  activity        the provider's ids while name, geography, period and type are
                  unchanged; otherwise a new activity index entry (and a new
                  activity name, if the name changed), declared in
                  usedUserMasterData the way ecoEditor declares its own
  texts           the provider's element when the workbook text is the same
                  (whitespace aside), the workbook's otherwise
  exchanges       matched by flow id and group (by name and compartment when the
                  id differs); the provider's element keeps its id, casNumber,
                  classifications, synonyms and property attributes and takes
                  the workbook's amount, comment, uncertainty and properties.
                  New rows are added, removed rows dropped.
  administrative  the provider's (companyId and all), with fresh timestamps
  master data     the provider's declarations, plus the pipeline's own custom
                  flows and persons, in the order ecoEditor writes them

Author: Andreas Giakoumatos
Last Updated: 2026-10-19
"""

import copy
import glob
import math
import os
import re
import uuid

from lxml import etree

_NS = 'http://www.EcoInvent.org/EcoSpold02'
_UMD_NS = 'http://www.EcoInvent.org/UsedUserMasterData'
_URL_NS = uuid.NAMESPACE_URL          # the converter's _gen_uuid namespace
_SYSTEM_MODEL_UNDEFINED_ID = '8b738ea0-f89e-4627-8679-433616064e82'

# Child order the EcoSpold2 schema requires, per parent.
_ACTIVITY_ORDER = ('activityName', 'synonym', 'includedActivitiesStart',
                   'includedActivitiesEnd', 'allocationComment', 'generalComment', 'tag')
_EXCHANGE_ORDER = ('name', 'unitName', 'comment', 'uncertainty', 'synonym', 'property',
                   'transferCoefficient', 'tag', 'productionVolumeComment',
                   'productionVolumeUncertainty', 'classification', 'compartment',
                   'inputGroup', 'outputGroup')
# usedUserMasterData, in the order ecoEditor writes it (activityName < company
# < person < parameter < intermediateExchange < activityIndexEntry, as seen in
# the providers' files).
_UMD_ORDER = ('activityName', 'classificationSystem', 'company', 'compartment', 'geography',
              'language', 'macroEconomicScenario', 'person', 'parameter', 'property', 'source',
              'systemModel', 'tag', 'unit', 'elementaryExchange', 'intermediateExchange',
              'activityIndexEntry')

# Exchange attributes the workbook decides; any other attribute of the
# provider's element (id, casNumber, formula, ...) is kept.
_EXCHANGE_VALUES = ('unitId', 'amount', 'variableName', 'mathematicalRelation', 'sourceId',
                    'pageNumbers', 'productionVolumeAmount', 'productionVolumeVariableName',
                    'productionVolumeMathematicalRelation', 'productionVolumeSourceId')
_FLOW_IDS = ('intermediateExchangeId', 'elementaryExchangeId')
_PROPERTY_VALUES = ('amount', 'unitId', 'mathematicalRelation', 'variableName')
_NUMERIC = {'amount', 'productionVolumeAmount', 'meanValue', 'mu', 'variance',
            'varianceWithPedigreeUncertainty', 'mostLikelyValue', 'minValue', 'maxValue',
            'standardDeviation95', 'mode', 'shape', 'scale'}


def _local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ''


def _kids(parent, tag: str) -> list:
    return [] if parent is None else [c for c in parent if _local(c) == tag]


def _kid(parent, tag: str):
    found = _kids(parent, tag)
    return found[0] if found else None


def _uuid(seed: str) -> str:
    return str(uuid.uuid5(_URL_NS, seed))


# ── Finding the provider's file ──────────────────────────────────────────────
_INDEX: dict = {}      # input folder -> (signature, {activity id: (path, position)})


def _input_folder(output_dir: str) -> str:
    """input datasets/<project> for output/<project>/spold_output."""
    project_dir = os.path.dirname(os.path.abspath(output_dir))
    root = os.path.dirname(os.path.dirname(project_dir))
    return os.path.join(root, 'input datasets', os.path.basename(project_dir))


def find_template(output_dir: str, activity_id) -> tuple | None:
    """(path, position) of the provider's activity dataset with this activity
    id, among the .spold files of the project's input folder -- or None."""
    activity_id = str(activity_id or '').strip().lower()
    folder = _input_folder(output_dir)
    if not activity_id or not os.path.isdir(folder):
        return None
    paths = sorted(glob.glob(os.path.join(folder, '*.spold')))
    signature = tuple((p, os.path.getmtime(p)) for p in paths)
    cached = _INDEX.get(folder)
    if cached is None or cached[0] != signature:
        found = {}
        for path in paths:
            try:
                root = etree.parse(path).getroot()
            except (OSError, etree.XMLSyntaxError):
                continue
            for pos, ds in enumerate(_kids(root, 'activityDataset')):
                act = _kid(_kid(ds, 'activityDescription'), 'activity')
                if act is not None and act.get('id'):
                    found.setdefault(act.get('id').lower(), (path, pos))
        cached = _INDEX[folder] = (signature, found)
    return cached[1].get(activity_id)


# ── A spold renamed by hand ──────────────────────────────────────────────────
def renamed_by_hand(output_dir: str, activity_name, geography) -> str | None:
    """
    The path of this dataset's .spold under a name given by hand, or None.

    A dataset's .spold is named after its workbook.  A .spold in spold_output
    that no workbook of the project is named after, and that holds the same
    activity in the same geography, is that file renamed -- "..., 2021 -
    2025.spold" for a period corrected by hand -- and is written again under
    that name, rather than doubled by a second file under the workbook's.
    """
    project_dir = os.path.dirname(os.path.abspath(output_dir))
    stems = [os.path.splitext(n)[0] for n in os.listdir(project_dir)
             if n.lower().endswith('.xlsx') and not n.startswith('~$')]
    want = (_norm(activity_name), _norm(geography))
    found = []
    for path in sorted(glob.glob(os.path.join(output_dir, '*.spold'))):
        name = os.path.basename(path)
        if any(name == s + '.spold' or name.startswith(s + '_') for s in stems):
            continue
        try:
            root = etree.parse(path).getroot()
        except (OSError, etree.XMLSyntaxError):
            continue
        ds = _kid(root, 'activityDataset')
        description = _kid(ds, 'activityDescription') if ds is not None else None
        if description is not None and _activity_identity(description)[:2] == want:
            found.append(path)
    return found[0] if len(found) == 1 else None


# ── The .spold files of one workbook ─────────────────────────────────────────
def files_of_workbook(output_dir: str, stem: str) -> list:
    """
    The .spold files in output_dir written from the workbook named `stem`:
    `<stem>.spold`, or `<stem>_<activity>_<geography>.spold` for each activity
    of a workbook that holds several.

    The name's start alone does not tell: a national dataset's name begins its
    regions' names (`orange_production__integrated__irrigated__fresh_grade` and
    `..._fresh_grade__centre`), so `<stem>_*` also matches every regional
    workbook's file -- and clearing the national dataset's old files deleted
    the regions' .spold.  A file that is, or starts with, the name of a longer
    workbook of the project belongs to that workbook.
    """
    project_dir = os.path.dirname(os.path.abspath(output_dir))
    try:
        names = os.listdir(project_dir)
    except OSError:
        names = []
    longer = [os.path.splitext(n)[0] for n in names
              if n.lower().endswith('.xlsx') and not n.startswith('~$')
              and os.path.splitext(n)[0].startswith(stem + '_')]
    folder, own_name = glob.escape(output_dir), glob.escape(stem)
    own = []
    for path in sorted(glob.glob(os.path.join(folder, own_name + '.spold'))
                       + glob.glob(os.path.join(folder, own_name + '_*.spold'))):
        name = os.path.basename(path)
        if any(name == s + '.spold' or name.startswith(s + '_') for s in longer):
            continue
        own.append(path)
    return own


# ── Comparing ────────────────────────────────────────────────────────────────
def _norm(text) -> str:
    return re.sub(r'\s+', ' ', text or '').strip()


def _read_back(text) -> str:
    """A provider text as the old reader stored it: pyecospold deleted every
    run of two or more spaces.  Workbooks read before the fix carry that."""
    return re.sub(' {2,}', '', text or '').replace('\n', ' ')


def _texts(elements) -> list:
    return [t for el in elements for t in el.itertext() if t and t.strip()]


def _same_text(provider: list, ours: list) -> bool:
    """Whether the workbook says what the provider's elements say: the same
    words, however the paragraphs are split or spaced -- also when the
    workbook carries the old reader's damage, or a list joined with commas."""
    theirs = _texts(provider)
    mine = _norm(' '.join(_texts(ours)))
    return mine in {_norm(' '.join(theirs)), _norm(', '.join(theirs)),
                    _norm(' '.join(_read_back(t) for t in theirs))}


def _same_number(a, b) -> bool:
    try:
        x, y = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    return math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-15)


def _same_element(a, b) -> bool:
    """Same tag, attributes (numbers by value) and texts, all the way down."""
    if a is None or b is None:
        return a is b
    if _local(a) != _local(b) or set(a.attrib) != set(b.attrib):
        return False
    for key, value in a.attrib.items():
        same = (_same_number(value, b.get(key)) if etree.QName(key).localname in _NUMERIC
                else _norm(value) == _norm(b.get(key)))
        if not same:
            return False
    ka = [c for c in a if isinstance(c.tag, str)]
    kb = [c for c in b if isinstance(c.tag, str)]
    return (_norm(a.text) == _norm(b.text) and len(ka) == len(kb)
            and all(_same_element(x, y) for x, y in zip(ka, kb)))


def _pick(provider: list, ours: list, compare=_same_text) -> list:
    """The provider's elements when the workbook says the same, else ours."""
    if provider and ours and compare(provider, ours):
        return [copy.deepcopy(e) for e in provider]
    if not provider and not ours:
        return []
    return [copy.deepcopy(e) for e in ours]


def _same_elements(provider: list, ours: list) -> bool:
    return len(provider) == len(ours) and all(_same_element(a, b) for a, b in zip(provider, ours))


def _set_value(element, attr: str, value) -> None:
    """Our value, or the provider's spelling of it when it is the same number.
    An attribute we do not write goes, unless the provider's was empty anyway."""
    if value is None:
        if element.get(attr):
            element.attrib.pop(attr)
    elif not (attr in _NUMERIC and _same_number(element.get(attr), value)):
        element.set(attr, value)


def _rebuild(parent, children: list, order: tuple) -> None:
    """Replace parent's children: the named ones in schema order, any other
    child the provider had kept after them."""
    rank = {tag: i for i, tag in enumerate(order)}
    for c in list(parent):
        parent.remove(c)
    placed = sorted(enumerate(children), key=lambda ic: (rank.get(_local(ic[1]), len(order)), ic[0]))
    for _, c in placed:
        parent.append(c)


def _merge_sections(theirs, mine, children: tuple, values: tuple = ()) -> object:
    """theirs (the provider's section element) with mine's attribute values in
    `values` and, per child tag in `children`, the provider's children when the
    workbook says the same.  Children of other tags stay the provider's."""
    if theirs is None:
        return copy.deepcopy(mine)
    if mine is None:
        return copy.deepcopy(theirs)
    out = copy.deepcopy(theirs)
    for attr in values:
        _set_value(out, attr, mine.get(attr))
    kept = [c for c in out if _local(c) not in children]
    picked = [e for tag in children for e in _pick(_kids(theirs, tag), _kids(mine, tag))]
    _rebuild(out, picked + kept, children)
    return out


# ── Exchanges ────────────────────────────────────────────────────────────────
def _group(ex) -> tuple:
    for tag in ('inputGroup', 'outputGroup'):
        g = _kid(ex, tag)
        if g is not None:
            return tag, (g.text or '').strip()
    return '', ''


def _flow_id(ex) -> str:
    return next((ex.get(a, '').lower() for a in _FLOW_IDS if ex.get(a)), '')


def _place(ex) -> tuple:
    comp = _kid(ex, 'compartment')
    where = tuple(_norm(c.text).lower() for c in comp if isinstance(c.tag, str)) if comp is not None else ()
    return _norm(next((n.text for n in _kids(ex, 'name')), '')).lower(), where


def _merge_properties(theirs: list, mine: list) -> list:
    """Our properties (the workbook's set), each on the provider's element of
    the same propertyId when it has one -- isDefiningValue, sourceId and the
    rest kept."""
    by_id = {}
    for p in theirs:
        by_id.setdefault(p.get('propertyId', '').lower(), []).append(p)
    out = []
    for p in mine:
        pool = by_id.get(p.get('propertyId', '').lower())
        if not pool:
            out.append(copy.deepcopy(p))
            continue
        base = pool.pop(0)
        merged = copy.deepcopy(base)
        for attr in _PROPERTY_VALUES:
            _set_value(merged, attr, p.get(attr))
        if 'mathematicalRelation' not in p.attrib and merged.get('isCalculatedAmount') == 'true':
            merged.attrib.pop('isCalculatedAmount')     # no formula left to calculate it
        kept = [c for c in merged if _local(c) not in ('uncertainty', 'comment')]
        picked = (_pick(_kids(base, 'uncertainty'), _kids(p, 'uncertainty'), _same_elements)
                  + _pick(_kids(base, 'comment'), _kids(p, 'comment')))
        _rebuild(merged, kept + picked, ('name', 'unitName', 'uncertainty', 'comment'))
        out.append(merged)
    return out


def _merge_exchange(theirs, mine, same_flow: bool):
    """The provider's exchange with the workbook's values."""
    out = copy.deepcopy(theirs)
    for attr in _EXCHANGE_VALUES + (_FLOW_IDS if same_flow else ()):
        _set_value(out, attr, mine.get(attr))
    if 'mathematicalRelation' not in mine.attrib and out.get('isCalculatedAmount') == 'true':
        out.attrib.pop('isCalculatedAmount')            # no formula left to calculate it
    if 'activityLinkId' not in mine.attrib:
        out.attrib.pop('activityLinkId', None)
    elif 'activityLinkId' not in theirs.attrib:
        # The converter can only hash a link; the provider's is a real one.
        out.set('activityLinkId', mine.get('activityLinkId'))
    children = []
    for tag in ('name', 'unitName'):
        children += _pick(_kids(theirs, tag), _kids(mine, tag))
    children += _pick(_kids(theirs, 'comment'), _kids(mine, 'comment'))
    children += _pick(_kids(theirs, 'uncertainty'), _kids(mine, 'uncertainty'), _same_elements)
    children += _merge_properties(_kids(theirs, 'property'), _kids(mine, 'property'))
    for tag in ('productionVolumeComment', 'productionVolumeUncertainty'):
        children += _pick(_kids(theirs, tag), _kids(mine, tag),
                          _same_elements if tag.endswith('Uncertainty') else _same_text)
    children += [copy.deepcopy(c) for c in theirs
                 if _local(c) in ('synonym', 'transferCoefficient', 'tag', 'classification', 'compartment')]
    children += [copy.deepcopy(c) for c in mine if _local(c) in ('inputGroup', 'outputGroup')]
    _rebuild(out, children, _EXCHANGE_ORDER)
    return out


def _merge_flow_data(theirs, mine) -> dict:
    """flowData rebuilt in the workbook's order; returns counts for the log."""
    pool = [e for e in theirs if _local(e) in ('intermediateExchange', 'elementaryExchange')]
    by_flow, by_place = {}, {}
    for e in pool:
        by_flow.setdefault((_local(e), _flow_id(e), _group(e)), []).append(e)
        by_place.setdefault((_local(e), _place(e), _group(e)), []).append(e)
    used, merged, counts = set(), [], {'kept': 0, 'added': 0, 'dropped': 0}

    def take(candidates):
        for e in candidates or ():
            if id(e) not in used:
                used.add(id(e))
                return e
        return None

    for e in mine:
        tag = _local(e)
        if tag not in ('intermediateExchange', 'elementaryExchange'):
            continue
        match = take(by_flow.get((tag, _flow_id(e), _group(e))))
        same_flow = match is not None
        if match is None:
            match = take(by_place.get((tag, _place(e), _group(e))))
        if match is None:
            merged.append(copy.deepcopy(e))
            counts['added'] += 1
        else:
            merged.append(_merge_exchange(match, e, same_flow))
            counts['kept'] += 1
    counts['dropped'] = len(pool) - len(used)
    others = [copy.deepcopy(c) for c in theirs
              if isinstance(c.tag, str) and _local(c) not in ('intermediateExchange', 'elementaryExchange')]
    _rebuild(theirs, merged + others, ('intermediateExchange', 'elementaryExchange', 'parameter', 'impactIndicator'))
    return counts


# ── The dataset ──────────────────────────────────────────────────────────────
def _activity_identity(description) -> tuple:
    act = _kid(description, 'activity')
    geo = _kid(description, 'geography')
    tp = _kid(description, 'timePeriod')
    return (_norm(_kid(act, 'activityName').text if _kid(act, 'activityName') is not None else ''),
            _norm(_kid(geo, 'shortname').text if _kid(geo, 'shortname') is not None else ''),
            (tp.get('startDate', '') if tp is not None else '')[:10],
            (tp.get('endDate', '') if tp is not None else '')[:10],
            act.get('specialActivityType', '0') if act is not None else '0')


def _merge_description(theirs, mine) -> dict:
    """activityDescription; returns what the master data must declare."""
    t_act, m_act = _kid(theirs, 'activity'), _kid(mine, 'activity')
    old, new = _activity_identity(theirs), _activity_identity(mine)
    activity = _merge_sections(t_act, m_act, _ACTIVITY_ORDER, ())
    t_geo, m_geo = _kid(theirs, 'geography'), _kid(mine, 'geography')
    if old[1] != new[1]:
        geography = copy.deepcopy(m_geo)
    else:
        geography = _merge_sections(t_geo, m_geo, ('shortname', 'comment'))
    declare = {'old_id': t_act.get('id'), 'activity_id': t_act.get('id'),
               'name_id': t_act.get('activityNameId'), 'new_name': None, 'new_entry': None}
    if old != new:
        name, geo_code, start, end, special = new
        if old[0] != new[0]:
            declare['name_id'] = _uuid('activityName:' + name)
            declare['new_name'] = name
        declare['activity_id'] = _uuid(f'activity:{name}:{geo_code}:{start}:{end}:{special}')
        declare['new_entry'] = {
            'id': declare['activity_id'], 'activityNameId': declare['name_id'],
            'geographyId': (geography.get('geographyId') if geography is not None else ''),
            'startDate': start, 'endDate': end, 'specialActivityType': special}
        activity.set('id', declare['activity_id'])
        activity.set('activityNameId', declare['name_id'])
        activity.set('specialActivityType', special)
        if m_act.get('type'):
            activity.set('type', m_act.get('type'))
    # The provider's classifications, ours only where the ISIC code changed.
    classes = [copy.deepcopy(c) for c in _kids(theirs, 'classification')]

    def system(c):
        return _norm(''.join(_kid(c, 'classificationSystem').itertext())
                     if _kid(c, 'classificationSystem') is not None else '').lower()
    for c in _kids(mine, 'classification'):
        same_system = [i for i, t in enumerate(classes) if system(t) == system(c)]
        if same_system:
            i = same_system[0]
            if not _same_text(_kids(classes[i], 'classificationValue'), _kids(c, 'classificationValue')):
                classes[i] = copy.deepcopy(c)
        else:
            classes.append(copy.deepcopy(c))
    technology = _merge_sections(_kid(theirs, 'technology'), _kid(mine, 'technology'),
                                 ('comment',), ('technologyLevel',))
    period = _merge_sections(_kid(theirs, 'timePeriod'), _kid(mine, 'timePeriod'),
                             ('comment',), ('startDate', 'endDate'))
    rest = [copy.deepcopy(c) for c in theirs
            if isinstance(c.tag, str) and _local(c) not in
            ('activity', 'classification', 'geography', 'technology', 'timePeriod')]
    children = [activity] + classes + [e for e in (geography, technology, period) if e is not None] + rest
    _rebuild(theirs, children, ('activity', 'classification', 'geography', 'technology',
                                'timePeriod', 'macroEconomicScenario'))
    return declare


def _merge_modelling(theirs, mine) -> None:
    if theirs is None or mine is None:
        return
    rep = _merge_sections(_kid(theirs, 'representativeness'), _kid(mine, 'representativeness'),
                          ('systemModelName', 'samplingProcedure', 'extrapolations'), ('percent',))
    reviews = _pick(_kids(theirs, 'review'), _kids(mine, 'review'))
    rest = [copy.deepcopy(c) for c in theirs
            if isinstance(c.tag, str) and _local(c) not in ('representativeness', 'review')]
    _rebuild(theirs, [e for e in [rep] if e is not None] + reviews + rest,
             ('representativeness', 'review'))


def _merge_administrative(theirs, mine) -> None:
    """The provider's (companyId, company code, file generator), with a new
    person where the workbook names another one, and fresh timestamps."""
    if theirs is None or mine is None:
        return
    for tag in ('dataEntryBy', 'dataGeneratorAndPublication'):
        t, m = _kid(theirs, tag), _kid(mine, tag)
        if t is not None and m is not None and _norm(t.get('personName')) != _norm(m.get('personName')):
            for attr in ('personId', 'personName', 'personEmail'):
                _set_value(t, attr, m.get(attr))
    t, m = _kid(theirs, 'fileAttributes'), _kid(mine, 'fileAttributes')
    if t is not None and m is not None:
        for attr in ('lastEditTimestamp', 'fileTimestamp'):
            if m.get(attr):
                t.set(attr, m.get(attr))


def _merge_master_data(theirs, mine, declare: dict, used_ids: set):
    """The provider's declarations for this activity, the pipeline's own
    custom flows and persons, and a new activity name / index entry when the
    activity's identity changed."""
    out = (copy.deepcopy(theirs) if theirs is not None
           else etree.Element(f'{{{_UMD_NS}}}usedUserMasterData', nsmap={None: _UMD_NS}))
    for c in list(out):
        tag = _local(c)
        # A file of several activities declares every one's name and entry;
        # only this activity's stay, and none that the new identity replaced.
        if tag == 'activityIndexEntry' and (c.get('id') != declare['activity_id']):
            out.remove(c)
        elif tag == 'activityName' and c.get('id') != declare['name_id']:
            out.remove(c)
    have = {(_local(c), (c.get('id') or '').lower()) for c in out if isinstance(c.tag, str)}
    for c in (mine if mine is not None else ()):
        tag = _local(c)
        if tag in ('activityName', 'activityIndexEntry') or not tag:
            continue
        key = (tag, (c.get('id') or '').lower())
        if key in have or (tag.endswith('Exchange') and key[1] not in used_ids):
            continue
        have.add(key)
        out.append(copy.deepcopy(c))
    umd = f'{{{_UMD_NS}}}'
    if declare['new_name'] and ('activityName', declare['name_id']) not in have:
        el = etree.SubElement(out, umd + 'activityName', id=declare['name_id'])
        name = etree.SubElement(el, umd + 'name')
        name.set('{http://www.w3.org/XML/1998/namespace}lang', 'en')
        name.text = declare['new_name']
    if declare['new_entry']:
        entry = dict(declare['new_entry'])
        old = next((c for c in (theirs if theirs is not None else ())
                    if _local(c) == 'activityIndexEntry' and c.get('id') == declare['old_id']), None)
        entry['systemModelId'] = old.get('systemModelId') if old is not None else _SYSTEM_MODEL_UNDEFINED_ID
        etree.SubElement(out, umd + 'activityIndexEntry', **{k: v for k, v in entry.items() if v})
    _rebuild(out, [c for c in out if isinstance(c.tag, str)], _UMD_ORDER)
    return out


def merge(template: tuple, generated_xml: str) -> tuple:
    """The provider's dataset `template` = (path, position), changed where the
    converter's `generated_xml` (the workbook) differs.  Returns (xml, counts)."""
    path, position = template
    t_root = etree.parse(path, etree.XMLParser(remove_blank_text=False)).getroot()
    t_ds = _kids(t_root, 'activityDataset')[position]
    t_umd = _kid(t_root, 'usedUserMasterData')
    m_root = etree.fromstring(generated_xml.encode('utf-8'))
    m_ds = _kid(m_root, 'activityDataset')
    m_umd = _kid(m_root, 'usedUserMasterData')

    ds = copy.deepcopy(t_ds)
    declare = _merge_description(_kid(ds, 'activityDescription'), _kid(m_ds, 'activityDescription'))
    counts = _merge_flow_data(_kid(ds, 'flowData'), _kid(m_ds, 'flowData'))
    _merge_modelling(_kid(ds, 'modellingAndValidation'), _kid(m_ds, 'modellingAndValidation'))
    _merge_administrative(_kid(ds, 'administrativeInformation'), _kid(m_ds, 'administrativeInformation'))

    used_ids = {_flow_id(e) for e in _kid(ds, 'flowData') if _flow_id(e)}
    root = etree.Element(t_root.tag, attrib=dict(t_root.attrib), nsmap=t_root.nsmap)
    root.append(ds)
    root.append(_merge_master_data(t_umd, m_umd, declare, used_ids))
    etree.cleanup_namespaces(root)
    etree.indent(root, space='  ')
    counts['activity'] = 'kept' if declare['new_entry'] is None else (
        'renamed' if declare['new_name'] else 'new index entry')
    xml = etree.tostring(root, xml_declaration=True, encoding='UTF-8').decode('utf-8')
    return xml + '\n', counts
