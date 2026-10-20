"""
Tests for the review-checklist checks ported from the two review skills
(meta_model/skill_checks.py) and for the one-workbook-per-project
grouping (review_workbook.py).

Every check is tested both ways, as the checkdataset skill asks: it fires on a
dataset carrying the defect, and stays quiet on the clean control.

    python tests/test_skill_checks.py
"""

import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'meta_model'))
sys.path.insert(0, os.path.join(HERE, '..', 'pipeline'))

import meta_model_new as M          # noqa: E402
import review_workbook as R         # noqa: E402
import skill_checks as K            # noqa: E402
import input_outputs as IO          # noqa: E402

# The tests run as the project 'tests', which uses ILCIDAF's emission models;
# a project with none is tested by name ('no models').
import json                         # noqa: E402
with open(os.path.join(HERE, '..', 'config', 'models', 'emission_models.json'), encoding='utf-8') as _fh:
    IO.SETTINGS_OVERRIDES['tests'] = json.load(_fh)['ILCIDAF project full']

ACT = 'olive production, integrated, irrigated'
PEDIGREE = dict(reliability=2, completeness=2, temporalCorrelation=2,
                geographicalCorrelation=1, furtherTechnologyCorrelation=1)


def exchange(group, name, unit, amount, compartment=None, subcompartment=None, **extra):
    row = {'activityName': ACT, 'geography': 'IT', 'group': group, 'name': name,
           'compartment': compartment, 'subcompartment': subcompartment,
           'unitName': unit, 'amount': amount}
    if group != 'ReferenceProduct':
        row.update({'uncertainty type': 'lognormal', 'variance': 0.0006, **PEDIGREE})
    row.update(extra)
    return row


def prop(name, group, prop_name, amount, unit):
    return {'activityName': ACT, 'geography': 'IT', 'group': group, 'name': name,
            'propertyName': prop_name, 'amount': amount, 'unitName': unit}


def clean():
    """A dataset every check passes."""
    olive = [prop('olive', 'ReferenceProduct', p, a, u) for p, a, u in (
        ('wet mass', 1.0, 'kg'), ('dry mass', 0.5, 'kg'), ('water in wet mass', 0.5, 'kg'),
        ('water content', 1.0, 'dimensionless'), ('carbon content, fossil', 0.0, 'dimensionless'),
        ('carbon content, non-fossil', 0.45, 'dimensionless'), ('price', 0.6, 'EUR2005'))]
    return {
        'meta': pd.DataFrame([{'activityName': ACT, 'geography': 'IT', 'ISIC': '0126:Growing of oleaginous fruits'}]),
        'exchanges': pd.DataFrame([
            exchange('ReferenceProduct', 'olive', 'kg', 1.0),
            exchange('FromTechnosphere', 'urea', 'kg', 0.01),
            exchange('ToEnvironment', 'Ammonia', 'kg', 0.001, 'air', K.AIR_AGRI_SUB),
            # What the urea implies (input_outputs): its nitrogen emissions,
            # the CO2 of its carbon (0.01 kg x 0.2 C x 44/12), its packaging.
            exchange('ToEnvironment', 'Dinitrogen monoxide', 'kg', 0.0001, 'air', K.AIR_AGRI_SUB),
            exchange('ToEnvironment', 'Nitrogen oxides', 'kg', 0.000021, 'air', K.AIR_AGRI_SUB),
            exchange('ToEnvironment', 'Nitrate', 'kg', 0.002, 'water', 'ground-'),
            exchange('ToEnvironment', 'Carbon dioxide, fossil', 'kg', 0.01 * 0.2 * 44 / 12,
                     'air', K.AIR_AGRI_SUB),
            exchange('FromTechnosphere', 'packaging, for fertilisers', 'kg', 0.0001),
        ]),
        'properties': pd.DataFrame(olive),
        'parameters': pd.DataFrame(columns=['activityName', 'name', 'variableName', 'mathematicalRelation']),
    }


def run(sheets):
    applied = {}
    findings = K.run(sheets, 'test.xlsx', ACT, 'tests', applied, M.Finding, M.EXCHANGE_PREFIX,
                     M.placement_column)
    return findings, applied


def kinds(findings):
    return {f.kind for f in findings if not (f.fixed and f.severity == 'PASS')}


CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


@check
def clean_dataset_raises_nothing():
    findings, applied = run(clean())
    assert not findings, [f'{f.kind}: {f.found}' for f in findings]
    assert not applied


@check
def missing_uncertainty_is_one_finding():
    s = clean()
    s['exchanges'].loc[1, ['uncertainty type', 'variance']] = None
    # No exchange left with a pedigree to take: the scores are to be given.
    s['exchanges'].loc[1:, list(PEDIGREE)] = None
    found = [f for f in run(s)[0] if f.kind == 'uncertainty or pedigree missing']
    assert len(found) == 1 and 'urea' in found[0].note and 'Ammonia' in found[0].note


@check
def pedigree_score_outside_range():
    s = clean()
    s['exchanges'].loc[1, 'reliability'] = 7
    assert 'pedigree score outside 1-5' in kinds(run(s)[0])


@check
def own_product_without_mandatory_properties_or_price():
    s = clean()
    s['properties'] = s['properties'][~s['properties']['propertyName'].isin(['dry mass', 'price'])]
    k = kinds(run(s)[0])
    assert {'mandatory properties missing', 'price missing'} <= k


@check
def property_equations():
    s = clean()
    p = s['properties']
    p.loc[p['propertyName'] == 'wet mass', 'amount'] = 2.0
    assert 'property equations do not hold' in kinds(run(s)[0])


@check
def unit_against_master_data():
    s = clean()
    s['exchanges'].loc[1, 'unitName'] = 'MJ'
    hits = [f for f in run(s)[0] if f.kind == 'unit differs from Master Data']
    assert hits and hits[0].expected == 'kg'


@check
def duplicated_flow():
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], s['exchanges'].iloc[[1]]], ignore_index=True)
    assert 'flow entered more than once' in kinds(run(s)[0])


@check
def template_residue_is_emptied():
    s = clean()
    s['exchanges']['PV_comment'] = pd.Series([None, None, 'leave empty'], dtype=object)
    findings, applied = run(s)
    assert 'template instruction text left in a data cell' in kinds(findings)
    assert s['exchanges']['PV_comment'].isna().all() and applied


@check
def undefined_formula_variable():
    s = clean()
    blank = [None] * len(s['exchanges'])
    s['exchanges']['mathematicalRelation'] = [None, 'yield_kgs * 0.02'] + blank[2:]
    hits = [f for f in run(s)[0] if f.kind == 'formula uses an undefined variable']
    assert hits and hits[0].found == 'yield_kgs'
    s['exchanges']['variableName'] = ['yield_kg'] + blank[1:]
    hits = [f for f in run(s)[0] if f.kind == 'formula uses an undefined variable']
    assert hits and hits[0].expected.startswith('yield_kg (the defined variable closest')
    s['exchanges']['mathematicalRelation'] = [None, 'yield_kg * 0.02'] + blank[2:]
    assert 'formula uses an undefined variable' not in kinds(run(s)[0])


def _property_formulas(dry_mass):
    """clean(), its olive's dry mass and water content computed by formulas
    (Congo's soybean seed: 'WM- WWM', 'WWM/ DM') whose names no row defines."""
    s = clean()
    p = s['properties']
    p['mathematicalRelation'] = None
    p.loc[p['propertyName'] == 'dry mass', 'mathematicalRelation'] = dry_mass
    p.loc[p['propertyName'] == 'water content', 'mathematicalRelation'] = 'WWM/ DM'
    return s


@check
def property_formulas_get_the_variables_they_are_written_with():
    s = _property_formulas('WM- WWM')
    findings, applied = run(s)
    assert 'formula uses an undefined variable' not in kinds(findings), findings
    fixed = [f for f in findings if f.kind == K.PROPERTY_VARIABLES_KIND]
    assert fixed and fixed[0].fixed and applied, fixed
    p = s['properties']
    names = dict(zip(p['propertyName'], p['variableName']))
    assert (names['wet mass'], names['water in wet mass'], names['dry mass']) == ('WM', 'WWM', 'DM'), names
    assert pd.isna(names['water content']), names
    # A formula that does not give the amount its property states is left to
    # the review, which says where the formula is: the property, not the exchange.
    findings, _ = run(_property_formulas('WM- 2*WWM'))
    hits = [f for f in findings if f.kind == 'formula uses an undefined variable']
    assert {f.found for f in hits} == {'WM', 'WWM', 'DM'}, hits
    assert any('the dry mass property of "olive"' in f.note for f in hits), [f.note for f in hits]


@check
def orphan_properties():
    s = clean()
    s['properties'] = pd.concat([s['properties'], pd.DataFrame(
        [prop('olive fruit', 'ReferenceProduct', 'dry mass', 0.5, 'kg')])], ignore_index=True)
    assert 'properties match no exchange' in kinds(run(s)[0])


@check
def agricultural_air_emission_always_goes_to_non_urban_air():
    kind = 'agricultural air emission not in non-urban air'
    s = clean()
    s['exchanges'].loc[2, 'subcompartment'] = 'low population density, long-term'
    findings, applied = run(s)
    hits = [f for f in findings if f.kind == kind]
    assert len(hits) == 1 and hits[0].fixed and not hits[0].options        # no decision asked
    assert s['exchanges'].loc[2, 'subcompartment'] == K.AIR_AGRI_SUB and applied
    # Already in non-urban air too: the amount joins that row, no duplicate.
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame([exchange(
        'ToEnvironment', 'Ammonia', 'kg', 0.002, 'air', 'low population density, long-term')])],
        ignore_index=True)
    run(s)
    ammonia = s['exchanges'][s['exchanges']['name'] == 'Ammonia']
    assert len(ammonia) == 1 and abs(ammonia['amount'].iloc[0] - 0.003) < 1e-12
    # apply = no in Corrections keeps the dataset's placement.
    s = clean()
    s['exchanges'].loc[2, 'subcompartment'] = 'low population density, long-term'
    K.run(s, 'test.xlsx', ACT, 'tests', {}, M.Finding, M.EXCHANGE_PREFIX, M.placement_column,
          rejected=lambda key: kind in key)
    assert s['exchanges'].loc[2, 'subcompartment'] == 'low population density, long-term'


@check
def livestock_checks_only_on_livestock():
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame([
        exchange('ToEnvironment', 'Nitrate', 'kg', 0.01, 'water', 'surface water')])],
        ignore_index=True)
    assert 'nitrate not to ground water' not in kinds(run(s)[0])        # a crop
    s['meta'].loc[0, 'activityName'] = 'cow milk production, suckler herd'
    k = kinds(run(s)[0])
    assert {'nitrate not to ground water', 'culled cow missing from a suckler herd'} <= k


@check
def one_answer_for_every_dataset_except_figures():
    def finding(dataset, column, kind, found):
        return M.Finding(dataset, ACT, column, found, '', kind, False, 'BLOCKING', 'n', '',
                         'tests', '', ())
    fs = [finding(f'd{i}.xlsx', 'exchange:Pyriproxifen', 'exchange name is not an ecoinvent '
                  'elementary flow', 'Pyriproxifen') for i in range(3)]
    fs += [finding(f'd{i}.xlsx', 'generalComment', 'yield line missing', '(no yield line)')
           for i in range(3)]
    groups = {g['kind']: g for g in R.group_findings(fs)}
    assert groups['exchange name is not an ecoinvent elementary flow']['shared']
    assert len(groups['exchange name is not an ecoinvent elementary flow']['findings']) == 3
    assert not groups['yield line missing']['shared']


@check
def checklist_rows_of_a_field():
    f = M.Finding('d.xlsx', ACT, 'geographyComment', '', '', 'x', False, 'BLOCKING', '',
                  '28-59 (Checks)', 'tests')
    assert R.finding_rows(f) == [('Checks', 48)]
    y = M.Finding('d.xlsx', ACT, 'generalComment', '', '', 'yield line missing', False,
                  'BLOCKING', '', '28-34 (Checks) / 3 (agri)', 'tests')
    assert R.finding_rows(y) == [('agri', 3)]


@check
def period_in_agricultural_seasons():
    import meta_spec as S
    import generate_metadata as G
    assert S.agricultural_seasons('2021-08-01', '2022-08-01') == 1
    assert S.agricultural_seasons('2023-05-15', '2026-05-15') == 3
    assert S.agricultural_seasons('2015-01-01', '2020-12-31') == 6
    assert S.stated_average_years('over the entire 5-year production period') == 5
    assert S.stated_average_years('[Provide ... a five-year average ...]') is None
    one = G.generate_time_period_comment(2021, 2022, n_years=1)
    assert 'one agricultural season (2021 - 2022)' in one
    stand = G.generate_time_period_comment(2021, 2022, n_years=1, average_years=5)
    assert 'five-year production period' in stand and 'one agricultural season' not in stand
    row = pd.Series({'startDate': '2021-08-01', 'endDate': '2022-08-01', 'timePeriodComment': '',
                     'generalComment': 'The yield is calculated over the entire 5-year production period.'})
    kinds = [item[3] for item in M.review_period(row, False)]
    assert 'the dates do not cover the generalComment period' in kinds


def _exchanges(*rows):
    return {'exchanges': pd.DataFrame([dict(zip(('group', 'name', 'compartment', 'subcompartment',
                                                 'unitName', 'amount'), r)) for r in rows])}


@check
def product_entered_as_resource_goes_to_technosphere():
    sheets = _exchanges(('FromEnvironment', 'pesticide, unspecified', None, None, 'kg', 0.000278),
                        ('FromEnvironment', 'Water, well, in ground', 'natural resource', 'in water', 'm3', 1.0))
    applied = {}
    found = M.fix_elementary_groups(sheets, 'd.xlsx', ACT, 'tests', applied)
    e = sheets['exchanges']
    assert e.loc[0, 'group'] == 'FromTechnosphere' and e.loc[0, 'name'] == 'pesticide, unspecified'
    assert e.loc[1, 'group'] == 'FromEnvironment'               # a real resource stays
    assert any(f.kind == 'product moved to its group' for f in found)


@check
def missing_group_read_from_compartment():
    sheets = _exchanges((None, 'Abamectine', 'water', 'ground-', 'kg', 6.48e-07),
                        (None, 'Water, river', 'natural resource', 'in water', 'm3', 1.0),
                        (None, 'something', None, None, 'kg', 1.0))
    applied = {}
    found = M.normalise_exchange_vocabulary(sheets, 'd.xlsx', ACT, 'tests', applied)
    e = sheets['exchanges']
    assert e.loc[0, 'group'] == 'ToEnvironment' and e.loc[1, 'group'] == 'FromEnvironment'
    assert pd.isna(e.loc[2, 'group'])                          # nothing to read it from
    left = [f for f in found if f.kind == 'exchange group missing' and not f.fixed]
    assert len(left) == 1 and left[0].severity == 'BLOCKING'


