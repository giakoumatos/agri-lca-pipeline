"""
One review workbook per project: every check, every dataset, one answer per error.

The meta model used to leave three files per project -- a findings report, a
corrections sheet and a fix sheet -- each listing the same error once per
dataset.  A project of 130 datasets built from one template repeats most of
its errors 130 times, so the pattern was hidden and the same answer had to be
typed over and over.  This writes ONE workbook instead, in the format of the
team's two review skills (checkdataset and livestock-ecoinvent-check): a
written verdict and a severity-ordered action list in which each distinct
error appears once, with every dataset it affects.

    output/<project>/review/<project> review.xlsx      (apart from the datasets)
    output/<project>/review/<project> review.html      (the same review as a page to read
                                                 and share -- review_html.py)

The verdict is drawn by consolidate_reviews.py (copied unchanged from the
checkdataset skill) from a results.json-shaped dict per dataset.  A reader
gets three sheets; the rest of what the skills' format draws repeats the
datasets or the Action_list and is not kept:

  Verdict              on top, the message to the data provider -- what was
                       corrected, what is still needed (provider_message.py);
                       then per-dataset status, common to all, must fix,
                       decisions, resolved -- the written verdict, as the first sheet
  Action_list          #, Severity, Area, Issue, Detail -- one row per distinct
                       error or decision, with its datasets, in severity order;
                       and the INPUT: `your_fix` answers it for every dataset on
                       the row (`choices`, `proposed_fix`)
  Changes Applied      everything written to the datasets (append-only), and
                       every row, cell, column or sheet a step removed, with its
                       content and why (from deletions_log.json beside the datasets)

Hidden, read back by the pipeline: Activities overview (each dataset's name),
_decisions (the decisions put to the review -- add_decisions), _answers, _log
and _register (the change log and the corrections register).

"Same error": the same field, the same issue and the same current value, and
it is answered ONCE for every dataset it affects.  Only where the answer
depends on the dataset's own figures (DATASET_SPECIFIC_KINDS: a yield, a
period, an allocation factor) does the error keep one number but get one
answer line per dataset (12-1, 12-2, ...).

Severity scale (both skills): Critical, High, Verify, Medium, Decision, Low.
  BLOCKING -> Critical          a finding offering choices -> Decision
  ACCEPTABLE_FOR_NOW -> Medium  WARNING not fixed -> High    INFO -> Verify
Fixed findings are not action items: they are in Changes Applied.
"""

import os
import re
import hashlib
import collections
from datetime import datetime

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.abspath(__file__))
from config_new_datasets import CHECKLIST_FILE           # config/review/
CHECKLIST_SHEETS = (('Checks', 'Checks'), ('agri related checks', 'agri'),
                    ('livestock related checks', 'livestock'))

ACTION_SHEET = 'feedback'
# The sheet's name before the reviewer's layout of 2026-10-23, read back.
OLD_ACTION_SHEET = 'Action_list'
CORRECTIONS_SHEET = 'Corrections'
CHANGES_SHEET = 'Changes Applied'
# Every change on its own (dataset, field, old, new, reason): hidden, the
# record behind the corrections Changes Applied states in a few sentences.
CHANGES_DETAIL = '_changes'
# The Action_list's columns a reader sees, the answer columns among them
# under their readers' names (read back under the pipeline's).
READER_NAMES = {'response_data_provider': 'your_fix', 'Answer': 'your_fix',
                'Proposed answer': 'proposed_fix'}
# Hidden: answers given per dataset (finding key -> answer).  The Action_list
# holds one answer per row, these one per dataset, and they win where both
# are given; answers that set a dataset's own values are kept here after they
# are applied, so a full run from the input applies them again.
ANSWERS_DATA = '_answers'

SEV_ORDER = {'Critical': 0, 'High': 1, 'Verify': 2, 'Medium': 3, 'Decision': 4, 'Low': 5}
SEV_FILL = {'Critical': 'FFC7CE', 'High': 'FFD966', 'Verify': 'FFF2CC',
            'Medium': 'FFF2CC', 'Decision': 'D9E1F2', 'Low': 'E7E6E6'}
STATUS_FILL = {'OK': 'D9EAD3', 'CORRECTED': 'CFE2F3', 'FAIL': 'F4CCCC',
               'VERIFY': 'FFF2CC', '-': 'FFFFFF'}
INPUT_FILL = 'FFFDE7'

WRAP = Alignment(wrap_text=True, vertical='top')
BOLD = Font(bold=True)

# The checklist rows the model's checks address.  Each finding names its row
# (Finding.checklist_row); these are every value those carry.  A row listed
# here with no finding for a dataset is OK for it; a row not listed is
# "not checked by the model" -- never OK by default.  Add a check's row here
# when the check is added.
MODEL_CHECKED_ROWS = (
    '14 (agri)', '26 (agri)', '28-34 (Checks) / 3 (agri)', '28-59 (Checks)',
    '35-38 (Checks)', '42 (Checks)', '45-46 (Checks)', '18 (agri)', '20 (agri)',
    # the cross-field checks (meta_model_new.cross_field_checks)
    '9 (Checks) / 5 (agri)', '85 (Checks)', '48 (Checks)',
    # a herd states the herd, not a yield (meta_model_new.herd_findings)
    '2 (livestock)', '3 (livestock)', '4 (livestock)', '5 (livestock)',
)
from skill_checks import CHECKED_ROWS as _SKILL_ROWS     # the ported skill checks
import input_outputs                                      # every input with its outputs
MODEL_CHECKED_ROWS = tuple(dict.fromkeys(MODEL_CHECKED_ROWS + _SKILL_ROWS
                                         + input_outputs.CHECKED_ROWS))


# Errors whose answer depends on the dataset's own figures -- each crop has
# its own yield, each dataset its own period and allocation factors -- so one
# answer cannot serve them all.  Every other error is answered once for every
# dataset it affects.
DATASET_SPECIFIC_KINDS = (
    'yield line missing',
    # each herd its own size, production and years
    'herd size not stated', 'herd production not stated', 'years of production not stated',
    'the dates and timePeriodComment disagree',
    'stated allocation factor differs from the computed one',
    'allocation sources not named',     # the answer is the comment, with this dataset's factors
    'the dates do not cover the generalComment period',
    # the correct amounts are each dataset's: its own irrigation, fertiliser, land
    'amount contradicts its comment',
    # a comment's figures against the dataset's own amounts
    'calculation in a comment does not add up',
    'figure in the comment differs from the amount',
    'comment says zero, the amount is not',
) + tuple(kind.lower() for kind in input_outputs.DATASET_SPECIFIC_KINDS)  # compared lowercased


# The Checks rows of each metadata field (the checkdataset skill's
# references/field_mapping.md).  Several checks tag their findings with a
# broad range ('28-59 (Checks)'); for the Checklist status a finding on a
# known field counts against that field's rows only, so one generalComment
# finding does not mark 32 rows FAIL.  Agri rows on the tag are kept.
FIELD_ROWS = {
    'activityName': '25-27 (Checks) / 2 (agri)',
    'generalComment': '28-34 (Checks)',
    'includedActivitiesStart': '35-36 (Checks)',
    'includedActivitiesEnd': '37-38 (Checks)',
    'synonyms': '39 (Checks)',
    'tags': '40 (Checks)',
    'allocationComment': '42 (Checks)',
    'ISIC': '45-46 (Checks)',
    'geography': '47 (Checks) / 2 (agri)',
    'Geography': '47-48 (Checks) / 2 (agri)',
    'geographyComment': '48 (Checks)',
    'technologyLevel': '49 (Checks)',
    'technologyComment': '50 (Checks)',
    'startDate': '51-52 (Checks)',
    'endDate': '51-52 (Checks)',
    'timePeriodComment': '54 (Checks)',
    'modellingAndValidation_percent': '55 (Checks)',
    'modellingAndValidation_samplingProcedure': '56-58 (Checks)',
    'modellingAndValidation_extrapolations': '59-60 (Checks)',
}


def finding_rows(finding) -> list:
    """The checklist rows a finding counts against."""
    tagged = parse_checklist_rows(finding.checklist_row)
    field = FIELD_ROWS.get(str(finding.column))
    if not field and str(finding.column).startswith('dataGeneratorAndPublication_'):
        field = '61-68 (Checks)'
    agri = [r for r in tagged if r[0] in ('agri', 'livestock')]
    if ('yield' in str(finding.kind).lower() or str(finding.kind).startswith(('herd ', 'years of'))) \
            and agri:
        return agri                 # the yield is agri 3, the herd livestock 3-5: not the comment's
    if not field:
        return tagged
    # The field's first row asks whether the field is right at all; the rows
    # after it ask narrower things (images, recontextualisation, ...) that
    # one finding on the field does not answer.
    return parse_checklist_rows(field)[:1] + agri


def _model():
    # The meta model as it is already running -- as __main__ when started
    # from the command line -- not a second copy imported beside it.
    import sys
    main = sys.modules.get('__main__')
    if main is not None and hasattr(main, 'finding_key') and hasattr(main, 'process_dataset'):
        return main
    import meta_model_new
    return meta_model_new


def _writing_path(path: str) -> str:
    """Where a review is written before it replaces the one in place (a '~'
    name, which the pipeline never takes for a dataset)."""
    return os.path.join(os.path.dirname(path), '~writing ' + os.path.basename(path))


