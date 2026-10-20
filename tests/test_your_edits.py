"""
Tests for "your edits win" (meta_model/your_edits.py): what you change in an
output workbook since the pipeline last wrote it is found, kept over the
answers kept in the review and over the pipeline's own corrections, and
logged.  Nothing here writes to output/.

    python tests/test_your_edits.py
"""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'meta_model'))
sys.path.insert(0, os.path.join(HERE, '..', 'pipeline'))

import pandas as pd                  # noqa: E402
from openpyxl import Workbook, load_workbook   # noqa: E402

import meta_model_new as M           # noqa: E402
from config_new_datasets import complete_sheet_schema   # noqa: E402
import review_workbook as RW         # noqa: E402
import your_edits as Y               # noqa: E402

CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


ACT = 'goat production'
AIR = ('air', 'non-urban air or from high stacks')


def sheets():
    rows = [('ReferenceProduct', 'raw cashmere', None, None, 1.0, 'kg'),
            ('ByProduct', 'milk', None, None, 5.9, 'kg'),
            ('ToEnvironment', 'Avermectin B1', 'water', 'unspecified', 1217.9, 'mg'),
            ('ToEnvironment', 'Water', *AIR, 428.68, 'm3'),
            ('FromTechnosphere', 'urea', None, None, 0.2, 'kg')]
    exchanges = pd.DataFrame([{'activityName': ACT, 'group': g, 'name': n, 'compartment': c,
                               'subcompartment': s, 'amount': a, 'unitName': u,
                               'comment': f'{n} as entered', 'reliability': 2}
                              for g, n, c, s, a, u in rows])
    properties = pd.DataFrame([{'activityName': ACT, 'name': 'milk', 'propertyName': 'price',
                                'amount': 0.49, 'unitName': 'EUR2005'}])
    meta = pd.DataFrame([{'activityName': ACT, 'startDate': pd.Timestamp('2019-01-01')}])
    # Every column a dataset's sheets have, as the pipeline writes them.
    return complete_sheet_schema({'meta': meta, 'exchanges': exchanges, 'properties': properties})


def edited():
    """The workbook as you left it: milk renamed, Avermectin B1 entered as
    Abamectin in kg, the Water to air row deleted, urea's amount changed."""
    data = sheets()
    ex = data['exchanges']
    ex.loc[1, 'name'] = 'goat milk'
    ex.loc[2, ['name', 'amount', 'unitName']] = ['Abamectin', 0.0012179, 'kg']
    ex.loc[4, 'amount'] = 0.25
    data['exchanges'] = ex.drop(index=3).reset_index(drop=True)
    data['properties'].loc[0, 'name'] = 'goat milk'
    return data


def by_what(changes):
    return {(c['sheet'], Y._describe(c['key']), c['column']): c['value'] for c in changes}


# ── finding your edits ──────────────────────────────────────────────────────

@check
def a_value_read_as_text_or_as_a_number_or_a_date_is_the_same():
    assert Y.norm(0.2) == Y.norm('0.2') == '0.2'
    assert Y.norm(pd.Timestamp('2019-01-01')) == Y.norm('2019-01-01 00:00:00') == '2019-01-01'
    assert Y.norm(float('nan')) == Y.norm(None) == Y.norm('nan') == ''


@check
def edits_renames_and_deleted_rows_are_found():
    changes = by_what(Y.diff(Y.snapshot(sheets()), Y.snapshot(edited())))
    assert changes[('exchanges', 'goat milk #1', 'name')] == 'goat milk', changes
    assert changes[('exchanges', 'Abamectin :: water / unspecified #1', 'unitName')] == 'kg'
    assert changes[('exchanges', 'urea #1', 'amount')] == '0.25'
    assert changes[('exchanges', 'Water :: air / non-urban air or from high stacks #1', Y.ROW)] \
        == Y.DELETED
    assert changes[('properties', 'goat milk :: price #1', 'name')] == 'goat milk'
    assert not [k for k in changes if k[1].startswith('raw cashmere')], 'unchanged rows: nothing'


@check
def a_row_you_added_is_found_with_its_cells():
    data = sheets()
    data['exchanges'] = pd.concat([data['exchanges'], pd.DataFrame([{
        'activityName': ACT, 'group': 'ToEnvironment', 'name': 'Ammonia', 'compartment': AIR[0],
        'subcompartment': AIR[1], 'amount': 0.5, 'unitName': 'kg'}])], ignore_index=True)
    added = [c for c in Y.diff(Y.snapshot(sheets()), Y.snapshot(data)) if c['column'] == Y.ROW]
    assert len(added) == 1 and '"amount": "0.5"' in added[0]['value'], added


# ── your edits against answers and corrections ──────────────────────────────