@check
def blank_unit_filled_from_master_data():
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame([
        exchange('ToEnvironment', 'Mineral oil', None, 0.00003, 'water', 'unspecified')])],
        ignore_index=True)
    findings, applied = run(s)
    assert s['exchanges'].iloc[-1]['unitName'] == 'kg'
    assert any(f.kind == 'unit missing' and f.fixed for f in findings) and applied


@check
def product_as_resource_with_a_compartment_is_a_decision():
    sheets = _exchanges(('FromEnvironment', 'pesticide, unspecified', 'natural resource', 'in ground', 'kg', 1.0))
    found = M.fix_elementary_groups(sheets, 'd.xlsx', ACT, 'tests', {})
    assert sheets['exchanges'].loc[0, 'group'] == 'FromEnvironment'     # not moved
    decision = [f for f in found if f.kind == 'product name entered as a resource']
    assert decision and decision[0].options[0][1] == 'FromTechnosphere'
    ok, _ = M.apply_fix(sheets | {'meta': pd.DataFrame([{'activityName': ACT}])},
                        decision[0].column, decision[0].kind, 'FromTechnosphere')
    assert ok and sheets['exchanges'].loc[0, 'group'] == 'FromTechnosphere'


@check
def thousands_comma_in_yields():
    import meta_spec as S
    import generate_metadata as G
    sys.path.insert(0, os.path.join(HERE, '..', 'calculators', 'agri_diesel'))
    import agri_diesel_calculator_new as D
    for text, value in (('12,582', 12582.0), ('1,900', 1900.0), ('1,234,567', 1234567.0),
                        ('8604,16', 8604.16), ('0,125', 0.125), ('26,299.94', 26299.94),
                        ('17.089,84', 17089.84), ('12582', 12582.0)):
        assert S.parse_number_loose(text) == value, (text, S.parse_number_loose(text))
        assert D._parse_number(text) == value, (text, D._parse_number(text))
    assert G.format_yield('12,582') == '12582.00' and G.format_yield('0,125') == '0.12'
    assert D.extract_yield('Yield: 12,582 kg/ha') == 12582.0


@check
def by_product_everywhere():
    import meta_spec as S
    assert S.apply_house_wording('Milk is a co-product; Co-products are allocated.') ==         'Milk is a by-product; By-products are allocated.'
    sheets = {'exchanges': pd.DataFrame([{'name': 'milk', 'comment': 'sold as a co-product'}])}
    M.apply_wording_to_comments(sheets, 'd.xlsx', ACT, 'tests', {})
    assert sheets['exchanges'].loc[0, 'comment'] == 'sold as a by-product'


@check
def yield_line_carries_the_yield_in_use():
    import meta_spec as S
    text = ('The dry matter yield is 12,582 kg/ha. Applying a 60% utilization factor, the '
            'effective yield considered in the dataset is 7,549 kg/ha.')
    assert '[7549.00]' in S.apply_yield_format(text)[0]
    assert '[12582.00]' in S.apply_yield_format('Yield: 12,582 kg/ha. In year 2, 13,500 kg/ha.')[0]


@check
def placement_answer_merges_into_an_existing_row_and_flags_it():
    rows = [('ToEnvironment', 'Mineral oil', 'air', 'non-urban air or from high stacks', 'kg', 0.0001),
            ('ToEnvironment', 'Mineral oil', 'soil', 'agricultural', 'kg', 0.001)]
    sheets = _exchanges(*rows)
    sheets['exchanges']['comment'] = ['air share', 'soil share']
    sheets['meta'] = pd.DataFrame([{'activityName': ACT}])
    column = M.placement_column('Mineral oil', 'air', 'non-urban air or from high stacks')
    ok, _ = M.apply_fix(sheets, column, 'exchange is in a compartment the flow does not have',
                        'soil / agricultural')
    e = sheets['exchanges']
    assert ok and len(e) == 1 and abs(e.loc[0, 'amount'] - 0.0011) < 1e-12
    assert 'moved from air / non-urban air or from high stacks' in e.loc[0, 'comment']


@check
def production_volume_kept_only_on_own_products():
    sheets = {'exchanges': pd.DataFrame([
        {'group': 'ReferenceProduct', 'name': 'lemon', 'PV_comment': 'FAOSTAT 2020'},
        {'group': 'ByProduct', 'name': 'straw', 'PV_comment': 'estimated'},
        {'group': 'FromEnvironment', 'name': 'Occupation, permanent crop', 'PV_comment': '7.33'},
        {'group': 'FromTechnosphere', 'name': 'zinc monosulfate', 'PV_comment': 'leave empty'}])}
    M.clear_production_volume_off_products(sheets, 'd.xlsx', ACT, 'tests', {})
    pv = sheets['exchanges']['PV_comment'].tolist()
    assert pv[:2] == ['FAOSTAT 2020', 'estimated'] and pv[2] is None and pv[3] is None


@check
def production_word_options_put_the_product_first():
    import meta_spec as S
    assert not S.lacks_production_word('wheat grain production, spring, conventional, hill region')
    assert not S.lacks_production_word('market for grass')
    first = lambda name, product=None: S.production_name_options(name, product)[0][1]
    assert first('alfalfa-grass silage', 'alfalfa-grass silage') == 'alfalfa-grass silage production'
    assert first('fescue grass cattle grazing', 'hay') == 'fescue grass production, cattle grazing'
    assert first('alfalfa-grass cattle grazing', 'alfalfa-grass cattle grazing') \
        == 'alfalfa-grass production, cattle grazing'
    assert first('grass, organic') == 'grass production, organic'
    assert S.production_name_options('grass', 'grass')[-1] == (S.PRODUCTION_KEEP_LABEL, 'grass')


@check
def rename_reaches_every_sheet_whatever_the_spacing():
    sheets = {
        'meta': pd.DataFrame([{'activityName': 'grass'}]),
        'exchanges': pd.DataFrame([{'activityName': 'Grass ', 'activityLink_activityName': None},
                                   {'activityName': 'hay making', 'activityLink_activityName': 'grass'}]),
    }
    ok, _ = M.apply_fix(sheets, 'activityName', M.PRODUCTION_NAME_KIND, 'grass production')
    assert ok and sheets['meta'].loc[0, 'activityName'] == 'grass production'
    assert sheets['exchanges']['activityName'].tolist() == ['grass production', 'hay making']
    assert sheets['exchanges'].loc[1, 'activityLink_activityName'] == 'grass production'


@check
def multinutrient_split_rows_always_carry_uncertainty():
    sys.path.insert(0, os.path.join(HERE, '..', 'calculators', 'multinutrient'))
    import multinutrient_calculator_new as MN
    fert = next(iter(MN._STRICT_LOOKUP))
    rows = [{'activityName': 'a', 'group': 'FromTechnosphere', 'name': fert, 'amount': 10.0},
            {'activityName': 'b', 'group': 'FromTechnosphere', 'name': fert, 'amount': 10.0,
             'uncertainty type': 'normal', 'variance': 0.5, 'reliability': 5}]
    out = MN.split_multinutrient_exchanges(pd.DataFrame(rows))
    split = out[out['name'].str.contains(', from ')]
    assert len(split) >= 2
    for column, value in MN.MULTINUTRIENT_DQS.items():
        assert (split[column] == value).all(), column


@check
def no_diesel_row_for_a_flow_missing_from_master_data():
    import tempfile
    import config_new_datasets as C
    sys.path.insert(0, os.path.join(HERE, '..', 'calculators', 'agri_diesel'))
    import agri_diesel_calculator_new as D
    known, unknown = 'tillage, ploughing', 'weed control, by brush cutter, pasture'
    assert D.has_diesel_flow(known) and not D.has_diesel_flow(unknown)
    stated = 'Brush cutting with a consumption of 5 kg of diesel per hectare.'
    fo = lambda act, name, comment='': {'activityName': act, 'geography': 'CH',
                                        'group': 'FromTechnosphere', 'name': name,
                                        'unitName': 'ha', 'amount': 0.001, 'comment': comment}
    exchanges = pd.DataFrame([
        fo('a', known), fo('a', unknown),                     # case 3
        fo('b', unknown, stated),                             # case 1
        fo('c', known), fo('c', unknown),                     # case 2, nothing named
        {'activityName': 'c', 'geography': 'CH', 'group': 'FromTechnosphere',
         'name': 'diesel, burned in agricultural machinery', 'unitName': 'kg',
         'amount': 0.05, 'comment': ''},
        {'activityName': 'a', 'geography': 'CH', 'group': 'FromTechnosphere',  # an earlier run's
         'name': f'diesel used in {unknown}', 'unitName': 'kg', 'amount': 0.004, 'comment': ''}])
    meta = pd.DataFrame([{'activityName': act, 'geography': 'CH',
                          'generalComment': 'Yield: [1000.00] kg/ha'} for act in 'abc'])
    folder = tempfile.mkdtemp()
    source, output = os.path.join(folder, 'in.xlsx'), os.path.join(folder, 'out.xlsx')
    with pd.ExcelWriter(source) as writer:
        exchanges.to_excel(writer, sheet_name='exchanges', index=False)
        meta.to_excel(writer, sheet_name='meta', index=False)
    geo_map, deferred = D.FO_GEO_MAPPING_FILE, os.environ.get(C.DEFER_SPOLD_ENV)
    D.FO_GEO_MAPPING_FILE = os.path.join(folder, 'fo_geography_map.csv')
    os.environ[C.DEFER_SPOLD_ENV] = '1'
    try:
        D.main(source, output, folder, _skip_split=True)
    finally:
        D.FO_GEO_MAPPING_FILE = geo_map
        if deferred is None:
            os.environ.pop(C.DEFER_SPOLD_ENV)
    out = pd.read_excel(output, sheet_name='exchanges')
    diesel = out[out['name'].str.startswith('diesel used in')]
    assert set(diesel['name']) == {f'diesel used in {known}'}, set(diesel['name'])
    share = diesel[diesel['activityName'] == 'c']
    assert len(share) == 1 and abs(share['amount'].iloc[0] - 0.05) < 1e-12    # the whole total
    assert 'diesel, burned in agricultural machinery' not in set(out['name'])
    kept = out[(out['activityName'] == 'b') & (out['name'] == unknown)]
    assert kept['comment'].iloc[0] == stated                  # the provider's figure stays
    reasons = {e['reason'] for e in C.read_deletions(folder)}
    assert any('not in the master data' in r for r in reasons), reasons


@check
def a_total_of_passes_broken_down_gives_each_operation_its_own():
    sys.path.insert(0, os.path.join(HERE, '..', 'calculators', 'agri_diesel'))
    import agri_diesel_calculator_new as D
    shared = ('Agricultural operations consisted of the use of tractor, with 6 passes in total '
              '(1 ploughing, 1 planting, 3 pulverisations, 1 harvest). The values are for {own}: '
              '1.5 hours on average for 1 ha.')
    passes = {fo: D.extract_fo_passes_from_comment(shared.format(own=own), fo) for fo, own in (
        ('tillage, ploughing', 'ploughing'), ('planting', 'planting'),
        ('combine harvesting, soybean', 'harvest'), ('tillage, disking', 'pulverisation'))}
    assert passes == {'tillage, ploughing': 1, 'planting': 1, 'combine harvesting, soybean': 1,
                      'tillage, disking': 3}, passes
    # Not in the breakdown: the total is nobody's.
    assert D.extract_fo_passes_from_comment(shared.format(own='mowing'), 'mowing, by rotary mower') is None
    said = ('used 6 times on average during the production of soybeans (1 fertilisation, 1 ploughing, '
            '1 planting, 2 pulverisations, and 1 harvest)')
    assert D.extract_fo_passes_from_comment(said, 'tillage, ploughing') == 1
    assert D.extract_fo_passes_from_comment('The quantity corresponds to 2 applications.', 'hoeing') == 2


@check
def a_diesel_row_out_of_scope_or_undeclared_is_dropped():
    import config_new_datasets as C
    M._REJECTED_FIXES = set()
    rows = [exchange('FromTechnosphere', 'weed control, by brush cutter, pasture', 'ha', 0.0001),
            exchange('FromTechnosphere', 'diesel used in weed control, by brush cutter, pasture', 'kg', 0.005),
            exchange('FromTechnosphere', 'diesel used in tillage, ploughing', 'kg', 0.01),
            exchange('FromTechnosphere', 'diesel used in moonwalking', 'kg', 0.002)]
    sheets = {'exchanges': pd.DataFrame(rows)}
    applied = {}
    found = M.drop_stale_diesel(sheets, 'd.xlsx', ACT, 'tests', applied)
    left = set(sheets['exchanges']['name'])
    assert left == {'weed control, by brush cutter, pasture', 'diesel used in tillage, ploughing'}, left
    assert len(found) == 2 and all(f.fixed for f in found) and len(applied) == 2
    assert any('outside the scope of the diesel project' in t for t, _d in applied.values())
    assert all(C.deleted_items(t) for t, _d in applied.values())   # in the deletions log


@check
def dqg_basic_uncertainty_and_pedigree_filled_except_own_products():
    full = dict(zip(K.PEDIGREE, (2, 3, 1, 2, 1)))
    e = pd.DataFrame([
        {'activityName': ACT, 'group': 'ReferenceProduct', 'name': 'grass', 'unitName': 'kg'},
        {'activityName': ACT, 'group': 'ByProduct', 'name': 'straw', 'unitName': 'kg'},
        {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'urea', 'unitName': 'kg',
         'uncertainty type': 'lognormal', 'variance': 0.0006, **full},
        {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'transport, lorry',
         'unitName': 'tkm'},
        {'activityName': ACT, 'group': 'ToEnvironment', 'name': 'Ammonia', 'unitName': 'kg',
         'compartment': 'air', 'subcompartment': 'non-urban air or from high stacks'},
        {'activityName': ACT, 'group': 'FromEnvironment', 'name': 'Occupation, annual crop',
         'unitName': 'm2*year', 'compartment': 'natural resource', 'subcompartment': 'land',
         'uncertainty type': 'normal'},
        # three inputs agree on one pedigree: the dataset's own
        {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'seed', 'unitName': 'kg',
         'uncertainty type': 'lognormal', 'variance': 0.0006, **full},
        {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'diesel', 'unitName': 'kg',
         'uncertainty type': 'lognormal', 'variance': 0.0006, **full}])
    applied = {}
    K.fill_dqg_uncertainty(e, 'd.xlsx', 'tests', applied, lambda k: False,
                           lambda *a, **k: None)
    assert pd.isna(e.loc[0, 'variance']) and pd.isna(e.loc[1, 'variance'])     # own products
    assert e.loc[3, 'variance'] == 0.12 and e.loc[4, 'variance'] == 0.008
    assert e.loc[4, 'uncertainty type'] == 'lognormal'
    assert pd.isna(e.loc[5, 'variance'])                  # a normal keeps its own parameters
    assert e.loc[3, 'reliability'] == 2                   # pedigree of the other inputs
    assert any('transport, lorry' in d for d, _ in applied.values())