def _save_atomically(wb, path: str) -> None:
    """Save the workbook whole or not at all: written beside it, then swapped
    in.  A write cut short (a crash, a window killed mid-save) leaves the
    review as it was -- written in place, it left a broken file, and the next
    run read no history from it and wrote the review afresh without any."""
    temp = _writing_path(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        wb.save(temp)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def review_path(project: str) -> str:
    """output/<project>/review/<project> review.xlsx -- apart from the datasets.
    Asking for it creates nothing: the folder is made when it is written."""
    from config_new_datasets import review_dir
    return os.path.join(review_dir(_model().meta_output_dir(project, create=False)),
                        f'{project} review.xlsx')


def fill(color: str) -> PatternFill:
    return PatternFill(start_color=color, end_color=color, fill_type='solid')


def squash(text) -> str:
    return ' '.join(str('' if text is None else text).split())


def severity_of(finding) -> str | None:
    """A finding on the skills' scale, or None when it is no action item."""
    if finding.fixed or finding.severity in ('PASS', 'MINOR'):
        return None
    if finding.severity in ('BLOCKING', 'ACCEPTABLE_FOR_NOW') and finding.options:
        return 'Decision'
    return {'BLOCKING': 'Critical', 'ACCEPTABLE_FOR_NOW': 'Medium',
            'WARNING': 'High', 'INFO': 'Verify'}.get(finding.severity)


def parse_checklist_rows(text) -> list:
    """'28-34 (Checks) / 3 (agri)' -> [('Checks', 28), ..., ('agri', 3)];
    '3 (livestock)' -> [('livestock', 3)]."""
    rows = []
    for part in str(text or '').split('/'):
        match = re.match(r'\s*(\d+)(?:\s*-\s*(\d+))?\s*\((\w+)', part)
        if not match:
            continue
        first, last = int(match.group(1)), int(match.group(2) or match.group(1))
        tag = match.group(3).lower()
        sheet = 'agri' if tag.startswith('agri') else 'livestock' if tag.startswith('livestock') \
            else 'Checks'
        rows.extend((sheet, n) for n in range(first, last + 1))
    return rows


def dataset_labels(datasets, findings=()) -> dict:
    """
    {workbook: the name a dataset goes by in the review}.

    Its activity name -- what a reviewer knows it as -- not a D1..Dn code.  A
    workbook holding several activities (Olive,TN), or two workbooks of the
    same activity name, go by the file name instead, so every name is unique.
    """
    activities = collections.defaultdict(set)
    for f in findings:
        if f.dataset and str(f.activity or '').strip():
            activities[f.dataset].add(str(f.activity).strip())
    names = {}
    for dataset in sorted(datasets):
        acts = activities.get(dataset, set())
        names[dataset] = next(iter(acts)) if len(acts) == 1 else os.path.splitext(dataset)[0]
    counts = collections.Counter(names.values())
    return {d: (n if counts[n] == 1 else os.path.splitext(d)[0]) for d, n in names.items()}


def _compact(labels: list) -> str:
    """The datasets of a row, by name, one per line."""
    return '\n'.join(sorted(labels))


# ── Grouping ────────────────────────────────────────────────────────────────

def group_findings(findings: list) -> list:
    """
    The action items, one group per distinct error, most severe first.

    Each group: severity, the shared finding fields, the findings in it, and
    whether one answer can serve every dataset in it.
    """
    groups: dict = collections.OrderedDict()
    for finding in findings:
        severity = severity_of(finding)
        if not severity:
            continue
        signature = (finding.column, finding.kind, squash(finding.found))
        group = groups.setdefault(signature, {
            'severity': severity, 'column': finding.column, 'kind': finding.kind,
            'found': finding.found, 'findings': [], 'shared': True})
        group['findings'].append(finding)
        if SEV_ORDER[severity] < SEV_ORDER[group['severity']]:
            group['severity'] = severity
    for group in groups.values():
        kind = str(group['kind']).lower()
        group['shared'] = (len(group['findings']) == 1 or not (
            kind in DATASET_SPECIFIC_KINDS or 'yield' in kind))
    return sorted(groups.values(), key=lambda g: (
        SEV_ORDER[g['severity']], -len({f.dataset for f in g['findings']}),
        str(g['kind']), str(g['column'])))


def _cell_keys(value) -> list:
    return [k.strip() for k in str(value or '').splitlines() if k.strip()]


# Files read once per run, not once per question asked of them: the register,
# the approvals, the rejections, the history and the answers are all read from
# the same review, and every dataset twice while it is written.  Keyed on the
# file's time and size, so a file written since is read afresh.
_READ_CACHE: dict = {}


def _cached_read(path: str, what, read):
    try:
        info = os.stat(path)
    except OSError:
        return None
    key = (path, what, info.st_mtime_ns, info.st_size)
    if key not in _READ_CACHE:
        if len(_READ_CACHE) > 256:
            _READ_CACHE.clear()
        _READ_CACHE[key] = read()
    return _READ_CACHE[key]


def _read_sheet(project: str, sheet: str) -> pd.DataFrame:
    path = review_path(project)

    def read():
        try:
            return pd.read_excel(path, sheet_name=sheet, dtype=object)
        except Exception:
            return pd.DataFrame()
    frame = _cached_read(path, sheet, read)
    return pd.DataFrame() if frame is None else frame.copy()


def resolve_answer(typed, choices, proposal) -> str | None:
    """
    A typed answer as the value to apply, or None when it is not one yet.

    A bare number picks that option from the row's `choices`; "yes" takes
    the proposed fix -- the same rules the fix sheet had.
    """
    model = _model()
    if model._blank(typed):
        return None
    text = str(typed).strip()
    picks = model.parse_choices(choices)
    number = re.fullmatch(r'(\d+)(?:\.0+)?', text)
    if number and picks:
        wanted = str(int(number.group(1)))
        if wanted in picks:
            return picks[wanted]
        print(f'  ! {text!r} is not one of the {len(picks)} options -- row skipped')
        return None
    if text.lower() in model.ACCEPT_ANSWERS:
        return None if model._blank(proposal) else str(proposal)
    return text


def load_answers(project: str) -> dict:
    """{finding key: value} -- one answer fans out to every dataset on its row.

    A reusable answer (a flow name, a placement, a house wording) is also
    remembered, as the review window does, so it still holds after the row
    has left the sheet -- a --fresh pipeline run starts the datasets again
    from their input, and the question would otherwise come back."""
    frame = _input_rows(project)
    answers = {}
    for _, row in frame.iterrows():
        if _combined(row):
            continue                    # each of its points needs its own value
        value = resolve_answer(row.get('your_fix'), row.get('choices'),
                               row.get('proposed_fix'))
        if value is None:
            continue
        keys = _cell_keys(row.get('keys'))
        for key in keys:
            answers[key] = value
    # Answers given per dataset are the more specific.
    answers.update(key_answers(project))
    return answers


def key_answers(project: str) -> dict:
    """{finding key: answer} given per dataset, in the hidden _answers sheet."""
    frame = _read_sheet(project, ANSWERS_DATA)
    if frame.empty or not {'key', 'answer'} <= set(frame.columns):
        return {}
    model = _model()
    return {str(r['key']): str(r['answer']) for _, r in frame.iterrows()
            if not model._blank(r.get('key')) and not model._blank(r.get('answer'))}


def _write_answers_sheet(wb, answers: dict) -> None:
    if ANSWERS_DATA in wb.sheetnames:
        del wb[ANSWERS_DATA]
    ws = _sheet(wb, ANSWERS_DATA, ['key', 'answer'],
                [[k, v] for k, v in sorted(answers.items())], [80, 80])
    ws.sheet_state = 'hidden'


def load_approvals(project: str) -> dict:
    """{correction key: bool} -- one 'no' rejects that change in every dataset.

    From the corrections register (every correction ever made, so a 'no'
    holds on every later run), with what is typed in the Corrections sheet
    on top of it."""
    model = _model()
    decisions = {key: entry['apply'].lower() not in model.NO_ANSWERS
                 for key, entry in _register(project).items() if entry['apply']}
    frame = _read_sheet(project, CORRECTIONS_SHEET)
    for _, row in frame.iterrows():
        answer = str(row.get('apply', '') or '').strip().lower()
        for key in _cell_keys(row.get('keys')):
            decisions[key] = answer not in model.NO_ANSWERS
    return decisions


def _typed_before(project: str) -> tuple:
    """What was typed in the current workbook, keyed per dataset, so a rewrite
    (a new scan, a re-run) keeps every answer not yet applied."""
    typed, applies = {}, {}
    if not os.path.isfile(review_path(project)):
        return typed, applies
    for _, row in _input_rows(project).iterrows():
        if not _model()._blank(row.get('your_fix')) and not _combined(row):
            for key in _cell_keys(row.get('keys')):
                typed[key] = row.get('your_fix')
    for _, row in _read_sheet(project, CORRECTIONS_SHEET).iterrows():
        answer = str(row.get('apply', '') or '').strip()
        for key in _cell_keys(row.get('keys')):
            applies[key] = answer
    return typed, applies


# ── Writing, in the skills' format ─────────────────────────────────────────
# The workbook IS the skills' consolidated review: consolidate_reviews.py --
# copied unchanged from the checkdataset skill -- draws every one of its
# sheets from a per-dataset results.json-shaped dict built here from the
# model's findings.  Only additions follow it: the answer columns at the
# right of Specific items (one row per distinct error, one answer for every
# dataset on it), the Corrections sheet, All findings, and a hidden log that
# keeps Changes Applied append-only across runs.

SPECIFIC_SHEET = 'Specific items'

# ── The corrections register ────────────────────────────────────────────────
# Every correction the model has made to a dataset -- metadata cells, the
# automatic flow fixes, your answers -- one entry per dataset and field, kept
# across runs.  The pipeline starts each dataset afresh from its input and
# makes the same corrections again, and its final pass then finds nothing
# left to correct: without the register a run's corrections vanished from the
# Corrections sheet the moment they were made, and a 'no' had no row to go
# on.  Now they stay listed, with when they were first and last applied, and
# apply = no is honoured on every later run (rejected_keys()).

REGISTER_SHEET = '_register'
REGISTER_COLUMNS = ('key', 'type', 'dataset', 'field', 'issue', 'before', 'after',
                    'first_applied', 'last_applied', 'apply')
_REJECTED_CACHE: dict = {}


def _text(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ''
    text = str(value)
    return '' if text.strip().lower() == 'nan' else text


def _register(project: str) -> dict:
    """{key: entry} as last saved in the workbook."""
    register = {}
    for _, row in _read_sheet(project, REGISTER_SHEET).iterrows():
        key = _text(row.get('key')).strip()
        if key:
            register[key] = {c: _text(row.get(c)) for c in REGISTER_COLUMNS}
    return register


def rejected_keys(project: str) -> set:
    """The corrections you set apply = no for -- every automatic fix checks
    this before it changes anything.  Read once per change of the workbook."""
    path = review_path(project)
    if not os.path.isfile(path):
        return set()
    stamp = os.path.getmtime(path)
    cached = _REJECTED_CACHE.get(project)
    if cached and cached[0] == stamp:
        return cached[1]
    keys = {key for key, ok in load_approvals(project).items() if not ok}
    _REJECTED_CACHE[project] = (stamp, keys)
    return keys


def _update_register(register: dict, committed, applied, answers, proposed, applies) -> dict:
    """Fold one run into the register: what it applied (dated), what it only
    proposed, and the apply yes/no typed in the Corrections sheet."""
    model = _model()
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    def entry(key):
        return register.setdefault(key, {c: '' for c in REGISTER_COLUMNS} | {'key': key})

    for c in committed:
        if c.get('minor'):
            continue
        e = entry(c['key'])
        e.update(type='metadata', dataset=c.get('dataset', ''), field=c.get('column', ''),
                 issue=c.get('issues', ''), before=_text(c.get('before')),
                 after=_text(c.get('after')), last_applied=stamp)
        e['first_applied'] = e['first_applied'] or stamp
    for key, (description, dataset) in (applied or {}).items():
        _project, _, after = key.partition('||')
        _dataset, _, rest = after.partition('|')
        column, kind = model.split_key_rest(rest)
        e = entry(key)
        e.update(type='your answer' if key in (answers or {}) else 'automatic fix',
                 dataset=dataset, field=column, issue=kind, after=_text(description),
                 last_applied=stamp)
        e['first_applied'] = e['first_applied'] or stamp
    for c in proposed:
        if c.get('minor'):
            continue
        e = entry(c['key'])
        if not e['last_applied']:          # never applied: still a proposal
            e.update(type='metadata', dataset=c.get('dataset', ''), field=c.get('column', ''),
                     issue=c.get('issues', ''), before=_text(c.get('before')),
                     after=_text(c.get('after')))
    for key, answer in (applies or {}).items():
        if key in register and _text(answer).strip():
            register[key]['apply'] = _text(answer).strip()
    for e in register.values():
        e['apply'] = e['apply'] or 'yes'
    return register


def _status(entry) -> str:
    if entry['apply'].strip().lower() in _model().NO_ANSWERS:
        return 'rejected -- not applied'
    return 'applied' if entry['last_applied'] else 'proposed'


def _write_corrections_sheet(wb, register: dict, labels: dict) -> None:
    """The Corrections sheet, drawn from the register: the same change in the
    same field across datasets is one row, with one `apply` for all of them."""
    index = wb.sheetnames.index(CORRECTIONS_SHEET) if CORRECTIONS_SHEET in wb.sheetnames else None
    if index is not None:
        del wb[CORRECTIONS_SHEET]
    groups = collections.OrderedDict()
    order = {'metadata': 0, 'automatic fix': 1, 'your answer': 2}
    for e in sorted(register.values(), key=lambda e: (order.get(e['type'], 3), e['field'], e['dataset'])):
        # "(3 row(s))" counts a dataset's rows: the same fix in two datasets
        # is still one fix, with one apply.
        after = re.sub(r'\s*\(\d+ row\(s\)\)', '', squash(e['after']))
        signature = (e['type'], e['field'], e['issue'], squash(e['before']), after,
                     _status(e), e['apply'].strip().lower())
        groups.setdefault(signature, []).append(e)
    rows = []
    for number, (signature, members) in enumerate(groups.items(), 1):
        e = members[0]
        names = sorted({labels.get(m['dataset'], os.path.splitext(m['dataset'])[0]) for m in members})
        firsts = [m['first_applied'] for m in members if m['first_applied']]
        lasts = [m['last_applied'] for m in members if m['last_applied']]
        rows.append([number, e['type'], e['field'], e['issue'], e['before'][:2000], e['after'][:2000],
                     _compact(names), len(members), min(firsts) if firsts else '',
                     max(lasts) if lasts else '', _status(e), e['apply'],
                     '\n'.join(m['key'] for m in members)])
    ws = _sheet(wb, CORRECTIONS_SHEET,
                ['#', 'type', 'field', 'issue', 'before', 'after', 'datasets', 'n',
                 'first applied', 'last applied', 'status', 'apply', 'keys'],
                rows, [6, 14, 30, 34, 50, 50, 30, 5, 19, 19, 20, 8, 30],
                input_columns=('apply',), freeze='D2')
    ws.column_dimensions['M'].hidden = True
    if index is not None:
        wb.move_sheet(ws, offset=index - wb.sheetnames.index(CORRECTIONS_SHEET))


def _write_register_sheet(wb, register: dict) -> None:
    if REGISTER_SHEET in wb.sheetnames:
        del wb[REGISTER_SHEET]
    ws = _sheet(wb, REGISTER_SHEET, list(REGISTER_COLUMNS),
                [[e[c] for c in REGISTER_COLUMNS] for e in register.values()],
                [40, 14, 40, 30, 34, 40, 40, 19, 19, 8])
    ws.sheet_state = 'hidden'


def _only_new(history: pd.DataFrame, rows: list) -> list:
    """The changes that are new or changed since the log last saw them: the
    pipeline makes the same corrections on every run, and logging each again
    filled Changes Applied with duplicates."""
    last = {}
    if not history.empty:
        for _, h in history.iterrows():
            last[(_text(h.get('dataset')), _text(h.get('field')), _text(h.get('issue')))] = \
                squash(_text(h.get('after')))
    fresh = []
    for row in rows:
        key = (_text(row.get('dataset')), _text(row.get('field')), _text(row.get('issue')))
        if last.get(key) != squash(_text(row.get('after'))):
            fresh.append(row)
            last[key] = squash(_text(row.get('after')))
    return fresh


# ── Decisions the review adds ───────────────────────────────────────────────
# What no check raises but a reviewer has to decide -- a figure the provider's
# report gives that the dataset lacks, a modelling choice -- kept in the hidden
# _decisions sheet and brought into every run as a finding
# (meta_model_new.decision_route): an Action_list row like any other, answered
# in `your_fix`, applied by the next run, logged in Changes Applied.  Once
# applied it is `decided` here and leaves the Action_list; answered "ask the
# data provider" it stays open and goes into the message to the provider.

DECISIONS_SHEET = '_decisions'
DECISION_COLUMNS = ('id', 'dataset', 'activity', 'field', 'issue', 'severity', 'why', 'found',
                    'proposed_fix', 'choices', 'request', 'audience', 'status', 'answer',
                    'added', 'decided')
# The review's severities as the model's: a decision with choices is a
# Decision (severity_of), without them a Medium.
_MODEL_SEVERITY = {'Critical': 'BLOCKING', 'High': 'WARNING', 'Medium': 'ACCEPTABLE_FOR_NOW',
                   'Decision': 'ACCEPTABLE_FOR_NOW', 'Verify': 'INFO', 'Low': 'INFO'}
# One option per line of `choices`: "value || why".
_OPTION_SEP = '||'


def decisions(project: str) -> list:
    """The project's decisions, as saved in its review workbook."""
    rows = []
    for _, row in _read_sheet(project, DECISIONS_SHEET).iterrows():
        entry = {c: _text(row.get(c)).strip() for c in DECISION_COLUMNS}
        if entry['id'] and entry['dataset'] and entry['field']:
            rows.append(entry)
    return rows


def _options(choices) -> list:
    """[(label, value)] of a decision's choices -- the Finding's options."""
    options = []
    for line in str(choices or '').splitlines():
        value, _, label = line.partition(_OPTION_SEP)
        if value.strip():
            options.append((label.strip() or value.strip(), value.strip()))
    return options


def decision_findings(project: str, dataset: str, sheets: dict, applied: dict | None = None,
                      answers: dict | None = None) -> list:
    """The open decisions of one dataset, as findings.  One answered and
    applied in this run is a fixed finding (Changes Applied, not the
    Action_list); one sent to the provider stays open, with its request."""
    model = _model()
    rows = [d for d in decisions(project) if d['dataset'] == dataset and d['status'] != 'decided']
    if not rows:
        return []
    meta = sheets.get('meta')
    names = ([str(a).strip() for a in meta['activityName'].dropna() if str(a).strip()]
             if meta is not None and 'activityName' in meta.columns else [])
    found = []
    for d in rows:
        # A workbook of one activity: the decision is its, whatever the
        # activity was called when the decision was taken.
        activity = d['activity']
        if names and activity not in names and len(set(names)) == 1:
            activity = names[0]
        finding = model.Finding(
            dataset, activity, d['field'], d['found'], '', d['issue'], False,
            _MODEL_SEVERITY.get(d['severity'], 'ACCEPTABLE_FOR_NOW'), d['why'], '', project,
            d['proposed_fix'], _options(d['choices']), origin=d['id'])
        key = model.finding_key(finding)
        answer = _text((answers or {}).get(key)).strip().lower()
        if d['audience'] == 'provider' or answer == model.DECISION_TO_PROVIDER:
            finding.request = d['request']
        elif key in (applied or {}):
            finding.fixed = True
        found.append(finding)
    return found


def settle_decisions(rows: list, applied: dict | None, answers: dict | None) -> list:
    """The decisions after a run: those whose answer it applied are decided,
    with the answer; "ask the data provider" makes one the provider's."""
    model = _model()
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    done = {}
    for key, value in (applied or {}).items():
        _project, _, after = str(key).partition('||')
        part, _, rest = after.partition('|')
        column, kind = model.split_key_rest(rest)
        if model.decision_route(column):
            done[(model.split_key_dataset(part)[0], column, kind)] = (key, value)
    for d in rows:
        hit = done.get((d['dataset'], d['field'], d['issue']))
        if not hit or d['status'] == 'decided':
            continue
        key, value = hit
        description = value[0] if isinstance(value, tuple) else value
        answer = _text((answers or {}).get(key)).strip() or _text(description)
        if answer.lower() == model.DECISION_TO_PROVIDER:
            d['audience'] = 'provider'
        else:
            d.update(status='decided', answer=answer, decided=stamp)
    return rows


def _write_decisions_sheet(wb, rows: list) -> None:
    if DECISIONS_SHEET in wb.sheetnames:
        del wb[DECISIONS_SHEET]
    ws = _sheet(wb, DECISIONS_SHEET, list(DECISION_COLUMNS),
                [[d.get(c, '') for c in DECISION_COLUMNS] for d in rows],
                [10, 40, 34, 34, 34, 10, 60, 30, 50, 50, 50, 10, 10, 40, 19, 19])
    ws.sheet_state = 'hidden'


# Where a dataset's workbook name is kept in the review: (sheet, column, whole
# cell or within a key).  A key reads "project||dataset[ @@ activity]|...".
_DATASET_CELLS = (('_answers', 'key', 'key'), (REGISTER_SHEET, 'key', 'key'),
                  (REGISTER_SHEET, 'dataset', 'cell'), (DECISIONS_SHEET, 'dataset', 'cell'),
                  ('_log', 'dataset', 'cell'), ('_written', 'dataset', 'cell'),
                  ('_your_edits', 'dataset', 'cell'), (ACTION_SHEET, 'keys', 'key'),
                  ('Activities overview', 'Source file', 'cell'))


def rename_dataset(project: str, old: str, new: str) -> int:
    """The review's answers, decisions, log and edits of the workbook `old`
    moved to `new` -- the same dataset, found in output/ under another name
    (recheck.output_workbooks).  Where both names hold an entry with the same
    key, the one applied last is kept.  Returns the cells changed."""
    path = review_path(project)
    if old == new or not os.path.isfile(path):
        return 0
    wb = load_workbook(path)
    changed = 0
    for sheet, column, how in _DATASET_CELLS:
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        header = [c.value for c in ws[1]]
        if column not in header:
            continue
        col = header.index(column) + 1
        for r in range(2, ws.max_row + 1):
            cell = ws.cell(r, col)
            value = cell.value
            if not isinstance(value, str):
                continue
            after = (value.replace(f'||{old}', f'||{new}') if how == 'key'
                     else new if value == old else value)
            if after != value:
                cell.value = after
                changed += 1
    # One entry per key: the register's latest, the answers' last.
    for sheet, order in ((REGISTER_SHEET, 'last_applied'), (ANSWERS_DATA, None)):
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        header = [c.value for c in ws[1]]
        rows = [[c.value for c in row] for row in ws.iter_rows(min_row=2)]
        if order in header:
            rows.sort(key=lambda r: str(r[header.index(order)] or ''))
        kept = {}
        for row in rows:
            kept[row[0]] = row
        if len(kept) < len(rows):
            ws.delete_rows(2, ws.max_row)
            for row in kept.values():
                ws.append(row)
    _save_atomically(wb, path)
    _READ_CACHE.clear()
    return changed + _rename_deletions(project, old, new)


def _rename_deletions(project: str, old: str, new: str) -> int:
    """The deletion log's entries of `old` filed under `new` (rename_dataset)."""
    import json
    from config_new_datasets import deletions_path
    path = deletions_path(_model().meta_output_dir(project, create=False))
    try:
        with open(path, encoding='utf-8') as fh:
            log = json.load(fh)
    except (OSError, ValueError):
        return 0
    moved = {}
    for key, entry in log.items():
        if entry.get('dataset') == old:
            entry = dict(entry, dataset=new)
            key = new + key[len(old):] if key.startswith(old) else key
        moved.setdefault(key, entry)
    changed = sum(1 for e in log.values() if e.get('dataset') == old)
    if changed:
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(moved, fh, indent=1, ensure_ascii=False)
    return changed


def add_decisions(project: str, rows: list) -> int:
    """
    Add decisions to the project's review (the Action_list shows them from the
    next run).  Each row: dataset (the workbook's file name), activity, field
    ("decision <route>: <target>"), issue, severity, why, found, proposed_fix,
    choices ("value || why" per line), request (how it reads to the provider);
    optional id, audience ('provider' sends it to them at once).  A row of an
    existing id replaces it while it is still open.  Returns how many were
    added or replaced.
    """
    model = _model()
    path = review_path(project)
    if not os.path.isfile(path):
        raise FileNotFoundError(f'no review workbook for {project!r}: {path}')
    current = {d['id']: d for d in decisions(project)}
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    count = 0
    for row in rows:
        entry = {c: _text(row.get(c)).strip() for c in DECISION_COLUMNS}
        if not model.decision_route(entry['field']):
            raise ValueError(f'{entry["field"]!r}: the field must read "decision <route>: '
                             f'<target>", route one of {", ".join(model.DECISION_ROUTES)}')
        # The issue ends a finding key, which splits on its last '|'.
        entry['issue'] = entry['issue'].replace('|', '/')
        entry['id'] = entry['id'] or 'D' + hashlib.sha1(
            '|'.join((entry['dataset'], entry['field'], entry['issue'])).encode('utf-8')).hexdigest()[:8]
        old = current.get(entry['id'])
        if old and old['status'] == 'decided':
            continue
        entry.update(severity=entry['severity'] or 'Decision', audience=entry['audience'] or 'reviewer',
                     status='open', answer='', decided='', added=(old or {}).get('added') or stamp)
        current[entry['id']] = entry
        count += 1
    wb = load_workbook(path)
    _write_decisions_sheet(wb, list(current.values()))
    _save_atomically(wb, path)
    return count


LOG_SHEET = '_log'
LOG_COLUMNS = ('when', 'dataset', 'field', 'issue', 'before', 'after', 'by')
INPUT_COLUMNS = ('proposed_fix', 'choices', 'your_fix', 'how_to_fix', 'current_value', 'keys')


def _input_rows(project: str) -> pd.DataFrame:
    """The rows that carry answers: the Action_list, or -- a workbook written
    before the livestock layout -- Specific items."""
    frame = _read_sheet(project, ACTION_SHEET).rename(columns=READER_NAMES)
    if 'keys' not in frame.columns:
        frame = _read_sheet(project, OLD_ACTION_SHEET).rename(columns=READER_NAMES)
    if 'keys' not in frame.columns:
        frame = _read_sheet(project, SPECIFIC_SHEET)
    return frame if 'keys' in frame.columns else pd.DataFrame()


def _combined(row) -> bool:
    """A feedback row asking once for several points (COMBINED_HOW)."""
    return str(row.get('combined') or '').strip().lower() == 'yes'


def open_keys(project: str) -> set:
    """The keys of the findings the review shows open: its Action_list rows."""
    frame = _input_rows(project)
    return {key for value in (frame['keys'] if 'keys' in frame.columns else ())
            for key in _cell_keys(value)}


def _sheet(wb, title, header, rows, widths, input_columns=(), freeze='A2'):
    ws = wb.create_sheet(title)
    ws.append(list(header))
    for cell in ws[1]:
        cell.font = BOLD
        cell.alignment = WRAP
    for row in rows:
        ws.append([('' if v is None else v) for v in row])
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(index)].width = width
    for column_name in input_columns:
        col = list(header).index(column_name) + 1
        ws.cell(1, col).fill = fill('FFEB9C')
        for r in range(2, ws.max_row + 1):
            ws.cell(r, col).fill = fill(INPUT_FILL)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    ws.freeze_panes = freeze
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions
    return ws


def _checklist_rows() -> list:
    """(sheet tag, row number) for every row of the checklist's two sheets."""
    if not os.path.isfile(CHECKLIST_FILE):
        return []
    rows = []
    wb = load_workbook(CHECKLIST_FILE, read_only=True)
    for sheet_name, tag in CHECKLIST_SHEETS:
        if sheet_name in wb.sheetnames:
            for number, values in enumerate(wb[sheet_name].iter_rows(min_row=2, values_only=True), 2):
                if any(values):
                    rows.append((tag, number))
    return rows


def _change_rows(committed, applied, answers) -> list:
    """Log rows for what one run wrote to the datasets."""
    model = _model()
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    rows = [{'when': stamp, 'dataset': c.get('dataset'), 'field': c.get('column'),
             'issue': c.get('issues'), 'before': c.get('before'),
             'after': c.get('after'), 'by': 'model (correction)'}
            for c in committed if not c.get('minor')]
    for key, (description, dataset) in sorted((applied or {}).items()):
        _project, _, after = key.partition('||')
        _dataset, _, rest = after.partition('|')
        column, kind = model.split_key_rest(rest)
        rows.append({'when': stamp, 'dataset': dataset, 'field': column, 'issue': kind,
                     'before': '', 'after': description,
                     'by': ('your edit' if kind in (model.your_edits.KIND, model.your_edits.RETIRED_KIND)
                            else 'your answer' if key in (answers or {}) else 'model (automatic)')})
    return rows


def _history(project: str) -> pd.DataFrame:
    """The change log so far: the hidden log (a workbook from before the
    skills' format kept it in Changes Applied)."""
    for sheet in (LOG_SHEET, CHANGES_SHEET):
        frame = _read_sheet(project, sheet)
        if 'when' in frame.columns:
            return frame.reindex(columns=list(LOG_COLUMNS))
    return pd.DataFrame(columns=list(LOG_COLUMNS))


# ── What the review leaves out ──────────────────────────────────────────────
# A full stop added, spaces tidied, a word put in the house spelling
# ("modeled" -> "modelled", "co-product" -> "by-product"): applied, but not
# listed -- they would bury the changes that mean something -- and no change
# is dated.  Decided on the text itself, so it holds for every project and
# for the rows an earlier run logged; the hidden log keeps everything.
_COSMETIC_ISSUES = ('house wording',)       # the exchange comments' spelling


def _plain(text) -> str:
    """A text with what carries no meaning set aside: the spacing, the final
    stop, the spelling of a word."""
    spec = _model().spec
    return re.sub(r'\s+', ' ', spec.apply_house_wording(spec.tidy_text(text))).strip().rstrip('.').strip()


def _substantive_issue(issue) -> str:
    """The issue without its cosmetic parts ('whitespace; yield line added' ->
    'yield line added'); '' when nothing else is left."""
    cosmetic = _model().MINOR_ISSUES + _COSMETIC_ISSUES
    parts = []
    for part in str(issue or '').split(';'):
        kept = [p.strip() for p in part.split('+') if p.strip() and p.strip() not in cosmetic]
        if kept:
            parts.append(' + '.join(kept))
    return '; '.join(dict.fromkeys(parts))


def reported_change(row) -> dict | None:
    """A logged change as the review lists it -- its reason without the
    cosmetic parts -- or None when the change is only cosmetic."""
    row = dict(row)
    issue = _text(row.get('issue')).strip()
    reason = _substantive_issue(issue)
    if issue and not reason:
        return None
    before, after = _text(row.get('before')), _text(row.get('after'))
    if (before.strip() or after.strip()) and _plain(before) == _plain(after):
        return None
    row['issue'] = reason or issue
    return row


def _reported_history(history: pd.DataFrame) -> pd.DataFrame:
    rows = [r for r in (reported_change(row) for _, row in history.iterrows()) if r]
    return pd.DataFrame(rows, columns=history.columns)


def _changed_by(by: str, issue: str) -> str:
    """Who made a change, as Changes Applied says it: only a person's decision
    (your answer, your edit, a hand edit) -- the pipeline's own corrections
    need no name in the review (the hidden log keeps it) -- and not again
    when the reason says it already."""
    by = str(by or '').strip()
    if not by or by.startswith('model') or by == 'meta model':
        return ''
    if by.startswith('hand edit'):
        by = 'hand edit'
    return '' if by.lower() in str(issue).lower() else by


def _skill_change(row, labels) -> list:
    """A log row as a Changes Applied row of the skills' format."""
    def text(v):
        return '' if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)
    issue = text(row.get('issue'))
    by = _changed_by(text(row.get('by')), issue)
    return [labels.get(text(row.get('dataset')), text(row.get('dataset'))),
            text(row.get('field')), text(row.get('before')) or '(empty / not present)',
            text(row.get('after')),
            f'{issue} -- {by}' if by else issue]


