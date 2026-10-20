"""
The review window's work, without the window.

Choosing datasets, scanning them, writing the mechanical corrections straight
away, re-scanning until nothing more can be done automatically, then keeping
your ticks, edited texts and answers until you save -- all of it lives here,
so every window onto it behaves the same:

    pipeline/app_server.py     the pipeline app (an HTML page in its own window)
    meta_model_ui.py           the Tkinter review window (shares the helpers)

ReviewSession holds one review: the datasets chosen, the corrections and
findings of the last scan, what you ticked, edited and answered, and every
change written this session.  Its slow work (scan, apply, save, writing the
review workbook) runs on a worker thread; each change of state bumps
`version`, and wait() lets a window sleep until the next one.

"Needs you" is combined across the datasets: one entry per issue in one
field (or one flow), whatever each dataset holds there now, so one answer
covers them all -- with {placeholders} ({crop}, {yield}, ...) filled in from
each dataset as it is applied, and any dataset given its own answer instead.
An answer that is the dataset's own figures (a yield, a period, its amounts;
review_workbook.DATASET_SPECIFIC_KINDS) is answered per dataset only.

Author: Andreas Giakoumatos
Last Updated: 2026-10-15
"""

import os
import threading
import traceback

import meta_model_new as model

ALL = '(all projects)'

# The skills' severity words, as the review workbook uses them.
_SEVERITY = {'BLOCKING': 'Critical', 'ACCEPTABLE_FOR_NOW': 'Medium'}
_SEV_ORDER = {'Critical': 0, 'Decision': 1, 'Medium': 2}

# How many automatic apply-and-rescan passes chase the corrections a fix
# just unlocked, before the loop gives up rather than spin forever.
MAX_AUTO_PASSES = 3


# ── The helpers both windows use ────────────────────────────────────────────

def mark_rejected(corrections: list) -> None:
    """A correction you set to apply = no in the review workbook stays
    rejected: never auto-applied, offered as a proposal instead."""
    import review_workbook
    rejected = set()
    for project in {c.get('project', '') for c in corrections}:
        rejected |= review_workbook.rejected_keys(project)
    for c in corrections:
        if c['key'] in rejected:
            c['apply'] = 'no'


def default_checked(corrections: list) -> set:
    """Mechanical corrections start ticked; a suggestion against a BLOCKING
    finding, or one rejected in the workbook, starts unticked."""
    return {c['key'] for c in corrections
            if str(c.get('apply', 'yes')).lower() != 'no'}


def applied_rows(committed, applied, findings, corrections, answers) -> list:
    """
    What was just written, as rows of the session log.

    `committed` are meta-cell corrections (with their before/after);
    `applied` are exchange fixes and typed answers, keyed like a finding,
    so the finding from the scan that produced them supplies the before.
    """
    by_finding = {model.finding_key(f): f for f in findings}
    by_correction = {model.correction_key(c.get('project', ''), c['dataset'],
                                          c['column']): c for c in corrections}
    rows = []
    for c in committed:
        rows.append({
            'project': c.get('project', ''), 'dataset': c['dataset'],
            'column': c['column'], 'issues': c.get('issues', ''),
            'before': c.get('before', ''), 'after': c.get('after', '')})
    for key, (description, dataset) in (applied or {}).items():
        project, _, rest = key.partition('||')
        rest = rest.partition('|')[2]
        finding = by_finding.get(key)
        edited = by_correction.get(key)
        if finding is not None:
            column, kind = finding.column, finding.kind
        elif edited is not None:
            column, kind = edited['column'], ''
        else:
            column, kind = model.split_key_rest(rest)
        if finding is not None:
            before = str(finding.found)
        elif edited is not None:
            before = edited.get('before', '')
        else:
            before = ''
        after = (answers or {}).get(key) or description
        rows.append({
            'project': project, 'dataset': dataset, 'column': column,
            'issues': kind or 'your edited text', 'before': before,
            'after': after if after == description else f'{after}\n\n({description})'})
    return _reported(rows)


