"""
Your edits in the output workbooks win.

A re-check works on output/<project>/ as you left it.  What you changed there
since the pipeline last wrote it -- a value, a name, a comment, a row deleted
or added -- is your correction, and the pipeline does not undo it:

  * an answer kept in the review (applied again on every run) that would
    change a cell you edited, or bring back a row you deleted, is retired --
    not applied again, and taken out of the review's kept answers;
  * a correction the pipeline makes on its own to a cell you edited is
    undone at the end of the run -- on this run and every later one: your
    value is kept in the review (_your_edits) and wins until you edit the
    cell again;
  * each edit is logged once in Changes Applied, by "your edit".

What the pipeline last wrote is kept per dataset in the review workbook's
hidden _written sheet: every row of the meta, exchanges, properties and
parameters sheets, by a key that names the row (its activity, flow and
compartment, or product and property) rather than its position, so deleting
a row does not make every row below it look edited.  A row you renamed
("milk" to "goat milk") is recognised as the same row when most of its other
cells are unchanged.

Only a re-check looks for new edits (meta_model_new --your-edits): a full run
starts from the input, and every difference would look like yours.  The
edits already kept are enforced on every run.
"""

import os
import re
import json
from datetime import datetime

import pandas as pd

SHEETS = ('meta', 'exchanges', 'properties', 'parameters')
WRITTEN_SHEET = '_written'
YOURS_SHEET = '_your_edits'
YOURS_COLUMNS = ('dataset', 'sheet', 'key', 'column', 'value', 'before', 'since')
KIND = 'your edit in the workbook'
RETIRED_KIND = 'kept answer retired: your edit wins'
ROW = '(row)'
DELETED = '(deleted)'
_KEY_SEP = ' || '

# What this process wrote and found, until the review workbook is saved:
# project -> dataset -> snapshot / [entries]; project -> retired answer keys.
_PENDING_WRITTEN: dict = {}
_PENDING_YOURS: dict = {}
_RETIRED: dict = {}


