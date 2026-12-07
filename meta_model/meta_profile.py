"""
Meta profiles -- GENERATED, do not edit by hand.

What really varies between projects, and so is not in the metadata
standard (meta_standard.py): the vocabulary of each project's activity
names -- its crop or animal families, the shape of their names, the
values seen on each axis, its regions -- and its data entry person.
Everything else (fixed values, ISIC, the wording of the comments) is
the standard's, the same for every project.

Keyed by project, so one run can judge every project at once and
profiling a new project leaves the others intact.

Written by meta_model/build_meta_spec.py -- re-run it with
--write for a new project, or when a project's names change.
"""

PROFILES = {
    'ILCIDAF project full': {
        'datasets': 129,
        'data_entry': {'active_author': 'True'},
        'regions': ('centre', 'islands', 'north east', 'north west', 'south'),
        'families': {
            'clementine production': {
                'datasets': 8,
                'fixed_segments': 3,
                'optional_last': True,
                'segment_counts': [3, 4],
                'open_axes': [False, False, False],
                'axis_labels': ['production_system', 'water_regime', 'grade'],
                'optional_label': 'region',
                'optional_vocabulary': ['centre', 'islands', 'north west', 'south'],
                'vocabulary': [
                    ['conventional', 'integrated', 'organic'],
                    ['irrigated'],
                    ['fresh grade'],
                ],
            },
            'grape production': {
                'datasets': 43,
                'fixed_segments': 4,
                'optional_last': False,
                'segment_counts': [4],
                'open_axes': [True, False, False, False],
                'axis_labels': [None, 'production_system', 'water_regime', 'region'],
                'optional_label': None,
                'optional_vocabulary': [],
                'vocabulary': [
                    ['aglianico del taburno', 'aglianico del vulture', 'asti', 'barbaresco', 'biferno', 'brunello montalcino', 'cabernet sauvignon', 'cannonau', 'castelli romani', 'chianti', 'cinque terre', 'cirò', 'colle della sabina', 'conegliano valdobbiadene', 'conero', 'emilia', 'friuli grave', 'fumin', 'greco di tufo', 'grillo', 'lago caldaro', 'lambrusco mantovano', 'lison pramaggiore', 'montefalco', "montepulciano d'abruzzo", 'nerello mascalese', "nero d'avola", 'orvieto', 'pinot nero', 'primitivo di manduria', 'puglia', 'reggiano lambrusco', 'riesling', 'romagna doc sangiovese superiore', 'romagna predappio doc sangiovese symbiotic wine', 'scavigna', 'terre dell’alta val d’agri', "trebbiano d'abruzzo", 'val polcevara', 'valcalepio', 'valpolicella', 'verdicchio', 'vermentino di sardegna'],
                    ['conventional', 'organic'],
                    ['irrigated'],
                    ['centre', 'islands', 'north east', 'north west', 'south'],
                ],
            },
            'lemon production': {
                'datasets': 9,
                'fixed_segments': 3,
                'optional_last': True,
                'segment_counts': [3, 4],
                'open_axes': [False, False, False],
                'axis_labels': ['production_system', 'water_regime', 'grade'],
                'optional_label': 'region',
                'optional_vocabulary': ['centre', 'islands', 'north west', 'south'],
                'vocabulary': [
                    ['conventional', 'integrated', 'organic'],
                    ['irrigated'],
                    ['fresh grade'],
                ],
            },
            'mandarin production': {
                'datasets': 8,
                'fixed_segments': 3,
                'optional_last': True,
                'segment_counts': [3, 4],
                'open_axes': [False, False, False],
                'axis_labels': ['production_system', 'water_regime', 'grade'],
                'optional_label': 'region',
                'optional_vocabulary': ['centre', 'islands', 'north west', 'south'],
                'vocabulary': [
                    ['conventional', 'integrated', 'organic'],
                    ['irrigated'],
                    ['fresh grade'],
                ],
            },
            'minor citrus fruit production': {
                'datasets': 8,
                'fixed_segments': 3,
                'optional_last': True,
                'segment_counts': [3, 4],
                'open_axes': [False, False, False],
                'axis_labels': ['production_system', 'water_regime', 'grade'],
                'optional_label': 'region',
                'optional_vocabulary': ['islands', 'north west', 'south'],
                'vocabulary': [
                    ['conventional', 'integrated', 'organic'],
                    ['irrigated'],
                    ['fresh grade'],
                ],
            },
            'olive production': {
                'datasets': 24,
                'fixed_segments': 4,
                'optional_last': True,
                'segment_counts': [4, 5],
                'open_axes': [False, False, False, False],
                'axis_labels': ['production_system', 'water_regime', 'training_system', None],
                'optional_label': 'region',
                'optional_vocabulary': ['centre', 'islands', 'north east', 'north west', 'south'],
                'vocabulary': [
                    ['integrated'],
                    ['irrigated', 'non irrigated'],
                    ['full wind', 'poli cone', 'single cone'],
                    ['hill', 'plain'],
                ],
            },
            'orange production': {
                'datasets': 8,
                'fixed_segments': 3,
                'optional_last': True,
                'segment_counts': [3, 4],
                'open_axes': [False, False, False],
                'axis_labels': ['production_system', 'water_regime', 'grade'],
                'optional_label': 'region',
                'optional_vocabulary': ['centre', 'islands', 'north west', 'south'],
                'vocabulary': [
                    ['conventional', 'integrated', 'organic'],
                    ['irrigated'],
                    ['fresh grade'],
                ],
            },
            'wheat grain production': {
                'datasets': 21,
                'fixed_segments': 3,
                'optional_last': True,
                'segment_counts': [3, 4],
                'open_axes': [False, False, False],
                'axis_labels': [None, 'production_system', 'water_regime'],
                'optional_label': 'region',
                'optional_vocabulary': ['centre', 'islands', 'north east', 'north west', 'south'],
                'vocabulary': [
                    ['common', 'durum'],
                    ['conventional', 'organic'],
                    ['non irrigated'],
                ],
            },
        },
    },
    '_prof': {
        'datasets': 6,
        'data_entry': {'active_author': 'True'},
        'regions': (),
        'families': {
            'grape production': {
                'datasets': 6,
                'fixed_segments': 4,
                'optional_last': False,
                'segment_counts': [4],
                'open_axes': [True, False, False, True],
                'axis_labels': [None, 'production_system', 'water_regime', 'region'],
                'optional_label': None,
                'optional_vocabulary': [],
                'vocabulary': [
                    ['asti', 'brunello montalcino', 'grillo', 'lago caldaro', 'puglia', "trebbiano d'abruzzo"],
                    ['conventional'],
                    ['irrigated'],
                    ['centre', 'islands', 'north east', 'north west', 'south'],
                ],
            },
        },
    },
    'cashmere': {
        'datasets': 2,
        'data_entry': {},
        'regions': (),
        'families': {
            'cashmere goat production': {
                'datasets': 2,
                'fixed_segments': 1,
                'optional_last': False,
                'segment_counts': [1],
                'open_axes': [True],
                'axis_labels': [None],
                'optional_label': None,
                'optional_vocabulary': [],
                'vocabulary': [
                    ['farmed', 'nomadic'],
                ],
            },
        },
    },
}