def entries():
    return [dict(c, dataset='a.xlsx') for c in Y.diff(Y.snapshot(sheets()), Y.snapshot(edited()))]


@check
def a_kept_answer_that_brings_back_a_deleted_row_clashes():
    mine = edited()
    trial = {n: f.copy(deep=True) for n, f in mine.items()}
    assert M.answer_amounts(trial, 'Water, unspecified natural origin',
                            'Water (air / non-urban air or from high stacks) = 428.68 m3', ACT)[0]
    clash = Y.conflicts(entries(), mine, trial)
    assert clash and 'you deleted' in clash[0], clash
    trial = {n: f.copy(deep=True) for n, f in mine.items()}
    M.answer_amounts(trial, 'urea', '0.2', ACT)
    assert 'which you edited' in Y.conflicts(entries(), mine, trial)[0]
    trial = {n: f.copy(deep=True) for n, f in mine.items()}
    trial['exchanges'].loc[0, 'comment'] = 'Per kg of raw cashmere.'
    assert Y.conflicts(entries(), mine, trial) == [], 'a cell you did not touch'


@check
def your_edits_are_made_true_again_after_a_run():
    after = edited()
    ex = after['exchanges']
    ex.loc[ex['name'] == 'urea', 'amount'] = 0.2          # the run changed it back
    after['exchanges'] = pd.concat([ex, sheets()['exchanges'].iloc[[3]]], ignore_index=True)
    undone = Y.protect(after, entries())
    ex = after['exchanges']
    assert float(ex.loc[ex['name'] == 'urea', 'amount'].iloc[0]) == 0.25, undone
    assert not (ex['name'] == 'Water').any(), 'the row you deleted stays out'
    assert len(undone) == 2, undone


# ── the whole run ───────────────────────────────────────────────────────────

@check
def a_recheck_keeps_your_edits_and_retires_the_answer_that_undoes_one():
    path_of = RW.review_path
    with tempfile.TemporaryDirectory() as folder:
        review = os.path.join(folder, 'p review.xlsx')
        dataset = os.path.join(folder, 'a.xlsx')
        wb = Workbook()
        wb.active.title = 'Verdict'                       # a review has a visible sheet
        answers = wb.create_sheet(RW.ANSWERS_DATA)
        key = f'p||a.xlsx @@ {ACT}|exchange:Water, unspecified natural origin|' \
              f'water taken in without a water output'
        answers.append(['key', 'answer'])
        answers.append([key, 'Water (air / non-urban air or from high stacks) = 428.68 m3'])
        wb.save(review)
        RW.review_path = lambda project: review
        try:
            # What the pipeline last wrote, then your edits on top of it.
            Y._PENDING_WRITTEN.setdefault('p', {})['a.xlsx'] = Y.snapshot(sheets())
            out, findings, _changed, applied = M.process_dataset(
                dataset, True, {}, 'p', edited(), find_your_edits=True)
            ex = out['exchanges']
            assert not ((ex['name'] == 'Water') & (ex['compartment'] == 'air')).any(), \
                'the kept answer did not bring the row back'
            assert key in Y.retired('p'), 'the answer is retired'
            mine = [k for k in applied if k.endswith('|' + Y.KIND)]
            assert len(mine) >= 4, applied.keys()
            assert any(f.kind == Y.RETIRED_KIND for f in findings)
            # Kept in the review for the next run: the edits, and no answer.
            wb = load_workbook(review)
            RW._write_answers_sheet(wb, {k: v for k, v in RW.key_answers('p').items()
                                         if k not in Y.retired('p')})
            Y.flush(wb, 'p')
            wb.save(review)
            assert RW.key_answers('p') == {}
            assert len(Y.kept_edits('p', 'a.xlsx')) == len(entries())
            assert wb[Y.WRITTEN_SHEET].sheet_state == 'hidden'
        finally:
            RW.review_path = path_of
            for store in (Y._PENDING_WRITTEN, Y._PENDING_YOURS, Y._RETIRED):
                store.pop('p', None)


@check
def a_product_you_renamed_takes_its_properties_along():
    data = sheets()
    data['exchanges'].loc[1, 'name'] = 'goat milk'                # renamed in Excel, the row only
    mine = [dict(e, dataset='a.xlsx') for e in Y.diff(Y.snapshot(sheets()), Y.snapshot(data))]
    assert Y.follow_renames(data, mine), mine
    assert data['properties'].loc[0, 'name'] == 'goat milk'
    data = sheets()
    data['exchanges'] = pd.concat([data['exchanges'], data['exchanges'].iloc[[1]]], ignore_index=True)
    data['exchanges'].loc[1, 'name'] = 'goat milk'                # another "milk" row is still there
    entry = {'sheet': 'exchanges', 'key': f'{ACT} || goat milk #1', 'column': 'name',
             'value': 'goat milk', 'before': 'milk'}
    assert Y.follow_renames(data, [entry]) == [] and data['properties'].loc[0, 'name'] == 'milk'