@check
def one_rows_pedigree_is_not_the_datasets():
    # A model's added row (OLCApest's emission) with its default scores is no
    # agreement: the provider's exchanges keep no pedigree rather than its.
    e = pd.DataFrame([
        {'activityName': ACT, 'group': 'ToEnvironment', 'name': 'Atrazine', 'unitName': 'kg',
         'compartment': 'soil', 'subcompartment': 'agricultural', 'uncertainty type': 'lognormal',
         'variance': 0.033, **dict(zip(K.PEDIGREE, (3, 3, 1, 2, 3)))},
        {'activityName': ACT, 'group': 'ToEnvironment', 'name': 'Methane, non-fossil', 'unitName': 'kg',
         'compartment': 'air', 'subcompartment': 'non-urban air or from high stacks'}])
    K.fill_dqg_uncertainty(e, 'd.xlsx', 'tests', {}, lambda k: False, lambda *a, **k: None)
    assert pd.isna(e.loc[1, 'reliability']), e.loc[1].to_dict()


@check
def deletions_are_logged_with_their_content():
    import tempfile
    import config_new_datasets as C
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, 'd.xlsx')
    rows = pd.DataFrame([{'group': 'FromTechnosphere', 'name': 'urea', 'amount': 0,
                          'unitName': 'kg', 'activityName': ACT}])
    C.record_deletions(path, 'meta model', 'exchanges', rows, 'zero amount')
    C.record_deletions(path, 'meta model', 'exchanges', rows, 'zero amount')   # again: one entry
    entries = C.read_deletions(folder)
    assert len(entries) == 1 and entries[0]['deleted'].startswith('urea [FromTechnosphere]: 0 kg')
    note = C.deleted_note(['a', 'b'])
    assert C.deleted_items('3 cells emptied. ' + note) == ['a', 'b']


@check
def comments_are_built_from_the_facts_sheet():
    import meta_facts as F
    facts = pd.DataFrame([
        {'activityName': '[explanation] one row per activity', 'data_source': 'x'},
        {'activityName': ACT, 'data_source': 'survey', 'data_source_reference': 'Farm survey (2021)',
         'farms_sampled': 12, 'extrapolations': 'Fertiliser rates taken from the centre'}])
    F.load('', 'd.xlsx', {'facts': facts})
    try:
        row = pd.Series({'activityName': ACT, 'geography': 'IT', 'startDate': '2021-01-01',
                         'endDate': '2021-12-31', 'technologyComment': 'Statistical data.'})
        sampling = M.generate_column('modellingAndValidation_samplingProcedure', row)
        assert 'measurements collected on field' in sampling       # the provider wins
        assert '12 farms' in sampling and 'Source: Farm survey (2021).' in sampling
        assert 'collected in the field' in M.generate_column('timePeriodComment', row)
        assert M.extrapolations_text(row, None) == 'Fertiliser rates taken from the centre.'
        assert F.facts_for(row)['data_source'] == ('field', F.PROVIDED)
    finally:
        F.load('', 'd.xlsx', {})


@check
def facts_are_derived_from_the_dataset_when_not_given():
    import meta_facts as F
    F.load('', 'd.xlsx', {})
    row = pd.Series({'activityName': ACT, 'technologyComment':
                     'Data were collected on field from 60 farmers in 2021 (Ribaudo, 2017; '
                     'Zampori and Pant (2019), August 2024).'})
    facts = F.facts_for(row)
    assert facts['data_source'] == ('field', 'technologyComment')
    assert facts['farms_sampled'] == (60, 'technologyComment')
    assert facts['data_source_reference'][0] == 'Ribaudo (2017); Zampori and Pant (2019)'
    assert F.citations('Ribaudo, 2017) and Ribaudo (2017)') == ['Ribaudo (2017)']


@check
def fields_are_checked_against_each_other():
    row = pd.Series({'activityName': 'grape production, organic, irrigated, south',
                     'geography': 'IT', 'startDate': '2021-01-01', 'endDate': '2023-12-31',
                     'geographyComment': 'Data refer to farms in Spain and Italy.'})
    e = pd.DataFrame([
        {'activityName': row['activityName'], 'group': 'ReferenceProduct', 'name': 'grape',
         'amount': 1, 'PV_comment': 'FAOSTAT, average 2009-2012'},
        {'activityName': row['activityName'], 'group': 'FromTechnosphere',
         'name': 'inorganic nitrogen fertiliser, as N', 'amount': 0.01, 'PV_comment': None},
        {'activityName': row['activityName'], 'group': 'FromEnvironment',
         'name': 'Occupation, permanent crop, non-irrigated, intensive', 'amount': 1.0,
         'PV_comment': None}])
    import meta_facts as F
    kinds = {k for _c, _f, _e, k, _s, _n, _r in F.cross_field_checks(row, e)}
    assert 'name says irrigated, the inventory has no irrigation' in kinds
    assert 'land-use flows contradict the water regime' in kinds
    assert 'organic production with synthetic nitrogen fertiliser' in kinds
    assert 'production volume source outside the dataset period' in kinds
    assert "another country named than the dataset's" in kinds
    # a rainfed crop's land-use flows are not irrigation
    assert not M.has_irrigation_exchange(row, e)



def _product_sheets():
    return {
        'exchanges': pd.DataFrame([
            {'activityName': ACT, 'group': 'ReferenceProduct', 'name': 'grass, tall fescue',
             'unitName': 'kg', 'amount': 1.0},
            {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'hay', 'unitName': 'kg',
             'amount': 0.2}]),
        'properties': pd.DataFrame([
            {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'hay',
             'propertyName': 'wet mass', 'amount': 1.5, 'unitName': 'kg', 'comment': None},
            {'activityName': ACT, 'group': 'ReferenceProduct', 'name': 'grass, tall fescue',
             'propertyName': 'price', 'amount': 0.09, 'unitName': 'EUR2005', 'comment': None}]),
        'meta': pd.DataFrame([{'activityName': ACT}]),
    }


@check
def a_typed_price_sets_the_price_never_the_name():
    sheets = _product_sheets()
    ok, _ = M.apply_fix(sheets, 'exchange:hay', 'price missing', '0.63')
    p = sheets['properties']
    assert ok and (sheets['exchanges']['name'] == 'hay').sum() == 1          # not renamed
    price = p[(p['name'] == 'hay') & (p['propertyName'] == 'price')]
    assert price['amount'].tolist() == [0.63] and price['unitName'].tolist() == ['EUR2005']
    ok, why = M.apply_fix(sheets, 'exchange:hay', 'product name not an ecoinvent product', '0.63')
    assert not ok and 'number' in why
    ok, _ = M.apply_fix(sheets, 'exchange:grass, tall fescue', 'mandatory properties missing',
                        'dry mass = 1; wet mass = 6.667')
    p = sheets['properties']
    assert ok and p[(p['name'] == 'grass, tall fescue') & (p['propertyName'] == 'wet mass')
                    ]['amount'].tolist() == [6.667]


@check
def master_data_properties_are_the_standard():
    import skill_checks
    saved = skill_checks._INDEX
    skill_checks._INDEX = {'properties': {
        'hay': {'wet mass': {'amount': 1.1236, 'unitName': 'kg'},
                'dry mass': {'amount': 1.0, 'unitName': 'kg'}},
        'grass, tall fescue': {'price': {'amount': 0.5, 'unitName': 'EUR2005'},
                               'dry mass': {'amount': 1.0, 'unitName': 'kg'}}}}
    try:
        sheets, applied = _product_sheets(), {}
        M.apply_master_data_properties(sheets, 'd.xlsx', ACT, 'tests', applied)
        p = sheets['properties']
        value = lambda n, q: p[(p['name'] == n) & (p['propertyName'] == q)]['amount'].tolist()
        assert value('hay', 'wet mass') == [1.1236]                     # replaced
        assert value('hay', 'dry mass') == [1.0]                        # added
        assert value('grass, tall fescue', 'price') == [0.09]           # own price kept
        assert 'hay: wet mass 1.5 kg -> 1.1236 kg' in next(iter(applied.values()))[0]
    finally:
        skill_checks._INDEX = saved


@check
def the_calculation_fingerprint_follows_only_what_is_calculated_from():
    import tempfile
    import config_new_datasets as C
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, 'd.xlsx')

    def save(comment, amount):
        with pd.ExcelWriter(path) as writer:
            pd.DataFrame([{'activityName': ACT, 'generalComment': comment}]).to_excel(
                writer, sheet_name='meta', index=False)
            pd.DataFrame([{'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'urea',
                           'amount': amount}]).to_excel(writer, sheet_name='exchanges', index=False)
        return C.calculation_fingerprint(path)

    base = save('Grapes. Yield: [9000.00] kg/ha.', 0.1)
    assert save('Wine grapes. Yield: [9000.00] kg/ha.', 0.1) == base     # wording only
    assert save('Grapes. Yield: [9500.00] kg/ha.', 0.1) != base          # the yield
    assert save('Grapes. Yield: [9000.00] kg/ha.', 0.2) != base          # an input


@check
def edits_in_a_split_excel_are_told_apart():
    import shutil
    import tempfile
    import split_edits as S
    folder = tempfile.mkdtemp()
    part = os.path.join(folder, 'part_1.xlsx')
    rows = [{'activityName': 'a', 'group': 'FromTechnosphere', 'name': f'input {i}',
             'amount': float(i), 'comment': 'old'} for i in range(5)]

    def save(frame):
        with pd.ExcelWriter(part) as writer:
            frame.to_excel(writer, sheet_name='exchanges', index=False)

    save(pd.DataFrame(rows))
    built = os.path.join(folder, 'built.xlsx')
    shutil.copy2(part, built)
    edited = pd.DataFrame(rows)
    edited['comment'] = 'new'                                 # every row changed
    edited = edited.drop(index=1)                             # one deleted
    edited = pd.concat([edited, pd.DataFrame([{**rows[0], 'name': 'added'}])])
    save(edited.reset_index(drop=True))
    edits = S.edits_in(part, built)
    changed = [(b['name'], a['comment']) for _s, b, a in edits if b is not None and a is not None]
    assert sorted(changed) == [(f'input {i}', 'new') for i in (0, 2, 3, 4)]
    assert [b['name'] for _s, b, a in edits if a is None] == ['input 1']
    assert [a['name'] for _s, b, a in edits if b is None] == ['added']


@check
def a_split_part_is_known_unedited_without_reading_it_and_edited_when_a_cell_changes():
    import tempfile
    import openpyxl
    import split_edits as S
    folder = tempfile.mkdtemp()
    part = os.path.join(folder, 'p_part_1.xlsx')
    sheets = {'meta': pd.DataFrame([{'activityName': 'a', 'generalComment': 'text'}]),
              'exchanges': pd.DataFrame([{'activityName': 'a', 'name': 'urea', 'amount': 0.01}])}
    with pd.ExcelWriter(part, engine='openpyxl') as writer:      # as the split writer does
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
        from openpyxl.packaging.custom import StringProperty
        writer.book.custom_doc_props.append(StringProperty(*S.stamp_for(sheets)))
    assert S._content_of(part) == S._fingerprint(part), 'as written = as read back'
    S._stamp(part, S._content_of(part))
    assert S._stamp_of(part).count(';') == 1 and not S._edited(part)
    book = openpyxl.load_workbook(part)
    book.save(part)                                  # saved again, nothing changed
    assert not S._edited(part)
    book = openpyxl.load_workbook(part)
    book['meta'].cell(2, 2).value = 'edited'
    book.save(part)
    assert S._edited(part)


@check
def a_split_excel_with_unsaved_changes_stops_the_recheck():
    import tempfile
    import split_edits as S
    root = tempfile.mkdtemp()
    part = os.path.join(root, 'part_1.xlsx')
    pd.DataFrame([{'name': 'x'}]).to_excel(part, index=False)
    saved_dir, saved_parts = os.environ.get('APPDATA'), S._parts
    os.environ['APPDATA'] = root
    S._parts = lambda project: [part]
    try:
        assert S.unsaved_in_excel('p') == []
        excel = os.path.join(root, 'Microsoft', 'Excel', 'part_1312831781979098421')
        os.makedirs(excel)
        older = os.path.join(excel, 'part_1((Unsaved-1)).xlsb')
        open(older, 'w').close()
        os.utime(older, (os.path.getmtime(part) - 60,) * 2)       # saved since: fine
        assert S.unsaved_in_excel('p') == []
        os.utime(older, (os.path.getmtime(part) + 60,) * 2)       # newer than the part
        assert len(S.unsaved_in_excel('p')) == 1
        os.remove(older)
        newer = os.path.join(excel, 'part_10((Unsaved-1)).xlsb')  # another part's
        open(newer, 'w').close()
        os.utime(newer, (os.path.getmtime(part) + 60,) * 2)
        assert S.unsaved_in_excel('p') == []
        os.remove(newer)
        # A name with spaces: Excel keeps its copy under the name URL-encoded.
        spaced = os.path.join(root, 'grass, AR - part 1.xlsx')
        os.rename(part, spaced)
        S._parts = lambda project: [spaced]
        encoded = os.path.join(excel, 'grass,%20AR%20-%20part%201((Unsaved-2)).xlsb')
        open(encoded, 'w').close()
        os.utime(encoded, (os.path.getmtime(spaced) + 60,) * 2)
        assert len(S.unsaved_in_excel('p')) == 1
        os.remove(encoded)
        open(os.path.join(root, '~$grass, AR - part 1.xlsx'), 'w').close()    # open in Excel
        assert any('open in Excel' in p for p in S.unsaved_in_excel('p'))
    finally:
        S._parts = saved_parts
        if saved_dir is None:
            os.environ.pop('APPDATA')
        else:
            os.environ['APPDATA'] = saved_dir