def _reported(rows: list) -> list:
    """The rows as the review lists them: no change that is only a full stop,
    spacing or a word's spelling (review_workbook.reported_change)."""
    import review_workbook
    listed = []
    for row in rows:
        kept = review_workbook.reported_change({**row, 'issue': row['issues']})
        if kept:
            listed.append({**row, 'issues': kept['issue']})
    return listed


def history_rows(project: str, filenames=None) -> list:
    """
    Every correction already made to these datasets, from the review
    workbook's corrections register -- so they can be reviewed however many
    times the pipeline has run (each run makes them again, and its own scan
    then finds them done).
    """
    import review_workbook
    try:
        register = review_workbook._register(project)
    except Exception:
        return []
    wanted = {os.path.splitext(os.path.basename(n))[0].lower() for n in (filenames or [])}
    rows = []
    for entry in register.values():
        dataset = entry['dataset']
        if wanted and os.path.splitext(dataset)[0].lower() not in wanted:
            continue
        kept = review_workbook.reported_change(entry)
        if not kept:
            continue
        status = review_workbook._status(entry)
        rows.append({
            'project': project, 'dataset': dataset, 'column': entry['field'],
            'issues': f"{kept['issue']}  [{entry['type']}, {status}]",
            'before': entry['before'], 'after': entry['after']})
    return rows


def needs_rows(findings: list) -> list:
    """The findings the model will not decide, most severe first."""
    order = {'BLOCKING': 0, 'ACCEPTABLE_FOR_NOW': 1}
    rows = [f for f in findings if f.severity in model.NEEDS_HUMAN]
    rows.sort(key=lambda f: (order.get(f.severity, 2), f.dataset))
    return rows


def needs_groups(findings: list) -> list:
    """
    "Needs you", combined across the datasets: one entry per issue in one
    field (or one flow), whatever each dataset holds there now.

    Each group: an id (its first finding's key), the findings it covers and
    whether one answer can serve them all (`shared`).  A shared answer is
    applied to each dataset with its {placeholders} filled in from that
    dataset ("... for the {crop}" -> "... for the chickpea").  An error whose
    answer is the dataset's own figures (a yield, a period, its amounts;
    review_workbook.DATASET_SPECIFIC_KINDS) is still one entry, but answered
    per dataset -- each its own value or its own proposal -- never with one
    answer for all, which would copy one dataset's figures into another.
    """
    import review_workbook
    groups: dict = {}
    for finding in needs_rows(findings):            # most severe first
        groups.setdefault((finding.column, finding.kind), []).append(finding)
    out = []
    for members in groups.values():
        kind = str(members[0].kind).lower()
        # A name is the dataset's identity: one name typed for all would give
        # every dataset the same one.  Each takes its own (or its own version
        # of a choice).
        shared = len(members) == 1 or not (
            kind in review_workbook.DATASET_SPECIFIC_KINDS or 'yield' in kind
            or members[0].column == 'activityName')
        sample = members[0]
        severity = 'Decision' if sample.options else _SEVERITY.get(sample.severity, 'Medium')
        out.append({'id': model.finding_key(sample), 'severity': severity,
                    'sample': sample, 'findings': members, 'shared': shared})
    out.sort(key=lambda g: (_SEV_ORDER.get(g['severity'], 3), -len(g['findings']),
                            str(g['sample'].kind), str(g['sample'].column)))
    return out


# The finding columns that name one exchange ("exchange:urea", "exchange
# placement:Ammonia :: air / non-urban air ..."): the page shows which.
_EXCHANGE_PREFIXES = ('exchange placement:', 'exchange as resource:', 'exchange:')


def exchange_target(column) -> tuple | None:
    """(exchange name, 'compartment / subcompartment' or '') a finding is about,
    or None when its column names no single exchange."""
    column = str(column or '')
    prefix = next((p for p in _EXCHANGE_PREFIXES if column.startswith(p)), None)
    if prefix is None:
        return None
    name, _, pair = column[len(prefix):].partition(' :: ')
    return name.strip(), pair.strip()


