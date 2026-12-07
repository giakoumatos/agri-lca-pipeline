"""
Meta Profile Builder  (maintenance script -- NOT part of the pipeline)

Induces meta_profile.py: the little about a project's `meta` sheet that the
metadata standard (meta_standard.py) cannot know by itself, because it really
varies between projects.

    python meta_model/build_meta_spec.py                 # preview
    python meta_model/build_meta_spec.py --write         # write it
    python meta_model/build_meta_spec.py --project "X"   # any project

What is induced, per project:

  * its crop or animal families, taken from the first segment of each
    activityName -- no list of crops is hardcoded anywhere;
  * for each family, how many segments its names carry, whether the last one
    is optional (present on some datasets, absent on others -- typically a
    region, absent on the national average), and the vocabulary observed at
    each position;
  * the project's region names;
  * its data entry: the person who enters the data and whether they are the
    active author, where most of its datasets agree.

Everything else -- the fixed values, the ISIC classes, the wording of every
comment -- is the standard's, the same for every project.

Author: Andreas Giakoumatos
Last Updated: 2026-12-07
"""

import os
import sys
import glob
import argparse
import collections

import pandas as pd

# The project root -- the folder holding config_new_datasets.py -- on the
# path, wherever in the project this file sits.
_ROOT = os.path.dirname(os.path.abspath(__file__))
while not os.path.isfile(os.path.join(_ROOT, 'config_new_datasets.py')):
    _ROOT = os.path.dirname(_ROOT)
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config_new_datasets import INPUT_PROJECT_FOLDER, BASE_DIR
import meta_spec as spec
from meta_standard import _PLACEHOLDER as PLACEHOLDER_RE

PROFILE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'meta_profile.py')

# An axis is treated as an open identifier rather than a controlled vocabulary
# when at least this share of the family's datasets carry a distinct value.
_OPEN_AXIS_SHARE = 0.5

# How sure the project has to be before a value is its own: the data entry
# person is the project's when at least this share of its datasets agree.
MAJORITY_SHARE = 0.75


# ── Reading the project ───────────────────────────────────────────────────────

def project_files(project_dir: str) -> list:
    from config_new_datasets import is_review_workbook
    return [p for p in sorted(glob.glob(os.path.join(project_dir, '*.xlsx')))
            if not os.path.basename(p).startswith('~')
            and 'master_data' not in os.path.basename(p)
            and 'meta_model_report' not in os.path.basename(p)
            and not is_review_workbook(p)]


def collect(project_dir: str) -> tuple:
    """Read every dataset's meta rows.  Returns (all_rows, by_family, n_files)."""
    files = project_files(project_dir)
    all_rows, by_family = [], collections.defaultdict(list)
    for path in files:
        try:
            meta = pd.read_excel(path, sheet_name='meta')
        except Exception:
            continue
        for _, row in meta.iterrows():
            segments = spec.canonical_segments(row.get('activityName'))
            if not segments:
                continue
            all_rows.append(row)
            by_family[segments[0]].append((row, segments))
    return all_rows, by_family, len(files)


def _clean(value) -> str:
    if value is None:
        return ''
    text = str(value)
    return '' if text.strip().lower() in ('nan', 'none') else text.strip()


