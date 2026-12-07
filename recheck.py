"""
Re-check a project after correcting its output workbooks by hand.

    & .venv\\Scripts\\python.exe recheck.py            # a window listing output/<project>/
    & .venv\\Scripts\\python.exe recheck.py --no-ui    # the config's project, no review window

The window lists the projects in output/ and the workbooks in each, as you
left them, whatever they are called: the ones ticked are re-checked.  Never
the input: a dataset chosen by its input name (--no-ui, run_pipeline.py's
Re-check button) is re-checked in the workbook of output/ that holds its
activity (output_workbooks).

Runs, on the workbooks in output/<project>/ as you left them:

    Meta model -- checks and review   every check, the corrections, the review
    Write .spold files                each .spold from the corrected workbook
    Verify output                     complete and current

then opens the review window on the re-checked datasets, as run_pipeline.py
does.

Your edits win: what you changed in a workbook since the pipeline last wrote
it -- a value, a name, a comment, a row deleted or added -- is kept, an answer
kept in the review that would undo it is retired, and each edit is logged in
Changes Applied as "your edit" (meta_model/your_edits.py).

Nothing is recalculated: the calculators start from input datasets/, so a
full run (run_pipeline.py) would replace your edits with the input's values.
That is right as long as the edit leaves alone what the calculators compute
from -- the yield, the inputs bought, the land.  Where it does not, the
datasets are named before the checks run: put the correction in the input
dataset (or answer it in the review's Action_list) and run run_pipeline.py.
"""

import os
import sys

# Python's compiled caches in one folder (.venv/pycache), not a __pycache__
# beside every code folder.
sys.pycache_prefix = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.venv', 'pycache')

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pipeline'))

from run_pipeline import META, SPLITS, SPOLD, VERIFY, ADVISORY, OPEN_REVIEW_WINDOW
from run_three_models import BATCH, PROJECT, choose_datasets, run_steps

# run()'s exit code when it stopped before checking anything (unsaved edits
# in the split Excels): there is nothing new to review.
STOPPED_UNSAVED = 2

STEPS = [
    ('Meta model -- checks and review', META,  BATCH, '--no-downstream', '--your-edits'),
    ('Rebuild split Excels',            SPLITS, '--project', PROJECT, '--rebuild'),
    ('Write .spold files',              SPOLD, BATCH),
    ('Verify output',                   VERIFY, '--project', PROJECT),
]
# run()'s exit code when a chosen dataset has no single workbook in output/.
STOPPED_NOT_FOUND = 3
ROOT = os.path.dirname(os.path.abspath(__file__))


# ── The workbooks to re-check: found in output/, whatever their name ───────

def _activity_key(name) -> tuple:
    return tuple(p.strip().lower() for p in str(name).split(',') if p.strip())


def _same_activity(a: tuple, b: tuple) -> bool:
    """The same activity, the pipeline's renaming allowed for: one name's
    parts all in the other's ('cashmere goat production, farmed' and
    '..., farmed, rainfed'), the product first in both."""
    return bool(a and b) and a[0] == b[0] and (set(a) <= set(b) or set(b) <= set(a))


def _activities(path: str) -> set:
    import pandas as pd
    try:
        meta = pd.read_excel(path, sheet_name='meta')
    except Exception:
        return set()
    return {_activity_key(a) for a in meta.get('activityName', pd.Series(dtype=object)).dropna()}