def dataset_facts(findings: list) -> tuple:
    """For every dataset something needs you in: ({(project, dataset, activity):
    placeholder values} -- what a shared answer's {crop}, {yield}, ... become
    -- and {(project, dataset): its exchanges}, to show which one an entry is
    about and what the dataset holds for it)."""
    import pandas as pd
    values, exchanges = {}, {}
    for project, dataset in sorted({(f.project, f.dataset) for f in needs_rows(findings)}):
        path = os.path.join(model.project_dir_of(project), dataset)
        try:
            sheets = pd.read_excel(path, sheet_name=['meta', 'exchanges'])
        except Exception:
            continue
        frame = sheets['exchanges']
        for _, row in sheets['meta'].iterrows():
            activity = str(row.get('activityName') or '').strip()
            values[(project, dataset, activity)] = model.answer_placeholders(row, frame)
        text = lambda v: '' if pd.isna(v) else str(v).strip()          # noqa: E731
        amount = lambda v: f'{v:g}' if isinstance(v, (int, float)) and not pd.isna(v) else text(v)  # noqa: E731
        exchanges[(project, dataset)] = [
            {'activity': text(r.get('activityName')), 'group': text(r.get('group')),
             'name': text(r.get('name')), 'amount': amount(r.get('amount')),
             'unit': text(r.get('unitName')), 'compartment': text(r.get('compartment')),
             'subcompartment': text(r.get('subcompartment'))}
            for _, r in frame.iterrows() if text(r.get('name'))]
    return values, exchanges


def is_template(value) -> bool:
    """A proposal with «...» slots only you can fill in: not an answer yet."""
    return '«' in str(value or '')


# ── One review ──────────────────────────────────────────────────────────────

class Busy(Exception):
    """The session is already scanning or saving."""