def induce_name_shape(entries: list) -> dict:
    """
    Work out the shape of one family's activityNames.

    fixed_segments  how many segments every name of this family carries
    optional_last   whether some names carry one more (a region, say, absent
                    on a national average)
    vocabulary      the values seen at each fixed position
    optional_vocab  the values seen in the optional trailing position
    """
    counts = collections.Counter(len(segments) - 1 for _, segments in entries)
    fixed  = min(counts)
    longest = max(counts)
    optional_last = longest == fixed + 1

    vocabulary = [set() for _ in range(fixed)]
    optional_vocab = set()
    for _row, segments in entries:
        axes = segments[1:]
        body = axes[:fixed] if (optional_last and len(axes) > fixed) else axes[:fixed]
        for index, value in enumerate(body):
            if index < fixed:
                vocabulary[index].add(value)
        if len(axes) > fixed:
            optional_vocab.add(axes[-1])

    # An axis whose values are nearly all distinct is an open identifier (the
    # grape variety: 43 values across 43 datasets), not a controlled
    # vocabulary. New values there are normal and must not be reported; an
    # axis with few repeated values is controlled, and a new value IS worth
    # reporting.
    n = len(entries)
    open_axes = [len(v) >= max(2, _OPEN_AXIS_SHARE * n) for v in vocabulary]

    # Name each axis from what it holds, so the generator can find the
    # production system and water regime without per-project slot labels.
    axis_labels = [spec.label_axis(v) for v in vocabulary]
    optional_label = spec.label_axis(optional_vocab) or ('region' if optional_vocab else None)

    return {
        'segment_counts': sorted(counts),
        'fixed_segments': fixed,
        'optional_last':  optional_last,
        'vocabulary':     [sorted(v) for v in vocabulary],
        'open_axes':      open_axes,
        'axis_labels':    axis_labels,
        'optional_label': optional_label,
        'optional_vocabulary': sorted(optional_vocab),
        'irregular': sorted(c for c in counts if c not in (fixed, fixed + 1)),
    }


def majority_value(values: list) -> tuple:
    """Return (value, share) of the most common non-empty value."""
    cleaned = [v for v in (_clean(x) for x in values) if v]
    if not cleaned:
        return None, 0.0
    value, n = collections.Counter(cleaned).most_common(1)[0]
    return value, n / len(cleaned)


def build(all_rows: list, by_family: dict) -> tuple:
    """Induce the whole profile.  Returns (profile, warnings)."""
    warnings = []
    frame = pd.DataFrame(all_rows)

    # The data entry, where most datasets agree on it.  A placeholder
    # ("[Current User]") is not a person.
    data_entry = {}
    for column, key in (('dataEntryBy_personName', 'person'),
                        ('dataEntryBy_isActiveAuthor', 'active_author')):
        if column not in frame.columns:
            continue
        values = [v for v in frame[column].tolist()
                  if _clean(v) and not PLACEHOLDER_RE.match(_clean(v))]
        value, share = majority_value(values)
        if value is not None and share >= MAJORITY_SHARE:
            data_entry[key] = value
        elif value is not None:
            warnings.append(f'{column}: no value reaches {MAJORITY_SHARE:.0%} '
                            f"(most common {value!r} at {share:.0%}) -- not the project's")

    families = {}
    for family, entries in sorted(by_family.items()):
        shape = induce_name_shape(entries)
        if shape['irregular']:
            warnings.append(f'{family}: activityNames with {shape["irregular"]} axes do not fit '
                            f'the {shape["fixed_segments"]}(+1) shape of the rest')
        families[family] = {
            'datasets':  len(entries),
            **{k: v for k, v in shape.items() if k != 'irregular'},
        }

    # Cross-family pass: regions are not a fixed vocabulary anyone can list,
    # but a project names them consistently.  Whatever appears as the optional
    # trailing axis of one family is this project's region vocabulary, so an
    # unlabelled axis drawn entirely from it is a region too -- that is how
    # grape's region gets found, where it is a fixed axis rather than an
    # optional one.
    regions = set()
    for info in families.values():
        if info.get('optional_label') == 'region':
            regions.update(info.get('optional_vocabulary') or [])
    if regions:
        for info in families.values():
            for index, label in enumerate(info['axis_labels']):
                if label is None and not info['open_axes'][index]:
                    values = set(info['vocabulary'][index])
                    if values and values <= regions:
                        info['axis_labels'][index] = 'region'

    return {'data_entry': data_entry, 'families': families,
            'regions': sorted(regions)}, warnings