@check
def the_message_to_the_provider_says_what_was_done_and_what_is_needed():
    import provider_message as P

    def action(kind, datasets, column, found='', expected='', note=''):
        finding = M.Finding('x.xlsx', datasets[0], column, found, expected, kind, False,
                            'BLOCKING', note, '', 'p')
        return {'issue': kind, 'severity': 'Critical', 'datasets': datasets, 'finding': finding}

    actions = [
        action('includedActivitiesStart opening not standard', ['A', 'B'], 'includedActivitiesStart'),
        action('includedActivitiesStart opening not standard', ['C'], 'includedActivitiesStart'),
        action('price missing', ['C'], 'exchange:fescue grazing'),
        action('nomenclature', ['A'], 'activityName'),                      # internal
        action('something new', ['B'], 'exchange:urea', note='Urea is odd. More text.'),
    ]
    history = pd.DataFrame([
        {'dataset': 'a.xlsx', 'field': 'exchange:hay', 'issue': 'price missing',
         'after': "1 exchange row(s) renamed to '0.63'"},                   # misread answer
        {'dataset': 'a.xlsx', 'field': 'split Excel', 'issue': 'edited in the split Excel',
         'after': '[exchanges] added: alfalfa grazing [ReferenceProduct]: 1.0 kg; '
                  '[properties] added: alfalfa grazing [ReferenceProduct], property'},
        {'dataset': 'a.xlsx', 'field': 'properties', 'issue': 'Master Data properties applied',
         'after': '9 propert(ies)'},
    ])
    products = {'a.xlsx': {'alfalfa grazing': {**{p: '1' for p in P.MANDATORY},
                                               'price': '0.13 EUR2005'}}}
    text = '\n'.join(P.lines('grass, AR', actions, history,
                             {'a.xlsx': 'A', 'b.xlsx': 'B', 'c.xlsx': 'C'}, products))
    assert text.count('Included activities start') == 1 and '(all three datasets)' in text, text
    assert '"fescue grazing" price (C)' in text
    assert 'cannot be checked' not in text and 'nomenclature' not in text
    assert '"urea" (B): urea is odd.' in text
    assert "'0.63'" not in text and '"0.63"' not in text
    assert 'The product is now named "alfalfa grazing".' in text
    assert '"alfalfa grazing" now has its full set of properties and a price of 0.13 EUR2005.' in text
    assert 'aligned with the ecoinvent Master Data' in text
    done = P.lines('p', [], pd.DataFrame(columns=history.columns), {'a.xlsx': 'A'}, {})
    assert any('Nothing further is needed' in line for line in done)


@check
def each_open_point_says_in_plain_words_what_was_found_and_what_is_needed():
    import provider_message as P

    def action(kind, datasets, column, found='', expected='', note=''):
        finding = M.Finding('x.xlsx', datasets[0], column, found, expected, kind, False,
                            'BLOCKING', note, '', 'p')
        return {'issue': kind, 'severity': 'High', 'datasets': datasets, 'finding': finding}

    names = ['soybean production, conventional, rainfed', 'soybean production, organic, rainfed']
    formula = ('"{}" is used in the mathematicalRelation of "soybean seed, for sowing" but is no '
               'variableName or parameter of this dataset, so the formula cannot be evaluated (a '
               'shifted cell often lands text here).')
    actions = [
        action(IO.KIND_FOSSIL_CO2, names[:1], 'exchange:diesel, low-sulfur',
               'Carbon dioxide, fossil 0.0444 kg',
               'Carbon dioxide, fossil (air / non-urban air or from high stacks) = 0.0528717 kg',
               'The carbon these inputs carry leaves as CO2 once they are applied or burned: diesel, '
               'low-sulfur 0.01667 kg x 0.865 C (Master Data carbon content) x 44/12 = 0.0528717 kg. '),
        action(IO.KIND_OCCUPATION, names, 'exchange:Occupation, permanent crop', 'no land transformation',
               note=f'The activity occupies land. Not computed: {IO.LAND_NO_YEARS}.'),
        *[action('formula uses an undefined variable', names[:1], f'formula variable:{v}', v,
                 note=formula.format(v)) for v in ('DM', 'WM')],
        action('Short-form citations found - verify full references are documented', names[:1],
               '(metadata, various fields)', "1 short-form citation(s): ['ATA, 2022)']"),
        action('Short-form citations found - verify full references are documented', names[1:],
               '(metadata, various fields)', "1 short-form citation(s): ['Calc2022']"),
    ]
    text = '\n'.join(P.lines('Congo', actions, pd.DataFrame(columns=['dataset', 'field', 'issue', 'after']),
                             {'a.xlsx': names[0], 'b.xlsx': names[1]}, {}))
    assert ('Diesel and its CO2 emission (soybean production, conventional, rainfed): the dataset '
            'uses 0.0167 kg of diesel, low-sulfur. When it is burned, its carbon is released as fossil '
            'CO2: 0.0167 kg × 0.865 kg carbon per kg × 44/12 (carbon to CO2) = 0.0529 kg CO2. The '
            'dataset reports 0.0444 kg of fossil CO2.') in text, text
    assert 'set "Carbon dioxide, fossil" (to air) to 0.0529 kg' in text
    assert '"diesel, burned in agricultural machinery"' in text
    assert 'Land transformation (both datasets):' in text and 'how many years the plantation' in text
    assert ('the formula of "soybean seed, for sowing" uses "DM" and "WM", which are not defined'
            in text), text
    assert 'Sources (both datasets): some sources are cited only in short form ("ATA, 2022" and "Calc2022")' in text
    for internal in ('checklist', '..', 'formula variable', 'shifted cell', 'in this pass', 'all two'):
        assert internal not in text, internal
    # Many datasets are counted by crop.
    many = [f'grape production, v{i}' for i in range(12)] + [f'lemon production, v{i}' for i in range(5)]
    assert P._which(many[:5] + many[12:], many) == '10 datasets: 5 of the 12 grape datasets; all 5 lemon datasets'


@check
def the_name_follows_the_inventory_and_the_text():
    import meta_spec as spec

    def name_of(name, comment, irrigation, farmed=True):
        row = pd.Series({'activityName': name, 'geography': 'IT', 'generalComment': comment})
        rows = [exchange('ReferenceProduct', name.split(',')[0].replace(' production', ''),
                         'kg', 1.0)]
        if farmed:
            rows.append(exchange('FromEnvironment', 'Occupation, annual crop', 'm2*year', 1.5,
                                 'natural resource', 'land'))
        if irrigation:
            rows.append(exchange('FromTechnosphere', 'irrigation', 'm3', 0.1))
        return M.evidence_name(row, pd.DataFrame(rows))

    # Not a cultivation (no land farmed): no "production", no water regime.
    name, _, _ = name_of('wheat grain processing, dry milling', 'Organic wheat.', False,
                         farmed=False)
    assert name == 'wheat grain processing, dry milling', name

    # Missing axes: water regime from the inventory, system from the text.
    name, reasons, _ = name_of('wheat grain production', 'Organic farms, organic methods.', False)
    assert name == 'wheat grain production, organic, rainfed', name
    # The name says irrigated, the inventory buys no irrigation: it follows the inventory,
    # keeping the dry wording it would use; the text saying otherwise is noted.
    name, _, notes = name_of('olive production, integrated, irrigated', 'Irrigated orchards.', False)
    assert name == 'olive production, integrated, rainfed' and notes, (name, notes)
    name, _, _ = name_of('olive production, integrated, non irrigated', '', True)
    assert name == 'olive production, integrated, irrigated'
    # One passing mention does not outvote the text: organic stays organic.
    text = 'Organic soybean on organic farms; compared with conventional standards. Organic seed.'
    name, _, _ = name_of('soybean production, organic, rainfed', text, False)
    assert name == 'soybean production, organic, rainfed'
    # "non‑irrigated" with a non-breaking hyphen is not read as "irrigated".
    assert spec.axis_value_in_text('cultivated in non‑irrigated orchards', 'water_regime') \
        == 'non-irrigated'
    # Nothing to change: the same name, no reasons.
    name, reasons, _ = name_of('olive production, integrated, non irrigated', 'Integrated.', False)
    assert name == 'olive production, integrated, non irrigated' and not reasons


@check
def another_crops_name_copied_from_a_sibling_is_replaced_by_the_own_crop():
    import meta_spec as spec
    row = pd.Series({
        'activityName': 'lemon production, integrated, irrigated, fresh grade', 'geography': 'IT',
        'technologyComment': 'Followed by full production clementine grove management.',
        'modellingAndValidation_extrapolations': 'Soils and the cultivation of durum wheat.',
        'timePeriodComment': 'Lemon is planted after the previous crop of wheat, in rotation.'})
    new_row, findings, _renamed = M.process_meta_row(row.copy(), 'd.xlsx', True, project='tests')
    assert new_row['technologyComment'] == 'Followed by full production lemon grove management.'
    # "durum wheat" and "wheat" together, longest first: no "durum lemon" left behind
    assert new_row['modellingAndValidation_extrapolations'] == 'Soils and the cultivation of lemon.'
    # a previous crop in a rotation may be meant: proposed, not replaced
    assert 'wheat' in new_row['timePeriodComment']
    assert any(f.kind.startswith('Cross-contamination') and not f.fixed
               and f.column == 'timePeriodComment' for f in findings), findings
    assert spec.crop_mention_is_legitimate('Agricultural lime application of 2 t/ha.', 'lime')
    assert not spec.crop_mention_is_legitimate('the yearly fluctuations of oranges production', 'orange')


@check
def a_nonstandard_included_start_gets_the_standard_opening():
    import meta_spec as spec
    said = ('This activity assumes the production of alfalfa for five years. It begins with '
            'soil cultivation and sowing after harvesting the previous crop. Seeds are included.')
    assert spec.standard_included_start(said, 'This activity starts with X.') == (
        'This activity starts with soil cultivation and sowing after harvesting the previous '
        'crop. This activity assumes the production of alfalfa for five years. Seeds are included.')
    # No sentence says where it starts: the opening built from the exchanges goes first.
    plain = 'This activity represents a pasture. Seeds are included.'
    built = 'This activity starts with the first field operation for the grass.'
    fixed = spec.standard_included_start(plain, built)
    assert fixed == f'{built} {plain}' and spec.included_start_status(fixed)[0] == 'ok'


def with_comments(*rows, yield_kg_ha=10000.0):
    """clean() plus exchanges carrying comments; run at the given yield."""
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame(list(rows))], ignore_index=True)
    applied = {}
    findings = K.run(s, 'test.xlsx', ACT, 'tests', applied, M.Finding, M.EXCHANGE_PREFIX,
                     M.placement_column, yield_of=lambda activity: yield_kg_ha)
    return [f for f in findings if f.checklist_row == K.ROW_COMMENT_AMOUNTS]


@check
def passes_stated_in_the_comment():
    # 2.5 passes at 10 t/ha are 0.00025 ha per kg.
    said = 'Data based on Ribaudo (2017). The quantity corresponds to 2.5 applications.'
    assert not with_comments(exchange('FromTechnosphere', 'mulching', 'ha', 0.00025, comment=said))
    hits = with_comments(exchange('FromTechnosphere', 'mulching', 'ha', 0.0003, comment=said))
    assert [f.kind for f in hits] == ['amount contradicts its comment'], hits


@check
def trees_stated_in_the_comment():
    said = ('Data collected on field refers on  400 of trees per ha divided by the lifetime '
            'years of the orchard (25 years).')
    seedling = 'fruit tree seedling, for planting'
    assert not with_comments(exchange('FromTechnosphere', seedling, 'unit', 0.0016, comment=said))
    assert with_comments(exchange('FromTechnosphere', seedling, 'unit', 0.002, comment=said))


@check
def planting_over_the_lifespan_or_its_productive_years():
    said = ('Data based on Ribaudo (2017). The quantity refers to the planting of 370 trees per '
            'hectare (planting grid 6 x 4.5 m) and a lifespan of 50 years, with the first '
            'three years unproductive. ')
    seedling = 'fruit tree seedling, for planting'
    for per_ha in (370 / 50, 370 / 47):                     # either reading is consistent
        assert not with_comments(exchange('FromTechnosphere', seedling, 'unit',
                                          per_ha / 10000, comment=said))
    assert with_comments(exchange('FromTechnosphere', seedling, 'unit', 370 / 40 / 10000,
                                  comment=said))


@check
def diesel_per_pass_against_its_field_operation():
    said = ('This flow represents the amount of kg of diesel consumed by the specific field '
            'operation. The diesel consumption of this field operation is 3 kg per hectare.')
    operation = exchange('FromTechnosphere', 'fertilising, by broadcaster', 'ha', 0.0002)
    right = exchange('FromTechnosphere', 'diesel used in fertilising, by broadcaster', 'kg',
                     0.0006, comment=said)
    wrong = dict(right, amount=0.0003)
    assert not with_comments(operation, right, yield_kg_ha=None)   # no yield needed
    assert with_comments(operation, wrong, yield_kg_ha=None)


@check
def irrigation_total_that_is_per_intervention():
    said = ('Irrigation process. The quantity refers to water and energy consumption per 55 '
            'micro-irrigation interventions, with a total use of approximately 30 m³ of water '
            'and 15.9 kWh of electricity.')
    assert not with_comments(exchange('FromTechnosphere', 'irrigation', 'm3', 0.003, comment=said))
    hits = with_comments(exchange('FromTechnosphere', 'irrigation', 'm3', 0.165, comment=said))
    assert hits and '55 is another number in the comment' in hits[0].note, hits


@check
def parts_listed_in_the_comment_sum_to_the_amount():
    said = 'Data collected on field – Abamectine (1,5E-07); Mineral Oil (8,92E-04);'
    pesticide = 'pesticide, unspecified'
    assert not with_comments(exchange('FromTechnosphere', pesticide, 'kg', 0.00089215,
                                      comment=said))
    assert with_comments(exchange('FromTechnosphere', pesticide, 'kg', 0.00096, comment=said))
    # A source year in brackets is no part.
    assert not with_comments(exchange('FromTechnosphere', 'sulfur', 'kg', 0.0035,
                                      comment='Data based on Ribaudo (2017), wettable'))


@check
def compartment_shares_stated_in_the_comment():
    said = ('Data based on Zampori and Pant (2019) - emissions of active ingredient (a.i.) in '
            'air (9%), water (1%) and soil (90%)')

    def split(air, water, soil):
        return [exchange('ToEnvironment', 'Pyriproxifen', 'kg', a, c, None, comment=said)
                for a, c in ((air, 'air'), (water, 'water'), (soil, 'soil'))]

    assert not with_comments(*split(0.09, 0.01, 0.9))
    assert with_comments(*split(0.2, 0.01, 0.79))


@check
def one_factor_across_an_activity_points_at_the_yield():
    said = 'The quantity corresponds to {} applications.'
    hits = with_comments(
        exchange('FromTechnosphere', 'mulching', 'ha', 0.000225, comment=said.format(2)),
        exchange('FromTechnosphere', 'hoeing', 'ha', 0.0004500, comment=said.format(4)))
    assert len(hits) == 2 and all('same factor' in f.note for f in hits), hits


