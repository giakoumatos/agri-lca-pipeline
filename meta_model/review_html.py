"""
The review workbook as a page: <project> review.html, beside the workbook.

    python meta_model/review_html.py                 # every project with a review
    python meta_model/review_html.py "grass, AR"     # one project
    python meta_model/review_html.py "grass, AR" --open

The workbook stays the review's record and the place answers are typed; the
page is for READING it.  Fourteen sheets of wrapped cells are hard to take in,
and a provider or a colleague without the pipeline cannot open the review
window at all.  The page shows the same content -- drawn from the saved
workbook, never recomputed, so the two cannot disagree -- as one file that
opens in any browser, needs nothing installed and nothing from the network,
and can be attached to an email:

  Overview          the verdict per dataset and the open items by severity
  Action list       one card per distinct error, with its datasets and the fix
  Provider message  the message to the data provider, with a copy button
  Checklist         the failing checklist items, and every check x dataset
  Corrections       every correction, before and after with the change marked
  Changes applied   everything written to the datasets
  Structure ...     the activity maps, searchable and filtered per dataset

write_review() and append_changes() rewrite the page whenever they save the
workbook, so it is always current; this script rebuilds it for a workbook
written before the page existed.

Author: Andreas Giakoumatos
Last Updated: 2026-10-15
"""

import os
import sys
import json
import datetime

from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = HERE
while not os.path.isfile(os.path.join(_ROOT, 'config_new_datasets.py')):
    _ROOT = os.path.dirname(_ROOT)
sys.path.insert(0, _ROOT)

from config_new_datasets import META_OUTPUT_DIR, REVIEW_SUFFIX, review_dir     # noqa: E402

TEMPLATE = os.path.join(HERE, 'review_report.html')
HTML_SUFFIX = ' review.html'
_DATA_MARK = '/*__REVIEW_DATA__*/'
_TITLE_MARK = '__REVIEW_TITLE__'

# The sheets the page shows, in its order.  The review now keeps Verdict,
# Action_list and Changes Applied; Activities overview is hidden in it but is
# the page's list of datasets.  The rest are read when an older review still
# has them.  The other hidden sheets (_log, _register, ...) stay out.
SHEETS = ('Verdict', 'Activities overview', 'feedback', 'Action_list', 'Review_vs_decisions',
          'Checklist status', 'Corrections', 'Changes Applied', 'Structure',
          'Naming_check', 'Emissions', 'Properties_check', 'Facts', 'Deleted',
          'All findings')


def workbook_path(project: str) -> str:
    return os.path.join(review_dir(os.path.join(META_OUTPUT_DIR, project)), project + REVIEW_SUFFIX)


def html_path(project: str) -> str:
    return os.path.join(review_dir(os.path.join(META_OUTPUT_DIR, project)), project + HTML_SUFFIX)


def _cell(value):
    """A cell as the page shows it: text, or a number that stays a number."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        if value != value:                               # NaN
            return ''
        return int(value) if value.is_integer() else value
    if isinstance(value, int):
        return value
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat(sep=' ') if isinstance(value, datetime.datetime) \
            else value.isoformat()
    text = str(value)
    return '' if text.strip().lower() == 'nan' else text


def _table(ws) -> dict:
    """{columns, rows} of one sheet; the first row is the header."""
    rows = ws.iter_rows(values_only=True)
    header = next(rows, None) or ()
    columns = [str(c).strip() if c is not None else '' for c in header]
    # Trailing unnamed columns are the sheet's formatting, not data.
    while columns and not columns[-1]:
        columns.pop()
    width = len(columns)
    body = []
    for row in rows:
        cells = [_cell(v) for v in list(row)[:width]]
        cells += [''] * (width - len(cells))
        if any(c != '' for c in cells):
            body.append(cells)
    return {'columns': columns, 'rows': body}


def _verdict(ws) -> dict:
    """The Verdict sheet: the provider message on top, then the written
    verdict, one line per row, in the skill's markdown-like form."""
    lines = [_cell(row[0]) if row else '' for row in ws.iter_rows(values_only=True)]
    lines = [str(line) for line in lines]
    message, verdict = '', lines
    if lines and lines[0].startswith('# Message to the data provider'):
        message = lines[1] if len(lines) > 1 else ''
        rest = lines[2:]
        # The rule under the message, then the verdict proper.
        while rest and (not rest[0].strip() or set(rest[0].strip()) <= {'─', '-'}):
            rest = rest[1:]
        verdict = rest
    return {'message': message, 'lines': verdict}