def output_workbooks(project: str, files: list) -> list | None:
    """
    The workbook in output/<project>/ that holds each chosen dataset: a
    re-check works on the outputs as you left them, whatever they are called.
    Found by the activity it holds (an input in .spold, whose activity is not
    read here, by its name).  A workbook under another name than its input's
    takes the review's answers along (review_workbook.rename_dataset).  None,
    with the reason printed, when a dataset has no workbook there or more than
    one.
    """
    sys.path.insert(0, ROOT)
    from config_new_datasets import is_review_workbook, META_MODEL_DIR
    out_dir = os.path.join(ROOT, 'output', project)
    in_dir = os.path.join(ROOT, 'input datasets', project)
    workbooks = sorted(n for n in os.listdir(out_dir) if n.lower().endswith('.xlsx')
                       and not n.startswith('~') and 'master_data' not in n
                       and not is_review_workbook(os.path.join(out_dir, n))) \
        if os.path.isdir(out_dir) else []
    held = {n: _activities(os.path.join(out_dir, n)) for n in workbooks}
    found, problems = [], []
    for name in files:
        stem = os.path.splitext(name)[0]
        if f'{stem}.xlsx' in workbooks:          # a workbook of output/, as picked
            found.append(f'{stem}.xlsx')
            continue
        wanted = _activities(os.path.join(in_dir, name)) if name.lower().endswith('.xlsx') else set()
        matches = ([n for n in workbooks if any(_same_activity(a, b) for a in wanted for b in held[n])]
                   if wanted else [n for n in workbooks if os.path.splitext(n)[0] == stem])
        if len(matches) == 1:
            found.append(matches[0])
        elif not matches:
            problems.append(f'{name}: no workbook in output/{project}/ holds '
                            + (', '.join(', '.join(a) for a in wanted) if wanted else 'it'))
        else:
            problems.append(f'{name}: {len(matches)} workbooks in output/{project}/ hold the same '
                            f'activity -- {"; ".join(matches)}. Keep only the one you corrected '
                            f'there (move the others out of the folder) and re-check again.')
    if problems:
        print()
        print('  Re-check stopped: the datasets are not found one to one in the output folder.')
        for line in problems:
            print(f'    - {line}')
        return None
    sys.path.insert(0, META_MODEL_DIR)
    import review_workbook
    for name, workbook in zip(files, found):
        if workbook != name:
            moved = review_workbook.rename_dataset(project, name, workbook)
            print(f'  {name}: re-checking output/{project}/{workbook}'
                  + (f' (the review\'s answers moved to it: {moved} cell(s))' if moved else ''))
    return found


def _workbooks_in(project: str) -> list:
    """The dataset workbooks in output/<project>/ (not the review's own)."""
    sys.path.insert(0, ROOT)
    from config_new_datasets import is_review_workbook
    folder = os.path.join(ROOT, 'output', project)
    if not os.path.isdir(folder):
        return []
    return sorted(n for n in os.listdir(folder)
                  if n.lower().endswith('.xlsx') and not n.startswith('~')
                  and 'master_data' not in n and not is_review_workbook(os.path.join(folder, n)))


def choose_outputs():
    """(project, [workbooks]) picked in a window listing output/ -- the
    workbooks as you left them -- or None when it was closed."""
    import time
    import tkinter as tk
    from tkinter import ttk
    projects = sorted(d for d in os.listdir(os.path.join(ROOT, 'output'))
                      if _workbooks_in(d)) if os.path.isdir(os.path.join(ROOT, 'output')) else []
    picked = {}
    root = tk.Tk()
    root.title('Re-check the output workbooks')
    root.configure(bg='#f5f5f5')
    root.minsize(520, 360)
    opened = time.monotonic()
    tk.Label(root, text='Project (output folder)', bg='#f5f5f5',
             font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=12, pady=(12, 2))
    project = tk.StringVar(value=projects[0] if projects else '')
    box = ttk.Combobox(root, textvariable=project, values=projects, state='readonly', width=60)
    box.pack(anchor='w', padx=12)
    tk.Label(root, text='Workbooks to re-check (as you left them in the output folder)',
             bg='#f5f5f5', font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=12, pady=(12, 2))
    listing = tk.Listbox(root, selectmode='extended', width=80, height=12)
    listing.pack(fill='both', expand=True, padx=12)

    def fill(*_):
        listing.delete(0, 'end')
        for name in _workbooks_in(project.get()):
            listing.insert('end', name)
        listing.selection_set(0, 'end')

    def go():
        # A click within half a second of the window opening is not a person's.
        if time.monotonic() - opened < 0.5:
            return
        files = [listing.get(i) for i in listing.curselection()]
        if project.get() and files:
            picked.update(project=project.get(), files=files)
            root.destroy()

    box.bind('<<ComboboxSelected>>', fill)
    fill()
    row = tk.Frame(root, bg='#f5f5f5')
    row.pack(fill='x', padx=12, pady=12)
    tk.Button(row, text='Re-check', bg='#0078d4', fg='white', padx=16, pady=6,
              command=go).pack(side='left')
    tk.Button(row, text='Cancel', padx=16, pady=6, command=root.destroy).pack(side='left', padx=8)
    root.lift()
    root.mainloop()
    return (picked['project'], picked['files']) if picked else None