@check
def per_hectare_figures_without_a_yield_are_reported_unchecked():
    said = 'The quantity corresponds to 2 applications.'
    hits = with_comments(exchange('FromTechnosphere', 'mulching', 'ha', 0.0002, comment=said),
                         yield_kg_ha=None)
    assert [(f.kind, f.severity) for f in hits] == [('comment figures not checked', 'INFO')]


# ── Every input with the outputs it implies (input_outputs.py) ──────────────

import input_outputs as IO          # noqa: E402


def with_rows(*rows, drop=()):
    """clean() with exchanges added, and rows named in `drop` taken out."""
    s = clean()
    frame = s['exchanges']
    frame = frame[~frame['name'].isin(drop)]
    s['exchanges'] = pd.concat([frame, pd.DataFrame(list(rows))], ignore_index=True)
    return s


def of_kind(sheets, kind):
    return [f for f in run(sheets)[0] if f.kind == kind]


def answered(sheets, finding, value=None):
    """`yes` to a finding: its proposal applied as the review applies it."""
    ok, description = M.apply_fix(sheets, finding.column, finding.kind,
                                  finding.proposal if value is None else value, finding.activity)
    assert ok, description
    return sheets


@check
def irrigation_needs_its_water_outputs_adding_up_to_it():
    irrigation = exchange('FromTechnosphere', 'irrigation', 'm3', 0.1,
                          comment='Drip irrigation, from the farm survey.')
    hits = of_kind(with_rows(irrigation), IO.KIND_IRRIGATION)
    assert len(hits) == 1 and hits[0].severity == 'BLOCKING', hits
    # The correct values: 0.9 consumed (drip) to air, the rest 80/20 to
    # surface and ground water -- together the 0.1 m3 of irrigation.
    proposal = hits[0].proposal
    for place, amount in (('air / non-urban air or from high stacks', '0.09 m3'),
                          ('water / surface water', '0.008 m3'), ('water / ground-', '0.002 m3')):
        assert f'Water ({place}) = {amount}' in proposal, proposal
    s = answered(with_rows(irrigation), hits[0])
    assert not of_kind(s, IO.KIND_IRRIGATION) and not of_kind(s, IO.KIND_IRRIGATION_BALANCE)
    water = s['exchanges'][s['exchanges']['name'] == 'Water']
    assert abs(water['amount'].sum() - 0.1) < 1e-12 and set(water['group']) == {'ToEnvironment'}


@check
def irrigation_technique_unknown_is_a_choice():
    # A crop with no technique of its own (an olive grove would be drip).
    def maize():
        s = with_rows(exchange('FromTechnosphere', 'irrigation', 'm3', 0.1))
        for sheet in ('meta', 'exchanges', 'properties'):
            s[sheet]['activityName'] = 'maize grain production, irrigated'
        return s
    hits = of_kind(maize(), IO.KIND_IRRIGATION)
    assert [label.split()[0] for label, _ in hits[0].options] == ['drip', 'sprinkler', 'surface']
    # Each option is one line of the choices cell, and is applied as it stands.
    assert all('\n' not in value for _, value in hits[0].options)
    s = answered(maize(), hits[0], hits[0].options[2][1])
    water = s['exchanges'][s['exchanges']['name'] == 'Water'].set_index('compartment')
    assert abs(water.loc['air', 'amount'] - 0.045) < 1e-12        # surface: 45 % consumed


@check
def one_missing_water_output_is_what_the_balance_leaves():
    rows = (exchange('FromTechnosphere', 'irrigation', 'm3', 0.1),
            exchange('ToEnvironment', 'Water', 'm3', 0.07, 'air', K.AIR_AGRI_SUB),
            exchange('ToEnvironment', 'Water', 'm3', 0.024, 'water', 'surface water'))
    hits = of_kind(with_rows(*rows), IO.KIND_IRRIGATION_BALANCE)
    assert hits and hits[0].proposal.startswith('Water (water / ground-) = 0.006 m3'), hits
    complete = rows + (exchange('ToEnvironment', 'Water', 'm3', 0.006, 'water', 'ground-'),)
    assert not of_kind(with_rows(*complete), IO.KIND_IRRIGATION_BALANCE)


@check
def water_taken_in_needs_a_water_output_unless_the_product_takes_it_up():
    well = exchange('FromEnvironment', 'Water, well, in ground', 'm3', 0.001,
                    'natural resource', 'in water')
    hits = of_kind(with_rows(well), IO.KIND_WATER)
    assert hits and hits[0].severity == 'WARNING' and '0.001 m3' in hits[0].expected
    taken_up = dict(well, comment='Absorbed by the grain while conditioning.')
    assert not of_kind(with_rows(taken_up), IO.KIND_WATER)
    # Beside an irrigation the well water is counted on its own, not with it.
    irrigation = exchange('FromTechnosphere', 'irrigation', 'm3', 0.1)
    hits = of_kind(with_rows(well, irrigation), IO.KIND_WATER)
    assert hits and hits[0].expected.startswith('Water outputs of 0.001 m3 more'), hits
    # The animals of a livestock dataset drink it: consumed, no Water output.
    # Its cleaning water leaves again -- all of it, or the cleaning share of
    # drinking and cleaning water together, which only the data give.
    def herd(*rows):
        s = with_rows(*rows)
        s['meta'].loc[0, 'ISIC'] = '0144:Raising of sheep and goats'
        return s
    assert not of_kind(herd(well), IO.KIND_WATER)
    assert not of_kind(herd(dict(well, comment='Drinking water of the herd.')), IO.KIND_WATER)
    import provider_message as P
    hits = of_kind(herd(dict(well, comment='Water for cleaning the milking parlour.')), IO.KIND_WATER)
    assert hits and '0.001 m3' in hits[0].expected, hits
    assert 'leaving the farm' in P._water(IO.KIND_WATER, hits[0])
    both = dict(well, comment='Drinking and cleaning water.')
    hits = of_kind(herd(both), IO.KIND_WATER)
    assert hits and 'cleaning share' in hits[0].found and not hits[0].proposal, hits
    assert 'How much of it is cleaning water' in P._water(IO.KIND_WATER, hits[0])
    out =exchange('ToEnvironment', 'Water', 'm3', 0.0002, 'water', 'surface water')
    assert not of_kind(herd(both, out), IO.KIND_WATER)


@check
def olcapest_reads_simapro_names_and_matches_crops_by_whole_words():
    sys.path.insert(0, os.path.join(HERE, '..', 'calculators', 'olcapest'))
    import read_pesticide_data_new as O
    # A pesticide bought under its SimaPro name is the tool's substance.
    assert O.substance_name('Atrazine {RoW}| atrazine production | Cut-off, S') == 'Atrazine'
    assert O.substance_name('copper oxide') == 'copper oxide'
    crops = {'Oat': 'Pooideae', 'Sugar beet': 'Roots and tubers', 'Grape': 'Grapes/ Vines'}
    assert O.crop_class('cashmere goat production, farmed', crops) is None     # not an oat
    assert O.crop_class('oat grain production, rainfed', crops) == 'Pooideae'
    assert O.crop_class('sugarbeet production', crops) == 'Roots and tubers'
    assert O.crop_class('wheatgrass production, cattle grazing', crops) == 'Pooideae'   # override


@check
def nitrogen_emissions_follow_the_nitrogen_applied():
    hits = of_kind(with_rows(drop=('Dinitrogen monoxide', 'Nitrogen oxides', 'Nitrate')),
                   IO.KIND_NITROGEN)
    assert hits and hits[0].found == 'missing: Dinitrogen monoxide, Nitrogen oxides, Nitrate'
    assert '«amount»' in hits[0].proposal and M.how_to_fix(hits[0]).startswith('Copy proposed_fix')
    # Nitrogen oxides beside a Dinitrogen monoxide: 0.21 x it.
    hits = of_kind(with_rows(drop=('Nitrogen oxides',)), IO.KIND_NITROGEN)
    assert hits[0].proposal.startswith(
        'Nitrogen oxides (air / non-urban air or from high stacks) = 2.1e-05 kg'), hits[0].proposal
    s = answered(with_rows(drop=('Nitrogen oxides',)), hits[0])
    assert not of_kind(s, IO.KIND_NITROGEN)


def _fertilised(n, p2o5, nh3=None, n2o=None, emitted=True, carrier='inorganic nitrogen fertiliser, as N'):
    """Rows of a crop fertilised as the datasets of one project are modelled:
    0.1 kg NH3-N per kg N, 0.022 kg N2O and 1.33 kg NO3 per kg N, 0.21 x the
    N2O as NOx, 0.0218 kg P per kg P2O5."""
    rows = [exchange('ReferenceProduct', 'olive', 'kg', 1.0),
            exchange('FromTechnosphere', carrier, 'kg', n),
            exchange('FromTechnosphere', 'inorganic phosphorus fertiliser, as P2O5', 'kg', p2o5)]
    if emitted:
        rows += [exchange('ToEnvironment', 'Ammonia', 'kg', nh3 or 0.1 * n * 17 / 14, 'air',
                          K.AIR_AGRI_SUB, comment='NH3 emissions due to application of synthetic '
                                                  'fertiliser: Model used: NH3 - IPCC 2006, tier 1'),
                 exchange('ToEnvironment', 'Dinitrogen monoxide', 'kg', n2o or 0.022 * n, 'air',
                          K.AIR_AGRI_SUB),
                 exchange('ToEnvironment', 'Nitrogen oxides', 'kg', 0.21 * 0.022 * n, 'air', K.AIR_AGRI_SUB),
                 exchange('ToEnvironment', 'Nitrate', 'kg', 1.33 * n, 'water', 'ground-'),
                 exchange('ToEnvironment', 'Phosphorus', 'kg', 0.0218 * p2o5, 'water', 'ground-')]
    return rows


def _model_findings(sheets, model, kind):
    found = K.run(sheets, 'test.xlsx', ACT, 'tests', {}, M.Finding, M.EXCHANGE_PREFIX,
                  M.placement_column, None, None, model)
    return [f for f in found if f.kind == kind]


@check
def missing_nutrient_emissions_are_computed_as_the_projects_other_datasets_compute_theirs():
    model = IO.nutrient_model([IO._Activity(f'olive production, {n}', pd.DataFrame(_fertilised(n, n)),
                                            None, {}) for n in (0.003, 0.004, 0.006)], {})
    assert abs(model['olive']['Dinitrogen monoxide']['value'] - 0.022) < 1e-12
    sheets = clean()
    sheets['exchanges'] = pd.DataFrame(_fertilised(0.005, 0.004, emitted=False))
    hits = _model_findings(sheets, model, IO.KIND_NITROGEN)
    assert hits and hits[0].proposal.splitlines() == [
        'Ammonia (air / non-urban air or from high stacks) = 0.000607143 kg -- NH3 emissions due to '
        'application of synthetic fertiliser: Model used: NH3 - IPCC 2006, tier 1. Calculated as '
        '(0.1 x 0.005 kg mineral N) x 17/14, the factor of 3 other olive datasets of the project.',
        'Dinitrogen monoxide (air / non-urban air or from high stacks) = 0.00011 kg -- Calculated as '
        '0.022 kg per kg N x 0.005 kg N, the factor of 3 other olive datasets of the project.',
        'Nitrogen oxides (air / non-urban air or from high stacks) = 2.31e-05 kg -- Calculated as 0.21 '
        'x the 0.00011 kg Dinitrogen monoxide, the factor of 3 other olive datasets of the project.',
        'Nitrate (water / ground-) = 0.00665 kg -- Calculated as 1.33 kg per kg N x 0.005 kg N, the '
        'factor of 3 other olive datasets of the project.'], hits[0].proposal
    phosphorus = _model_findings(sheets, model, IO.KIND_PHOSPHORUS)
    assert phosphorus[0].proposal.startswith('Phosphorus (water / ground-) = 8.72e-05 kg'), phosphorus
    answered(answered(sheets, hits[0]), phosphorus[0])
    assert not _model_findings(sheets, model, IO.KIND_NITROGEN)
    assert not _model_findings(sheets, model, IO.KIND_PHOSPHORUS)
    assert not _model_findings(sheets, model, IO.KIND_NUTRIENT_MODEL)
    # Ammonia and nitrous oxide swapped: off the model, each by its own factor.
    sheets['exchanges'] = pd.DataFrame(_fertilised(0.005, 0.004, nh3=0.022 * 0.005,
                                                   n2o=0.1 * 0.005 * 17 / 14))
    off = _model_findings(sheets, model, IO.KIND_NUTRIENT_MODEL)
    assert off and off[0].proposal.splitlines()[0].startswith(
        'Ammonia (air / non-urban air or from high stacks) = 0.000607143 kg'), off
    assert 'Nitrogen oxides' not in off[0].proposal           # follows the N2O the model gives
    answered(sheets, off[0])
    assert not _model_findings(sheets, model, IO.KIND_NUTRIENT_MODEL)
    # A manure Master Data gives no nitrogen content: the one ecoinvent's crops
    # give it, x its dry mass (0.03681 x 0.075), at IPCC's 0.2 for organic N.
    sheets['exchanges'] = pd.DataFrame(_fertilised(0.5, 0.004, emitted=False,
                                                   carrier='manure, liquid, cattle'))
    hits = _model_findings(sheets, model, IO.KIND_NITROGEN)
    n = 0.5 * 0.03681 * 0.075
    assert '«amount»' not in hits[0].proposal and '0.00276075 kg N per kg' in hits[0].note, hits[0].note
    n2o = model['olive']['Dinitrogen monoxide']['value'] * n
    assert (f'Dinitrogen monoxide (air / non-urban air or from high stacks) = {n2o:.6g} kg'
            in hits[0].proposal), hits[0].proposal
    assert f'(0.2 x {n:.6g} kg organic N) x 17/14' in hits[0].proposal
    assert 'synthetic' not in hits[0].proposal                # a manure is no synthetic fertiliser
    # Its phosphorus, the WFLDB guidelines': 1.5 kg P2O5 per m3, a m3 as 1 t.
    phosphorus = _model_findings(sheets, model, IO.KIND_PHOSPHORUS)
    p2o5 = 0.5 * 0.0015 + 0.004
    assert '0.0015 kg P2O5 per kg' in phosphorus[0].note, phosphorus[0].note
    assert phosphorus[0].proposal.startswith(
        f'Phosphorus (water / ground-) = {model["olive"]["Phosphorus|water|ground-"]["value"] * p2o5:.6g} kg')
    # One whose content nothing gives: the formula, to complete.
    sheets['exchanges'] = pd.DataFrame(_fertilised(0.5, 0.004, emitted=False,
                                                   carrier='manure, liquid, goat'))
    hits = _model_findings(sheets, model, IO.KIND_NITROGEN)
    assert '«amount»' in hits[0].proposal and 'nitrogen content of manure, liquid, goat' in hits[0].note
    assert 'Calculated as 0.022 kg per kg N applied' in hits[0].proposal