# ── editing in the review window ────────────────────────────────────────────

@check
def the_window_edits_a_dataset_as_excel_would():
    """A cell changed and a row deleted in the window: written, kept as your
    edits, logged, and the kept answer that would bring the row back retired."""
    saved = (RW.review_path, Y._project_of, M.write_dataset)
    with tempfile.TemporaryDirectory() as folder:
        review = os.path.join(folder, 'p review.xlsx')
        dataset = os.path.join(folder, 'a.xlsx')
        data = sheets()
        with pd.ExcelWriter(dataset, engine='openpyxl') as writer:
            for name, frame in data.items():
                frame.to_excel(writer, sheet_name=name, index=False)
        wb = Workbook()
        wb.active.title = 'Verdict'
        changes = wb.create_sheet(RW.CHANGES_SHEET)
        changes.append(['Dataset', 'Field / Exchange', 'Old value', 'New value', 'Checklist row', 'Reason'])
        wb.create_sheet(RW.LOG_SHEET).append(list(RW.LOG_COLUMNS))
        answers = wb.create_sheet(RW.ANSWERS_DATA)
        key = f'p||a.xlsx @@ {ACT}|exchange:Water, unspecified natural origin|' \
              f'water taken in without a water output'
        answers.append(['key', 'answer'])
        answers.append([key, 'Water (air / non-urban air or from high stacks) = 428.68 m3'])
        wb.save(review)
        RW.review_path = lambda project: review
        Y._project_of = lambda path: ('p', os.path.basename(path))

        def write(path, frames, applied=None):
            with pd.ExcelWriter(path, engine='openpyxl') as writer:
                for name, frame in frames.items():
                    frame.to_excel(writer, sheet_name=name, index=False)
            Y.remember(path, frames)
        M.write_dataset = write
        try:
            view = Y.editable(dataset)
            urea = next(r for r in view['exchanges'] if r['cells']['name'] == 'urea')
            water = next(r for r in view['exchanges'] if r['cells']['name'] == 'Water')
            assert urea['cells']['amount'] == '0.2' and view['meta'][0]['fields'], view['meta']
            result = Y.save_edits(dataset, [
                {'sheet': 'exchanges', 'key': urea['key'], 'column': 'amount', 'value': '0.25'},
                {'sheet': 'exchanges', 'key': water['key'], 'column': Y.ROW},
                {'sheet': 'exchanges', 'key': 'no such row', 'column': 'amount', 'value': '1'}])
            assert result['written'] == 2 and len(result['retired']) == 1, result
            ex = pd.read_excel(dataset, sheet_name='exchanges')
            assert float(ex.loc[ex['name'] == 'urea', 'amount'].iloc[0]) == 0.25
            assert not (ex['name'] == 'Water').any(), 'the row is deleted'
            assert RW.key_answers('p') == {}, 'the answer that would bring it back is retired'
            log = pd.read_excel(review, sheet_name=RW.LOG_SHEET)
            assert (log['by'] == 'your edit').sum() == 3, log[['field', 'by']]
            view = Y.editable(dataset)
            urea = next(r for r in view['exchanges'] if r['cells']['name'] == 'urea')
            assert urea['yours'] == ['amount'] and len(view['deleted']) == 1, (urea, view['deleted'])
            assert Y.save_edits(dataset, [{'sheet': 'exchanges', 'key': urea['key'], 'column': 'amount',
                                           'value': '0.25'}])['written'] == 0, 'the same value: nothing'
        finally:
            RW.review_path, Y._project_of, M.write_dataset = saved
            for store in (Y._PENDING_WRITTEN, Y._PENDING_YOURS, Y._RETIRED):
                store.pop('p', None)


@check
def a_change_is_logged_as_your_edit():
    rows = RW._change_rows([], {f'p||a.xlsx|exchanges: urea #1: amount|{Y.KIND}': ('0.2 -> 0.25',
                                                                                 'a.xlsx')}, {})
    assert rows[0]['by'] == 'your edit', rows


@check
def changes_applied_names_only_a_persons_change():
    def reason(issue, by):
        return RW._skill_change({'dataset': 'a.xlsx', 'issue': issue, 'by': by}, {})[5]
    assert reason('missing', 'model (correction)') == 'missing'
    assert reason('renamed', 'model (automatic)') == 'renamed'
    assert reason('water taken in without a water output', 'your answer') == \
        'water taken in without a water output -- your answer'
    assert reason('your edit in the workbook', 'your edit') == 'your edit in the workbook'
    assert reason('comment review', 'hand edit -- comment review') == 'comment review -- hand edit'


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