def norm(value) -> str:
    """A cell as text that compares equal however it was read: 0.2 and
    '0.2', a blank and NaN."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return '' if pd.isna(value) else f'{float(value):.12g}'
    if isinstance(value, (pd.Timestamp, datetime)) or hasattr(value, 'isoformat'):
        if pd.isna(value):
            return ''
        text = str(pd.Timestamp(value))
    else:
        text = str(value).strip()
    if text.lower() in ('nan', 'nat', 'none'):
        return ''
    if re.fullmatch(r'[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?', text):
        return f'{float(text):.12g}'
    # A date the same whether it was read as a date or as text.
    return re.sub(r'^(\d{4}-\d{2}-\d{2})[ T]00:00:00$', r'\1', text)


def _ident(sheet: str, row) -> str:
    def t(column):
        return norm(row.get(column))
    if sheet == 'exchanges':
        place = f'{t("compartment")} / {t("subcompartment")}' if t('compartment') else ''
        return t('name') + (' :: ' + place if place else '')
    if sheet == 'properties':
        return t('name') + ' :: ' + t('propertyName') if t('name') else ''
    if sheet == 'parameters':
        return t('variableName') or t('name')
    return ''


def row_keys(sheet: str, frame: pd.DataFrame) -> list:
    """The key of each row of a sheet (None for a blank row): activity, what
    the row is, and its number among rows of the same name."""
    keys, seen = [], {}
    for position, (_index, row) in enumerate(frame.iterrows()):
        if sheet == 'meta':
            keys.append(f'#{position + 1}')
            continue
        ident = _ident(sheet, row)
        if not ident:
            keys.append(None)
            continue
        base = norm(row.get('activityName')) + _KEY_SEP + ident
        seen[base] = seen.get(base, 0) + 1
        keys.append(f'{base} #{seen[base]}')
    return keys


def snapshot(sheets: dict) -> dict:
    """{sheet: {row key: {column: text}}} of the sheets a dataset is made of."""
    shot = {}
    for sheet in SHEETS:
        frame = sheets.get(sheet)
        if frame is None or frame.empty:
            continue
        rows = {}
        for key, (_index, row) in zip(row_keys(sheet, frame), frame.iterrows()):
            if key:
                rows[key] = {str(c): norm(v) for c, v in row.items()
                             if norm(v) and not str(c).startswith('Unnamed')}
        shot[sheet] = rows
    return shot


def _describe(key: str) -> str:
    return key.split(_KEY_SEP, 1)[-1]


def _summary(cells: dict) -> str:
    return ', '.join(f'{c} = {v}' for c, v in list(cells.items())[:6])


def diff(before: dict, after: dict) -> list:
    """What changed from one snapshot to the other: [{sheet, key, column,
    before, value}] -- a cell, or a whole row (column ROW): deleted (value
    DELETED) or added (value: its cells as JSON).  A row renamed, with most
    of its other cells the same, is one row with its name changed."""
    changes = []
    for sheet in SHEETS:
        old, new = before.get(sheet, {}), after.get(sheet, {})
        gone = [k for k in old if k not in new]
        came = [k for k in new if k not in old]
        pairs = {}
        # A row renamed: the same group, and most of its cells unchanged.
        candidates = []
        for o in gone:
            for n in came:
                a, b = old[o], new[n]
                if a.get('group', '') != b.get('group', ''):
                    continue
                columns = set(a) | set(b)
                same = sum(a.get(c, '') == b.get(c, '') for c in columns)
                if columns and same / len(columns) >= 0.5:
                    candidates.append((same / len(columns), o, n))
        for _score, o, n in sorted(candidates, reverse=True):
            if o not in pairs and n not in pairs.values():
                pairs[o] = n
        for o, n in [(k, k) for k in old if k in new] + list(pairs.items()):
            a, b = old[o], new[n]
            for column in sorted(set(a) | set(b)):
                if a.get(column, '') != b.get(column, ''):
                    changes.append({'sheet': sheet, 'key': n, 'column': column,
                                    'before': a.get(column, ''), 'value': b.get(column, '')})
        for o in gone:
            if o not in pairs:
                changes.append({'sheet': sheet, 'key': o, 'column': ROW,
                                'before': _summary(old[o]), 'value': DELETED})
        for n in came:
            if n not in pairs.values():
                changes.append({'sheet': sheet, 'key': n, 'column': ROW, 'before': '',
                                'value': json.dumps(new[n], ensure_ascii=False)})
    return changes


def describe(entry: dict) -> str:
    """One edit as a reader names it."""
    where = _describe(entry['key'])
    if entry['column'] == ROW:
        return f'{entry["sheet"]} row "{where}" ' + ('deleted' if entry['value'] == DELETED
                                                     else 'added')
    return f'{entry["sheet"]}: {where}: {entry["column"]}'


# ── What the review keeps ───────────────────────────────────────────────────

def _project_of(path: str):
    """(project, dataset file) of a dataset workbook in output/<project>/."""
    folder, name = os.path.split(os.path.abspath(path))
    from config_new_datasets import META_OUTPUT_DIR
    if os.path.normcase(os.path.dirname(folder)) != os.path.normcase(os.path.abspath(META_OUTPUT_DIR)):
        return None, name
    return os.path.basename(folder), name


def remember(path: str, sheets: dict) -> None:
    """What was just written to (or found in) a dataset workbook: kept as what
    the pipeline last wrote, once the review workbook is saved."""
    project, dataset = _project_of(path)
    if project:
        _PENDING_WRITTEN.setdefault(project, {})[dataset] = snapshot(sheets)


def written(project: str) -> dict:
    """{dataset: snapshot} -- what the pipeline last wrote, this process's
    writes on top of the review workbook's."""
    import review_workbook
    shots = {}
    frame = review_workbook._read_sheet(project, WRITTEN_SHEET)
    for _, row in frame.iterrows():
        dataset, sheet, key = (str(row.get(c, '')) for c in ('dataset', 'sheet', 'key'))
        try:
            cells = json.loads(row.get('cells') or '{}')
        except (TypeError, ValueError):
            continue
        shots.setdefault(dataset, {}).setdefault(sheet, {})[key] = cells
    shots.update(_PENDING_WRITTEN.get(project, {}))
    return shots


def kept_edits(project: str, dataset: str) -> list:
    """The edits of yours the review keeps for a dataset, with those found in
    this process on top (a later edit of a cell replaces the earlier)."""
    import review_workbook
    entries = {}
    frame = review_workbook._read_sheet(project, YOURS_SHEET)
    for _, row in frame.iterrows():
        entry = {c: '' if pd.isna(row.get(c)) else str(row.get(c)) for c in YOURS_COLUMNS}
        if entry['dataset'] == dataset:
            entries[(entry['sheet'], entry['key'], entry['column'])] = entry
    for entry in _PENDING_YOURS.get(project, {}).get(dataset, []):
        entries[(entry['sheet'], entry['key'], entry['column'])] = entry
    return list(entries.values())