@check
def a_crop_is_computed_with_its_own_factors_alone():
    olives = [IO._Activity(f'olive production, {n}', pd.DataFrame(_fertilised(n, n)), None, {})
              for n in (0.003, 0.004, 0.006)]
    oranges = [IO._Activity(f'orange production, {n}', pd.DataFrame(_fertilised(
        n, n, nh3=0.15 * n * 17 / 14, carrier='organic nitrogen fertiliser, as N')), None, {})
        for n in (0.003, 0.004, 0.006)]
    model = IO.nutrient_model(olives + oranges, {})
    assert abs(model['']['Ammonia|organic']['value'] - 0.15) < 1e-12
    assert 'Ammonia|organic' not in IO.model_for(model, ACT)        # the olives have none
    sheets = clean()
    sheets['exchanges'] = pd.DataFrame(_fertilised(0.005, 0.004, emitted=False,
                                                   carrier='organic nitrogen fertiliser, as N'))
    hits = _model_findings(sheets, model, IO.KIND_NITROGEN)
    assert '(0.2 x 0.005 kg organic N) x 17/14' in hits[0].proposal, hits[0].proposal  # not 0.15
    assert 'other olive datasets' in hits[0].proposal and 'organic N: IPCC 2006 tier 1' in hits[0].proposal
    # Manure emissions a dataset computed from its own content are not judged
    # on the content ecoinvent's crops give the manure.
    sheets['exchanges'] = pd.DataFrame(_fertilised(0.5, 0.004, carrier='manure, liquid, cattle'))
    assert not _model_findings(sheets, model, IO.KIND_NUTRIENT_MODEL)
    assert not _model_findings(sheets, model, IO.KIND_NITROGEN)
    # Two organic olive groves at the oranges' factor, too few for one of their
    # own: they show it, so the olives take it.
    organic = [IO._Activity(f'olive production, organic {n}', pd.DataFrame(_fertilised(
        n, n, nh3=0.15 * n * 17 / 14, carrier='organic nitrogen fertiliser, as N')), None, {})
        for n in (0.003, 0.004)]
    model = IO.nutrient_model(olives + oranges + organic, {})
    assert 'Ammonia|organic' not in model['olive']
    assert abs(IO.model_for(model, ACT)['Ammonia|organic']['value'] - 0.15) < 1e-12


@check
def nutrient_emissions_are_applied_as_the_project_computes_them():
    model = IO.nutrient_model([IO._Activity(f'olive production, {n}', pd.DataFrame(_fertilised(n, n)),
                                            None, {}) for n in (0.003, 0.004, 0.006)], {})
    saved, M.project_nutrient_model = M.project_nutrient_model, lambda project: model
    M._REJECTED_FIXES = set()
    try:
        # Missing: added.
        sheets = clean()
        sheets['exchanges'] = pd.DataFrame(_fertilised(0.005, 0.004, emitted=False))
        applied = {}
        found = M.nutrient_emissions_from_model(sheets, 'd.xlsx', 'tests', applied)
        assert {f.kind for f in found} == {IO.KIND_NITROGEN, IO.KIND_PHOSPHORUS} and applied, found
        assert not _model_findings(sheets, model, IO.KIND_NITROGEN)
        assert not _model_findings(sheets, model, IO.KIND_PHOSPHORUS)
        # Swapped: set right.  So far off the input is in doubt: left to the review.
        sheets['exchanges'] = pd.DataFrame(_fertilised(0.005, 0.004, nh3=0.022 * 0.005,
                                                       n2o=0.1 * 0.005 * 17 / 14))
        assert M.nutrient_emissions_from_model(sheets, 'd.xlsx', 'tests', {})
        assert not _model_findings(sheets, model, IO.KIND_NUTRIENT_MODEL)
        sheets['exchanges'] = pd.DataFrame(_fertilised(0.005, 0.004, nh3=1e-7))
        assert not M.nutrient_emissions_from_model(sheets, 'd.xlsx', 'tests', {})
        assert _model_findings(sheets, model, IO.KIND_NUTRIENT_MODEL)
    finally:
        M.project_nutrient_model = saved
    # A comment's own '; ' is not a line of its own.
    sheets = clean()
    ok, said = M.answer_amounts(sheets, 'nitrogen inputs',
                                'Ammonia (air / non-urban air or from high stacks) = 0.002 kg -- as the '
                                'others; organic N at tier 1.\nNitrate (water / ground-) = 0.003 kg',
                                ACT, IO.KIND_NITROGEN)
    assert ok, said


@check
def master_data_masses_that_contradict_each_other_do_not_replace_the_products_own():
    M._REJECTED_FIXES = set()
    md = K.master_data().get('properties', {})
    assert not M._masses_consistent(md['mandarin, fresh grade'])     # 0.11 + 0.47026 != 1
    assert M._masses_consistent(md['orange, fresh grade'])
    mandarin = 'mandarin production, integrated, irrigated'
    own = {'wet mass': 1.0, 'dry mass': 0.112281, 'water in wet mass': 0.887719, 'water content': 7.90619}
    sheets = {'exchanges': pd.DataFrame([dict(exchange('ReferenceProduct', 'mandarin, fresh grade', 'kg', 1.0),
                                              activityName=mandarin)]),
              'properties': pd.DataFrame([dict(prop('mandarin, fresh grade', 'ReferenceProduct', k, v,
                                                    'dimensionless' if k == 'water content' else 'kg'),
                                               activityName=mandarin) for k, v in own.items()])}
    M.apply_master_data_properties(sheets, 'd.xlsx', mandarin, 'tests', {})
    after = dict(zip(sheets['properties']['propertyName'], sheets['properties']['amount']))
    assert all(abs(after[k] - v) < 1e-9 for k, v in own.items()), after


@check
def the_carbon_of_urea_and_lime_leaves_as_co2():
    hits = of_kind(with_rows(drop=('Carbon dioxide, fossil',)), IO.KIND_FOSSIL_CO2)
    assert hits and '= 0.00733333 kg' in hits[0].expected, hits    # 0.01 x 0.2 x 44/12
    s = answered(with_rows(drop=('Carbon dioxide, fossil',)), hits[0])
    assert not of_kind(s, IO.KIND_FOSSIL_CO2)
    lime = exchange('FromTechnosphere', 'limestone, milled, loose', 'kg', 0.1)
    hits = of_kind(with_rows(lime), IO.KIND_FOSSIL_CO2)
    assert hits and '= 0.0513333 kg' in hits[0].expected, hits     # + 0.1 x 0.12 x 44/12


@check
def a_pesticide_applied_is_emitted():
    glyphosate = exchange('FromTechnosphere', 'glyphosate', 'kg', 0.001)
    packed = exchange('FromTechnosphere', 'packaging, for pesticides', 'kg', 0.0001)
    hits = of_kind(with_rows(glyphosate, packed), IO.KIND_PESTICIDE)
    assert hits and hits[0].expected == 'Glyphosate (soil / agricultural) = 0.001 kg', hits
    emitted = exchange('ToEnvironment', 'Glyphosate', 'kg', 0.001, 'soil', 'agricultural')
    assert not of_kind(with_rows(glyphosate, packed, emitted), IO.KIND_PESTICIDE)
    # A product standing for the ingredient its comment names, emitted under it.
    proxy = exchange('FromTechnosphere', 'copper oxide', 'kg', 0.001, comment='Copper oxychloride')
    oxychloride = exchange('ToEnvironment', 'Copper oxychloride', 'kg', 0.001, 'soil', 'agricultural')
    assert not of_kind(with_rows(proxy, packed, oxychloride), IO.KIND_PESTICIDE)
    # Its comment names another ingredient, but the same mass is emitted under a
    # pesticide name: that is this application (OLCA-Pest's own rule), not a missing one.
    other = exchange('FromTechnosphere', 'copper oxide', 'kg', 0.000444, comment='Cupric hydroxide')
    as_mass = [exchange('ToEnvironment', 'Copper oxychloride', 'kg', a, c, sub) for a, c, sub in (
        (0.00004, 'air', 'non-urban air or from high stacks'), (0.000004, 'water', 'surface water'),
        (0.0004, 'soil', 'agricultural'))]
    assert not of_kind(with_rows(other, packed, *as_mass), IO.KIND_PESTICIDE)


@check
def a_field_operations_diesel_follows_its_amount():
    said = ('This flow represents the amount of kg of diesel consumed by the specific field '
            'operation. The diesel consumption of this field operation is 8.712 kg per hectare.')
    sheets = {'exchanges': pd.DataFrame([
        exchange('FromTechnosphere', 'tillage, currying, by weeder', 'ha', 0.000276964),
        exchange('FromTechnosphere', 'diesel used in tillage, currying, by weeder', 'kg',
                 0.002314620473, comment=said),
        exchange('FromTechnosphere', 'diesel used in sowing', 'kg', 0.001,
                 comment='Share of the total diesel the provider states.')])}   # case 2: left alone
    applied = {}
    found = M.sync_diesel(sheets, 'd.xlsx', 'tests', applied)
    e = sheets['exchanges']
    assert abs(e.loc[1, 'amount'] - 8.712 * 0.000276964) < 1e-12 and e.loc[2, 'amount'] == 0.001
    assert [f.kind for f in found] == [M.DIESEL_SYNC_KIND] and found[0].fixed and applied
    assert not M.sync_diesel(sheets, 'd.xlsx', 'tests', {}), 'in step: nothing more to do'


def _land(stated, occupation, transformation, comment='Data based on ISTAT.'):
    meta = pd.DataFrame([{'activityName': ACT, 'geography': 'IT',
                          'generalComment': f'Some text. Yield: [{stated:.2f}] kg/ha.'}])
    exchanges = pd.DataFrame([
        exchange('ReferenceProduct', 'olive', 'kg', 1.0),
        exchange('FromEnvironment', 'Occupation, permanent crop, irrigated', 'm2*year',
                 occupation, 'natural resource', 'land', comment=comment),
        exchange('FromEnvironment', 'Transformation, from permanent crop, irrigated', 'm2',
                 transformation, 'natural resource', 'land'),
        exchange('FromEnvironment', 'Transformation, to permanent crop, irrigated', 'm2',
                 transformation, 'natural resource', 'land')])
    return {'meta': meta, 'exchanges': exchanges}


@check
def the_land_occupation_is_set_from_the_stated_yield():
    M._REJECTED_FIXES = set()
    # Occupation and transformation (over 22 productive years) both from another yield.
    sheets = _land(5645.85, 10000 / 5415.86, 10000 / 5415.86 / 22)
    assert abs(M.activity_yield(sheets, ACT) - 5645.85) < 1e-6     # stated, not the land's
    applied = {}
    hits = M.occupation_from_yield(sheets, 'd.xlsx', 'tests', applied)
    e = sheets['exchanges']
    assert [f.kind for f in hits] == [M.OCCUPATION_KIND] and hits[0].fixed and applied, hits
    assert abs(e.loc[1, 'amount'] - 10000 / 5645.85) < 1e-9
    assert abs(e.loc[2, 'amount'] - 10000 / 5645.85 / 22) < 1e-9 and e.loc[2, 'amount'] == e.loc[3, 'amount']
    assert e.loc[1, 'comment'].startswith('Data based on ISTAT. Calculated as 10000 m2 x 1 year / 5645.85')
    assert not M.occupation_from_yield(sheets, 'd.xlsx', 'tests', {}), 'in step: nothing more to do'
    # A transformation already the stated yield's stays, however off the occupation was.
    sheets = _land(17222.70, 10000 / 17222.70 / 22, 10000 / 17222.70 / 22)
    M.occupation_from_yield(sheets, 'd.xlsx', 'tests', {})
    e = sheets['exchanges']
    assert abs(e.loc[1, 'amount'] - 10000 / 17222.70) < 1e-9
    assert abs(e.loc[2, 'amount'] - 10000 / 17222.70 / 22) < 1e-9
    # The figures of a comment that computes it are the new ones.
    said = 'Dividing 10,000 m2a/ha by the annual yield of 1,400.351401 kg olives/ha gives 7.141064731 m2a/kg.'
    sheets = _land(1500.00, 10000 / 1400.351401, 10000 / 1400.351401 / 80, said)
    M.occupation_from_yield(sheets, 'd.xlsx', 'tests', {})
    assert sheets['exchanges'].loc[1, 'comment'] == ('Dividing 10,000 m2a/ha by the annual yield of '
                                                    '1,500.000000 kg olives/ha gives 6.666666667 m2a/kg.')


def _occupied(use, general_comment, occupation=1.85185, comment=None):
    """One activity occupying land of `use`, with no land transformation."""
    meta = pd.DataFrame([{'activityName': ACT, 'geography': 'IT', 'generalComment': general_comment}])
    exchanges = pd.DataFrame([
        exchange('ReferenceProduct', 'olive', 'kg', 1.0),
        exchange('FromEnvironment', f'Occupation, {use}', 'm2*year', occupation,
                 'natural resource', 'land', comment=comment)])
    return {'meta': meta, 'exchanges': exchanges}


def _transformed(sheets):
    e = sheets['exchanges']
    return e[e['name'].astype(str).str.startswith('Transformation')]