def append_changes(project: str, committed: list = (), applied: dict | None = None,
                   answers: dict | None = None, refresh_page: bool = True) -> None:
    """Add what was just saved to the log and to Changes Applied, leaving the
    rest of the workbook as it is (the review window commits without
    re-scanning, the pipeline's prepare pass before the final one).
    `refresh_page` False when the whole review is written again right after
    (the prepare pass, a re-check's split-Excel edits): the page is then
    rebuilt with it, and building it here too only costs time."""
    path = review_path(project)
    if not os.path.isfile(path):
        return
    rows = _only_new(_history(project), _change_rows(committed, applied, answers))
    # What you typed in the Corrections sheet first: redrawing it from the
    # register alone turned a fresh 'no' back into 'yes'.
    register = _update_register(_register(project), committed, applied, answers, (),
                                _typed_before(project)[1])
    settled = settle_decisions(decisions(project), applied, answers)
    wb = load_workbook(path)
    if settled:
        _write_decisions_sheet(wb, settled)
    if LOG_SHEET in wb.sheetnames:
        for row in rows:
            wb[LOG_SHEET].append(['' if row.get(c) is None else str(row.get(c))
                                  for c in LOG_COLUMNS])
    detail = CHANGES_DETAIL if CHANGES_DETAIL in wb.sheetnames else CHANGES_SHEET
    if detail in wb.sheetnames:
        labels = {}
        if 'Activities overview' in wb.sheetnames:
            for label, _name, source, *_ in wb['Activities overview'].iter_rows(
                    min_row=2, values_only=True):
                if source:
                    labels[str(source)] = str(label)
        for row in filter(None, map(reported_change, rows)):
            wb[detail].append(_skill_change(row, labels))
        _write_register_sheet(wb, register)
        if CORRECTIONS_SHEET in wb.sheetnames:
            _write_corrections_sheet(wb, register, labels)
    # What was just written to the datasets, and your edits found: kept for
    # the next re-check (your_edits.py).
    _model().your_edits.flush(wb, project)
    _save_atomically(wb, path)
    # The review page beside it (review_html.py) shows what was just added.
    if refresh_page:
        import review_html
        review_html.refresh(project, path)