def detect(project: str, dataset: str, sheets: dict) -> list:
    """Your edits of a dataset since the pipeline last wrote it, marked new
    and kept for the review.  None when there is no record of what it wrote
    (the first run of a project): nothing can be told apart then."""
    shot = written(project).get(dataset)
    if shot is None:
        return []
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    found = [dict(e, dataset=dataset, since=stamp, new=True) for e in diff(shot, snapshot(sheets))]
    if found:
        _PENDING_YOURS.setdefault(project, {}).setdefault(dataset, []).extend(found)
    return found


def retire(project: str, key: str) -> None:
    _RETIRED.setdefault(project, set()).add(key)


def retired(project: str) -> set:
    return set(_RETIRED.get(project, set()))


def _rows(wb, project: str, sheet: str, columns) -> list:
    """The rows of one of these sheets: from `wb` when it has it, else from
    the review workbook on disk."""
    if sheet in wb.sheetnames:
        return [r for r in wb[sheet].iter_rows(min_row=2, values_only=True) if r and r[0]]
    import review_workbook
    frame = review_workbook._read_sheet(project, sheet)
    if frame.empty:
        return []
    return [tuple(None if pd.isna(row.get(c)) else row.get(c) for c in columns)
            for _, row in frame.iterrows()]


def flush(wb, project: str) -> None:
    """Write what this process wrote and found into the review workbook
    (both sheets hidden), keeping the other datasets' rows as they were."""
    pending_written = _PENDING_WRITTEN.pop(project, {})
    pending_yours = _PENDING_YOURS.pop(project, {})
    retired_now = _RETIRED.pop(project, set())
    # A retired answer leaves the review's kept answers, whoever writes it.
    if retired_now and '_answers' in wb.sheetnames:
        ws = wb['_answers']
        for row in range(ws.max_row, 1, -1):
            if str(ws.cell(row, 1).value or '') in retired_now:
                ws.delete_rows(row)
    if pending_written or WRITTEN_SHEET not in wb.sheetnames:
        # The rows kept before: from this workbook, or from the one on disk
        # when the review is being written afresh.
        rows = [r for r in _rows(wb, project, WRITTEN_SHEET, ('dataset', 'sheet', 'key', 'cells'))
                if r and r[0] not in pending_written]
        if WRITTEN_SHEET in wb.sheetnames:
            del wb[WRITTEN_SHEET]
        for dataset, shot in sorted(pending_written.items()):
            for sheet, keyed in shot.items():
                for key, cells in keyed.items():
                    rows.append((dataset, sheet, key, json.dumps(cells, ensure_ascii=False)))
        ws = wb.create_sheet(WRITTEN_SHEET)
        ws.append(['dataset', 'sheet', 'key', 'cells'])
        for row in rows:
            ws.append(list(row))
        ws.sheet_state = 'hidden'
    if pending_yours or YOURS_SHEET not in wb.sheetnames:
        kept = {}
        for r in _rows(wb, project, YOURS_SHEET, YOURS_COLUMNS):
            entry = dict(zip(YOURS_COLUMNS, ('' if v is None else str(v) for v in r)))
            kept[(entry['dataset'], entry['sheet'], entry['key'], entry['column'])] = entry
        if YOURS_SHEET in wb.sheetnames:
            del wb[YOURS_SHEET]
        for dataset, entries in pending_yours.items():
            for entry in entries:
                kept[(dataset, entry['sheet'], entry['key'], entry['column'])] = \
                    {c: str(entry.get(c, '')) for c in YOURS_COLUMNS}
        ws = wb.create_sheet(YOURS_SHEET)
        ws.append(list(YOURS_COLUMNS))
        for entry in kept.values():
            ws.append([entry[c] for c in YOURS_COLUMNS])
        ws.sheet_state = 'hidden'


# ── Enforcing them ──────────────────────────────────────────────────────────

def _typed(text: str):
    """A kept value back as a cell: a number where it reads as one."""
    if text == '':
        return None
    if re.fullmatch(r'[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?', text):
        return float(text)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        return pd.Timestamp(text)                  # a date typed as text is a date again
    return text


def conflicts(entries: list, before: dict, after: dict) -> list:
    """What a change from `before` to `after` (an answer applied) would do to
    your edits: a cell you edited changed, a row you deleted back, a row you
    added gone.  [description]."""
    if not entries:
        return []
    edited = {(e['sheet'], e['key'], e['column']) for e in entries if e['column'] != ROW}
    deleted = {(e['sheet'], e['key']) for e in entries
               if e['column'] == ROW and e['value'] == DELETED}
    added = {(e['sheet'], e['key']) for e in entries
             if e['column'] == ROW and e['value'] != DELETED}
    clash = []
    for change in diff(snapshot(before), snapshot(after)):
        where = (change['sheet'], change['key'])
        if change['column'] == ROW:
            if change['value'] != DELETED and where in deleted:
                clash.append(f'it brings back the {change["sheet"]} row '
                             f'"{_describe(change["key"])}" you deleted')
            elif change['value'] == DELETED and where in added:
                clash.append(f'it removes the {change["sheet"]} row "{_describe(change["key"])}" '
                             f'you added')
        elif where + (change['column'],) in edited:
            clash.append(f'it changes {describe(change)}, which you edited')
    return clash