@check
def an_occupation_gets_its_transformation_as_the_checklist_computes_it():
    M._REJECTED_FIXES = set()
    # An annual crop: 10000 m2 / the stated yield, from and to the land occupied.
    sheets = _occupied('annual crop, non-irrigated, intensive', 'Soybean. Yield: [1800.00] kg/ha.')
    applied = {}
    hits = M.transformation_from_yield(sheets, 'd.xlsx', 'tests', applied)
    rows = _transformed(sheets)
    assert [f.kind for f in hits] == [M.TRANSFORMATION_KIND] and hits[0].fixed and applied, hits
    assert list(rows['name']) == ['Transformation, from annual crop, non-irrigated, intensive',
                                  'Transformation, to annual crop, non-irrigated, intensive'], rows
    assert all(abs(a - 10000 / 1800) < 1e-6 for a in rows['amount']) and set(rows['unitName']) == {'m2'}
    assert set(rows['group']) == {'FromEnvironment'} and set(rows['subcompartment']) == {'land'}
    assert rows['comment'].iloc[0].startswith(IO.ANNUAL_TRANSFORMATION + ': 10000 m2 / 1800.00 kg/ha')
    assert not M.transformation_from_yield(sheets, 'd.xlsx', 'tests', {}), 'in step: nothing more to do'
    # No yield line yet: the yield the occupation's comment computes it with.
    sheets = _occupied('annual crop', 'Soybean.', comment='(10000x0.333)/1800kg = 1.85185')
    M.transformation_from_yield(sheets, 'd.xlsx', 'tests', {})
    assert len(_transformed(sheets)) == 2 and abs(_transformed(sheets)['amount'].iloc[0] - 10000 / 1800) < 1e-6
    # A perennial crop: over the years of cultivation its texts state.
    sheets = _occupied('permanent crop, irrigated',
                       'An olive grove with a lifespan of 50 years. Yield: [1400.00] kg/ha.', 10000 / 1400)
    M.transformation_from_yield(sheets, 'd.xlsx', 'tests', {})
    assert all(abs(a - 10000 / (1400 * 50)) < 1e-9 for a in _transformed(sheets)['amount'])
    assert _transformed(sheets)['comment'].iloc[0].startswith(IO.PERENNIAL_TRANSFORMATION)
    # Not a machine's lifetime, and never guessed: the review asks for the years.
    sheets = _occupied('permanent crop, irrigated',
                       'The tractor has a lifetime of 12 years. Yield: [1400.00] kg/ha.', 10000 / 1400)
    assert not M.transformation_from_yield(sheets, 'd.xlsx', 'tests', {}) and _transformed(sheets).empty
    found = []

    def report(column, now, expected, kind, severity, note, row='', fixed=False, proposal='',
               options=(), activity=None):
        found.append((kind, note, proposal))
    for act in IO.activities(sheets):
        IO.land(act, report, 'exchange:', {})
    assert [k for k, _n, _p in found] == [IO.KIND_OCCUPATION], found
    assert IO.LAND_NO_YEARS in found[0][1] and not found[0][2], found


@check
def a_yield_line_read_out_of_a_four_month_occupation_is_put_back():
    M._REJECTED_FIXES = set()
    said = '(10000x0.333)/1800kg = 1.85185 : The soybean takes 4 months to grow'
    sheets = _land(5400.01, 1.85185, 0.0, said)
    applied = {}
    hits = M.occupation_from_yield(sheets, 'd.xlsx', 'tests', applied)
    assert [f.kind for f in hits] == [M.YIELD_FROM_OCCUPATION_COMMENT_KIND], hits
    assert M.stated_yield(sheets['meta'].iloc[0]) == 1800.0
    assert sheets['exchanges'].loc[1, 'amount'] == 1.85185            # four months of 1800 kg/ha
    assert M.occupation_comment_yield(said) == (1800.0, 4 / 12)
    # Without a yield line, the comment's yield is the line; the occupation's
    # amount alone is only proposed.
    row = sheets['meta'].iloc[0].copy()
    row['generalComment'] = 'Some text.'
    _row, found, _renamed = M.process_meta_row(row, 'd.xlsx', True, M.profile_for('tests'), 'tests',
                                               exchanges=sheets['exchanges'])
    added = [f for f in found if f.kind == 'yield line added']
    assert added and '1800.00' in added[0].proposal, [f.kind for f in found]
    sheets['exchanges'].loc[1, 'comment'] = 'Data based on ISTAT.'
    _row, found, _renamed = M.process_meta_row(row, 'd.xlsx', True, M.profile_for('tests'), 'tests',
                                               exchanges=sheets['exchanges'])
    missing = [f for f in found if f.kind == 'yield line missing']
    assert missing and not missing[0].fixed and missing[0].severity == 'BLOCKING', [f.kind for f in found]


@check
def fertiliser_and_pesticide_come_with_packaging():
    hits = of_kind(with_rows(drop=('packaging, for fertilisers',)), IO.KIND_PACKAGING)
    assert [f.column for f in hits] == ['exchange:packaging, for fertilisers'], hits
    assert IO.ROW_PACKAGING in R.MODEL_CHECKED_ROWS
    # The amount is the provider's: filled in, the line adds the bought input.
    s = answered(with_rows(drop=('packaging, for fertilisers',)), hits[0],
                 hits[0].proposal.replace('«amount»', '0.0002'))
    row = s['exchanges'][s['exchanges']['name'] == 'packaging, for fertilisers'].iloc[0]
    assert (row['group'], row['amount']) == ('FromTechnosphere', 0.0002)
    assert not of_kind(s, IO.KIND_PACKAGING)


@check
def a_typed_answer_to_an_input_never_renames_it():
    well = exchange('FromEnvironment', 'Water, well, in ground', 'm3', 0.001,
                    'natural resource', 'in water')
    s = with_rows(well)
    hit = of_kind(s, IO.KIND_WATER)[0]
    ok, _ = M.apply_fix(s, hit.column, hit.kind, 'added the water outputs', hit.activity)
    assert not ok and (s['exchanges']['name'] == 'Water, well, in ground').any()
    ok, _ = M.apply_fix(s, hit.column, hit.kind, '0.001', hit.activity)
    assert not ok                       # a bare number: which output?
    answered(s, hit, 'Water (air / non-urban air or from high stacks) = 0.001 m3')
    assert not of_kind(s, IO.KIND_WATER)


@check
def land_transformed_from_and_to_match():
    def land(to_amount):
        return (exchange('FromEnvironment', 'Occupation, permanent crop, irrigated, intensive',
                         'm2*year', 0.0264, 'natural resource', 'land'),
                exchange('FromEnvironment', 'Transformation, from permanent crop, irrigated, '
                         'intensive', 'm2', 0.0264, 'natural resource', 'land'),
                exchange('FromEnvironment', 'Transformation, to permanent crop, irrigated, '
                         'intensive', 'm2', to_amount, 'natural resource', 'land'))
    assert not of_kind(with_rows(*land(0.0264)), IO.KIND_LAND_BALANCE)
    hits = of_kind(with_rows(*land(0.58)), IO.KIND_LAND_BALANCE)
    # The from side equals the occupation: the to side is the one off.
    assert hits and hits[0].expected == ('Transformation, to permanent crop, irrigated, intensive '
                                         '(natural resource / land) = 0.0264 m2'), hits
    s = answered(with_rows(*land(0.58)), hits[0])
    assert not of_kind(s, IO.KIND_LAND_BALANCE)
    hits = of_kind(with_rows(*land(0.0264)[:2]), IO.KIND_LAND_PAIR)
    assert hits and '0.0264 m2' in hits[0].expected, hits


@check
def co2_uptake_is_the_carbon_of_the_products():
    # olive: 1 kg x dry mass 0.5 x carbon 0.45 x 44/12 = 0.825 kg CO2
    uptake = exchange('FromEnvironment', 'Carbon dioxide, in air', 'kg', 0.825,
                      'natural resource', 'in air')
    assert not of_kind(with_rows(uptake), IO.KIND_CO2_UPTAKE)
    hits = of_kind(with_rows(dict(uptake, amount=1.29)), IO.KIND_CO2_UPTAKE)
    assert hits and hits[0].expected == '0.825 kg', hits


@check
def livestock_emits_methane_ammonia_and_nitrous_oxide():
    s = with_rows(exchange('FromTechnosphere', 'barley grain, feed', 'kg', 2.0))
    s['meta'].loc[0, 'activityName'] = s['exchanges'].loc[0, 'activityName'] = ACT
    hits = [f for f in K.run(s, 'test.xlsx', ACT, 'tests', {}, M.Finding, M.EXCHANGE_PREFIX,
                             M.placement_column) if f.kind == IO.KIND_LIVESTOCK]
    assert not hits                    # not a livestock dataset: no animals named
    s['meta'].loc[0, 'ISIC'] = '0144:Raising of sheep and goats'
    hits = [f for f in K.run(s, 'test.xlsx', ACT, 'tests', {}, M.Finding, M.EXCHANGE_PREFIX,
                             M.placement_column) if f.kind == IO.KIND_LIVESTOCK]
    assert hits and 'Methane, non-fossil' in hits[0].found, hits


@check
def an_input_output_finding_names_its_own_activity():
    # In a workbook of several activities, the answer reaches the right one.
    s = with_rows(dict(exchange('FromTechnosphere', 'irrigation', 'm3', 0.1,
                                comment='drip'), activityName='second activity'))
    hits = of_kind(s, IO.KIND_IRRIGATION)
    assert hits and hits[0].activity == 'second activity', hits
    assert IO.KIND_IRRIGATION in R.DATASET_SPECIFIC_KINDS


# ── The correct value, where the error is certain ───────────────────────────

@check
def an_amount_off_its_comment_gets_the_amount_the_comment_gives():
    said = 'The quantity corresponds to 2.5 applications.'
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame([exchange(
        'FromTechnosphere', 'mulching', 'ha', 0.0003, comment=said)])], ignore_index=True)
    findings = K.run(s, 'test.xlsx', ACT, 'tests', {}, M.Finding, M.EXCHANGE_PREFIX,
                     M.placement_column, yield_of=lambda activity: 10000.0)
    hit = next(f for f in findings if f.kind == 'amount contradicts its comment')
    assert hit.proposal == '0.00025' and hit.expected.startswith('0.00025 ha'), hit.expected
    answered(s, hit)
    assert s['exchanges'].loc[s['exchanges']['name'] == 'mulching', 'amount'].iloc[0] == 0.00025


@check
def an_amount_per_operation_is_kept_with_its_total_in_the_comment():
    said = ('Irrigation process. The quantity refers to water and energy consumption per 55 '
            'micro-irrigation interventions, with a total use of approximately 30 m³ of water.')
    hits = with_comments(exchange('FromTechnosphere', 'irrigation', 'm3', 0.165, comment=said))
    assert hits and '0.003 m3' in hits[0].expected, hits
    # The amount is 55 x the figure: kept, the comment saying the total, is
    # proposed; the comment's amount is the other choice.
    assert hits[0].proposal.startswith('irrigation = 0.165 m3 -- In total 1650 m3 of water per '
                                       'hectare (55 x 30).'), hits[0].proposal
    assert [value for _label, value in hits[0].options][1] == '0.003'
    s = with_rows(exchange('FromTechnosphere', 'irrigation', 'm3', 0.165, comment=said))
    answered(s, hits[0])
    assert not [f for f in run(s)[0] if f.kind == 'amount contradicts its comment']


@check
def a_citrus_orchard_is_drip_irrigated_and_its_water_follows():
    M._REJECTED_FIXES = set()
    citrus = 'orange production, integrated, irrigated'
    rows = [dict(exchange('ReferenceProduct', 'orange', 'kg', 1.0), activityName=citrus),
            dict(exchange('FromTechnosphere', 'irrigation', 'm3', 0.2, comment='Data collected on field'),
                 activityName=citrus)]
    sheets = {'meta': pd.DataFrame([{'activityName': citrus, 'geography': 'IT'}]),
              'exchanges': pd.DataFrame(rows)}
    applied = {}
    hits = M.drip_comment(sheets, 'd.xlsx', 'tests', applied)
    comment = sheets['exchanges'].loc[1, 'comment']
    assert [f.kind for f in hits] == [M.DRIP_COMMENT_KIND] and applied, hits
    assert comment.startswith('Data collected on field. Drip irrigation, the irrigation technique of citrus')
    assert not M.drip_comment(sheets, 'd.xlsx', 'tests', {}), 'said once'
    # The water outputs as drip irrigation gives them: 90 % to air, drip in the comment.
    found = []
    settings = IO.emission_settings('tests')
    act = IO._Activity(citrus, sheets['exchanges'], sheets['meta'].iloc[0], {})
    IO.water(act, lambda *a, **k: found.append((a, k)), 'exchange:', settings)
    lines = found[0][1]['proposal'].splitlines()
    assert lines[0].startswith('Water (air / non-urban air or from high stacks) = 0.18 m3') and 'drip' in lines[0]
    # A citrus whose texts name no technique at all is still drip -- in this project.
    irrigation = settings['irrigation']
    assert IO._irrigation_technique(IO._Activity(citrus, pd.DataFrame(rows), None, {}),
                                    [{'comment': '', 'low': 'irrigation'}], irrigation)[0] == 0.9
    assert IO._irrigation_technique(IO._Activity(citrus, pd.DataFrame(rows), None, {}),
                                    [{'comment': '', 'low': 'irrigation'}], {})[0] is None
    # Olive groves and vineyards too; a technique the texts name wins.
    assert IO.crop_group('olive production, integrated, irrigated') == 'olive groves'
    assert IO.crop_group('grape production, conventional, irrigated') == 'vineyards'
    assert IO.crop_group('grapefruit production') == 'citrus orchards'
    assert not IO.crop_group('wheat grain production')
    tanker = [{'comment': 'Complementary irrigation by tanker.', 'low': 'irrigation'}]
    assert IO._irrigation_technique(IO._Activity('olive production', pd.DataFrame(rows), None, {}),
                                    tanker, irrigation)[0] == 0.45


@check
def the_crops_of_the_rotation_are_never_replaced_by_the_own_crop():
    import meta_spec as S
    said = ('Soybean is grown as first crop, then followed often by maize, or wheat. '
            'It can befollowed by maize or cassava or a fallow.')
    assert S.is_rotation_partner(said, 'maize') and S.is_rotation_partner(said, 'wheat')
    assert S.crop_mention_is_legitimate(said, 'wheat')
    # A template copied from another crop's dataset is still one.
    copied = 'The activities include planting, followed by full production clementine grove management.'
    assert not S.crop_mention_is_legitimate(copied, 'clementine')
    assert not S.crop_mention_is_legitimate('This activity ends after the harvesting of the clementines.',
                                            'clementine')
    # And a replacement may never list the own crop twice.
    assert S.lists_crop_twice('followed often by soybean, or soybean', 'soybean')
    assert not S.lists_crop_twice('followed by soybean or cassava', 'soybean')


@check
def the_end_sentence_of_the_dataset_gets_the_standard_opening_once():
    import meta_spec as S
    assert S.included_end_reformat('the activity ends with soybean harvest') == \
        'This activity ends with soybean harvest.'
    doubled = 'This activity ends after the harvesting of the soybean. the activity ends with soybean harvest.'
    assert S.included_end_reformat(doubled, 'This activity ends after the harvesting of the soybean.') == \
        'This activity ends with soybean harvest.'
    assert S.included_end_reformat('Transport to the market is excluded.') == ''   # no end sentence of its own


@check
def a_kept_answer_the_dataset_already_reads_as_is_not_applied_again():
    import review_workbook as RW
    M._REJECTED_FIXES = set()
    renamed = 'tests||d.xlsx|exchange:urea|exchange name is not an ecoinvent product'
    gone = 'tests||d.xlsx|exchange:Abamectine|exchange name is not an ecoinvent elementary flow'
    saved = RW.key_answers
    RW.key_answers = lambda project: {renamed: 'urea', gone: 'Abamectin'} if project == 'tests' else {}
    try:
        _s, found, _changed, applied = M.process_dataset('d.xlsx', True, None, 'tests', clean())
    finally:
        RW.key_answers = saved
    assert renamed not in applied and gone not in applied, applied        # nothing to write again
    assert not [f for f in found if f.kind.startswith('your_fix could not be applied')]
    assert M.answer_lasts(renamed) and M.answer_lasts(
        'p||d.xlsx|timePeriodComment|does not match the house wording')
    assert M.settled_answers({renamed: 'urea'}, 'tests', 'd.xlsx') == {
        ('exchange:urea', 'exchange name is not an ecoinvent product'): 'urea'}