class ReviewSession:
    """One review, shared by whichever window shows it.  Thread-safe."""

    def __init__(self):
        self._lock = threading.RLock()
        self._changed = threading.Condition(self._lock)
        # Writes to the datasets and to the review workbook, one at a time:
        # a save must not land while the workbook is being rewritten.
        self._io = threading.Lock()
        self.version = 0
        self.project = ALL
        self.entries: list = []          # (project, path) on offer
        self.selected: set = set()       # chosen paths; empty means all
        self.corrections: list = []
        self.checked: set = set()
        self.findings: list = []
        self.groups: list = []
        self.values: dict = {}           # placeholder values per activity
        self.exchanges: dict = {}        # each dataset's exchanges
        self.answers: dict = {}
        self.applied_log: list = []
        self.busy = ''                   # '', 'scan', 'apply', 'save'
        self.writing_review = False
        self.status = 'Ready.'
        self.error = ''
        self.unsaved = False
        self.scanned = False
        self.tab = ''                    # the tab worth showing after a scan
        self.notice: dict | None = None  # the last save, to be announced once
        self._auto_pass = 0

    # ── change notification ──────────────────────────────────────────────
    def _bump(self) -> None:
        with self._changed:
            self.version += 1
            self._changed.notify_all()

    def wait(self, version: int, timeout: float = 25.0) -> int:
        """Sleep until the state is newer than `version` (or the timeout)."""
        with self._changed:
            if self.version == version:
                self._changed.wait(timeout)
            return self.version

    def _set(self, **fields) -> None:
        with self._lock:
            for name, value in fields.items():
                setattr(self, name, value)
        self._bump()

    # ── choosing the datasets ────────────────────────────────────────────
    @staticmethod
    def projects() -> list:
        return model.list_projects()

    def use_project(self, project: str) -> None:
        """Offer the datasets of one project -- or of every project."""
        projects = model.list_projects() if project in ('', ALL) else [project]
        entries = [(p, path) for p in projects for path in model.dataset_files(p)]
        with self._lock:
            self.project = project or ALL
            self.entries = entries
            self.selected = {path for _p, path in entries}
            self.status = (f'{len(entries)} dataset(s) across {len(projects)} project(s). '
                           f'Choose the datasets and press Scan.')
        self._bump()

    def select(self, paths) -> None:
        known = {path for _p, path in self.entries}
        with self._lock:
            self.selected = {p for p in paths if p in known}
        self._bump()

    def preselect(self, project: str, filenames=None) -> None:
        """Start on the project and files a run or the chooser handed over."""
        if project in model.list_projects():
            self.use_project(project)
        else:
            self.use_project(ALL)
        if filenames:
            wanted = {os.path.splitext(os.path.basename(n))[0].lower() for n in filenames}
            chosen = {path for _p, path in self.entries
                      if os.path.splitext(os.path.basename(path))[0].lower() in wanted}
            with self._lock:
                if chosen:
                    self.selected = chosen
                else:
                    self.selected = {path for _p, path in self.entries}
                    self.status = ('None of the chosen files are in the output folder yet '
                                   '-- showing the whole project.')
            self._bump()

    def show_history(self, project: str, filenames=None) -> None:
        """Every correction made so far to these datasets, not just this run's."""
        rows = history_rows(project, filenames)
        with self._lock:
            self.applied_log.extend(rows)
        self._bump()

    def selected_entries(self) -> dict:
        """The chosen datasets, grouped by the project they belong to."""
        with self._lock:
            chosen = [(p, path) for p, path in self.entries
                      if not self.selected or path in self.selected]
        by_project: dict = {}
        for project, path in chosen:
            by_project.setdefault(project, []).append(path)
        return by_project

    # ── scanning, and the automatic corrections ─────────────────────────
    def scan(self, _after_save: bool = False) -> None:
        """Scan the chosen datasets, write what needs no decision, and scan
        again until only the decisions are left.  Returns at once."""
        with self._lock:
            if self.busy and not (_after_save and self.busy == 'save'):
                self.status = 'Still working -- wait for the current scan to finish.'
                self._bump()
                raise Busy(self.status)
            by_project = self.selected_entries()
            if not by_project:
                raise ValueError('There are no datasets to scan: choose a project '
                                 'with datasets in its output folder.')
            count = sum(len(p) for p in by_project.values())
            self.busy, self.error, self._auto_pass = 'scan', '', 0
            self.status = f'Scanning {count} dataset(s)...'
        self._bump()
        threading.Thread(target=self._scan_loop, args=(by_project,), daemon=True,
                         name='review-scan').start()

    def _scan_loop(self, by_project: dict) -> None:
        try:
            while True:
                corrections, findings = [], []
                for project, paths in by_project.items():
                    part_c, part_f = model.scan(project, paths)
                    corrections.extend(part_c)
                    findings.extend(part_f)
                # The model accepts cosmetic tidy-ups outright and keeps them
                # out of its sheet; the review shows the same list.
                corrections = [c for c in corrections if not c.get('minor')]
                mark_rejected(corrections)
                checked = default_checked(corrections)
                values, exchanges = dataset_facts(findings)
                with self._lock:
                    self.corrections, self.findings = corrections, findings
                    self.groups = needs_groups(findings)
                    self.values, self.exchanges = values, exchanges
                    self.checked, self.answers = set(checked), {}
                    self.scanned = True
                self._bump()
                # Exchange fixes (a renamed flow, a misspelled group, a
                # remembered decision) change the exchanges sheet, not a meta
                # cell, so they never appear as a ticked correction -- they
                # must be written all the same.
                pending = any(f.fixed for f in findings)
                if not ((checked or pending) and self._auto_pass < MAX_AUTO_PASSES):
                    break
                self._auto_pass += 1
                self._set(busy='apply', status='Applying automatic corrections...')
                committed, applied, written = self._commit(by_project, checked, None)
                with self._lock:
                    self.applied_log.extend(applied_rows(
                        committed, applied, self.findings, self.corrections, {}))
                    self.unsaved = False
                if not (committed or written):
                    break
                self._set(busy='scan', status=f'Corrections applied automatically across '
                          f'{written} file(s).  Re-scanning for what still needs you...')
            with self._lock:
                needs = len(self.groups)
                self.busy = ''
                # Set here, with busy cleared, so the session is never seen
                # idle while the workbook is still to be written.
                self.writing_review = True
                self.tab = 'needs' if needs else 'corrections'
                self.status = (f'Nothing left to fix automatically.  {needs} item(s) need you.'
                               if (self.corrections or self.findings) else 'Nothing to save.')
            self._bump()
            self._write_reviews(by_project, findings, corrections)
        except Exception:
            self._failed('Scan failed.', traceback.format_exc())

    def _commit(self, by_project: dict, checked: set, answers) -> tuple:
        committed, applied, written = [], {}, 0
        with self._io:
            for project, paths in by_project.items():
                part_c, part_a, part_w = model.commit_selected(project, checked, paths, answers)
                committed.extend(part_c)
                applied.update(part_a)
                written += part_w
        return committed, applied, written

    def _write_reviews(self, by_project: dict, findings: list, corrections: list) -> None:
        """
        The project's review workbook (and its page), for the WHOLE project,
        however few datasets were scanned -- in the background, since that
        takes a minute on a large project.
        """
        def work():
            try:
                with self._io:
                    for project, paths in sorted(by_project.items()):
                        try:
                            model.write_project_review(
                                project,
                                [f for f in findings if f.project == project],
                                [c for c in corrections if c.get('project') == project],
                                covered=paths)
                        except Exception as exc:
                            print(f'  Review workbook of {project!r} not written: '
                                  f'{exc.__class__.__name__}: {exc}')
            finally:
                self._set(writing_review=False)
        threading.Thread(target=work, daemon=True, name='review-workbook').start()

    def _failed(self, what: str, trace: str) -> None:
        print(trace)
        self._set(busy='', status=what, error=trace[-2000:])

    # ── your decisions ──────────────────────────────────────────────────
    def _correction(self, key: str) -> dict:
        for c in self.corrections:
            if c['key'] == key:
                return c
        raise KeyError(f'No correction {key!r} in the last scan -- scan again.')

    def set_checked(self, keys, value: bool) -> None:
        with self._lock:
            known = {c['key'] for c in self.corrections}
            for key in keys:
                if key not in known:
                    continue
                if value:
                    self.checked.add(key)
                else:
                    self.checked.discard(key)
            self.unsaved = True
        self._bump()

    def edit_after(self, key: str, text: str) -> str:
        """
        Use your own text for a correction instead of the model's proposal.
        Stored the way a typed answer is: it goes straight into the sheet on
        save, since typing your own wording already IS the decision.
        Returns a short note of what happened.
        """
        edited = str(text or '').strip()
        if not edited:
            raise ValueError('Type the text to use in the "after" box first.')
        with self._lock:
            correction = self._correction(key)
            original = correction.setdefault('_model_after', correction['after'])
            answer_key = model.correction_key(correction.get('project', ''),
                                              correction['dataset'], correction['column'])
            if edited == original:
                self.answers.pop(answer_key, None)
                correction['edited'] = False
                note = 'Back to the model’s own text.'
            else:
                self.answers[answer_key] = edited
                correction['edited'] = True
                note = 'Edited text kept -- press Save to write it.'
            correction['after'] = edited
            self.checked.add(correction['key'])
            self.unsaved = True
            self.status = note
        self._bump()
        return note

    def set_answer(self, keys, value: str) -> None:
        """Answer the findings `keys` (one group) -- or clear with ''."""
        value = str(value or '').strip()
        with self._lock:
            for key in keys:
                if value:
                    self.answers[key] = value
                else:
                    self.answers.pop(key, None)
            self.unsaved = True
        self._bump()

    def set_answers(self, answers: dict) -> None:
        """Answer findings one by one -- {key: answer}, '' clearing one: each
        dataset of a combined entry its own answer."""
        with self._lock:
            for key, value in answers.items():
                value = str(value or '').strip()
                if value:
                    self.answers[str(key)] = value
                else:
                    self.answers.pop(str(key), None)
            self.unsaved = True
        self._bump()

    def pending(self) -> dict:
        """What Save would write."""
        with self._lock:
            return {'checked': len(self.checked), 'answers': len(self.answers),
                    'skipped': len(self.corrections) - len(self.checked),
                    'datasets': sum(len(p) for p in self.selected_entries().values()),
                    'templates': sum(1 for v in self.answers.values() if is_template(v))}

    # ── saving ───────────────────────────────────────────────────────────
    def save(self) -> None:
        """Write the ticked corrections and the answers, then scan again."""
        with self._lock:
            if self.busy:
                raise Busy('A scan is still running. Wait for it to finish, then save '
                           '-- your ticks and typed answers are kept.')
            if not self.checked and not self.answers:
                raise ValueError('No corrections are ticked and no answers typed.')
            checked, answers = set(self.checked), dict(self.answers)
            by_project = self.selected_entries()
            self.busy, self.error = 'save', ''
            self.status = 'Saving...'
        self._bump()
        threading.Thread(target=self._save_work, args=(by_project, checked, answers),
                         daemon=True, name='review-save').start()

    def _save_work(self, by_project: dict, checked: set, answers: dict) -> None:
        try:
            committed, applied, written = self._commit(by_project, checked, answers or None)
        except Exception:
            self._failed('Save failed.', traceback.format_exc())
            return
        import review_workbook
        with self._lock:
            self.applied_log.extend(applied_rows(
                committed, applied, self.findings, self.corrections, answers))
            self.unsaved = False
            text = (f'Saved {len(committed)} correction(s) and {len(applied)} answer(s) '
                    f'across {written} file(s).')
            self.status = text + ' Re-scanning to confirm...'
            self.notice = {'id': self.version + 1, 'text': text,
                           'logged_in': [review_workbook.review_path(p)
                                         for p in sorted(by_project)]}
        self._bump()
        # Straight on to the re-scan, still busy: never idle in between.
        try:
            self.scan(_after_save=True)
        except (Busy, ValueError):
            self._set(busy='')

    # ── a dataset edited as in Excel ────────────────────────────────────
    def _known_path(self, path: str) -> str:
        with self._lock:
            known = {p for _project, p in self.entries}
        if path not in known:
            raise ValueError('That dataset is not on offer here: choose its project first.')
        return path

    def dataset_view(self, path: str) -> dict:
        """What a dataset holds, cell by cell, for the window to edit
        (your_edits.editable)."""
        import your_edits
        return your_edits.editable(self._known_path(path))

    def save_dataset_edits(self, path: str, edits: list) -> dict:
        """
        Your edits to one dataset, written as an edit in Excel would be: they
        win over kept answers and automatic corrections (your_edits.py), are
        logged in Changes Applied, and the datasets are scanned again after.
        """
        import your_edits
        import review_workbook
        path = self._known_path(path)
        with self._lock:
            if self.busy:
                raise Busy('A scan or a save is still running. Wait for it to finish -- '
                           'your edits stay on the page.')
            self.busy, self.error = 'save', ''
            self.status = 'Saving your edits...'
        self._bump()
        try:
            with self._io:
                result = your_edits.save_edits(path, edits)
        except Exception:
            self._failed('Saving your edits failed.', traceback.format_exc())
            raise
        project = next((p for p, x in self.entries if x == path), '')
        dataset = os.path.basename(path)
        with self._lock:
            self.applied_log.extend(
                {'project': project, 'dataset': dataset, 'column': change['where'],
                 'issues': your_edits.KIND, 'before': change['before'], 'after': change['after']}
                for change in result.get('changes', []))
            text = (f'Saved {result["written"]} edit(s) of yours to {dataset}'
                    + (f'; {len(result["retired"])} kept answer(s) that would undo them retired'
                       if result['retired'] else '') + '.')
            self.status = text + ' Re-scanning...'
            self.notice = {'id': self.version + 1, 'text': text,
                           'logged_in': [review_workbook.review_path(project)]}
        self._bump()
        try:
            self.scan(_after_save=True)
        except (Busy, ValueError):
            self._set(busy='')
        return result

    # ── for a window ─────────────────────────────────────────────────────
    def _dataset_side(self, finding) -> dict:
        """One dataset of a combined entry: what it holds, what is proposed
        for it, its answer, and what each {placeholder} becomes in it."""
        activity = str(finding.activity or '').strip()
        values = self.values.get((finding.project, finding.dataset, activity))
        if values is None:            # renamed since the scan read it: its workbook's first
            values = next((v for (p, d, _a), v in self.values.items()
                           if p == finding.project and d == finding.dataset), {})
        key = model.finding_key(finding)
        return {'project': finding.project, 'dataset': finding.dataset, 'activity': activity,
                'key': key, 'found': str(finding.found), 'proposal': str(finding.proposal or ''),
                'options': [str(value) for _label, value in (finding.options or ())],
                'answer': self.answers.get(key, ''), 'values': values,
                'exchange': self._exchange(finding, activity)}

    def _exchange(self, finding, activity: str) -> dict | None:
        """The exchange a finding is about, as this dataset holds it: its rows
        (group, amount, unit, compartment), its own activity's first."""
        target = exchange_target(finding.column)
        if target is None:
            return None
        name, pair = target
        rows = [r for r in self.exchanges.get((finding.project, finding.dataset), [])
                if r['name'] == name and (not pair or
                                          f"{r['compartment']} / {r['subcompartment']}" == pair)]
        rows.sort(key=lambda r: r['activity'] != activity)
        return {'name': name, 'pair': pair, 'rows': rows[:3]}

    def snapshot(self) -> dict:
        """The whole state as plain data, for the app's page."""
        with self._lock:
            multi = len({p for p, _path in self.entries}) > 1
            corrections = []
            for c in self.corrections:
                corrections.append({
                    'key': c['key'], 'project': c.get('project', ''),
                    'dataset': c['dataset'], 'column': c['column'],
                    'issues': c.get('issues', ''), 'before': c.get('before', ''),
                    'after': c.get('after', ''),
                    'model_after': c.get('_model_after', c.get('after', '')),
                    'proposal': str(c.get('apply', 'yes')).lower() == 'no',
                    'edited': bool(c.get('edited')),
                    'checked': c['key'] in self.checked})
            groups = []
            for g in self.groups:
                f = g['sample']
                keys = [model.finding_key(m) for m in g['findings']]
                given = {self.answers.get(k, '') for k in keys}
                groups.append({
                    'id': g['id'], 'severity': g['severity'], 'model_severity': f.severity,
                    'column': f.column, 'kind': f.kind, 'found': str(f.found),
                    'expected': str(f.expected or ''), 'note': str(f.note or ''),
                    'proposal': str(f.proposal or ''),
                    'options': [{'label': str(label), 'value': str(value)}
                                for label, value in (f.options or ())],
                    'how': model.how_to_fix(f), 'shared': g['shared'], 'keys': keys,
                    'datasets': [self._dataset_side(m) for m in g['findings']],
                    'same_found': len({str(m.found) for m in g['findings']}) == 1,
                    'answer': given.pop() if len(given) == 1 else '',
                    'partly': len(given) > 1})
            applied = [dict(row, id=i) for i, row in enumerate(self.applied_log)]
            applied.reverse()
            return {
                'version': self.version,
                'project': self.project,
                'entries': [{'project': p, 'path': path, 'name': os.path.basename(path),
                             'label': (f'{p} / ' if multi else '') + os.path.basename(path),
                             'selected': not self.selected or path in self.selected}
                            for p, path in self.entries],
                'busy': self.busy, 'writing_review': self.writing_review,
                'status': self.status, 'error': self.error, 'unsaved': self.unsaved,
                'scanned': self.scanned, 'tab': self.tab, 'notice': self.notice,
                'corrections': corrections, 'groups': groups, 'applied': applied,
                'answers': len(self.answers), 'checked': len(self.checked),
                'placeholders': list(model.PLACEHOLDERS),
                'review_projects': sorted(self.selected_entries()),
            }
