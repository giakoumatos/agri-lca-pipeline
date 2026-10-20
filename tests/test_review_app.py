"""
Tests for the HTML review: the review page (meta_model/review_html.py), the
review's shared logic (review_session.py) and the review window's server
(review_app.py).  Nothing here writes to output/.

    python tests/test_review_app.py
"""

import os
import sys
import json
import tempfile
import threading
import urllib.request
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'meta_model'))
sys.path.insert(0, os.path.join(HERE, '..', 'pipeline'))

import pandas as pd                  # noqa: E402
from openpyxl import Workbook        # noqa: E402

import meta_model_new as M           # noqa: E402
import provider_message as PM        # noqa: E402
import review_workbook as RW         # noqa: E402
import review_html as H              # noqa: E402
import review_session as RS          # noqa: E402
import review_app as RA              # noqa: E402

CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


# ── the review page ─────────────────────────────────────────────────────────

def review_workbook(path, detail='Now: no price'):
    """A small workbook in the review workbook's layout."""
    wb = Workbook()
    ws = wb.active
    ws.title = 'Verdict'
    for line in ('# Message to the data provider -- copy the cell below into an email',
                 'Subject: test datasets\n\nDear [Name],\n\nStill needed from you\n1. a price',
                 '─' * 60, None, '# Batch review verdict — 2 dataset(s)',
                 '## Must fix (1 items)', '- [Critical] 1/2 datasets: a price'):
        ws.append([line])
    ws = wb.create_sheet('Activities overview')
    ws.append(['Label', 'Activity name', 'Source file', 'Verdict', 'Critical'])
    ws.append(['wheat production', 'wheat production', 'wheat.xlsx', 'Blocked - critical issues', 1])
    ws.append(['maize production', 'maize production', 'maize.xlsx', 'Ready', 0])
    ws = wb.create_sheet('Action_list')
    ws.append(['#', 'Severity', 'Issue', 'Detail', 'Datasets', 'n', 'your_fix'])
    ws.append(['1', 'Critical', 'price missing', detail, 'wheat production', 1, None])
    ws = wb.create_sheet('Changes Applied')
    ws.append(['Dataset', 'Field / Exchange', 'Old value', 'New value', 'Checklist row', 'Reason'])
    ws.append(['maize production', 'generalComment', 'old text', 'new text', None, 'tidy'])
    wb.save(path)


@check
def the_page_reads_the_message_verdict_and_sheets():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'test review.xlsx')
        review_workbook(path)
        data = H.build_data('test', path)
    assert data['verdict']['message'].startswith('Subject: test datasets'), data['verdict']
    assert data['verdict']['lines'][0].startswith('# Batch review verdict'), data['verdict']['lines']
    overview = data['sheets']['Activities overview']
    assert overview['columns'][:2] == ['Label', 'Activity name'] and len(overview['rows']) == 2
    assert overview['rows'][0][4] == 1, 'a number stays a number'
    assert data['sheets']['Action_list']['rows'][0][6] == '', 'an empty cell is empty text'


@check
def nothing_in_a_cell_can_end_the_pages_script():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'test review.xlsx')
        review_workbook(path, detail='</script><script>alert(1)</script><!-- x')
        page = H.render(H.build_data('test', path))
    assert '</script><script>alert(1)' not in page
    assert page.count('</script>') == 2, 'the data block and the page script, nothing more'
    start = page.index('id="review-data"')
    payload = page[page.index('>', start) + 1:page.index('</script>', start)]
    data = json.loads(payload)
    assert '</script>' in data['sheets']['Action_list']['rows'][0][3], 'the text itself is kept'


# ── "Needs you", one entry per distinct error ───────────────────────────────

def finding(dataset, kind, found, column='exchange:urea', severity='BLOCKING', options=()):
    return M.Finding(dataset, f'act {dataset}', column, found, '', kind, False, severity,
                     project='p', options=options)


