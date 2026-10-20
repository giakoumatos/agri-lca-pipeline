"""
Tests for the comment checks (meta_model/comment_checks.py): repeats,
spelling, calculations, figures against the amount, "zero" said of a flow
with an amount, unnamed sources, exchanges without a comment, and the
answers to them.  Nothing here writes to output/.

    python tests/test_comment_checks.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'meta_model'))
sys.path.insert(0, os.path.join(HERE, '..', 'pipeline'))

import pandas as pd                  # noqa: E402

import comment_checks as C           # noqa: E402
import meta_model_new as M           # noqa: E402
import provider_message as PM        # noqa: E402

CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


ACT = 'goat production'
EX = 'comment cell:exchanges.comment'


def sheets(comments=None, general=''):
    """A small dataset: one activity, its exchanges with these comments."""
    comments = comments or {}
    rows = [('ReferenceProduct', 'raw cashmere', '', '', 1.0, 'kg'),
            ('ToEnvironment', 'Dinitrogen monoxide', 'air', 'non-urban air or from high stacks',
             3.6, 'kg'),
            ('ToEnvironment', 'Dinitrogen monoxide', 'air', 'non-urban air or from high stacks',
             0.0, 'kg'),
            ('FromTechnosphere', 'inorganic nitrogen fertiliser, as N', '', '', 0.20916, 'kg'),
            ('FromTechnosphere', 'urea', '', '', 0.5, 'kg')]
    frame = pd.DataFrame([{'activityName': ACT, 'group': g, 'name': n, 'compartment': c or None,
                           'subcompartment': s or None, 'amount': a, 'unitName': u,
                           'comment': comments.get(i)}
                          for i, (g, n, c, s, a, u) in enumerate(rows)])
    return {'meta': pd.DataFrame([{'activityName': ACT, 'generalComment': general}]),
            'exchanges': frame}


def run(data, settled=None):
    applied = {}
    found = C.run(data, 'a.xlsx', ACT, 'p', applied, M.Finding, settled=settled)
    return found, applied


def kinds(found):
    return sorted(f.kind for f in found)


# ── repeats ─────────────────────────────────────────────────────────────────

@check
def a_sentence_written_twice_is_taken_out_and_logged():
    text = ('Water consumed by the herd, as the report counts it. The water kept in the fibre is '
            'small. Water consumed by the herd, as the report counts it. The water kept in the '
            'fibre is small.')
    data = sheets({4: text})
    found, applied = run(data)
    assert data['exchanges'].loc[4, 'comment'] == ('Water consumed by the herd, as the report '
                                                   'counts it. The water kept in the fibre is small.')
    repeated = [f for f in found if f.kind == C.KIND_REPEATED]
    assert repeated and repeated[0].fixed and applied, (found, applied)


@check
def garbled_characters_an_item_listed_twice_and_the_full_stop_are_fixed():
    data = sheets(general='Surveys in Augustâ€“September 2023 in Khövsgöl')
    data['meta']['technologyComment'] = ('Herd management, grazing, manure management, water '
                                         'consumption, manure management.')
    found, applied = run(data)
    assert data['meta'].loc[0, 'generalComment'] == 'Surveys in August–September 2023 in Khövsgöl.'
    assert data['meta'].loc[0, 'technologyComment'] == ('Herd management, grazing, manure '
                                                        'management, water consumption.')
    fixed = {f.kind for f in found if f.fixed}
    assert {C.KIND_GARBLED, C.KIND_FULL_STOP, C.KIND_REPEATED} <= fixed, fixed
    assert len(applied) == 3, applied


@check
def a_list_that_only_mentions_a_word_twice_is_left_alone():
    text = 'Ammonia, nitrate and N2O are emitted, as N2O, ammonia and nitrate.'
    assert C.without_repeats(text) == (text, 0)


@check
def lines_and_short_sentences_stay_as_they_are():
    text, repeats = C.without_repeats('Yield: 1.\nYield: 1.\nA longer sentence that is here.')
    assert repeats == 0 and text == 'Yield: 1.\nYield: 1.\nA longer sentence that is here.'


# ── spelling ────────────────────────────────────────────────────────────────

@check
def misspellings_are_found_with_their_correction():
    pairs = dict(C.misspellings('Emission due to application of synthetic fertilizar. Data besed '
                                'on the survey.', C._base_vocabulary()))
    assert pairs == {'fertilizar': 'fertilizer', 'besed': 'based'}, pairs


@check
def a_word_of_the_trade_is_the_correction_preferred():
    assert dict(C.misspellings('Applied as cupper oxychloride.', C._base_vocabulary())) \
        == {'cupper': 'copper'}


@check
def links_names_british_spelling_and_other_languages_are_left_alone():
    text = ('Data from eurostat (https://ec.europa.eu/eurostat/databrowser/view/sts). The '
            'fertilisation is modelled per hectare. Grown by Mukwa in Kinshasa. Common wheat '
            '(Triticum aestivum) is grown. Sécurité alimentaire, niveau de production agricole '
            'et animale.')
    assert C.misspellings(text, C._base_vocabulary()) == [], \
        C.misspellings(text, C._base_vocabulary())


@check
def the_datasets_own_names_are_words():
    data = sheets()
    data['meta'].loc[0, 'activityName'] = 'grape production, trebbiano, conventional'
    vocabulary = C._base_vocabulary() | C.dataset_vocabulary(data)
    assert C.misspellings('The trebbiano grapes are harvested.', vocabulary) == []


@check
def a_word_written_twice_is_found():
    assert C.doubled_words('Based on the the default value.') == [('the the', 'the')]


# ── calculations and figures ────────────────────────────────────────────────

@check
def a_calculation_is_read_and_checked():
    ok = C.calculations('NPK (Table 5): 11.6 kg/ha x 0.6 ha x 15% = 1.04 kg.')
    assert len(ok) == 1 and abs(ok[0][1] - 1.044) < 1e-9 and abs(ok[0][1] / ok[0][2] - 1) < ok[0][3]
    wrong = C.calculations('In total 2 x 3 = 7 kg.')
    assert wrong and abs(wrong[0][1] / wrong[0][2] - 1) > wrong[0][3]
    assert C.calculations('Nex x 0.197 x EF4 x 44/28 = 3.2 kg') == [], 'a symbol: unknowns'
    assert C.calculations('Water: 428.7 m3 x 0.56 = 240.07 m3')[0][1] == 428.7 * 0.56


@check
def a_figure_a_little_off_the_amount_is_found():
    def flagged(comment, row=3):
        found, _ = run(sheets({row: comment}))
        return [f for f in found if f.kind == C.KIND_FIGURE]
    hit = flagged('11.6 kg/ha x 0.09 ha = 1.04 kg, so 0.2088 kg of each nutrient.')
    assert len(hit) == 1 and hit[0].proposal == '0.2088 -> 0.2092', [f.proposal for f in hit]
    assert not flagged('so 0.209 kg of each nutrient.'), 'equal at its precision'
    assert not flagged('11.6 kg/ha, 1.04 kg in all.'), 'per hectare, and far off: other figures'


@check
def figures_agree_at_the_coarser_precision():
    assert C._fmt_like(0.0246908, '2.40E-02') == '2.47E-02'
    data = sheets({3: 'Carbon content 0.209157 kg.'})
    data['exchanges'].loc[3, 'amount'] = 0.2092
    found, _ = run(data)
    assert not [f for f in found if f.kind == C.KIND_FIGURE]


@check
def zero_said_of_a_flow_with_an_amount_is_found():
    claim = 'N leaching is zero: no nitrate to ground water and no indirect N2O from leaching.'
    found, _ = run(sheets({1: claim, 2: claim}))
    zero = [f for f in found if f.kind == C.KIND_ZERO]
    assert len(zero) == 1 and zero[0].column.endswith('#1'), [(f.column, f.found) for f in zero]
    assert C.zero_claims('packaging, for fertilisers', 'the packaging amount is 0.21 kg') == []
    assert C.zero_claims('Dinitrogen monoxide', 'Includes 0.1 kg moved from air / low population '
                         'density: the master data has no Dinitrogen monoxide there.') == []


# ── sources and missing comments ────────────────────────────────────────────

@check
def a_source_referred_to_but_not_named_is_found():
    assert C.vague_sources('Density from the LCA report, Table 21.') == ['the LCA report']
    assert C.vague_sources('Density 1.032 kg/L (ICAR, 2018; Longworth et al. 2026).') == []
    assert C.vague_sources('Distances assumed in this study.') == []


@check
def exchanges_without_a_comment_are_listed_once_per_activity():
    found, _ = run(sheets({1: 'Direct emission, IPCC 2019.'}))
    bare = [f for f in found if f.kind == C.KIND_NO_COMMENT]
    assert len(bare) == 1 and bare[0].found.startswith('3 of 4 exchanges'), [f.found for f in bare]


# ── answers ─────────────────────────────────────────────────────────────────

@check
def an_answer_replaces_in_that_cell_only():
    data = sheets({3: 'so 0.2088 kg of each.', 4: 'so 0.2088 kg of each.'})
    column = f'{EX} :: inorganic nitrogen fertiliser, as N'
    ok, _ = M.apply_fix(data, column, C.KIND_FIGURE, '0.2088 -> 0.209', ACT)
    assert ok and data['exchanges'].loc[3, 'comment'] == 'so 0.209 kg of each.'
    assert data['exchanges'].loc[4, 'comment'] == 'so 0.2088 kg of each.', 'another row untouched'
    ok, text = M.apply_fix(data, column, C.KIND_FIGURE, '0.2088 -> 0.209', ACT)
    assert ok and 'already' in text, 'made again: done'


@check
def an_old_text_with_a_semicolon_is_one_pair():
    assert C.replacements('(report Table 6, p. 38; -> (Smith 2026, Table 6, p. 38;') == \
        [('(report Table 6, p. 38;', '(Smith 2026, Table 6, p. 38;')]
    assert C.replacements('besed -> based; fertilizar -> fertiliser') == \
        [('besed', 'based'), ('fertilizar', 'fertiliser')]
    assert C.replacements('A whole new text.') is None
    data = sheets({4: 'Urea (report Table 6, p. 38; Table 5).'})
    ok, _ = M.apply_fix(data, f'{EX} :: urea', C.KIND_SOURCE, '-> nothing', ACT)
    assert not ok and data['exchanges'].loc[4, 'comment'] == 'Urea (report Table 6, p. 38; Table 5).'


@check
def the_nth_row_of_a_flow_is_addressed():
    data = sheets({1: 'Direct N2O.', 2: 'Indirect N2O, frac 0.'})
    cells = {c.address: c.text for c in C.cells(data, ACT)}
    first = f'{EX} :: Dinitrogen monoxide :: air / non-urban air or from high stacks #1'
    assert cells[first] == 'Direct N2O.' and cells[first[:-1] + '2'] == 'Indirect N2O, frac 0.'
    assert M.apply_fix(data, first[:-1] + '2', C.KIND_SPELLING, 'frac -> fraction', ACT)[0]
    assert data['exchanges'].loc[2, 'comment'] == 'Indirect N2O, fraction 0.'
    assert data['exchanges'].loc[1, 'comment'] == 'Direct N2O.'


@check
def keep_and_a_whole_new_text_are_answers_too():
    data = sheets({4: 'Urea, besed on Table 5.'})
    column = f'{EX} :: urea'
    assert M.apply_fix(data, column, C.KIND_SPELLING, 'keep', ACT)[0]
    assert data['exchanges'].loc[4, 'comment'] == 'Urea, besed on Table 5.'
    assert M.apply_fix(data, column, C.KIND_SPELLING, 'Urea, from Table 5.', ACT)[0]
    assert data['exchanges'].loc[4, 'comment'] == 'Urea, from Table 5.'


@check
def a_kept_keep_is_not_asked_again():
    data = sheets({4: 'Urea, besed on Table 5.'})
    found, _ = run(data, settled={(f'{EX} :: urea', C.KIND_SPELLING): 'keep'})
    assert C.KIND_SPELLING not in kinds(found)
    assert M.answer_lasts(M.finding_key(M.Finding('a.xlsx', ACT, f'{EX} :: urea', '', '',
                                                  C.KIND_SPELLING, project='p')))


@check
def a_kept_amount_answer_adds_its_comment_once():
    data = sheets({4: 'Urea applied.'})
    kind = M.input_outputs.ANSWER_KINDS[0] if M.input_outputs.ANSWER_KINDS else M.COMMENT_AMOUNT_KIND
    for run in range(3):
        if run == 2:
            data['exchanges'].loc[4, 'comment'] = 'Urea applied, as Table 5 gives it.'   # reworded
        M.answer_amounts(data, 'urea', 'urea = 0.6 kg -- From Table 5.', ACT, kind)
        if run == 1:
            assert data['exchanges'].loc[4, 'comment'] == 'Urea applied. From Table 5.', \
                data['exchanges'].loc[4, 'comment']
    assert data['exchanges'].loc[4, 'comment'] == 'Urea applied, as Table 5 gives it.', \
        'the same amount again: a comment reworded since stays'


@check
def a_kept_property_answer_applied_again_keeps_the_comment_written_since():
    data = sheets()
    data['exchanges'].loc[0, 'group'] = 'ReferenceProduct'
    assert M.answer_properties(data, 'raw cashmere', 'mandatory properties missing', 'dry mass = 0.877')[0]
    props = data['properties']
    row = props.index[(props['name'] == 'raw cashmere') & (props['propertyName'] == 'dry mass')][0]
    props.loc[row, 'comment'] = '1 kg less the 0.123 kg of water in it.'
    M.answer_properties(data, 'raw cashmere', 'mandatory properties missing', 'dry mass = 0.877')
    assert data['properties'].loc[row, 'comment'] == '1 kg less the 0.123 kg of water in it.'
    M.answer_properties(data, 'raw cashmere', 'mandatory properties missing', 'dry mass = 0.88')
    assert data['properties'].loc[row, 'comment'] == 'Value given in the review.', 'a new value: its comment'


@check
def an_emission_the_dataset_says_is_zero_is_not_missing():
    import input_outputs as IO
    rows = pd.DataFrame([{'activityName': ACT, 'group': 'ToEnvironment', 'name': 'Dinitrogen monoxide',
                          'compartment': 'air', 'subcompartment': 'non-urban air or from high stacks',
                          'amount': 0.0, 'unitName': 'kg',
                          'comment': 'N leaching is zero in the dry climate (Frac_leach = 0), so there '
                                     'is no nitrate to ground water either.'}])
    act = IO._Activity(ACT, rows, {}, {})
    assert act.said_zero('Nitrate') and not act.said_zero('Nitrogen oxides')


@check
def spelling_is_the_reviewers_and_figures_go_to_the_provider():
    def request(kind, found, expected=''):
        f = M.Finding('a.xlsx', ACT, f'{EX} :: urea', found, expected, kind, project='p')
        return PM._request({'issue': kind, 'finding': f})
    assert request(C.KIND_SPELLING, 'besed') is None
    asked = request(C.KIND_FIGURE, '0.2088 kg in the comment; amount 0.20916 kg', '0.2092 kg')
    assert asked.startswith('The comment of "urea" ({where})') and '0.20916 kg' in asked, asked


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
