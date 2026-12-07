"""
Build ecoinvent_reference_products.json from the ecoinvent database overview.

    python calculators/agri_diesel/build_reference_products.py

The overview (DATABASE_OVERVIEW_FILE in config_new_datasets.py) lists every
activity of the undefined system model with its products, one row per product
and geography.  The pipeline needs only each activity's reference product(s):
the product a dataset without one is given (meta_model_new.
reference_product_from_properties), from the closest ecoinvent activity.

Re-run after an ecoinvent release; the pipeline never reads the overview itself.

Author: Andreas Giakoumatos
"""

import os
import sys
import json
import collections
from datetime import date

# The project root -- the folder holding config_new_datasets.py -- on the
# path, wherever in the project this file sits.
_ROOT = os.path.dirname(os.path.abspath(__file__))
while not os.path.isfile(os.path.join(_ROOT, 'config_new_datasets.py')):
    _ROOT = os.path.dirname(_ROOT)
sys.path.insert(0, _ROOT)
from config_new_datasets import DATABASE_OVERVIEW_FILE, REFERENCE_PRODUCTS_FILE

SHEET = 'Undefined AO'
WANTED = ('Activity Name', 'Product Group', 'Product Name', 'Unit')


def main() -> int:
    from openpyxl import load_workbook
    print(f'Reading {DATABASE_OVERVIEW_FILE} ...')
    wb = load_workbook(DATABASE_OVERVIEW_FILE, read_only=True, data_only=True)
    ws = wb[SHEET]
    products: dict = collections.defaultdict(dict)       # activity -> {product: unit}
    header = None
    for row in ws.iter_rows(values_only=True):
        if header is None:
            header = {str(h).strip(): i for i, h in enumerate(row) if h is not None}
            missing = [w for w in WANTED if w not in header]
            if missing:
                print(f'  sheet {SHEET!r}: columns missing {missing}')
                return 1
            continue
        if str(row[header['Product Group']] or '').strip() != 'reference product':
            continue
        activity = str(row[header['Activity Name']] or '').strip()
        product = str(row[header['Product Name']] or '').strip()
        if activity and product:
            products[activity][product] = str(row[header['Unit']] or '').strip()
    wb.close()
    out = {'_source': os.path.basename(DATABASE_OVERVIEW_FILE),
           '_built': date.today().isoformat(), 'activities': products}
    with open(REFERENCE_PRODUCTS_FILE, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=0, sort_keys=True)
    print(f'{len(products):,} activities written to {REFERENCE_PRODUCTS_FILE}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