@check
def the_same_error_in_three_datasets_is_answered_once():
    findings = [finding(d, 'price missing', 'no price') for d in ('a.xlsx', 'b.xlsx', 'c.xlsx')]
    groups = RS.needs_groups(findings)
    assert len(groups) == 1 and len(groups[0]['findings']) == 3 and groups[0]['shared'], groups


@check
def a_dataset_specific_error_is_one_entry_answered_per_dataset():
    findings = [finding(d, 'yield line missing', '(no yield line)', column='generalComment')
                for d in ('a.xlsx', 'b.xlsx')]
    groups = RS.needs_groups(findings)
    # One entry, but no answer for all: each crop has its own yield.
    assert len(groups) == 1 and len(groups[0]['findings']) == 2, groups
    assert not groups[0]['shared'], groups


@check
def the_same_issue_in_one_field_is_one_entry_whatever_each_dataset_holds():
    groups = RS.needs_groups([
        finding('a.xlsx', 'opening not standard', 'This activity assumes ...',
                column='includedActivitiesStart'),
        finding('b.xlsx', 'opening not standard', 'This activity represents ...',
                column='includedActivitiesStart')])
    assert len(groups) == 1 and groups[0]['shared'] and len(groups[0]['findings']) == 2, groups


@check
def activity_names_are_answered_per_dataset():
    groups = RS.needs_groups([finding(d, 'Nomenclature format/axis issues', f'name of {d}',
                                      column='activityName', options=[('one', f'{d} one')])
                              for d in ('a.xlsx', 'b.xlsx')])
    # One entry, but never one name for all: each dataset takes its own.
    assert len(groups) == 1 and not groups[0]['shared'], groups


@check
def different_fields_or_flows_stay_different_entries():
    groups = RS.needs_groups([finding('a.xlsx', 'price missing', 'no price'),
                              finding('b.xlsx', 'price missing', 'no price',
                                      column='exchange:potassium chloride'),
                              finding('c.xlsx', 'price missing', 'no price',
                                      column='includedActivitiesStart')])
    assert len(groups) == 3, groups


@check
def each_dataset_of_an_entry_has_its_own_answer_and_placeholder_values():
    findings = [finding(d, 'opening not standard', 'x', column='includedActivitiesStart')
                for d in ('a.xlsx', 'b.xlsx')]
    session = RS.ReviewSession()
    session.findings, session.groups = findings, RS.needs_groups(findings)
    session.values = {('p', 'a.xlsx', 'act a.xlsx'): {'crop': 'chickpea'},
                      ('p', 'b.xlsx', 'act b.xlsx'): {'crop': 'lentil'}}
    key_a, key_b = (M.finding_key(f) for f in findings)
    session.set_answers({key_a: 'starts for the {crop}', key_b: 'own text for b'})
    group = session.snapshot()['groups'][0]
    sides = {d['dataset']: d for d in group['datasets']}
    assert sides['a.xlsx']['values'] == {'crop': 'chickpea'} and sides['b.xlsx']['values'] == {'crop': 'lentil'}
    assert sides['a.xlsx']['answer'] == 'starts for the {crop}' and sides['b.xlsx']['answer'] == 'own text for b'
    assert group['partly'] and not group['answer'], group
    session.set_answers({key_b: ''})                     # cleared again
    assert key_b not in session.answers


@check
def each_entry_names_the_exchange_it_corrects_and_what_each_dataset_holds():
    assert RS.exchange_target('exchange:urea') == ('urea', '')
    assert RS.exchange_target('exchange placement:Ammonia :: air / urban air') == ('Ammonia', 'air / urban air')
    assert RS.exchange_target('includedActivitiesStart') is None
    findings = [finding('a.xlsx', 'price missing', 'no price')]            # exchange:urea
    session = RS.ReviewSession()
    session.findings, session.groups = findings, RS.needs_groups(findings)
    row = {'activity': 'act a.xlsx', 'group': 'FromTechnosphere', 'name': 'urea', 'amount': '0.002',
           'unit': 'kg', 'compartment': '', 'subcompartment': ''}
    session.exchanges = {('p', 'a.xlsx'): [row, dict(row, name='potash')]}
    side = session.snapshot()['groups'][0]['datasets'][0]
    assert side['exchange'] == {'name': 'urea', 'pair': '', 'rows': [row]}, side['exchange']