def _item_name(column: str) -> str:
    """How an item reads in the Action_list: the flow, not the model's key."""
    column = str(column)
    route = _model().decision_route(column)
    if route:
        return route[1] or column
    if column.startswith(_model().comment_checks.CELL_PREFIX):
        return _model().comment_checks.describe(column)
    return column[len('exchange:'):] if column.startswith('exchange:') else column


# ── The livestock-ecoinvent-check layout ────────────────────────────────────
# The skill's report: an Action_list (#, Severity, Area, Issue, Detail) in
# severity order.  Kept from the model's own review: one Action_list row per
# distinct error, answered once for every dataset on it, and the history.

# The internal checklist writes Master Data as "MD".
_MD_RE = re.compile(r'\bMD\b')
MD_SPELLED_OUT = 'Master Data (MD)'
OLD_SHEETS = ('Specific items', 'Flow issues')        # merged into the Action_list
# The review a reader gets: the verdict with the message to the provider, the
# Action_list -- every open point and decision, answered in it -- and Changes
# Applied, everything done to the datasets (what was deleted included).  The
# rest of what the skills' format draws (Structure, Naming_check, Emissions,
# Properties_check, Facts, the checklist sheets, All findings) repeats the
# datasets or the Action_list and is not written.  Corrections is gone with
# it: a correction is refused in the review window, and the register keeps it.
SHEET_ORDER = (ACTION_SHEET, CHANGES_SHEET)
# Kept but hidden: the bookkeeping the pipeline reads back.  The overview
# gives each dataset's name in the review (append_changes); the Verdict holds
# the message to the data provider (provider_message.py), unhidden to copy it.
HIDDEN_SHEETS = ('Verdict', 'Activities overview', DECISIONS_SHEET, ANSWERS_DATA, LOG_SHEET,
                 REGISTER_SHEET, CHANGES_DETAIL,
                 '_written', '_your_edits')  # your_edits.WRITTEN_SHEET, YOURS_SHEET