@check
def a_project_without_emission_models_keeps_its_checks_but_gets_no_amounts():
    M._REJECTED_FIXES = set()
    assert IO.emission_settings('no models') == {}

    def found(sheets, kind):
        return [f for f in K.run(sheets, 'test.xlsx', ACT, 'no models', {}, M.Finding,
                                 M.EXCHANGE_PREFIX, M.placement_column) if f.kind == kind]
    # Irrigation without its outputs: still reported, no amounts, no technique to pick.
    hits = found(with_rows(exchange('FromTechnosphere', 'irrigation', 'm3', 0.1)), IO.KIND_IRRIGATION)
    assert hits and hits[0].severity == 'BLOCKING' and '«amount»' in hits[0].proposal
    assert not hits[0].options and 'no water model' in hits[0].note
    # Nitrogen oxides missing beside the N2O: reported, not computed with a fixed ratio.
    hits = found(with_rows(drop=('Nitrogen oxides',)), IO.KIND_NITROGEN)
    assert hits and 'Nitrogen oxides (air / non-urban air or from high stacks) = «amount» kg' in hits[0].proposal
    # Spraying water: reported, not sent to air.
    water = exchange('FromEnvironment', 'Water, well, in ground', 'm3', 0.0002, 'natural resource',
                     'in ground', comment='Data assumed for the application of chemicals')
    hits = found(with_rows(water), IO.KIND_WATER)
    assert hits and not hits[0].proposal
    # Nothing corrected automatically.
    citrus = 'orange production, integrated, irrigated'
    sheets = {'meta': pd.DataFrame([{'activityName': citrus}]),
              'exchanges': pd.DataFrame([dict(exchange('FromTechnosphere', 'irrigation', 'm3', 0.2),
                                              activityName=citrus)])}
    assert not M.drip_comment(sheets, 'd.xlsx', 'no models', {})
    assert not M.nutrient_emissions_from_model(sheets, 'd.xlsx', 'no models', {})


@check
def water_outputs_off_the_irrigation_technique_are_reported_unless_their_own():
    said = 'Drip irrigation from the farm survey.'
    def outputs(air, comment=''):
        return [exchange('FromTechnosphere', 'irrigation', 'm3', 0.1, comment=said),
                exchange('ToEnvironment', 'Water', 'm3', air, 'air', 'non-urban air or from high stacks',
                         comment=comment),
                exchange('ToEnvironment', 'Water', 'm3', (0.1 - air) * 0.8, 'water', 'surface water'),
                exchange('ToEnvironment', 'Water', 'm3', (0.1 - air) * 0.2, 'water', 'ground-')]
    hits = of_kind(with_rows(*outputs(0.06)), IO.KIND_IRRIGATION_TECHNIQUE)
    assert hits and hits[0].proposal.startswith('Water (air / non-urban air or from high stacks) = 0.09 m3')
    assert not of_kind(with_rows(*outputs(0.09)), IO.KIND_IRRIGATION_TECHNIQUE)
    # The outputs' own efficiency (a mix of techniques), followed: theirs.
    assert not of_kind(with_rows(*outputs(0.06, 'An irrigation-efficiency factor of 0.60 was applied.')),
                       IO.KIND_IRRIGATION_TECHNIQUE)


@check
def an_allocation_comment_is_proposed_with_the_price_properties():
    said = ('For the allocation of wheat, a factor of 0.865 is used (while for straw the factor is '
            '0.135) derived from an economic-physical allocation. The average price of durum wheat '
            '(292.25 €/t) and straw (50 €/t) is reported in "Ribaudo, 2017".')
    shares = [('ReferenceProduct', 'wheat grain', 0.8148148, '200 €/t'),
              ('ByProduct', 'straw', 0.1851852, '50 €/t')]
    assert M.stated_factors_mismatch(said, shares)
    proposed = M.allocation_comment_from_prices(said, shares)
    assert proposed == said.replace('0.865', '0.815').replace('0.135', '0.185').replace('292.25', '200')
    assert not M.stated_factors_mismatch(proposed, shares)
    assert M.allocation_comment_from_prices('a factor of 0.9 only', shares) == ''   # not one to one


@check
def the_review_lists_no_cosmetic_change_and_dates_none():
    # A full stop, spacing, a word's house spelling: applied, not listed.
    assert R.reported_change({'issue': 'missing final stop', 'before': 'Text', 'after': 'Text.'}) is None
    assert R.reported_change({'issue': 'normalisation', 'before': 'Data are modeled  on fertilizers',
                              'after': 'Data are modelled on fertilisers.'}) is None
    assert R.reported_change({'issue': 'house wording', 'before': '',
                              'after': '9 comment(s) in the house wording'}) is None
    # A change that means something stays, its reason without the cosmetic part.
    kept = R.reported_change({'issue': 'whitespace + missing final stop; yield line added',
                              'before': 'Text', 'after': 'Text. Yield: [100.00] kg/ha.'})
    assert kept['issue'] == 'yield line added', kept
    assert R.reported_change({'issue': 'normalisation', 'before': '[name of process 1]',
                              'after': 'cashmere goat production, nomadic'})
    row = R._skill_change({'dataset': 'd.xlsx', 'field': 'generalComment', 'issue': 'yield line added',
                           'by': 'model (correction)', 'when': '2026-10-05 10:30:55',
                           'before': '', 'after': 'x'}, {})
    assert row[-1] == 'yield line added', 'the pipeline\'s own change needs no name: %r' % row


@check
def an_empty_allocation_comment_is_written_from_the_prices():
    import meta_facts as F
    act = 'cashmere goat production, nomadic'
    converted = ' The prices were converted to EUR based on the ECB (https://data.ecb.europa.eu).'
    e = pd.DataFrame([
        {'activityName': act, 'group': 'ReferenceProduct', 'name': 'raw cashmere',
         'amount': 1.0, 'unitName': 'kg', 'comment': None},
        {'activityName': act, 'group': 'ByProduct', 'name': 'goat for slaughtering, live weight',
         'amount': 32.0, 'unitName': 'kg', 'comment': None}])
    p = pd.DataFrame([
        {'activityName': act, 'name': 'raw cashmere', 'propertyName': 'price', 'amount': 20.0,
         'unitName': 'EUR2005', 'comment': 'Original price: 34.8 USD (2022-2023).' + converted},
        {'activityName': act, 'name': 'goat for slaughtering, live weight', 'propertyName': 'price',
         'amount': 0.5, 'unitName': 'EUR2005',
         'comment': 'Original price: 0.86 USD (2022-2023).' + converted}])
    row = pd.Series({'activityName': act, 'geography': 'MN', 'startDate': '2019-01-01',
                     'endDate': '2023-12-31', 'allocationComment': None})

    def run_row(facts=None):
        F.load('', 'd.xlsx', {'facts': pd.DataFrame(facts)} if facts else {})
        try:
            new, found, _ = M.process_meta_row(row.copy(), 'd.xlsx', True, M.profile_for('tests'),
                                               'tests', exchanges=e, properties=p)
        finally:
            F.load('', 'd.xlsx', {})
        return new['allocationComment'], {f.kind: f for f in found}

    # No source cited: written all the same -- 20 / (20 + 32 x 0.5) = 0.556 --
    # over the years the prices refer to, the sources asked for.
    written, found = run_row()
    assert 'a factor of 0.556 is used (while for goat for slaughtering, live weight the factor is ' \
           '0.444)' in written, written
    assert '(20000 €/t)' in written and '(500 €/t)' in written and '(2022-2023)' in written
    assert written.count('reported by the data provider') == 2 and '«' not in written
    assert found[M.ALLOCATION_WRITTEN_KIND].fixed
    asked = found[M.ALLOCATION_SOURCES_KIND]
    assert not asked.fixed and asked.proposal == written
    # The sources the dataset cites, for its products and their prices; the
    # conversion's currency is no source.
    e.loc[0, 'comment'] = 'Herd statistics (MSIS, 2023).'
    p['comment'] = 'Herder market prices (FAO, 2023). ' + p['comment']
    written, found = run_row()
    assert 'yields are reported in "MSIS (2023)"' in written, written
    assert 'is reported in "FAO (2023)"' in written and 'USD' not in written
    assert M.ALLOCATION_SOURCES_KIND not in found
    # The provider's facts sheet wins.
    written, _ = run_row([{'activityName': act, 'yield_source': 'Herder survey (2023)',
                           'price_source': 'NSO Mongolia (2023)'}])
    assert '"Herder survey (2023)"' in written and '"NSO Mongolia (2023)"' in written, written


@check
def spraying_water_is_proposed_to_air_and_an_annual_crop_its_transformations():
    water = exchange('FromEnvironment', 'Water, well, in ground', 'm3', 0.0002, 'natural resource',
                     'in ground', comment='Data assumed for the application of chemicals')
    hits = of_kind(with_rows(water), IO.KIND_WATER)
    assert hits[0].proposal.startswith(
        'Water (air / non-urban air or from high stacks) = 0.0002 m3'), hits
    s = answered(with_rows(water), hits[0])
    assert not of_kind(s, IO.KIND_WATER)
    occupied = exchange('FromEnvironment', 'Occupation, annual crop, non-irrigated', 'm2*year',
                        10000 / 4000, 'natural resource', 'land')
    s = with_rows(occupied)
    s['meta'].loc[0, 'generalComment'] = 'Text. Yield: [4000.00] kg/ha.'
    hits = of_kind(s, IO.KIND_OCCUPATION)
    assert hits[0].proposal.splitlines()[0].startswith(
        'Transformation, from annual crop, non-irrigated (natural resource / land) = 2.5 m2'), hits
    answered(s, hits[0])
    assert not of_kind(s, IO.KIND_OCCUPATION) and not of_kind(s, IO.KIND_LAND_PAIR)


@check
def property_equations_give_the_value_that_is_off():
    s = clean()
    p = s['properties']
    p.loc[p['propertyName'] == 'water content', 'amount'] = 0.9     # 0.5 / 0.5 = 1
    hit = next(f for f in run(s)[0] if f.kind == 'property equations do not hold')
    assert hit.proposal == 'water content = 1', hit.proposal
    answered(s, hit)
    assert not [f for f in run(s)[0] if f.kind == 'property equations do not hold']
    # Neither equation holds: each reading offered, the water share among them.
    p.loc[:, 'amount'] = p['propertyName'].map({
        'wet mass': 1.0, 'dry mass': 0.11, 'water in wet mass': 0.47026, 'water content': 0.887719,
        'carbon content, fossil': 0.0, 'carbon content, non-fossil': 0.45, 'price': 0.6})
    hit = next(f for f in run(s)[0] if f.kind == 'property equations do not hold')
    assert hit.options[0][1] == 'water in wet mass = 0.89; water content = 8.09091', hit.options
    assert any('water share of the wet mass' in label for label, _ in hit.options)


@check
def master_datas_own_inconsistent_values_are_not_the_datasets_error():
    s = clean()
    md = K.master_data()['properties']['hydrated lime, packed']
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame([exchange(
        'FromTechnosphere', 'hydrated lime, packed', 'kg', 0.01)])], ignore_index=True)
    s['properties'] = pd.concat([s['properties'], pd.DataFrame([
        prop('hydrated lime, packed', 'FromTechnosphere', k, md[k]['amount'], md[k]['unitName'])
        for k in ('wet mass', 'dry mass', 'water in wet mass', 'water content')])],
        ignore_index=True)
    k = {(f.kind, f.severity) for f in run(s)[0]}
    assert ('property equations do not hold in Master Data', 'INFO') in k, k
    assert not any(kind == 'property equations do not hold' for kind, _ in k)


@check
def a_missing_mandatory_property_is_derived_where_the_others_settle_it():
    s = clean()
    s['properties'] = s['properties'][~s['properties']['propertyName'].isin(
        ['water in wet mass', 'water content'])]
    hit = next(f for f in run(s)[0] if f.kind == 'mandatory properties missing')
    assert hit.proposal == 'water content = 1; water in wet mass = 0.5', hit.proposal
    answered(s, hit)
    assert not [f for f in run(s)[0] if f.kind == 'mandatory properties missing']


@check
def a_unit_off_master_data_gets_the_converted_amount():
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], pd.DataFrame([exchange(
        'FromTechnosphere', 'electricity, medium voltage', 'MJ', 3.6)])], ignore_index=True)
    hit = next(f for f in run(s)[0] if f.kind == 'unit differs from Master Data')
    assert hit.expected == '3.6 MJ = 1 kWh' and hit.proposal == 'kWh', hit.expected
    answered(s, hit)                   # yes converts: never renames the flow to 'kWh'
    row = s['exchanges'][s['exchanges']['name'] == 'electricity, medium voltage'].iloc[0]
    assert (row['unitName'], round(row['amount'], 9)) == ('kWh', 1.0)


@check
def a_variance_of_zero_is_replaced_by_the_dqg_one():
    s = clean()
    s['exchanges'].loc[1, 'variance'] = 0
    findings, applied = run(s)
    assert s['exchanges'].loc[1, 'variance'] == 0.0006 and applied
    assert not [f for f in findings if f.kind == 'lognormal variance not positive']


@check
def a_duplicated_flow_states_the_merged_amount():
    s = clean()
    s['exchanges'] = pd.concat([s['exchanges'], s['exchanges'].iloc[[1]]], ignore_index=True)
    hit = next(f for f in run(s)[0] if f.kind == 'flow entered more than once')
    assert hit.expected == 'one row of 0.02 kg', hit.expected


@check
def orphan_properties_answered_are_given_to_the_exchange():
    s = clean()
    s['properties'].loc[s['properties']['name'] == 'olive', 'name'] = 'olives'
    hit = next(f for f in run(s)[0] if f.kind == 'properties match no exchange')
    answered(s, hit)
    assert set(s['properties']['name']) == {'olive'}


if __name__ == '__main__':
    failed = 0
    for fn in CHECKS:
        try:
            fn()
            print(f'  ok    {fn.__name__}')
        except Exception as exc:
            failed += 1
            print(f'  FAIL  {fn.__name__}: {exc.__class__.__name__}: {exc}')
    print(f'\n{len(CHECKS) - failed}/{len(CHECKS)} passed')
    sys.exit(1 if failed else 0)
