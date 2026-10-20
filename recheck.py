"""
Re-check a project after correcting its output workbooks by hand.

    & .venv\\Scripts\\python.exe recheck.py            # the chooser, as run_pipeline.py
    & .venv\\Scripts\\python.exe recheck.py --no-ui    # the config's project, no review window

Runs, on the workbooks in output/<project>/ as you left them:

    Meta model -- checks and review   every check, the corrections, the review
    Write .spold files                each .spold from the corrected workbook
    Verify output                     complete and current

then opens the review on the re-checked datasets -- the HTML review window
(HTML_REVIEW in the config; --tk for the Tkinter one), as run_pipeline.py does.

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


def main() -> int:
    chosen = choose_datasets('--no-ui' in sys.argv, run_label='Re-check')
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
    # The review of what was just re-checked, as run_pipeline.py opens it:
    # the HTML review window (or the Tkinter one -- meta_model_ui.show_ui).
    if review and code != STOPPED_UNSAVED:
        print()
        print("  Opening the review window...")
        sys.stdout.flush()
        from config_new_datasets import META_MODEL_DIR
        sys.path.insert(0, META_MODEL_DIR)
        from meta_model_ui import show_ui
        show_ui(project=project, filenames=files)
    return code


def run(project: str, files: list) -> int:
    """Re-check the chosen datasets -- also run_pipeline.py's Re-check button."""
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