def protect(sheets: dict, entries: list) -> list:
    """Your kept edits made true again in the sheets after a run: [what the
    pipeline had changed back]."""
    undone = []
    for sheet in SHEETS:
        frame = sheets.get(sheet)
        mine = [e for e in entries if e['sheet'] == sheet]
        if frame is None or frame.empty or not mine:
            continue
        index_of = {k: i for k, i in zip(row_keys(sheet, frame), frame.index) if k}
        drop, add = [], []
        for e in mine:
            index = index_of.get(e['key'])
            if e['column'] == ROW:
                if e['value'] == DELETED and index is not None:
                    drop.append(index)
                    undone.append(f'{describe(e)}: taken out again')
                elif e['value'] != DELETED and index is None:
                    try:
                        add.append({c: _typed(v) for c, v in json.loads(e['value']).items()})
                    except ValueError:
                        continue
                    undone.append(f'{describe(e)}: put back')
                continue
            if index is None or e['column'] not in frame.columns:
                continue
            if norm(frame.at[index, e['column']]) != e['value']:
                if frame[e['column']].dtype != object:
                    frame[e['column']] = frame[e['column']].astype(object)
                undone.append(f'{describe(e)}: {norm(frame.at[index, e["column"]])} -> {e["value"]}')
                value = _typed(e['value'])
                if isinstance(value, pd.Timestamp) and isinstance(frame.at[index, e['column']], str):
                    value = e['value']                # a date the cell held as text stays text
                frame.at[index, e['column']] = value
        if drop:
            frame = frame.drop(index=drop).reset_index(drop=True)
        if add:
            frame = pd.concat([frame, pd.DataFrame(add)], ignore_index=True)
        sheets[sheet] = frame
    return undone


# ── Editing in the review window ────────────────────────────────────────────
# The review window edits a dataset as you would in Excel -- a cell, or a row
# deleted -- and what it saves is your edit, exactly as one made in the
# workbook: written, kept over the answers and corrections that would undo
# it, and logged.

# The cells offered: the meta sheet's texts and period (the activity name is
# the dataset's identity, renamed in every sheet: answered in "Needs you"),
# and what each exchange and property row holds.
EDIT_META = ('includedActivitiesStart', 'includedActivitiesEnd', 'generalComment',
             'geographyComment', 'technologyComment', 'timePeriodComment', 'allocationComment',
             'modellingAndValidation_samplingProcedure', 'modellingAndValidation_extrapolations',
             'startDate', 'endDate')
EDIT_COLUMNS = {'exchanges': ('name', 'compartment', 'subcompartment', 'amount', 'unitName', 'comment'),
                'properties': ('name', 'propertyName', 'amount', 'unitName', 'comment')}


def editable(path: str) -> dict:
    """A dataset's cells as the review window shows them, each row by its key,
    with the cells and rows that are your edits marked."""
    project, dataset = _project_of(path)
    sheets = pd.read_excel(path, sheet_name=None)
    mine = kept_edits(project, dataset) if project else []
    yours = {(e['sheet'], e['key'], e['column']) for e in mine}
    view = {'project': project or '', 'dataset': dataset, 'meta': [], 'exchanges': [],
            'properties': [], 'deleted': [describe(e) for e in mine
                                          if e['column'] == ROW and e['value'] == DELETED]}
    meta = sheets.get('meta')
    if meta is not None:
        for key, (_index, row) in zip(row_keys('meta', meta), meta.iterrows()):
            view['meta'].append({
                'key': key, 'activity': norm(row.get('activityName')),
                'fields': [{'column': c, 'value': norm(row.get(c)), 'yours': ('meta', key, c) in yours}
                           for c in EDIT_META if c in meta.columns]})
    for sheet, columns in EDIT_COLUMNS.items():
        frame = sheets.get(sheet)
        if frame is None:
            continue
        for key, (_index, row) in zip(row_keys(sheet, frame), frame.iterrows()):
            if not key:
                continue
            view[sheet].append({
                'key': key, 'activity': norm(row.get('activityName')), 'group': norm(row.get('group')),
                'cells': {c: norm(row.get(c)) for c in columns if c in frame.columns},
                'yours': [c for c in columns if (sheet, key, c) in yours]})
    return view