HEADER_FONT = Font(bold=True, color='FFFFFF')
HEADER_FILL = '305496'


def area_of(finding) -> str:
    """The skill's Area of a finding: Naming, Emissions, Properties,
    Allocation, Structure, Exchanges or Metadata."""
    column, kind = str(finding.column), str(finding.kind).lower()
    route = _model().decision_route(column)
    if route:
        return {'amounts': 'Exchanges', 'properties': 'Properties', 'meta': 'Metadata',
                'rename': 'Naming'}.get(route[0], 'Decision')
    cell = _model().comment_checks.parse_address(column)
    if cell:
        return {'exchanges': 'Exchanges', 'properties': 'Properties'}.get(cell[0], 'Metadata')
    if kind == _model().comment_checks.KIND_NO_COMMENT:
        return 'Exchanges'
    if column.startswith('exchange placement:') or any(
            word in kind for word in ('compartment', 'emission', 'elementary')):
        return 'Emissions'
    if 'propert' in kind or 'propert' in column.lower() or 'price' in kind:
        return 'Properties'
    if 'allocation' in kind or 'allocation' in column.lower():
        return 'Allocation'
    if any(word in kind for word in ('bull', 'herd', 'heifer', 'culled', 'manure', 'dairy')):
        return 'Structure'
    if column == 'activityName':
        return 'Naming'
    if column.startswith('exchange'):
        # A flow's name or unit not as in the master data is a naming slip;
        # the rest (a duplicate, a zero amount, uncertainty) is the exchange's.
        return ('Naming' if any(word in kind for word in ('name', 'unit', 'master', 'declared'))
                else 'Exchanges')
    return 'Metadata'


def _style_header(ws) -> None:
    for cell in ws[1]:
        if cell.value not in (None, ''):
            cell.font = HEADER_FONT
            cell.fill = fill(HEADER_FILL)
            cell.alignment = WRAP


def _read_dataset(project: str, dataset: str) -> dict:
    path = os.path.join(_model().meta_output_dir(project, create=False), dataset)

    def read():
        try:
            return pd.read_excel(path, sheet_name=['exchanges', 'properties'], dtype=object)
        except Exception:
            return {}
    sheets = _cached_read(path, 'dataset', read)
    return {} if sheets is None else {name: frame.copy() for name, frame in sheets.items()}


# ── Changes Applied, grouped ────────────────────────────────────────────────
# One line per kind of correction, in plain personless words, the changes
# themselves folded under it (Excel's outline, +).  A change goes to the first
# group whose pattern its reason matches; one corrected in the workbook by
# hand, to the group its field and flow say.  Rebuilt from the rows on every
# write, so it holds for the rows a run or the review window appends.
_GROUP_MARK = '▸ '
CHANGE_GROUPS = (
    ('deleted', 'Rows removed (template examples, zero amounts, rows replaced by others), each '
                'with its content.'),
    ('perkg', 'Herd totals converted to amounts per kg of the reference product: each input and '
              'emission for the herd\'s year divided by the herd\'s yearly production.'),
    ('herd', 'Herd size and yearly production stated in the general comment.'),
    ('merged', 'Flows entered more than once in the same place added up into one row, each part '
               'listed in its comment.'),
    ('props', 'Properties of products and inputs completed from Master Data and the ecoinvent '
              'defaults, or corrected.'),
    ('texts', 'Exchange comments and metadata texts completed or corrected from the source '
              'study, with their references.'),
    ('names', 'Flow names, groups, compartments, units and geography aligned with ecoinvent '
              'Master Data.'),
    ('emissions', 'Emissions calculated or corrected with the methods named in their comments '
                  '(nitrogen, phosphorus, pesticides, CO2).'),
    ('water', 'Water inputs split by source and water released added.'),
    ('land', 'Land occupation and transformation calculated.'),
    ('amounts', 'Inputs, prices and production volumes corrected (fertiliser nutrients, units, '
                'prices in EUR2005, volumes).'),
    ('packaging', 'Packaging of fertilisers and pesticides added.'),
    ('quality', 'Uncertainty and pedigree completed (ecoinvent data quality guideline, Table 10.3).'),
    ('meta', 'Metadata completed in the template format (ISIC class, technology level, dates); '
             'template instructions removed.'),
    ('other', 'Other corrections.'),
)
_GROUP_TEXT = dict(CHANGE_GROUPS)
# By the recorded reason, first match wins.
_BY_REASON = (
    ('herd', r'herd (?:size|production) not stated'),
    ('perkg', r'per kg of|whole herd'),
    ('merged', r'more than once|merged flow'),
    ('quality', r'uncertainty|pedigree'),
    ('texts', r'comment|allocation sources|garbled|full stop|text repeated|period of the data|'
              r'included-?activities|house wording|sentence|opening'),
    ('props', r'propert|ecoinvent defaults'),
    ('packaging', r'packaging'),
    ('water', r'water'),
    ('land', r'land |occupation|transformation|cropland'),
    ('amounts', r'litre|price|EUR2005|production volume|NPK|multinutrient fertiliser'),
    ('emissions', r'Multinutrient|OLCA|emission|nitrate|nitrous|carbon of urea|pesticide|'
                  r'parasite|herbicide|manure'),
    ('names', r'name|SimaPro|misspelled|geography|compartment|renamed'),
    ('meta', r'template|normalisation|^missing|unexpected value|meta columns|value filled|'
             r'reference amount'),
)
_EMISSION_FLOW_RE = re.compile(r'Methane|Dinitrogen|Ammonia|Nitrogen oxides|Carbon dioxide|'
                               r'Phosphate|Phosphorus|Nitrate|Abamectin|Avermectin|Atrazine', re.I)
_META_TEXTS = ('generalComment', 'geographyComment', 'includedActivitiesStart',
               'includedActivitiesEnd', 'modellingAndValidation_extrapolations',
               'modellingAndValidation_samplingProcedure', 'allocationComment',
               'technologyComment', 'timePeriodComment')
# Who did a change is not the review's to say.
_PERSON_RE = re.compile(r'\s*--\s*(?:your answer|your edit|hand edit)\s*$', re.I)
_PERSON_WORDS = (('kept answer retired: your edit wins',
                  'an earlier answer replaced by the correction in the workbook'),
                 ('your edit in the workbook', 'corrected in the workbook'),
                 ('as the product you renamed', 'with the renamed product'))


def _personless(text: str) -> str:
    text = _PERSON_RE.sub('', str(text or ''))
    for old, new in _PERSON_WORDS:
        text = text.replace(old, new)
    return text


def change_group(field: str, new: str, reason: str) -> str:
    """The group (CHANGE_GROUPS) of one Changes Applied row."""
    field, new, reason = str(field or ''), str(new or ''), str(reason or '')
    if '(deleted)' in field or new.strip() == '(deleted)' or re.search(r' row .* deleted$', field):
        flow = re.search(r'"([^":#]+)', field)
        if not flow or not re.search(r'water|avermectin', flow.group(1), re.I):
            return 'deleted'
    if 'your edit' not in reason:
        for group, pattern in _BY_REASON:
            if re.search(pattern, reason, re.I):
                return group
    # Corrected in the workbook: by the field and the flow.
    flow = (re.search(r'"([^":#]+)', field) or re.search(r'^\w+:\s*([^:]+)', field))
    flow = flow.group(1).strip() if flow else ''
    column = field.rsplit(':', 1)[-1].strip()
    if field.startswith('properties'):
        return 'props'
    if field.startswith('meta'):
        return 'texts' if column in _META_TEXTS else 'meta'
    if re.search(r'reliability|completeness|Correlation|uncertainty|variance', column):
        return 'quality'
    if re.search(r'^Water', flow):
        return 'water'
    if re.search(r'Occupation|Transformation', flow):
        return 'land'
    if 'packaging' in flow:
        return 'packaging'
    if column == 'comment':
        return 'texts'
    if column in ('name', 'subcompartment', 'compartment', 'unitName', 'geography'):
        return 'names'
    if _EMISSION_FLOW_RE.search(flow):
        return 'emissions'
    if column.startswith('PV_') or column in ('mathematicalRelation', 'variableName')             or re.search(r'fertiliser|amount', field):
        return 'amounts'
    return 'other'


def _item_and_part(field: str) -> tuple:
    """(the flow or field changed, what of it) from a Field / Exchange cell:
    'exchanges: Methane #1: amount' -> ('Methane', 'amount')."""
    field = str(field or '')
    added = re.search(r'^(\w+) row "([^":#]+?)\s*(?:::[^"]*)?(?:#\d+)?"\s+(added|deleted)', field)
    if added:
        return added.group(2).strip(), f'{added.group(1)} rows {added.group(3)}'
    dotted = re.match(r'^(\w+)\.(\w+)\s*::\s*(.+?)(?:\s*\(.*\))?$', field)
    if dotted:
        return dotted.group(3).strip(), dotted.group(2)
    colon = re.match(r'^(\w+):\s*(.+?)(?:\s*#\d+)?(?::\s*(\w+))?$', field)
    if colon:
        return colon.group(2).strip(), colon.group(3) or colon.group(1)
    meta = re.match(r'^(?:meta\.)?(\w+)$', field)
    return (field, 'metadata') if meta else (field, '')