def build_data(project: str, path: str | None = None) -> dict:
    """Everything the page shows, read from the saved review workbook."""
    path = path or workbook_path(project)
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = {}
        verdict = {'message': '', 'lines': []}
        for name in SHEETS:
            if name not in wb.sheetnames:
                continue
            ws = wb[name]
            if name == 'Verdict':
                verdict = _verdict(ws)
            else:
                sheets[name] = _table(ws)
    finally:
        wb.close()
    written = datetime.datetime.fromtimestamp(os.path.getmtime(path))
    return {
        'project': project,
        'workbook': os.path.basename(path),
        'written': written.strftime('%Y-%m-%d %H:%M'),
        'built': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'verdict': verdict,
        'sheets': sheets,
    }


def render(data: dict) -> str:
    """The page: the template with the data embedded, one self-contained file."""
    with open(TEMPLATE, encoding='utf-8') as fh:
        page = fh.read()
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    # Nothing in a cell may end the <script> block the data sits in: every
    # "<" -- only ever inside a string here -- as its JSON escape.
    payload = payload.replace('<', '\\u003c')
    title = f'{data["project"]} review'.replace('&', '&amp;').replace('<', '&lt;')
    return page.replace(_TITLE_MARK, title).replace(_DATA_MARK, payload)


def write_report(project: str, xlsx: str | None = None) -> str:
    """Write <project> review.html beside the review workbook.  Returns its path."""
    xlsx = xlsx or workbook_path(project)
    target = os.path.join(os.path.dirname(xlsx), project + HTML_SUFFIX)
    page = render(build_data(project, xlsx))
    # Written beside and then swapped in, so a page open in a browser never
    # reads a half-written file.
    partial = target + '.part'
    with open(partial, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(page)
    os.replace(partial, target)
    return target


def refresh(project: str, xlsx: str | None = None) -> str | None:
    """
    Rewrite the page after the workbook was saved -- for the workbook's own
    writers.  The page is a view of the workbook: failing to draw it must
    never cost the review itself, so this reports and carries on.
    """
    try:
        return write_report(project, xlsx)
    except Exception as exc:
        print(f'  Review page: not written ({exc.__class__.__name__}: {exc})')
        return None


def ensure_report(project: str) -> str | None:
    """The page's path, rewritten first when the workbook is newer than it.
    None when the project has no review workbook yet."""
    xlsx = workbook_path(project)
    if not os.path.isfile(xlsx):
        return None
    target = html_path(project)
    stale = (not os.path.isfile(target)
             or os.path.getmtime(target) < os.path.getmtime(xlsx)
             or os.path.getmtime(target) < os.path.getmtime(TEMPLATE))
    return write_report(project, xlsx) if stale else target


def projects_with_review() -> list:
    if not os.path.isdir(META_OUTPUT_DIR):
        return []
    return sorted(name for name in os.listdir(META_OUTPUT_DIR)
                  if os.path.isfile(workbook_path(name)))


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    args = list(sys.argv[1:] if argv is None else argv)
    open_after = '--open' in args
    projects = [a for a in args if not a.startswith('--')] or projects_with_review()
    if not projects:
        print('No review workbooks found under ' + META_OUTPUT_DIR)
        return 1
    code = 0
    for project in projects:
        if not os.path.isfile(workbook_path(project)):
            print(f'  {project}: no review workbook ({workbook_path(project)})')
            code = 1
            continue
        path = write_report(project)
        print(f'  {project}: {path}')
        if open_after:
            os.startfile(path)
    return code


if __name__ == '__main__':
    sys.exit(main())