@check
def a_review_save_cut_short_leaves_the_review_as_it_was():
    import review_workbook as RW
    folder = tempfile.mkdtemp()
    path = os.path.join(folder, 'p review.xlsx')
    old = Workbook()
    old.active['A1'] = 'the history'
    old.save(path)

    class Broken(Workbook):
        def save(self, filename):          # dies halfway through writing
            open(filename, 'wb').write(b'PK\x03\x04 half a zip')
            raise OSError('killed mid-save')

    try:
        RW._save_atomically(Broken(), path)
    except OSError:
        pass
    from openpyxl import load_workbook
    assert load_workbook(path).active['A1'].value == 'the history'
    assert os.listdir(folder) == ['p review.xlsx'], os.listdir(folder)
    new = Workbook()
    new.active['A1'] = 'rewritten'
    RW._save_atomically(new, path)
    assert load_workbook(path).active['A1'].value == 'rewritten'


@check
def placeholders_are_filled_from_each_dataset():
    import pandas as pd
    row = pd.Series({'activityName': 'chickpea production, conventional, rainfed',
                     'geography': 'CA', 'startDate': '2021-01-01', 'endDate': '2023-12-31',
                     'generalComment': 'Yield: 2249.90 kg/ha.'})
    values = M.answer_placeholders(row, pd.DataFrame([
        {'group': 'ReferenceProduct', 'name': 'chickpea', 'amount': 1.0, 'unitName': 'kg'}]))
    assert (values['crop'], values['product'], values['start_year'], values['end_year'],
            values['production_system'], values['water_regime']) == (
        'chickpea', 'chickpea', '2021', '2023', 'conventional', 'rainfed'), values
    text, missing = M.fill_placeholders('Data for the {crop} in {geography}, {start_year}-{end_year}.', values)
    assert text == 'Data for the chickpea in CA, 2021-2023.' and not missing
    assert M.fill_placeholders('{nonsense}', values)[1] == ['nonsense']


@check
def choices_make_a_decision_and_decisions_come_after_critical():
    groups = RS.needs_groups([
        finding('a.xlsx', 'names differ', 'x', options=[('one', '1'), ('two', '2')]),
        finding('b.xlsx', 'price missing', 'no price'),
        finding('c.xlsx', 'period', 'y', severity='ACCEPTABLE_FOR_NOW')])
    assert [g['severity'] for g in groups] == ['Critical', 'Decision', 'Medium'], groups


@check
def only_what_needs_a_human_is_listed():
    groups = RS.needs_groups([finding('a.xlsx', 'whatever', 'x', severity='WARNING'),
                              finding('a.xlsx', 'info', 'y', severity='INFO')])
    assert groups == [], groups


# ── the review window's server ──────────────────────────────────────────────

@check
def the_window_finds_the_workbook_in_the_review_folder():
    root = RA.OUTPUT_ROOT
    with tempfile.TemporaryDirectory() as folder:
        RA.OUTPUT_ROOT = folder
        try:
            Workbook().save(os.path.join(cfg_review_dir(folder, 'p'), 'p review.xlsx'))
            os.makedirs(os.path.join(folder, 'q'))
            reviewed = {p['name']: p['review'] is not None for p in RA.output_projects()}
            assert reviewed == {'p': True, 'q': False}, reviewed
            assert os.path.isfile(RA.review_workbook('p'))
        finally:
            RA.OUTPUT_ROOT = root


def cfg_review_dir(output_root, project):
    return RA.cfg.review_dir(os.path.join(output_root, project), create=True)