# Lines of old and new values a grouped row shows; the hidden log keeps all.
_CHANGE_LINES = 60


def _clip(text, limit: int = 160) -> str:
    text = re.sub(r'\s+', ' ', '' if text is None else str(text)).strip()
    return text if len(text) <= limit else text[:limit - 1] + '…'


def group_changes(ws, start: int = 2) -> None:
    """
    Changes Applied grouped: one row per dataset, kind of correction and field
    -- the amounts of 37 exchanges converted per kg are one row, its flows
    listed with their old and new values -- in the order of CHANGE_GROUPS,
    the reason its group's sentence.  Every row visible; the hidden log keeps
    each change on its own.  `start`: the first row to group -- the rows
    just appended (append_changes); those above are grouped already.
    """
    for merged in list(ws.merged_cells.ranges):
        ws.unmerge_cells(str(merged))
    for index in list(ws.row_dimensions):
        ws.row_dimensions[index].hidden = False
        ws.row_dimensions[index].outline_level = 0
    drop_checklist_column(ws)
    # Dataset, Field / Exchange, Old value, New value, Reason.
    rows = [[c.value for c in row][:5] for row in ws.iter_rows(min_row=start)]
    rows = [r + [None] * (5 - len(r)) for r in rows
            if any(v not in (None, '') for v in r) and not str(r[0] or '').startswith(_GROUP_MARK)]
    for r in rows:
        r[3] = _personless(r[3]) if isinstance(r[3], str) else r[3]
        r[4] = _personless(r[4])
    # The same change logged by several runs: once.
    rows = list({tuple('' if v is None else str(v) for v in r[:4]): r for r in rows}.values())
    order = {g: i for i, (g, _) in enumerate(CHANGE_GROUPS)}
    group_of_text = {text: g for g, text in CHANGE_GROUPS}
    combined = collections.OrderedDict()
    for r in rows:
        # A row grouped before (its reason a group's sentence) stays as it is.
        done = group_of_text.get(r[4])
        group = done or change_group(r[1], r[3], r[4])
        combined.setdefault((order[group], str(r[0] or ''), group, bool(done)), []).append(r)
    if ws.max_row >= start:
        ws.delete_rows(start, ws.max_row - start + 1)
    for (_, dataset, group, done), members in sorted(combined.items(), key=lambda kv: kv[0][:2]):
        sentence = _GROUP_TEXT[group]
        if done:
            for r in members:
                ws.append(r)
            continue
        if len(members) == 1:
            r = members[0]
            ws.append([dataset, r[1], r[2], r[3], sentence])
            continue
        labelled = []
        for r in members:
            item, part = _item_and_part(r[1])
            labelled.append((f'{item} ({part})' if part and part not in item else item, r))
        items = list(dict.fromkeys(_item_and_part(r[1])[0] for r in members))
        shown = labelled[:_CHANGE_LINES]
        more = (f'\n… and {len(labelled) - _CHANGE_LINES} more' if len(labelled) > _CHANGE_LINES
                else '')
        ws.append([dataset,
                   f'{len(members)} changes: ' + '; '.join(items),
                   '\n'.join(f'{label}: {_clip(r[2], 100)}' for label, r in shown) + more,
                   '\n'.join(f'{label}: {_clip(r[3], 100)}' for label, r in shown) + more,
                   sentence])
    # The skill's colours: the old value red, the new one green.
    old_fill, new_fill = fill('FCE5CD'), fill('D9EAD3')
    for row in ws.iter_rows(min_row=start):
        for cell in row:
            cell.alignment = WRAP
        row[2].fill, row[3].fill = old_fill, new_fill
    for letter, width in zip('ABCDE', (22, 30, 40, 40, 40)):
        ws.column_dimensions[letter].width = width


def drop_checklist_column(ws) -> None:
    """Changes Applied without its Checklist row column (the reviewer's
    layout): the skill writes it, the review does not show it."""
    header = [c.value for c in ws[1]]
    if 'Checklist row' in header:
        ws.delete_cols(header.index('Checklist row') + 1)


def corrections_done(ws) -> list:
    """The corrections the email lists: the groups of Changes Applied, in its
    words and order, each with its number of changes -- so the email says
    nothing the workbook does not show."""
    header = [c.value for c in ws[1]]
    reason_at = header.index('Reason') if 'Reason' in header else len(header) - 1
    counts = collections.Counter()
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(v not in (None, '') for v in row) or str(row[0] or '').startswith(_GROUP_MARK):
            continue
        reason = _personless(row[reason_at])
        group = (next((g for g, text in CHANGE_GROUPS if reason == text), None)
                 or change_group(row[1], row[3], reason))
        listed = re.match(r'(\d+) changes:', str(row[1] or ''))
        counts[group] += int(listed.group(1)) if listed else 1
    return [f'{text[:-1]} ({counts[g]} change{"s" if counts[g] > 1 else ""}).'
            for g, text in CHANGE_GROUPS if counts[g]]


def email_path(project: str) -> str:
    """<project> email.txt, beside the review workbook."""
    return os.path.join(os.path.dirname(review_path(project)), f'{project} email.txt')


def write_email(project: str, lines) -> str:
    """The message to the data provider as a text file (rebuilt on every run)."""
    path = email_path(project)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines).rstrip() + '\n')
    return path


# ── The two sheets a reader gets ────────────────────────────────────────────
# Action_list: one short question per open point.  Changes Applied: one
# sentence per correction (review_summary.py), the change-by-change record
# hidden behind it (CHANGES_DETAIL).  A text edited in the workbook is kept on
# the next run: each row holds the text it was given in a hidden column, and
# a visible text that differs from it was edited.  A Changes Applied list
# written by hand (its rows without a key) is kept as a whole.
# The layout of a technical review as the team sends it (the polyester review,
# 2026-08-28): the request, the datasets it concerns, the provider's response
# -- the answer the next run applies -- and ecoinvent's.
QUESTION_COLUMNS = ('#', 'feedback_ecoinvent', 'impacted_datasets', 'response_data_provider',
                    'ecoinvent_response')
QUESTION_HIDDEN = ('topic', 'question_generated', 'Proposed answer', 'choices', 'how_to_fix',
                   'current_value', 'keys', 'Area', 'Issue', 'Item', 'Detail', 'Checklist check',
                   'combined')
# A row asking once what several points ask each ('the production volume of
# all reference products'): its reply is read by the reviewer, never fanned
# out to every point -- each needs its own value, given in the review window.
COMBINED_HOW = 'One value per item: give each in the review window.'
CORRECTION_COLUMNS = ('#', 'correction', 'impacted_datasets')
CORRECTION_HIDDEN = ('key', 'generated')


def _previous_texts(path: str) -> dict:
    """The texts the review held: 'questions', the feedback rows [{keys,
    shown, given, reply, answer, datasets}], and 'corrections' [(datasets,
    shown, key, given)]."""
    out = {'questions': [], 'corrections': []}
    if not os.path.isfile(path):
        return out
    try:
        wb = load_workbook(path, read_only=True)
    except Exception:
        return out

    def rows(*names):
        name = next((n for n in names if n in wb.sheetnames), None)
        if not name:
            return []
        values = list(wb[name].iter_rows(values_only=True))
        if not values:
            return []
        header = [str(v) if v is not None else '' for v in values[0]]
        return [dict(zip(header, v)) for v in values[1:]]
    for r in rows(ACTION_SHEET, OLD_ACTION_SHEET):
        shown = _text(r.get('feedback_ecoinvent') or r.get('Question'))
        if shown:
            out['questions'].append({
                'keys': _cell_keys(r.get('keys')), 'shown': shown,
                'given': _text(r.get('question_generated')),
                'reply': _text(r.get('ecoinvent_response')),
                'answer': r.get('response_data_provider') or r.get('Answer') or r.get('your_fix'),
                'datasets': _text(r.get('impacted_datasets') or r.get('Dataset'))})
    for r in rows(CHANGES_SHEET):
        text = _text(r.get('correction') or r.get('Correction'))
        if text:
            out['corrections'].append((_text(r.get('impacted_datasets') or r.get('Dataset')),
                                       text, _text(r.get('key')), _text(r.get('generated'))))
    wb.close()
    return out


def datasets_text(names: list, all_names: list) -> str:
    """The datasets a row concerns: their names, one per line, in the order of
    the review's datasets -- never "all datasets" (user, 2026-10-23)."""
    names = set(n for n in names if n)
    return '\n'.join([n for n in all_names if n in names] + sorted(names - set(all_names)))


# Rows as high as their text: Excel does not size a row to the wrapped text of
# an openpyxl workbook, so the height is set from the text -- its lines at the
# column's width (about one character per width unit at Calibri 11), 15
# points a line, at most Excel's 409.
def fit_rows(ws, columns) -> None:
    """Each row of `ws` (from row 2) as high as its text in `columns`."""
    import math
    widths = {c: (ws.column_dimensions[c].width or 10) for c in columns}
    for row in range(2, ws.max_row + 1):
        lines = 1
        for c in columns:
            text = ws[f'{c}{row}'].value
            if text in (None, ''):
                continue
            chars = max(1, int(widths[c] * 1.1) - 1)
            lines = max(lines, sum(max(1, math.ceil(len(part) / chars))
                                   for part in str(text).split('\n')))
        ws.row_dimensions[row].height = min(409, 15 * lines + 3)