def existing_profiles() -> dict:
    """
    The profiles already recorded, so profiling one project does not erase the
    others.  This is what lets a single run judge every project at once.
    """
    try:
        import importlib
        import meta_profile
        importlib.reload(meta_profile)
        return dict(getattr(meta_profile, 'PROFILES', {}) or {})
    except Exception:
        return {}


def render(profiles: dict) -> str:
    """Render the whole PROFILES table -- every project, not just this one."""
    out = [
        '"""',
        'Meta profiles -- GENERATED, do not edit by hand.',
        '',
        'What really varies between projects, and so is not in the metadata',
        "standard (meta_standard.py): the vocabulary of each project's activity",
        'names -- its crop or animal families, the shape of their names, the',
        'values seen on each axis, its regions -- and its data entry person.',
        'Everything else (fixed values, ISIC, the wording of the comments) is',
        "the standard's, the same for every project.",
        '',
        'Keyed by project, so one run can judge every project at once and',
        'profiling a new project leaves the others intact.',
        '',
        'Written by meta_model/build_meta_spec.py -- re-run it with',
        "--write for a new project, or when a project's names change.",
        '"""',
        '',
        'PROFILES = {',
    ]
    for project, profile in sorted(profiles.items()):
        entry = dict(sorted((profile.get('data_entry') or {}).items()))
        out.append(f'    {project!r}: {{')
        out.append(f'        {"datasets"!r}: {profile.get("datasets", 0)},')
        out.append(f'        {"data_entry"!r}: {entry!r},')
        out.append(f'        {"regions"!r}: {tuple(profile.get("regions") or ())!r},')
        out.append(f'        {"families"!r}: {{')
        for family, info in sorted((profile.get('families') or {}).items()):
            out.append(f'            {family!r}: {{')
            for field in ('datasets', 'fixed_segments', 'optional_last',
                          'segment_counts', 'open_axes', 'axis_labels',
                          'optional_label', 'optional_vocabulary'):
                out.append(f'                {field!r}: {info.get(field)!r},')
            out.append(f'                {"vocabulary"!r}: [')
            for values in info.get('vocabulary') or []:
                out.append(f'                    {values!r},')
            out.append('                ],')
            out.append('            },')
        out.append('        },')
        out.append('    },')
    out.append('}')
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', default=INPUT_PROJECT_FOLDER)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()

    project_dir = os.path.join(BASE_DIR, 'output', args.project)
    if not os.path.isdir(project_dir):
        print(f"  ERROR: reference project not found: {project_dir}")
        return 1

    print(f"1. Reading reference project {args.project!r}...")
    all_rows, by_family, n_files = collect(project_dir)
    if not all_rows:
        print("   No meta rows found.")
        return 1
    print(f"   {n_files} dataset(s), {len(by_family)} family(ies).")

    print("\n2. Inducing the profile...")
    profile, warnings = build(all_rows, by_family)
    print(f"   data entry  : {profile['data_entry'] or '(none agreed)'}")
    print(f"   families    : {len(profile['families'])}")
    for family, info in sorted(profile['families'].items()):
        shape = f'{info["fixed_segments"]}{"(+1)" if info["optional_last"] else ""} axes'
        print(f'     {family:<32} {info["datasets"]:>4} datasets  {shape}')
    for warning in warnings[:12]:
        print(f'   WARNING: {warning}')
    if len(warnings) > 12:
        print(f'   ... and {len(warnings) - 12} more warning(s)')

    profiles = existing_profiles()
    was_known = args.project in profiles
    profile["datasets"] = n_files
    profiles[args.project] = profile
    text = render(profiles)

    others = [name for name in profiles if name != args.project]
    print(f"   {'updated' if was_known else 'added'} profile for {args.project!r}; "
          f"{len(others)} other project(s) kept: {others}")

    if not args.write:
        print(f"   ({len(text.splitlines())} lines)  Re-run with --write to save "
              f"{os.path.basename(PROFILE_FILE)}.")
        return 0

    open(PROFILE_FILE, 'w', encoding='utf-8').write(text)
    print(f"\n3. Written: {PROFILE_FILE}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