def request(app, path, token=True, host=None):
    req = urllib.request.Request(f'http://127.0.0.1:{app.port}{path}',
                                 headers={'X-Token': app.token} if token else {})
    if host:
        req.add_unredirected_header('Host', host)
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, res.headers.get('Content-Type', '')
    except urllib.error.HTTPError as err:
        return err.code, ''


@check
def the_window_answers_only_its_own_page():
    app = RA.App('test')
    server = RA.make_server(app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, kind = request(app, '/', token=False)
        assert status == 200 and kind.startswith('text/html'), (status, kind)
        status, kind = request(app, '/static/app.js', token=False)
        assert status == 200 and kind.startswith('text/javascript'), (status, kind)
        assert request(app, '/api/boot', token=False)[0] == 403, 'no key, no answer'
        assert request(app, '/api/boot')[0] == 200
        assert request(app, '/api/boot', host='example.com:80')[0] == 403, 'another host name'
        assert request(app, '/static/..%2Freview_app.py', token=False)[0] == 404, 'no way out'
        assert request(app, '/report/..%2F..', token=True)[0] == 400, 'no project outside output/'
        # the dataset editor opens only the datasets the review has on offer
        assert request(app, '/api/review/dataset?path=C%3A%2FWindows%2Fwin.ini')[0] == 400
    finally:
        server.shutdown()


# ── decisions put to the review ─────────────────────────────────────────────

ACT = 'goat production'


def goat_sheets():
    return {
        'meta': pd.DataFrame([{'activityName': ACT, 'startDate': '2022-09-01'}]),
        'exchanges': pd.DataFrame([
            {'activityName': ACT, 'group': 'ReferenceProduct', 'name': 'milk', 'amount': 1.0,
             'unitName': 'kg', 'compartment': None, 'subcompartment': None, 'comment': None},
            {'activityName': ACT, 'group': 'FromTechnosphere', 'name': 'urea', 'amount': 0.2,
             'unitName': 'kg', 'compartment': None, 'subcompartment': None, 'comment': None}]),
    }


@check
def a_decision_column_names_where_its_answer_goes():
    assert M.decision_route('decision amounts: urea') == ('amounts', 'urea')
    assert M.decision_route('decision record:production volume') == ('record', 'production volume')
    for column in ('decision bogus: urea', 'decision amounts', 'exchange:urea', None):
        assert M.decision_route(column) is None, column


@check
def a_decision_answer_goes_where_its_route_says():
    sheets = goat_sheets()
    before = sheets['exchanges'].copy()
    for answer in ('ask the data provider', 'Keep as entered'):
        ok, _ = M.apply_fix(sheets, 'decision amounts: urea', '', answer, ACT)
        assert ok and sheets['exchanges'].equals(before), answer
    ok, text = M.apply_fix(sheets, 'decision record: herd basis', '', 'one herd-year', ACT)
    assert ok and text == 'decided: one herd-year' and sheets['exchanges'].equals(before), text
    assert M.apply_fix(sheets, 'decision amounts: urea', '', '0.5', ACT)[0]
    assert sheets['exchanges'].loc[1, 'amount'] == 0.5
    assert M.apply_fix(sheets, 'decision rename: urea', '', 'inorganic nitrogen fertiliser, as N', ACT)[0]
    assert sheets['exchanges'].loc[1, 'name'] == 'inorganic nitrogen fertiliser, as N'
    assert M.apply_fix(sheets, 'decision meta: startDate', '', '2019-01-01', ACT)[0]
    assert str(sheets['meta'].loc[0, 'startDate']).startswith('2019-01-01'), sheets['meta']
    assert M.apply_fix(sheets, 'decision properties: milk', '', 'dry mass = 0.13', ACT)[0]
    props = sheets['properties']
    assert ((props['name'] == 'milk') & (props['propertyName'] == 'dry mass')
            & (props['amount'] == 0.13)).sum() == 1, props


@check
def only_a_decision_that_changes_the_dataset_is_applied_on_every_run():
    def key(column):
        return M.finding_key(M.Finding('a.xlsx', ACT, column, '', '', 'an issue', project='p'))
    assert not M.answer_lasts(key('decision record: herd basis'))
    assert M.answer_lasts(key('decision amounts: urea'))


@check
def a_decision_is_an_action_list_row_until_it_is_decided():
    decision = {'dataset': 'a.xlsx', 'activity': ACT, 'field': 'decision amounts: urea',
                'issue': 'urea | a figure in the report', 'why': 'Table 5 gives 0.5 kg.',
                'found': '0.2 kg', 'proposed_fix': '0.5',
                'choices': '0.5 || as the report\nkeep as entered || as entered',
                'request': 'please confirm the urea per herd-year'}
    path_of = RW.review_path
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'p review.xlsx')
        Workbook().save(path)
        RW.review_path = lambda project: path
        try:
            assert RW.add_decisions('p', [decision]) == 1
            assert RW.add_decisions('p', [dict(decision, why='Table 5: 0.5 kg.')]) == 1
            rows = RW.decisions('p')
            assert len(rows) == 1 and rows[0]['status'] == 'open' and rows[0]['id'].startswith('D')
            assert rows[0]['issue'] == 'urea / a figure in the report', 'no "|" in a key'
            try:
                RW.add_decisions('p', [dict(decision, field='exchange:urea')])
                raise AssertionError('a field without a route is refused')
            except ValueError:
                pass

            found = RW.decision_findings('p', 'a.xlsx', goat_sheets())
            assert len(found) == 1 and found[0].origin == rows[0]['id'], found
            assert RW.severity_of(found[0]) == 'Decision' and found[0].proposal == '0.5'
            assert found[0].options == [('as the report', '0.5'), ('as entered', 'keep as entered')]
            assert PM._request({'issue': found[0].kind, 'finding': found[0]}) is None, \
                'internal until it is sent to the provider'

            key = M.finding_key(found[0])
            sent = RW.decision_findings('p', 'a.xlsx', goat_sheets(),
                                        answers={key: 'ask the data provider'})
            assert sent[0].request == decision['request'] and not sent[0].fixed
            ask = PM._request({'issue': sent[0].kind, 'finding': sent[0]})
            assert ask == 'Urea ({where}): please confirm the urea per herd-year', ask
            asked = RW.settle_decisions(RW.decisions('p'), {key: 'sent to the data provider'},
                                        {key: 'ask the data provider'})
            assert asked[0]['audience'] == 'provider' and asked[0]['status'] == 'open', asked

            applied = {key: "'urea': amount 0.2 -> 0.5"}
            assert RW.decision_findings('p', 'a.xlsx', goat_sheets(), applied, {key: '1'})[0].fixed
            settled = RW.settle_decisions(RW.decisions('p'), applied, {key: '0.5'})
            assert settled[0]['status'] == 'decided' and settled[0]['answer'] == '0.5', settled
            wb = RW.load_workbook(path)
            RW._write_decisions_sheet(wb, settled)
            wb.save(path)
            assert RW.decision_findings('p', 'a.xlsx', goat_sheets()) == [], 'decided: off the list'
            assert RW.add_decisions('p', [decision]) == 0, 'a decided one is not reopened'
        finally:
            RW.review_path = path_of


@check
def the_page_keeps_the_hidden_dataset_list_and_no_bookkeeping():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, 'test review.xlsx')
        review_workbook(path)
        wb = RW.load_workbook(path)
        wb['Activities overview'].sheet_state = 'hidden'
        wb.create_sheet('_decisions').sheet_state = 'hidden'
        wb.save(path)
        data = H.build_data('test', path)
    assert len(data['sheets']['Activities overview']['rows']) == 2, 'the page lists the datasets'
    assert '_decisions' not in data['sheets'], data['sheets'].keys()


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