def write_questions(wb, actions: list, all_names: list, previous: dict, check_text) -> list:
    """The feedback sheet: one row per open point, its request short and plain.
    What the reviewer did in the sheet stays: a request reworded (its text
    differs from the one the review gave it), rows merged into one (the row
    holds the keys of several open points), a row added by hand (no key).
    Returns [(number, datasets, request)] as written."""
    import provider_message
    before = previous['questions']

    def owner(keys):
        mine = set(keys)
        return next((p for p in before if mine and p['keys'] and mine <= set(p['keys'])), None)
    # A workbook of several activities: a point of one of them names it, not
    # the workbook (Olive,TN's olive_datasets_TN_new holds four).
    held = collections.defaultdict(set)
    for a in actions:
        if len(a['names']) == 1 and _text(a['finding'].activity):
            held[a['names'][0]].update(a.get('activities') or [_text(a['finding'].activity)])
    # Points of one kind asked once, as a reviewer writes them: 'the
    # production volume of all reference products', not one row per product.
    by_kind = collections.OrderedDict()
    for a in actions:
        by_kind.setdefault(a['issue'], []).append(a)
    asked_once = {kind: (asked, group) for kind, group in by_kind.items()
                  for asked in [provider_message.combined_request(kind, group)] if asked}
    grouped, done = [], set()
    for a in actions:
        if a['issue'] not in asked_once:
            grouped.append(a)
            continue
        if a['issue'] in done:
            continue
        done.add(a['issue'])
        asked, group = asked_once[a['issue']]
        keys = [k for g in group for k in _cell_keys(dict(zip(INPUT_COLUMNS, g['inputs'])).get('keys'))]
        grouped.append({**a, 'combined': asked,
                        'names': sorted({n for g in group for n in g['names']}),
                        'activities': sorted({x for g in group for x in (g.get('activities') or [])}),
                        'inputs': ['', '', '', COMBINED_HOW, '', '\n'.join(dict.fromkeys(keys))],
                        'rows': [r for g in group for r in g['rows']]})
    actions = grouped
    several = {label for label, acts in held.items() if len(acts) > 1 and label not in acts}
    rows, written, used, same = [], [], set(), {}
    for a in actions:
        inputs = dict(zip(INPUT_COLUMNS, a['inputs']))
        keys = _cell_keys(inputs.get('keys'))
        # What only the reviewer settles (spelling, Master Data's own values,
        # a crop family without a profile) is not asked of the provider.
        if provider_message._internal(str(a['issue'])) and not getattr(a['finding'], 'origin', ''):
            continue
        topic, given = a.get('combined') or provider_message.question(
            {'issue': a['issue'], 'finding': a['finding'], 'datasets': a['names']})
        if not _text(given):
            continue
        given = provider_message.feedback_text(topic, given)
        names = (a.get('activities') or a['names']) if len(a['names']) == 1 \
            and a['names'][0] in several else a['names']
        text, reply, datasets = given, '', datasets_text(names, all_names)
        answer = inputs.get('your_fix')
        p = owner(keys)
        if p is not None and id(p) in used:
            continue                            # merged into a row already written
        edited = p is not None and bool(p['shown']) and p['shown'] != p['given']
        if p is not None:
            used.add(id(p))
            reply, answer = p['reply'], answer or p['answer']
            if edited:
                text = p['shown']
            if len(p['keys']) > len(keys):      # rows merged into one
                keys, datasets = p['keys'], p['datasets'] or datasets
        # The same request, for the same current value and proposed answer:
        # one row for all its datasets, as a reviewer writes it.
        twin = (given, _text(inputs.get('proposed_fix')), _text(inputs.get('choices')),
                _text(inputs.get('current_value')))
        if not edited and twin in same:
            row = rows[same[twin]]
            row[1] = '\n'.join(dict.fromkeys(row[1].split('\n') + datasets.split('\n')))
            row[10] = '\n'.join(dict.fromkeys(row[10].split('\n') + keys))
            row[2] = row[2] or answer
            row[3] = row[3] or reply
            continue
        if not edited:
            same[twin] = len(rows)
        rows.append([text, datasets, answer, reply,
                     topic, given, inputs.get('proposed_fix'), inputs.get('choices'),
                     inputs.get('how_to_fix'), inputs.get('current_value'), '\n'.join(keys),
                     a['area'], a['issue'], a['item'], a['detail'],
                     '\n'.join(dict.fromkeys(f'• {check_text(t, n)}' for t, n in a['rows'])),
                     'yes' if a.get('combined') else ''])
    # Rows written by hand: kept, after the review's own.
    for p in before:
        if not p['keys']:
            rows.append([p['shown'], p['datasets'], p['answer'], p['reply'], '', 'written by hand',
                         '', '', '', '', '', '', '', '', '', '', ''])
    rows = [[number] + r for number, r in enumerate(rows, 1)]
    written = [(r[0], r[2], r[1]) for r in rows]
    header = list(QUESTION_COLUMNS + QUESTION_HIDDEN)
    ws = _sheet(wb, ACTION_SHEET, header,
                [[('' if v is None else v) for v in r] for r in rows],
                [5, 90, 40, 45, 45] + [30] * len(QUESTION_HIDDEN),
                input_columns=('response_data_provider',), freeze='B2')
    for name in QUESTION_HIDDEN:
        ws.column_dimensions[get_column_letter(header.index(name) + 1)].hidden = True
    ws.auto_filter.ref = f'A1:{get_column_letter(len(QUESTION_COLUMNS))}{ws.max_row}'
    fit_rows(ws, [get_column_letter(i) for i in range(1, len(QUESTION_COLUMNS) + 1)])
    return written


def write_corrections(wb, project: str, datasets: list, labels: dict, history,
                      previous: dict) -> list:
    """Changes Applied: the corrections in a few sentences per dataset.
    Returns [(datasets, sentence)] as written."""
    import review_summary
    all_names = [labels.get(d, d) for d in datasets]
    by_hand = [c for c in previous['corrections'] if not c[2]]
    rows = []
    if by_hand:
        rows = [(names, text, '', '') for names, text, _key, _given in by_hand]
    else:
        edited = {(d, k): text for d, text, k, given in previous['corrections']
                  if k and text != given}
        for dataset in datasets:
            label = labels.get(dataset, dataset)
            for key, given in review_summary.corrections_keyed(project, dataset, history):
                rows.append((label, edited.get((label, key), given), key, given))
        # The same sentence for every dataset: one row, naming them all.
        same = collections.Counter(text for _d, text, _k, _g in rows)
        merged, seen = [], set()
        for d, text, key, given in rows:
            if same[text] == len(all_names) > 1:
                if text in seen:
                    continue
                seen.add(text)
                d = datasets_text(all_names, all_names)
            merged.append((d, text, key, given))
        rows = merged
    if CHANGES_SHEET in wb.sheetnames:
        del wb[CHANGES_SHEET]
    header = list(CORRECTION_COLUMNS + CORRECTION_HIDDEN)
    ws = _sheet(wb, CHANGES_SHEET, header,
                [[i, text, d, key, given] for i, (d, text, key, given) in enumerate(rows, 1)],
                [5, 110, 40, 20, 20], freeze='B2')
    for name in CORRECTION_HIDDEN:
        ws.column_dimensions[get_column_letter(header.index(name) + 1)].hidden = True
    ws.auto_filter.ref = f'A1:{get_column_letter(len(CORRECTION_COLUMNS))}{ws.max_row}'
    fit_rows(ws, [get_column_letter(i) for i in range(1, len(CORRECTION_COLUMNS) + 1)])
    return [(d, text) for d, text, _k, _g in rows]


def _fold_deleted(wb, project: str, labels: dict) -> int:
    """What any step removed from the datasets, as Changes Applied rows: the
    content in Old value, "(deleted)" as New value, why in Reason (which step
    removed it is the pipeline's to know: the deletion log keeps it).
    Returns how many."""
    from config_new_datasets import read_deletions
    entries = read_deletions(_model().meta_output_dir(project, create=False))
    ws = wb[CHANGES_DETAIL if CHANGES_DETAIL in wb.sheetnames else CHANGES_SHEET]
    drop_checklist_column(ws)
    for e in entries:
        ws.append([labels.get(e.get('dataset'), os.path.splitext(str(e.get('dataset', '')))[0]),
                   f"{e.get('sheet', '')} (deleted)", str(e.get('deleted', '')), '(deleted)',
                   str(e.get('reason', ''))])
    return len(entries)