def main() -> int:
    if '--no-ui' in sys.argv:
        chosen = choose_datasets(True, run_label='Re-check')
        if chosen is None:
            return 0
        project, files = chosen
        files = output_workbooks(project, files)
        if files is None:
            return STOPPED_NOT_FOUND
    else:
        chosen = choose_outputs()
        if chosen is None:
            print("Chooser closed without running. Exiting.")
            return 0
        project, files = chosen
    review = OPEN_REVIEW_WINDOW and '--no-ui' not in sys.argv
    print()
    print(f"  Re-checking {len(files)} dataset(s) of {project!r}: the {len(STEPS)} steps below run "
          f"here, in this terminal.")
    if review:
        print("  The review window opens when they have finished -- on a large project that "
              "takes a few minutes.")
    sys.stdout.flush()
    code = run(project, files)
    # The review of what was just re-checked, as run_pipeline.py opens it.
    if review and code not in (STOPPED_UNSAVED, STOPPED_NOT_FOUND):
        print()
        print("  Opening the review window...")
        sys.stdout.flush()
        from config_new_datasets import META_MODEL_DIR
        sys.path.insert(0, META_MODEL_DIR)
        from review_app import show_review
        show_review(project=project, filenames=files)
    return code


def run(project: str, files: list) -> int:
    """Re-check the chosen datasets -- also run_pipeline.py's Re-check button."""
    # The workbooks in output/ that hold them, whatever they are called.
    files = output_workbooks(project, files)
    if files is None:
        return STOPPED_NOT_FOUND
    # Edits made in the split Excels first: they are corrections of the
    # datasets like any other, checked with them below.  Only saved edits can
    # be read, and the parts are rebuilt at the end -- so a part still open,
    # or edited and closed unsaved, stops the re-check before anything is lost.
    import split_edits
    unsaved = split_edits.unsaved_in_excel(project)
    if unsaved and '--ignore-unsaved' not in sys.argv:
        print()
        print('  Re-check stopped: edits in the split Excels are not saved to them yet.')
        for line in unsaved:
            print(f'    - {line}')
        print('  (recheck.py --ignore-unsaved re-checks anyway; the unsaved edits are then lost.)')
        return STOPPED_UNSAVED
    split_edits.apply(project)
    from config_new_datasets import stale_calculations
    stale = stale_calculations(project, files)
    if stale:
        print()
        print('  ' + '!' * 74)
        print(f'  {len(stale)} dataset(s) changed in what the calculators compute from (the yield,')
        print('  the inputs bought, the land) since the last full run -- their emissions')
        print('  and diesel are out of date.  Put the correction in the input dataset, or')
        print('  answer it in the review, and run run_pipeline.py:')
        for name in stale:
            print(f'    - {name}')
        print('  ' + '!' * 74)
    code = run_steps(STEPS, project, files, advisory=ADVISORY)
    from config_new_datasets import review_dir
    review = os.path.join(review_dir(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                  'output', project)), f'{project} review.xlsx')
    if os.path.isfile(review):
        print(f"\n  Review workbook: {review}")
    return code


if __name__ == '__main__':
    sys.exit(main())