def save_edits(path: str, edits: list) -> dict:
    """
    Your edits typed in the review window: [{sheet, key, column, value}] --
    {column: ROW} deletes the row.  Written into the workbook, kept as your
    edits, any kept answer that would undo one retired, and each logged in
    Changes Applied.  Returns {'written': n, 'retired': [why]}.
    """
    import review_workbook
    import meta_model_new as model
    project, dataset = _project_of(path)
    if not project:
        raise ValueError(f'{path} is not a dataset of an output project')
    sheets = pd.read_excel(path, sheet_name=None)
    shot = snapshot(sheets)
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    entries = []
    for edit in edits or ():
        sheet, key = str(edit.get('sheet', '')), str(edit.get('key', ''))
        column = str(edit.get('column', ''))
        cells = shot.get(sheet, {}).get(key)
        if cells is None or sheet not in SHEETS:
            continue                                  # the row is not there any more
        if column == ROW:
            entries.append({'sheet': sheet, 'key': key, 'column': ROW, 'value': DELETED,
                            'before': _summary(cells)})
            continue
        value = norm(edit.get('value'))
        if value != cells.get(column, ''):
            entries.append({'sheet': sheet, 'key': key, 'column': column, 'value': value,
                            'before': cells.get(column, '')})
    if not entries:
        return {'written': 0, 'retired': [], 'changes': []}
    for entry in entries:
        entry.update(dataset=dataset, since=stamp, new=True)
    protect(sheets, entries)                          # the edits made
    # A kept answer that would undo one of them: retired.
    retired = []
    for key, value in review_workbook.key_answers(project).items():
        key_project, _, after = key.partition('||')
        key_dataset, _, rest = after.partition('|')
        key_dataset, activity = model.split_key_dataset(key_dataset)
        if key_project != project or key_dataset != dataset or not model.answer_lasts(key):
            continue
        column, kind = model.split_key_rest(rest)
        trial = {name: frame.copy(deep=True) for name, frame in sheets.items()}
        try:
            ok = model.apply_fix(trial, column, kind, value, activity)[0]
        except Exception:
            ok = False
        clash = conflicts(entries, sheets, trial) if ok else []
        if clash:
            retire(project, key)
            retired.append((column, clash[0]))
    model.write_dataset(path, sheets)                 # remembered as what is written
    _PENDING_YOURS.setdefault(project, {}).setdefault(dataset, []).extend(entries)
    applied = {f'{project}||{dataset}|{describe(e)}|{KIND}':
               (f'{e["before"] or "(empty)"} -> ' + ('(deleted)' if e['column'] == ROW
                                                     else e['value'] or '(empty)'), dataset)
               for e in entries}
    for column, why in retired:
        applied[f'{project}||{dataset}|{column}|{RETIRED_KIND}'] = (f'not applied again: {why}', dataset)
    review_workbook.append_changes(project, [], applied, {})      # logged, kept, saved
    return {'written': len(entries), 'retired': [why for _column, why in retired],
            'changes': [{'where': describe(e), 'before': e['before'],
                         'after': '(deleted)' if e['column'] == ROW else e['value']}
                        for e in entries]}


def follow_renames(sheets: dict, entries: list) -> list:
    """A product you renamed takes its properties with it: the property rows
    of its old name, in its activity, renamed -- unless an exchange still has
    the old name, or the new name has properties already.  (Left as they
    were, the properties would belong to no exchange, and the pipeline would
    rename the product back to them.)  Returns what moved."""
    props, exchanges = sheets.get('properties'), sheets.get('exchanges')
    if props is None or props.empty or 'name' not in props.columns or exchanges is None:
        return []
    done = []
    for e in entries:
        if e['sheet'] != 'exchanges' or e['column'] != 'name' or not e.get('before') or not e['value']:
            continue
        activity = e['key'].split(_KEY_SEP, 1)[0]

        def in_activity(frame):
            acts = frame['activityName'].map(norm) if 'activityName' in frame.columns \
                else pd.Series('', index=frame.index)
            return (acts == activity) | (acts == '')
        names = props['name'].map(norm)
        old = (names == e['before']) & in_activity(props)
        still_there = ((exchanges['name'].map(norm) == e['before']) & in_activity(exchanges)).any()
        if old.any() and not still_there and not ((names == e['value']) & in_activity(props)).any():
            if props['name'].dtype != object:
                props['name'] = props['name'].astype(object)
            props.loc[old, 'name'] = e['value']
            done.append(f'{int(old.sum())} property row(s) of "{e["before"]}" moved to "{e["value"]}"')
    return done