def write_review(project: str, findings: list, corrections: list = (),
                 committed: list = (), applied: dict | None = None,
                 answers: dict | None = None) -> str:
    """
    Write the project's one review workbook, in the skills' format.  Returns
    its path.  The written verdict is its first sheet; no separate file.

    findings     every finding of the project's datasets (this scan)
    corrections  the cell changes the model makes (proposed)
    committed    the corrections saved this run      -> Changes Applied
    applied      {key: (description, dataset)} written this run (answers,
                 automatic exchange fixes)            -> Changes Applied
    answers      the typed answers this run applied (to credit them as yours)
    """
    import consolidate_reviews as skill

    model = _model()
    findings = [f for f in findings if f.severity != model.MINOR]
    typed, applies = _typed_before(project)
    per_dataset = key_answers(project)        # read before the workbook is rewritten
    history = _history(project)
    decision_rows = settle_decisions(decisions(project), applied, answers)
    new_changes = _only_new(history, _change_rows(committed, applied, answers))
    register = _update_register(_register(project), committed, applied, answers,
                                corrections, applies)
    if new_changes:
        history = pd.concat([history, pd.DataFrame(new_changes)], ignore_index=True)
    listed = _reported_history(history)        # what the review reports of it

    datasets = sorted({f.dataset for f in findings if f.dataset}
                      | {c['dataset'] for c in corrections if c.get('dataset')})
    labels = dataset_labels(datasets, findings)
    activity = {}
    for f in findings:
        if f.dataset and f.activity:
            activity.setdefault(f.dataset, f.activity)

    # ── One Specific items row per distinct error ───────────────────────────
    # The skill groups hotspots by (item, issue).  The model's groups are
    # finer -- the same issue with a different current value is a different
    # error, and a dataset's own figure (a yield) is answered per dataset --
    # so the item is named apart where a group would otherwise merge.
    groups = group_findings(findings)
    by_name = collections.Counter((_item_name(g['column']), g['kind']) for g in groups)
    actions = []                           # one Action_list row per distinct error
    hotspots = collections.defaultdict(list)
    flow_checks = collections.defaultdict(list)
    for number, group in enumerate(groups, 1):
        lines = ([group['findings']] if group['shared'] else
                 [[f] for f in group['findings']])
        for line, members in enumerate(lines, 1):
            item = _item_name(group['column'])
            own = sorted({labels[f.dataset] for f in members if f.dataset in labels})
            if not group['shared'] or by_name[(item, group['kind'])] > 1:
                item = f'{item} ({"; ".join(own)})'
            sample = members[0]
            keys = [model.finding_key(f) for f in members]
            detail = [str(sample.note).strip()] if str(sample.note or '').strip() else []
            detail.append(f'Now: {str(group["found"])[:400]}')
            if str(sample.expected or '').strip() and sample.expected != sample.proposal:
                detail.append(f'Expected: {str(sample.expected)[:400]}')
            actions.append({
                '#': str(number) if len(lines) == 1 else f'{number}-{line}',
                'severity': group['severity'], 'area': area_of(sample),
                'issue': group['kind'], 'item': item, 'detail': '\n'.join(detail),
                'datasets': _compact(own), 'n': len(own), 'names': own, 'finding': sample,
                'activities': sorted({_text(f.activity) for f in members if _text(f.activity)}),
                'rows': list(dict.fromkeys(cell for f in members for cell in finding_rows(f))),
                'inputs': [sample.proposal, model.render_choices(sample),
                           next((typed[k] for k in keys if k in typed), ''),
                           model.how_to_fix(sample), str(group['found'])[:500], '\n'.join(keys)]})
            for f in members:
                hotspots[f.dataset].append({
                    'exchange_name': item, 'issue': group['kind'],
                    'checklist_row': f.checklist_row, 'expected': str(f.expected)[:500],
                    'actual': str(f.found)[:500], 'note': str(f.note)[:1500],
                    'severity': severity_of(f) or group['severity']})
                if str(f.column).startswith(('exchange:', 'exchange placement:')):
                    flow_checks[f.dataset].append({
                        'flow_name': _item_name(f.column), 'check': group['kind'],
                        'result': 'FAIL', 'fixable': bool(f.proposal and not f.options),
                        'comment': f'{str(f.found)[:300]} -- {str(f.note)[:600]}'})

    # ── Every checklist row, per dataset (coverage, as the skills require) ─
    covered = {cell for text in MODEL_CHECKED_ROWS for cell in parse_checklist_rows(text)}
    per_row = collections.defaultdict(list)          # (dataset, cell) -> findings
    for f in findings:
        for cell in finding_rows(f):
            per_row[(f.dataset, cell)].append(f)
    decision_of = {'Critical': 'BLOCKING', 'Medium': 'ACCEPTABLE_FOR_NOW', 'Decision': 'DECISION'}

    def entry(dataset, cell):
        hits = per_row.get((dataset, cell), [])
        open_ = [f for f in hits if severity_of(f) and severity_of(f) != 'Verify']
        if open_:
            severity = min((severity_of(f) for f in open_), key=lambda s: SEV_ORDER[s])
            text = '; '.join(dict.fromkeys(f'{f.kind} ({_item_name(f.column)})' for f in open_))
            return {'status': 'FAIL', 'comment': f'FAIL: {text}'[:1500],
                    'decision': decision_of.get(severity), 'severity': severity}
        verify = [f for f in hits if severity_of(f) == 'Verify']
        if verify:
            return {'status': 'INFO', 'comment': 'Verify: ' + '; '.join(
                dict.fromkeys(f.kind for f in verify))[:1500]}
        fixed = [f for f in hits if f.fixed]
        if fixed:
            return {'status': 'CORRECTED', 'comment': 'CORRECTED: ' + '; '.join(
                dict.fromkeys(f.kind for f in fixed))[:1500]}
        if cell in covered or any(f.severity == 'PASS' for f in hits):
            return {'status': 'OK', 'comment': 'OK -- checked by the model'}
        return {'status': 'INFO', 'comment': 'not checked by the model -- needs a reviewer'}

    checklist = _checklist_rows()
    results = []
    for dataset in datasets:
        log = listed[listed['dataset'].astype(str) == dataset] if not listed.empty else listed
        results.append({
            # The verdict reads "<label> = <dataset_name>": the dataset's name,
            # then the file it is in.
            'dataset_name': dataset, 'dataset_label': labels[dataset],
            'Checks': {str(n): entry(dataset, ('Checks', n)) for t, n in checklist if t == 'Checks'},
            'agri related checks': {str(n): entry(dataset, ('agri', n))
                                    for t, n in checklist if t == 'agri'},
            'hotspots': hotspots.get(dataset, []),
            'flow_checks': flow_checks.get(dataset, []),
            'changes': [dict(zip(('field', 'old_value', 'new_value', 'reason'),
                                 _skill_change(row, labels)[1:]))
                        for _, row in log.iterrows()],
        })

    # 'full': the datasets by name (dataset_label), not D1..Dn.
    data = skill.build(results, CHECKLIST_FILE, 'full')
    path = review_path(project)
    # The texts the review held, so that one edited in the workbook stays.
    previous = _previous_texts(path)
    skill.write_workbook(data, _writing_path(path))   # built aside, swapped in when whole

    # ── The additions: answer columns, Corrections, All findings, the log ──
    wb = load_workbook(_writing_path(path))
    # The skill's change-by-change list: the hidden record behind the
    # corrections Changes Applied states in sentences (write_corrections).
    if CHANGES_SHEET in wb.sheetnames:
        wb[CHANGES_SHEET].title = CHANGES_DETAIL
        drop_checklist_column(wb[CHANGES_DETAIL])
    # The overview's "Source file" is the workbook itself (the skill puts the
    # label there, which is now the dataset's name).
    ws = wb['Activities overview']
    header = [c.value for c in ws[1]]
    by_name = {name: dataset for dataset, name in labels.items()}
    for r in range(2, ws.max_row + 1):
        name = ws.cell(r, header.index('Label') + 1).value
        dataset = by_name.get(name, name)
        ws.cell(r, header.index('Activity name') + 1, activity.get(dataset, name))
        ws.cell(r, header.index('Source file') + 1, dataset)
    ws.column_dimensions[get_column_letter(header.index('Label') + 1)].width = 50

    # The checks themselves, not row numbers: "Checks row 76" or
    # "76-78 (Checks) / 17 (agri)" means nothing without the checklist open.
    texts = skill.load_checklist_text(CHECKLIST_FILE)     # {(sheet, row): (area, check)}
    sheet_of = {'Checks': 'Checks', 'agri': 'agri related checks',
                'livestock': 'livestock related checks'}

    def check_text(tag, number):
        area, check = texts.get((sheet_of[tag], number), ('', ''))
        topic = area.split(' / ')[-1].strip() if area else ''
        return f'{topic}: {check}' if topic and check else check or f'{tag} row {number}'

    # The skill's per-checklist-item list and its checklist matrix repeat the
    # Action_list item by item: the Action_list is the livestock skill's, one
    # row per distinct error, and the only one written (SHEET_ORDER).
    for name in (ACTION_SHEET, OLD_ACTION_SHEET, 'Checklist status') + OLD_SHEETS:
        if name in wb.sheetnames:
            del wb[name]
    ws = wb['Verdict']
    for r in range(1, ws.max_row + 1):
        line = ws.cell(r, 1).value
        if isinstance(line, str):
            line = re.sub(r'\b(?:Checks|agri) row \d+(?::| —) ', '', line)
            line = line.replace('Specific items', ACTION_SHEET)
            ws.cell(r, 1, line)

    # The open points, one short question each (write_questions).
    questions = write_questions(wb, actions, sorted(labels.values()), previous, check_text)

    # What was deleted is a change like any other: in Changes Applied.
    deleted_count = _fold_deleted(wb, project, labels)
    _write_register_sheet(wb, register)
    _write_decisions_sheet(wb, decision_rows)
    # The corrections, a few sentences per dataset (write_corrections).
    corrections = write_corrections(wb, project, datasets, labels, history, previous)

    ws = _sheet(wb, LOG_SHEET, list(LOG_COLUMNS),
                history.reindex(columns=list(LOG_COLUMNS)).fillna('').astype(str).values.tolist(),
                [19, 50, 30, 34, 50, 50, 18])
    ws.sheet_state = 'hidden'

    # How to answer, at the end of the verdict.
    ws = wb['Verdict']
    ws.append([''])
    ws.append(['How to answer: type in the yellow Answer column of the Action_list (one '
               'answer covers every dataset on the row; a number picks from `choices`; "yes" '
               'takes the proposed answer). Decisions are rows of the Action_list too: pick a '
               f'choice, or type "{model.DECISION_TO_PROVIDER}" to put the point in the message '
               'to the provider. Then re-check (or run the pipeline) and the answers are '
               'applied; each one is logged in Changes Applied, which lists everything done to '
               'these datasets. A correction of the model is refused in the review window.'])
    ws.cell(ws.max_row, 1).font = BOLD
    ws.cell(ws.max_row, 1).alignment = WRAP
    ws.append([f'Deleted: {deleted_count} item(s) were removed from these datasets by the model '
               f'or the calculators -- every one is listed, with its content, in Changes '
               f'Applied.' if deleted_count else 'Deleted: nothing was removed from these datasets.'])
    ws.cell(ws.max_row, 1).font = BOLD
    ws.cell(ws.max_row, 1).alignment = WRAP

    # The message to the data provider, on top of the verdict: what was
    # corrected and what is still needed, ready to copy into an email.
    import provider_message
    message = provider_message.email(project, sorted(labels.values()), corrections, questions)
    # The email as a text file beside the review, ready to send.
    write_email(project, message)
    # One cell, so it is copied in one go.
    ws = wb['Verdict']
    ws.insert_rows(1, amount=4)
    ws.cell(1, 1, '# Message to the data provider -- copy the cell below into an email '
                  '(rebuilt on every run)').font = BOLD
    cell = ws.cell(2, 1, '\n'.join(message))
    cell.alignment = WRAP
    # Tall enough to read it whole: its lines as wrapped at the column's width
    # (Excel allows a row at most 409 points).
    width = int(ws.column_dimensions['A'].width or 100)
    shown = sum(max(1, -(-len(line) // width)) for line in message)
    ws.row_dimensions[2].height = min(409, 15 * shown)
    ws.cell(3, 1, '─' * 60)

    # The per-dataset answers still to apply -- with the answers that set a
    # dataset's own values (amounts, properties, a unit, a yield), kept to be
    # applied again on every run: a full run starts the dataset afresh from its
    # input (model.answer_lasts).  apply = no in Corrections stops one: it is
    # then not applied, and so not kept.
    open_keys = {model.finding_key(f) for f in findings if severity_of(f)}
    lasting = {k: str(v) for k, v in (answers or {}).items()
               if k in (applied or {}) and model.answer_lasts(k)}
    # The answers kept before stay kept -- the dataset reading as answered
    # does not make one less of an answer -- unless set to apply = no.
    rejected = rejected_keys(project)
    kept = {k: v for k, v in per_dataset.items() if model.answer_lasts(k) and k not in rejected}
    # An answer that would undo an edit of yours in the workbook is retired
    # (your_edits.py): your edit wins.
    retired = model.your_edits.retired(project)
    _write_answers_sheet(wb, {k: v for k, v in
                              {**{k: v for k, v in per_dataset.items() if k in open_keys},
                               **kept, **lasting}.items() if k not in retired})
    model.your_edits.flush(wb, project)

    # Only the review a reader gets (SHEET_ORDER), with its bookkeeping hidden.
    for ws in list(wb.worksheets):
        if ws.title in HIDDEN_SHEETS:
            ws.sheet_state = 'hidden'
        elif ws.title not in SHEET_ORDER:
            del wb[ws.title]
    # The skill's look: its sheet order, white-on-blue headers.
    for index, name in enumerate(n for n in SHEET_ORDER if n in wb.sheetnames):
        wb.move_sheet(name, offset=index - wb.sheetnames.index(name))
    # Excel opens on the first sheet: the Action_list, not a hidden one.
    wb.active = wb.sheetnames.index(ACTION_SHEET)
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == ACTION_SHEET
    for ws in wb.worksheets:
        if ws.sheet_state == 'visible' and ws.title != 'Verdict':
            _style_header(ws)
    # The checklist's abbreviation, spelled out wherever its text is shown.
    for name in (ACTION_SHEET,):
        if name in wb.sheetnames:
            for row in wb[name].iter_rows():
                for cell in row:
                    if isinstance(cell.value, str) and _MD_RE.search(cell.value):
                        cell.value = _MD_RE.sub(MD_SPELLED_OUT, cell.value)
    wb.active = 0
    _save_atomically(wb, path)
    # The same review as a page, beside the workbook: <project> review.html.
    import review_html
    review_html.refresh(project, path)
    return path
