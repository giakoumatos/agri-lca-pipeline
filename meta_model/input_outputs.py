"""
Every input with the outputs it implies.

What an activity takes in has to leave it again, and the inventory has to say
where.  Irrigation water evaporates or drains away; the nitrogen of a
fertiliser volatilises and leaches; the carbon of urea and lime goes up as
CO2; land transformed to an orchard was transformed from something.  An input
without its outputs leaves the dataset unbalanced -- 90 irrigated grape and
citrus datasets bought irrigation and emitted no water at all.

Each rule names the inputs it applies to, the outputs they require and --
wherever the dataset or a fixed rule settles it -- the amount each output
should have.  A missing or wrong output is reported WITH that amount, and the
amounts are offered as the proposed fix ("Water (air / ...) = 0.036 m3"), so
`yes` in your_fix writes them:

  irrigation (m3)            Water to air (non-urban), to surface water and to
                             ground water, adding up to the irrigation.  To air
                             the share the crop consumes (the irrigation
                             efficiency: the one the dataset states, else the
                             technique's; citrus, olive, grape: drip, 0.9),
                             the rest 80 % to surface water and 20 % to ground
                             water -- the WFLDB water balance of ecoinvent's
                             own irrigated crops; outputs that add up but
                             not in the technique's shares are reported
                                                                     15 (Checks)
  water taken or bought      a Water output for it, unless its comment says
                             the product takes it up.  In a livestock
                             dataset the animals drink it, consumed: the
                             water its comment says cleans needs one, all
                             of it; water the data do not split (drinking
                             and cleaning water together, or of no stated
                             use) releases 17 % to surface water, the rest
                             consumed -- WFLDB's default (Nemecek et al.
                             2019, section 3.5.5), computed and written
                                                                     15 (Checks)
  nitrogen: fertiliser,      Ammonia, Dinitrogen monoxide and Nitrogen oxides
    manure, compost          to air, Nitrate to water.  Nitrogen oxides missing
                             beside a Dinitrogen monoxide: 0.21 x it, the method
                             of ecoinvent's Swiss crops and of these projects
                             (WFLDB derives it from the N applied instead).
                             Not in a livestock dataset: the animals' rule
                             below covers its nitrogen emissions
                                                           11 (Checks) / 21 (agri)
  phosphorus: fertiliser,    Phosphate or Phosphorus to water         11 (Checks)
    manure, compost
  nitrogen, phosphorus       each missing emission computed with the factors
                             the project's other datasets are (their crop's
                             alone, where it has its own: kg NH3-N, N2O, NO3
                             per kg N, NOx per N2O,
                             P per kg P2O5); one there but more than 10 % off
                             them is reported with the amount they give
                                                           11 (Checks) / 21 (agri)
  phosphorus fertiliser,     heavy metals to agricultural soil        11 (Checks)
    manure, compost
  urea, carbonate lime,      Carbon dioxide, fossil to air: the carbon they
    fuel bought unburned     carry x 44/12 -- urea 0.20, limestone 0.12,
                             dolomite 0.13 kg C/kg (IPCC 2006, as ecoinvent's
                             crops: 0.733 kg CO2 per kg urea), any other the
                             Master Data carbon content; less is missing
                             CO2, more is carbon from nowhere          11 (Checks)
  pesticide                  its emission -- OLCA-Pest's (step 1), or else
                             ecoinvent's default: all of it to agricultural soil
                                                                      11 (Checks)
  fertiliser, pesticide      their packaging                            19 (agri)
  Transformation, from       Transformation, to of the same area, and the
                             other way round                         22 (Checks)
  Occupation                 a Transformation, from and to the land it
                             occupies, as the checklist's FO calculations
                             compute it: 10000 m2 / the stated yield for an
                             annual crop, 10000 m2 / (the stated yield x the
                             years of cultivation) for a perennial one
                             (written by meta_model_new.transformation_from_yield)
                                                                     22 (Checks)
  Carbon dioxide, in air     the carbon of the products and of the biogenic
                             emissions (organic carbon to soil among them),
                             less the carbon of the seed or seedlings
                                                                      11 (Checks)
  Energy, gross calorific    the heating value, net of the products, less
    value, in biomass        that of the seed or seedlings -- the ecoinvent
                             growth balance (LCIA, "Carbon, water, and
                             energy balances in biomass growth processes")
                                                                      11 (Checks)
  livestock (feed, animals)  by the WFLDB guidelines (Nemecek et al. 2019,
                             v3.5): Methane, non-fossil, Ammonia, Dinitrogen
                             monoxide and Nitrogen oxides to air, Nitrate to
                             ground water (section 3.12.2), each missing one
                             proposed with WFLDB's formula and its section in
                             the comment.  The enteric methane computed where
                             the feed intake is known: GE x Ym / 55.65, GE
                             18.45 MJ per kg feed dry matter, Ym of Tab. 10
                             (cattle: 6.5 % down to 3.0 % at 90 % cereals and
                             compound feed), and written; Nitrogen oxides
                             from the manure's ammonia, WFLDB splitting the
                             nitrogen volatilised 60 % NH3, 40 % NOx.  The
                             same calculations check the amounts there,
                             unless the flow's comment names a newer method
                             (IPCC 2019, SALCA, Agrammon, a source of 2020
                             on)                         11 (Checks) / 21 (agri)

Every other input needs no output of its own in the dataset -- seed, field
operations, transport, electricity, machinery, buildings, potassium (no field
emission of its own): their emissions are in the datasets they come from.

Which output is wrong, where an amount does not add up, is often not
derivable; where it is (one of the three water outputs missing, one side of a
land transformation equal to the occupation), the correct value is stated.

The amounts the water and nutrient rules compute come from models that are
not verified: each project chooses its own in config/models/
emission_models.json.  A project not listed there gets the findings -- an
input without its outputs, outputs that do not add up -- but no amounts
computed and nothing corrected automatically.  The livestock rules are the
exception: they follow one cited method, the WFLDB guidelines, in every
project, as the CO2 of urea follows IPCC 2006.
"""

import collections
import json
import os
import re


from meta_spec import find_yield, format_yield
from skill_checks import _number, _text, master_data, OWN_PRODUCTS

ROW_WATER = '15 (Checks)'
ROW_BALANCE = '11 (Checks)'
ROW_NITROGEN = '11 (Checks) / 21 (agri)'
ROW_PACKAGING = '19 (agri)'
ROW_LAND = '22 (Checks)'
# The rows these rules answer in full, for the review's Checklist status.  The
# water and mass balances (15, 11) are only answered in part -- the water in
# the products' wet mass, the dry-mass balance are not checked -- so a
# dataset without a finding is not marked OK there.
CHECKED_ROWS = (ROW_PACKAGING, ROW_LAND)

KIND_IRRIGATION = 'irrigation without its water outputs'
KIND_IRRIGATION_BALANCE = 'water outputs do not add up to the irrigation'
KIND_IRRIGATION_TECHNIQUE = 'water outputs do not follow the irrigation technique'
KIND_WATER = 'water taken in without a water output'
KIND_NITROGEN = 'nitrogen applied without its emissions'
KIND_PHOSPHORUS = 'phosphorus applied without its emission to water'
KIND_NUTRIENT_MODEL = "nutrient emissions off the project's emission model"
KIND_METALS = 'fertiliser without heavy-metal emissions'
KIND_METALS_HERD = 'heavy metals of feed, excreta and fertiliser not given'
KIND_FOSSIL_CO2 = 'carbon of urea, lime or fuel not emitted as CO2'
KIND_PESTICIDE = 'pesticide without its emission'
KIND_PACKAGING = 'fertiliser or pesticide without packaging'
KIND_LAND_BALANCE = 'land transformed from and to differ'
KIND_LAND_PAIR = 'land transformation without its counterpart'
KIND_OCCUPATION = 'land occupation without transformation'
KIND_LAND_TYPE = 'land transformed to another use than it occupies'
KIND_CO2_UPTAKE = 'CO2 uptake differs from the carbon in the products'
KIND_ENERGY_UPTAKE = 'energy uptake differs from the energy in the products'
KIND_LIVESTOCK = 'livestock without enteric and manure emissions'
KIND_ENTERIC = 'livestock without its enteric methane emission'
KIND_LIVESTOCK_CALC = 'livestock emission off its calculation'
KIND_LIVESTOCK_WATER = 'livestock water without its release'
KIND_MACHINERY = 'machinery given instead of its field operation'

# The machines that stand for one field operation, and that operation:
# ecoinvent models the work per hectare, the machine, the tractor and the
# diesel included, so a dataset giving the farm's machine in kg instead is
# asked what the flow represents.  General machinery (tractors, trailers,
# "agricultural machinery, unspecified") serves every operation: not here.
MACHINERY_OPERATIONS = {
    'harvester': 'combine harvesting',
    'agricultural machinery, tillage': 'tillage (ploughing, harrowing or cultivating)',
    'liquid manure tank trailer': 'liquid manure spreading, by vacuum tanker',
}
# A field operation whose passes were calculated from the machinery the data
# give (the review's machinery-to-operation method): its comment says so.
_FROM_MACHINERY_RE = re.compile(r'([\d.]+) (\w+) passes per ha\b.*?calculated from the (.+?) given '
                                r'in the data', re.I | re.S)

# Answered with exchange amounts, one "Name (compartment / subcompartment) =
# amount unit" per line -- the correct values the finding reports, offered as
# its proposed fix (meta_model_new.answer_amounts).
AMOUNT_KINDS = (KIND_IRRIGATION, KIND_IRRIGATION_BALANCE, KIND_IRRIGATION_TECHNIQUE, KIND_NITROGEN, KIND_PHOSPHORUS,
                KIND_NUTRIENT_MODEL, KIND_FOSSIL_CO2, KIND_PESTICIDE, KIND_LAND_BALANCE, KIND_LAND_PAIR,
                KIND_CO2_UPTAKE, KIND_ENERGY_UPTAKE, KIND_LIVESTOCK, KIND_ENTERIC, KIND_LIVESTOCK_CALC,
                KIND_LIVESTOCK_WATER)
# Amounts set by another method than the one the dataset used: an answer
# replaces the row's comment with its calculation instead of adding to it.
RECALCULATED_KINDS = (KIND_LIVESTOCK_CALC,)
# The correct values are each dataset's own, so each dataset answers for itself.
DATASET_SPECIFIC_KINDS = AMOUNT_KINDS + (KIND_WATER,)
# Every kind whose typed answer is read as rows -- never as a new name for the
# input the finding is filed under.  (A land use, KIND_LAND_TYPE, is a name.)
ANSWER_KINDS = AMOUNT_KINDS + (KIND_WATER, KIND_METALS, KIND_METALS_HERD, KIND_PACKAGING,
                              KIND_OCCUPATION, KIND_MACHINERY)

PLACEHOLDER = '«amount»'

# The livestock rules' method, cited in every flow they write or propose: the
# newest WFLDB guidelines.
WFLDB = 'Nemecek et al. 2019, WFLDB guidelines v3.5'

# ── The project's emission models ───────────────────────────────────────────
# Irrigation efficiencies and the water balance, the technique of a crop, the
# fate of spraying water, the factors filling what a project's datasets do not
# show: models chosen per project (config/models/emission_models.json), never
# fixed here.
_SETTINGS_CACHE: list = [None, {}]          # [the file's mtime, {project: models}]


def emission_settings(project) -> dict:
    """The emission models `project` uses -- {} when it uses none."""
    from config_new_datasets import EMISSION_MODELS_FILE
    try:
        stamp = os.path.getmtime(EMISSION_MODELS_FILE)
    except OSError:
        return {}
    if _SETTINGS_CACHE[0] != stamp:
        try:
            with open(EMISSION_MODELS_FILE, encoding='utf-8') as handle:
                _SETTINGS_CACHE[:] = [stamp, json.load(handle)]
        except (OSError, ValueError):
            _SETTINGS_CACHE[:] = [stamp, {}]
    return _SETTINGS_CACHE[1].get(project) or {}


# ── Water ───────────────────────────────────────────────────────────────────
# The share of the irrigation water the crop consumes (evapotranspiration, to
# air) is the irrigation efficiency: the one the dataset states ("an
# irrigation-efficiency factor of 0.60"), else its technique's in the
# project's models; the rest runs off and percolates in the project's split.
_TECHNIQUES = (
    ('drip', re.compile(r'\bdrip\b|micro-?irrigat|\btrickle\b|locali[sz]ed irrigation', re.I)),
    ('sprinkler', re.compile(r'sprinkl|\bpivot\b', re.I)),
    ('surface', re.compile(r'surface irrigation|\bfurrow|\bflood|\bbasin\b|border irrigation'
                           r'|\btanker\b', re.I)),
)
_EFFICIENCY_RE = re.compile(r'efficien\w*(?:[- ]factor)?\s*(?:of|=|:|is)?\s*(\d+(?:[.,]\d+)?)\s*(%?)'
                            r'|(\d+(?:[.,]\d+)?)\s*%\s*(?:irrigation\s+)?efficien', re.I)
WATER_AIR = ('air', 'non-urban air or from high stacks')
WATER_SURFACE = ('water', 'surface water')
WATER_GROUND = ('water', 'ground-')
_IRRIGATION_RE = re.compile(r'^irrigation\b', re.I)
# Water taken from nature that its comment states is for irrigation (the
# livestock tool opens the comment with its use: "Use: irrigation of ...").
_IRRIGATION_USE_RE = re.compile(r'^\s*use:\s*irrigation\b', re.I)
_BOUGHT_WATER_RE = re.compile(r'^(?:tap water|water, (?:deionised|decarbonised|completely softened'
                              r'|ultrapure|unspecified)|water$)', re.I)
_SPRAY_WATER_RE = re.compile(r'applica\w* of (?:the )?(?:chemical|fertili|pesticid|plant protection|'
                             r'treatment)|spray|dilut', re.I)
_ABSORBED_RE = re.compile(r'absorb|incorporat|taken up by|into the product|in the product', re.I)
# Water a livestock input's comment says cleans the stable, the milking
# equipment, the animals -- and says the animals drink.
_CLEANING_RE = re.compile(r'clean|\bwash|\brins|\bflush|hygien|disinfect', re.I)
_DRINKING_RE = re.compile(r'drink|\bwatering\b|livestock water'
                          r"|for (?:the )?(?:animals|herd|livestock)\b(?!['’]s)", re.I)   # not "for the herd's year"
# Water a livestock input's comment says is consumed: the data's own fate of it.
_CONSUMED_RE = re.compile(r'\bconsum', re.I)
# The share of the water animal production uses (drinking and cleaning) that
# is released where no data say: WFLDB, after Shaffer (2008); the rest, 83 %,
# is consumed.
LIVESTOCK_WATER_RELEASED = 0.17
_WATER_TOLERANCE = 0.02
_TECHNIQUE_TOLERANCE = 0.02      # of the irrigation, to air

# ── Nutrients ───────────────────────────────────────────────────────────────
_OPERATION_RE = re.compile(r'spreading|loading|\bby\b|^application of|^diesel used in', re.I)
_ORGANIC_RE = r'\bmanure\b|\bslurry\b|\bcompost\b|\bdigestate\b|sewage sludge|\bguano\b'
_NITROGEN_RE = re.compile(r'nitrogen fertili[sz]er|\burea\b|ammoni|nitrate|\bnpk\b|' + _ORGANIC_RE, re.I)
_PHOSPHORUS_RE = re.compile(r'phosphorus fertili[sz]er|phosphate|phosphoric acid|\bnpk\b|'
                            + _ORGANIC_RE, re.I)
_POTASSIUM_RE = re.compile(r'potassium fertili[sz]er|potassium (?:chloride|sulfate|nitrate)'
                           r'|\bpotash\b|\bnpk\b', re.I)
N_EMISSIONS = (('Ammonia', 'air', 'non-urban air or from high stacks'),
               ('Dinitrogen monoxide', 'air', 'non-urban air or from high stacks'),
               ('Nitrogen oxides', 'air', 'non-urban air or from high stacks'),
               ('Nitrate', 'water', 'ground-'))
P_EMISSIONS = (('Phosphate', 'water', 'ground-'), ('Phosphate', 'water', 'surface water'),
               ('Phosphorus', 'water', 'surface water'))
HEAVY_METALS = ('Cadmium', 'Chromium', 'Copper', 'Lead', 'Mercury', 'Nickel', 'Zinc')

# ── Carbon ──────────────────────────────────────────────────────────────────
CO2_PER_C = 44.0 / 12.0
_UREA_RE = re.compile(r'^urea\b|\burea ammonium nitrate\b|, as n, from urea\b', re.I)
_LIME_RE = re.compile(r'\blimestone\b|calcium carbonate|\bdolomite\b|\bchalk\b', re.I)
_FUEL_RE = re.compile(r'^(?:diesel|petrol|gasoline|light fuel oil|heavy fuel oil|kerosene'
                      r'|liquefied petroleum gas)\b', re.I)
# Carbon per kg of urea CO(NH2)2, CaCO3 and CaMg(CO3)2: the IPCC 2006 factors
# (vol. 4, ch. 11, eq. 11.12-11.13) ecoinvent's own crops reproduce -- 0.733 kg
# CO2 per kg urea, 0.44 per kg limestone.  Urea as N carries 12 g C per 28 g N.
_CARBON_FALLBACK = (('as n, from urea', 12.0 / 28.0), ('urea', 0.20), ('dolomite', 0.13),
                    ('limestone', 0.12), ('calcium carbonate', 0.12), ('chalk', 0.12))
FOSSIL_CO2 = ('Carbon dioxide, fossil', 'air', 'non-urban air or from high stacks')
_CARBON_TOLERANCE = 0.05
# Biogenic carbon leaving as an emission, kg C per kg of the flow -- 'Organic
# carbon' to soil is the carbon of residues worked into the soil.
_BIOGENIC_C = {'Carbon dioxide, non-fossil': 12.0 / 44.0, 'Methane, non-fossil': 12.0 / 16.0,
               'Carbon monoxide, non-fossil': 12.0 / 28.0, 'Organic carbon': 1.0}
# The seed or seedlings a crop is grown from: what they bring is not grown.
_SEED_RE = re.compile(r'\bfor (?:sowing|planting)\b|\bseed(?:s|lings?)?\b', re.I)
ENERGY_UPTAKE = 'Energy, gross calorific value, in biomass'

# ── Pesticides, packaging ───────────────────────────────────────────────────
_PLANT_PROTECTION_RE = re.compile(
    r'-compound\b|^pesticide, unspecified$|\b(?:pesticides?|fungicides?|herbicides?|insecticides?'
    r'|acaricides?|nematicides?|molluscicides?|plant protection products?)\b', re.I)
_PACKAGING_FERTILISER_RE = re.compile(r'^packaging, for fertili[sz]ers', re.I)
_PACKAGING_PESTICIDE_RE = re.compile(r'^packaging, for (?:fertili[sz]ers or )?pesticides', re.I)

# ── Land ────────────────────────────────────────────────────────────────────
_AREA = {'m2': 1.0, 'ha': 10000.0, 'km2': 1e6}
_AREA_TIME = {'m2*year': 1.0, 'm2a': 1.0, 'm2*a': 1.0, 'ha*year': 10000.0, 'ha*a': 10000.0,
              'ha_a': 10000.0, 'haa': 10000.0}
_LAND_TOLERANCE = 0.01
# The land uses the checklist's FO calculations transform once per harvest
# (an annual crop) or once per plantation (a perennial one: an orchard, a
# vineyard, a sown pasture), and its standard comments for them.
_ANNUAL_LAND_RE = re.compile(r'^(?:annual crop|arable land)', re.I)
_PERENNIAL_LAND_RE = re.compile(r'^(?:permanent crop|pasture|grassland)', re.I)
ANNUAL_TRANSFORMATION = ('Transformation for agricultural production is estimated by dividing '
                         '1 ha (10,000 m2) by the yield of the crop')
PERENNIAL_TRANSFORMATION = ('For a perennial crop, 1 ha (10,000 m2) is divided by the total '
                            'yield of the crop during the plantation period')
# Why a transformation was not computed -- the provider message asks for what
# is missing by these.
LAND_NO_YIELD = 'the yield (kg/ha) is not stated in the general comment'
LAND_NO_YEARS = 'the years of cultivation of the plantation are not stated'
LAND_OTHER_USE = 'the land occupied is neither an annual nor a perennial crop'
# The years a plantation is cultivated, as its texts state them: "a lifespan
# of 50 years", "the lifetime years of the orchard (25)", "25 years of
# cultivation", "a productive life of 22 years".  Only a sentence about the
# plantation counts -- a tractor's or a building's lifetime is no crop's.
_YEARS_RE = re.compile(
    r'(?:life\s*-?\s*(?:time|span)|productive (?:life|period|phase|years)|years of '
    r'(?:cultivation|production)|plantation (?:life|period|duration)|crop duration|duration of the '
    r'(?:plantation|orchard|vineyard|grove|crop))[^.\d]{0,40}?(\d+(?:[.,]\d+)?)\s*(?:years?\b|yrs?\b|a\b|\))'
    r'|(\d+(?:[.,]\d+)?)[- ]years?\s+(?:of\s+)?(?:life\s*-?\s*(?:time|span)|productive life'
    r'|cultivation|production)\b', re.I)
_PLANTATION_RE = re.compile(r'orchard|plantation|grove|vineyard|\bvines?\b|\btrees?\b|\bcrop\b'
                            r'|\bstand\b|pasture|meadow|grassland|sward', re.I)
_MACHINERY_RE = re.compile(r'tractor|machine|equipment|implement|building|shed|greenhouse|'
                           r'irrigation system|pump|tank|engine|vehicle', re.I)
_PLANTING_INPUT_RE = re.compile(r'orchard|seedling|sapling|planting|vine\b|tree|nursery', re.I)

# ── Livestock ───────────────────────────────────────────────────────────────
# By the WFLDB guidelines (WFLDB above), their factors IPCC 2006 Tier 2.
_FEED_RE = re.compile(r'\bfeed\b|\bsilage\b|\bhay\b|\bfodder\b|\bconcentrate\b|\bforage\b', re.I)
_AIR = ('air', 'non-urban air or from high stacks')
# The emissions of animal production (section 3.12.2).
LIVESTOCK_EMISSIONS = (('Methane, non-fossil', *_AIR), ('Ammonia', *_AIR),
                       ('Dinitrogen monoxide', *_AIR), ('Nitrogen oxides', *_AIR),
                       ('Nitrate', 'water', 'ground-'))
# WFLDB's figures for each animal, the first whose words the activity or its
# product has: Ym, the share of the gross energy intake lost as enteric
# methane (Tab. 10); Bo, the m3 CH4 a kg of the manure's volatile solids gives
# (Tab. 11); kg N per kg of the manure's dry matter (Tab. 9); kg N2O-N per kg
# N left on pasture (IPCC 2006, Tab. 11.1; section 3.9.5.2).  None: WFLDB has
# no value for it.
_ANIMALS = (
    ('lambs', r'\blambs?\b', 0.045, 0.19, 0.034, 0.01),
    ('sheep', r'\bsheep\b|\bewes?\b|\bwool\b|\bmutton\b', 0.065, None, 0.034, 0.01),
    ('goats', r'\bgoats?\b|\bcashmere\b', 0.065, None, None, 0.01),
    ('pigs', r'\bpigs?\b|\bswine\b|\bsows?\b|\bpiglets?\b|\bhogs?\b|\bpork\b', 0.006, 0.45, 0.070, 0.02),
    ('laying hens', r'\blaying hens?\b|\beggs?\b', 0.0016, 0.39, 0.073, 0.02),
    ('turkeys', r'\bturkeys?\b', 0.0016, 0.36, 0.055, 0.02),
    ('broilers', r'\bbroilers?\b|\bchickens?\b', 0.0016, 0.36, 0.055, 0.02),
    ('poultry', r'\bpoultry\b|\bducks?\b|\bgeese\b|\bhens?\b', 0.0016, None, None, 0.02),
    ('horses', r'\bhorses?\b', 0.025, None, None, 0.01),
    ('dairy cows', r'^(?=.*\b(?:cows?|cattle|dairy)\b).*\b(?:dairy|milk)\b', 0.065, 0.24, 0.045, 0.02),
    ('cattle', r'\bcattle\b|\bcows?\b|\bcalf\b|\bcalves\b|\bheifers?\b|\bsteers?\b|\bbulls?\b|'
               r'\bsuckler\b|\bbeef\b|\boxen\b|\bveal\b', 0.065, 0.18, 0.045, 0.02),
)
_ISIC_ANIMALS = {'0141': 'cattle', '0142': 'horses', '0145': 'pigs', '0146': 'poultry'}
# Cattle: Ym linearised from 6.5 % on no concentrate to 3.0 % on 90 % or more
# (Fig. 6), concentrate being "cereals and compounds".
YM_CATTLE, YM_FEEDLOT, FULL_CONCENTRATE = 0.065, 0.03, 0.9
GE_PER_KG_DM = 18.45                # MJ per kg feed dry matter (IPCC 2006)
CH4_MJ_PER_KG = 55.65
# Feed, by its Master Data CPC: crops (01, not seed for sowing), grain mill
# products (231), oil-cake and oilseed meals (2191, 2192), animal feed
# preparations (233); concentrate, WFLDB's cereals and compounds: 011, 231, 233.
_FEED_CPC_RE = re.compile(r'^(?:01(?!94)|231|219[12]|233)')
_CONCENTRATE_CPC_RE = re.compile(r'^(?:011|231|233)')
_GRAZING_RE = re.compile(r'graz|pasture|meadow|grassland|rangeland|nomadic|transhuman', re.I)
_GRAZED_FEED_RE = re.compile(r'\bgrass\b|\bpasture\b|\bgrazed\b|\bherbage\b', re.I)
_HOUSED_RE = re.compile(r'\bhous|\bstable|\bbarn|feedlot|confine|indoor|\bsheds?\b|\bstall|slurry'
                        r'|deep litter', re.I)
_NO_LEACHING_RE = re.compile(r'\bno\s+(?:nitrogen\s+|nitrate\s+|N\s+)?leaching\b'
                             r'|\bleach\w*\b[^.;]{0,40}?\b(?:is|are|=)\s*(?:zero|nil|0)(?![\d.,])'
                             r'|frac_?leach\w*\s*=\s*0(?![\d.,])', re.I)
# A method newer than WFLDB v3.5, or the data's own model, named in a flow's
# comment -- IPCC 2019, SALCA, Agrammon, Tier 3, a source of 2020 on: its
# amount is not checked against WFLDB (the newer guideline wins).
_NEWER_METHOD_RE = re.compile(r'IPCC[\s,(]*2019|2019 refinement|\bSALCA\b|\bAgrammon\b|\btier\s*3\b', re.I)
_NEWER_SOURCE_RE = re.compile(r'(?:\bet al\.?|\b[A-Z][A-Za-z&-]+)\s*[,(]?\s*20(?:2\d|[3-9]\d)\b(?![.,]\d)')
# The nitrogen volatilised from excreta and applied manure: 0.197 kg NH3-N and
# 0.015 kg NOx-N per kg N, together FracGASM 0.21 (IPCC 2019, Vol. 4, Ch. 11,
# Annex 11A.8, Table 8A.1, p. 11.39); NOx from fertiliser N, 0.012 kg NOx-N
# per kg N; NOx reported as NO2.
NH3_N_PER_N, NOX_N_PER_N = 0.197, 0.015
NOX_N_PER_NH3_N = NOX_N_PER_N / NH3_N_PER_N
IPCC_8A1 = 'IPCC 2019, Vol. 4, Ch. 11, Annex 11A.8, Table 8A.1, p. 11.39'
NOX_N_PER_FERTILISER_N = 0.012
NO2_PER_N = 46.0 / 14.0
# Fertiliser N below this share of the NH3-N: the ammonia is the manure's.
_FERTILISER_SHARE = 0.05


def _fmt(value) -> str:
    return f'{value:.6g}'


def line(name, compartment, subcompartment, amount, unit, comment='') -> str:
    """One output as the answer gives it: 'Water (air / ...) = 0.036 m3 -- why'."""
    value = amount if isinstance(amount, str) else _fmt(amount)
    return (f'{name} ({compartment} / {subcompartment}) = {value} {unit}'
            + (f' -- {comment}' if comment else ''))


class _Activity:
    """The exchanges of one activity, read once."""

    def __init__(self, name, frame, meta_row, properties):
        self.name = name
        self.meta = meta_row if meta_row is not None else {}
        self.rows = []
        for _, r in frame.iterrows():
            flow = _text(r.get('name'))
            if not flow:
                continue
            self.rows.append({
                'name': flow, 'low': flow.lower(), 'group': _text(r.get('group')),
                'compartment': _text(r.get('compartment')),
                'subcompartment': _text(r.get('subcompartment')),
                'unit': _text(r.get('unitName')), 'amount': _number(r.get('amount')) or 0.0,
                'comment': _text(r.get('comment'))})
        self.properties = properties

    def inputs(self, test, group='FromTechnosphere'):
        return [r for r in self.rows if r['group'] == group and r['amount'] and test(r)]

    def emissions(self, name=None, compartment=None, subcompartment=None, test=None):
        found = []
        for r in self.rows:
            if r['group'] != 'ToEnvironment':
                continue
            if name is not None and r['name'] != name:
                continue
            if compartment is not None and r['compartment'] != compartment:
                continue
            if subcompartment is not None and not (
                    r['subcompartment'] == subcompartment
                    or r['subcompartment'].startswith(subcompartment + ',')):
                continue
            if test is not None and not test(r):
                continue
            found.append(r)
        return found

    def text(self) -> str:
        """What the activity says about itself, for the irrigation technique."""
        return ' '.join(_text(self.meta.get(c)) for c in (
            'activityName', 'technologyComment', 'generalComment', 'includedActivitiesStart'))

    def said_zero(self, flow: str) -> bool:
        """Whether the dataset documents `flow` as zero -- "no nitrate to
        ground water", "N leaching is zero ... nitrate" -- in an exchange
        comment or its texts: an emission it says does not occur is not a
        missing one."""
        import comment_checks
        texts = [r['comment'] for r in self.rows] + [_text(self.meta.get(c)) for c in (
            'generalComment', 'technologyComment', 'includedActivitiesEnd',
            'modellingAndValidation_extrapolations')]
        return any(comment_checks.zero_claims(flow, t) for t in texts if t)

    def products(self):
        return [r for r in self.rows if r['group'] in OWN_PRODUCTS]

    def unit_of_product(self) -> str:
        reference = next((r for r in self.rows if r['group'] == 'ReferenceProduct'), None)
        return reference['unit'] if reference and reference['unit'] else 'unit'


def _operation(row) -> bool:
    return bool(_OPERATION_RE.search(row['low'])) or row['low'].startswith('packaging')


def _carrier(row, pattern, own_basis) -> bool:
    """An input that brings the nutrient onto the field: matching its name,
    and not the share of a multinutrient given as another nutrient
    ('inorganic nitrogen fertiliser, as N, from diammonium phosphate')."""
    low = row['low']
    if _operation(row) or not pattern.search(low) or _PLANT_PROTECTION_RE.search(low):
        return False
    basis = re.search(r', as (n|p2o5|k2o)\b', low)
    return basis is None or basis.group(1) == own_basis


_MD_SPELLINGS: list = [None, {}]        # [the Master Data index, {lowercase name: spelling}]


def _md_name(name, md_elem):
    """The Master Data spelling of an elementary flow name, or None (the first
    spelling Master Data lists; looked up in a table built once per index)."""
    if _MD_SPELLINGS[0] is not md_elem:
        spellings = {}
        for key in md_elem:
            spelling = key.split('|', 1)[0]
            spellings.setdefault(spelling.lower(), spelling)
        _MD_SPELLINGS[:] = [md_elem, spellings]
    return _MD_SPELLINGS[1].get(name.lower())


def _placed(name, compartment, subcompartment, md_elem) -> bool:
    return not md_elem or f'{name}|{compartment}|{subcompartment}' in md_elem


# ── The rules ───────────────────────────────────────────────────────────────

# The crop groups a project can give an irrigation technique of their own
# (its models' crop_technique) -- recognised here, decided there.
CROP_GROUPS = (
    ('citrus orchards', re.compile(r'\b(?:citrus|clementines?|lemons?|limes?|mandarins?|oranges?|'
                                   r'tangerines?|grapefruits?|bergamots?|pomelos?|kumquats?)\b', re.I)),
    ('olive groves', re.compile(r'\bolives?\b', re.I)),
    ('vineyards', re.compile(r'\bgrapes?\b|\bvines?\b|\bvineyards?\b', re.I)),
)


def stated_efficiency(text):
    """The irrigation efficiency a text states (0.6 for '60 %' or 'a factor of
    0.60'), or None."""
    match = _EFFICIENCY_RE.search(str(text or ''))
    if not match:
        return None
    figure = float((match.group(1) or match.group(3)).replace(',', '.'))
    share = figure / 100 if (match.group(2) or match.group(3) or figure > 1) else figure
    return share if 0 < share <= 1 else None


def crop_group(activity_name) -> str:
    """'citrus orchards', 'olive groves', 'vineyards' -- the crop group of
    CROP_GROUPS an activity grows -- or ''."""
    return next((where for where, pattern in CROP_GROUPS if pattern.search(str(activity_name or ''))), '')


def crop_technique(activity_name, model: dict) -> tuple:
    """(technique, crop group) the project's irrigation models give the
    activity's crop, or ('', '')."""
    where = crop_group(activity_name)
    technique = (model.get('crop_technique') or {}).get(where, '') if where else ''
    return (technique, where) if technique in (model.get('efficiency') or {}) else ('', '')


def technique_sentence(technique: str, where: str, model: dict) -> str:
    """The irrigation comment's sentence naming the technique and the water
    balance it gives, in the project's figures."""
    share, surface = model['efficiency'][technique], model.get('not_consumed_to_surface')
    rest = (f', the rest runs off to surface water ({surface:.0%}) and percolates to ground '
            f'water ({1 - surface:.0%})' if surface is not None else '')
    return (f'{technique.capitalize()} irrigation, the irrigation technique of {where} '
            f'(efficiency {share:g}: {share:.0%} of the water is consumed by the crop and '
            f'emitted to air{rest}).')


def names_technique(text) -> bool:
    """Does a text name the irrigation technique, or state its efficiency?"""
    text = str(text or '')
    return bool(_EFFICIENCY_RE.search(text)) or any(p.search(text) for _t, p in _TECHNIQUES)


def _irrigation_technique(act, irrigation, model=None):
    """(efficiency, how it was settled) -- or (None, '') when nothing says.
    The efficiency the irrigation comment states first; then the technique the
    comment or the activity's texts name, or the project gives the crop, at
    the project's efficiency for it (`model`: its irrigation models)."""
    model = model or {}
    efficiency = model.get('efficiency') or {}
    for row in irrigation:
        share = stated_efficiency(row['comment'])
        if share is not None:
            named = [t for t, pattern in _TECHNIQUES if pattern.search(row['comment'])]
            return share, (f'{named[0]} irrigation, the efficiency of {share:g} its comment states'
                           if len(named) == 1 else
                           f'the irrigation efficiency of {share:g} its comment states')
    sources = [('the irrigation comment', ' '.join(r['comment'] for r in irrigation)),
               ('the activity', act.text())]
    for where, text in sources:
        named = [t for t, pattern in _TECHNIQUES if pattern.search(text)]
        if len(named) == 1:
            technique = named[0]
            if technique not in efficiency:
                return None, ''
            return (efficiency[technique],
                    f'{technique} irrigation ({where}), efficiency {efficiency[technique]:g}')
    technique, where = crop_technique(act.name, model)
    if technique:
        share = efficiency[technique]
        return share, f'{technique} irrigation ({where} are {technique}-irrigated), efficiency {share:g}'
    return None, ''


def _water_lines(irrigation_m3, share, how, unit_of_product, model):
    """The three Water outputs of the irrigation: the consumed share to air,
    the rest to surface and ground water in the project's split."""
    to_surface = model['not_consumed_to_surface']
    consumed = irrigation_m3 * share
    rest = irrigation_m3 - consumed
    per = f'm3 per {unit_of_product}'
    source = model.get('balance_source')
    basis = (f'Water balance of {_fmt(irrigation_m3)} {per} of irrigation'
             + (f' ({source})' if source else '') + ': ')
    return [
        line('Water', *WATER_AIR, consumed, 'm3',
             basis + f'the share the crop consumes, {how}, emitted to air.'),
        line('Water', *WATER_SURFACE, rest * to_surface, 'm3',
             basis + f'{to_surface:.0%} of the water not consumed runs off to surface water.'),
        line('Water', *WATER_GROUND, rest * (1 - to_surface), 'm3',
             basis + f'{1 - to_surface:.0%} of the water not consumed percolates to ground water.'),
    ]


def _m3(row):
    unit = row['unit'].lower()
    if unit in ('m3', 'm³'):
        return row['amount']
    if unit in ('l', 'litre', 'liter', 'kg'):
        return row['amount'] / 1000.0
    return None


def water(act, report, prefix, settings=None, livestock=False):
    """`settings`: the project's emission models -- without its irrigation
    models no Water output is computed, only reported missing or off.
    `livestock`: a livestock dataset -- the water it takes in is drunk by the
    animals, consumed, and has no Water output of its own; its cleaning water
    has."""
    settings = settings or {}
    model = settings.get('irrigation') or {}
    balanced = model.get('not_consumed_to_surface') is not None
    irrigation = act.inputs(lambda r: bool(_IRRIGATION_RE.search(r['low']))) + act.inputs(
        lambda r: r['low'].startswith('water,') and bool(_IRRIGATION_USE_RE.search(r['comment'])),
        'FromEnvironment')
    taken = [r for r in act.inputs(lambda r: r['low'].startswith('water,'), 'FromEnvironment')
             + act.inputs(lambda r: bool(_BOUGHT_WATER_RE.search(r['low'])))
             if not _ABSORBED_RE.search(r['comment']) and r not in irrigation]
    irrigated = sum(_m3(r) or 0.0 for r in irrigation)
    other = sum(_m3(r) or 0.0 for r in taken)
    outputs = act.emissions('Water')
    out = sum(_m3(r) or 0.0 for r in outputs)
    product = act.unit_of_product()

    if irrigated > 0:
        slots = {'air': [r for r in outputs if r['compartment'] == 'air'],
                 'surface water': [r for r in outputs if r['subcompartment'] == 'surface water'],
                 'ground water': [r for r in outputs if r['subcompartment'].startswith('ground-')]}
        missing = [s for s, rows in slots.items() if not rows]
        column = prefix + irrigation[0]['name']
        if not outputs:
            share, how = _irrigation_technique(act, irrigation, model) if balanced else (None, '')
            found = 'no Water output for the irrigation'
            note = (f'The activity buys {_fmt(irrigated)} m3 of irrigation per {product} and '
                    f'emits no water. Every m3 of it leaves the field: the crop consumes a '
                    f'share (to air) and the rest drains to surface and ground water, so the '
                    f'three Water outputs add up to the irrigation -- as in ecoinvent\'s own '
                    f'irrigated crops. ')
            if share is not None:
                lines = _water_lines(irrigated, share, how, product, model)
                report(column, found, '\n'.join(l.partition(' -- ')[0] for l in lines),
                       KIND_IRRIGATION, 'BLOCKING',
                       note + f'The share to air follows {how}; replace it with the crop\'s '
                              f'own water use where the data give one.',
                       ROW_WATER, proposal='\n'.join(lines), activity=act.name)
            elif balanced and model.get('efficiency'):
                # An option is one line in the choices cell: its outputs '; '-joined.
                options = []
                for technique, share in model['efficiency'].items():
                    lines = _water_lines(irrigated, share, f'{technique} irrigation, efficiency '
                                                           f'{share:g}', product, model)
                    options.append((f'{technique} irrigation: {share:.0%} to air',
                                    '; '.join(lines)))
                to_surface = model['not_consumed_to_surface']
                report(column, found,
                       f'Water outputs adding up to {_fmt(irrigated)} m3: to air the share the '
                       f'crop consumes, the rest {to_surface:.0%} to surface water '
                       f'and {1 - to_surface:.0%} to ground water',
                       KIND_IRRIGATION, 'BLOCKING',
                       note + 'Neither the irrigation comment nor the activity says which '
                              'technique is used, which sets the share to air: pick it.',
                       ROW_WATER, options=options, activity=act.name)
            else:
                report(column, found, f'Water outputs adding up to {_fmt(irrigated)} m3',
                       KIND_IRRIGATION, 'BLOCKING',
                       note + 'This project has no water model (config/models/'
                              'emission_models.json): give the three outputs from the one the '
                              'data use, and name it in their comments.',
                       ROW_WATER, proposal='\n'.join(line('Water', *place, PLACEHOLDER, 'm3')
                                                     for place in (WATER_AIR, WATER_SURFACE,
                                                                   WATER_GROUND)),
                       activity=act.name)
        else:
            low, high = irrigated, irrigated + other
            if missing or out < low * (1 - _WATER_TOLERANCE) or out > high * (1 + _WATER_TOLERANCE):
                present = ', '.join(f"{r['compartment']}/{r['subcompartment']} {_fmt(r['amount'])}"
                                    for r in outputs)
                proposal, expected = '', f'Water outputs adding up to {_fmt(irrigated)} m3'
                if other > 0:
                    expected = (f'Water outputs to air, surface water and ground water for the '
                                f'{_fmt(irrigated)} m3 of irrigation, besides those of the other '
                                f'{_fmt(other)} m3 of water taken in')
                if len(missing) == 1 and irrigated - out > 0:
                    # The balance settles the one that is missing.
                    place = {'air': WATER_AIR, 'surface water': WATER_SURFACE,
                             'ground water': WATER_GROUND}[missing[0]]
                    proposal = line('Water', *place, irrigated - out, 'm3',
                                    f'Water balance: the {_fmt(irrigated)} m3 of irrigation per '
                                    f'{product} less the other Water outputs ({_fmt(out)} m3).')
                    expected = proposal.partition(' -- ')[0]
                report(column, f'Water outputs {_fmt(out)} m3 ({present})', expected,
                       KIND_IRRIGATION_BALANCE, 'INFO',
                       f'The irrigation is {_fmt(irrigated)} m3 per {product}, the Water outputs '
                       f'add up to {_fmt(out)} m3'
                       + (f' and none goes to {" or ".join(missing)}' if missing else '')
                       + '. The irrigation leaves the field entirely: the crop consumes a share '
                         '(to air) and the rest drains to surface and ground water'
                       + (f', in addition to the outputs of the other {_fmt(other)} m3 of water '
                          f'taken in. ' if other > 0 else ', so the outputs should add up to it. ')
                       + ('The missing output is what the balance leaves.' if proposal
                          else 'Which output is off is not derivable.'),
                       ROW_WATER, proposal=proposal, activity=act.name)
                return
            # They add up: the share to air is the technique's -- what the crop
            # consumes of drip irrigation is not what it does of a sprinkler's.
            # Outputs that state the efficiency they were computed with, and
            # follow it, are the provider's own balance (a mix of techniques).
            share, how = _irrigation_technique(act, irrigation, model) if balanced else (None, '')
            if livestock and other > 0:
                # The animals' evaporated water goes to air too: the air
                # output is not the crop's share alone.
                share = None
            to_air = sum(_m3(r) or 0.0 for r in slots['air'])
            own = [e for e in map(stated_efficiency, (r['comment'] for r in outputs)) if e is not None]
            if own and all(abs(to_air / irrigated - e) <= _TECHNIQUE_TOLERANCE for e in own):
                share = None
            if share is not None and not missing and abs(to_air / irrigated - share) > _TECHNIQUE_TOLERANCE:
                lines = _water_lines(irrigated, share, how, product, model)
                report(column, f'{to_air / irrigated:.0%} of the irrigation to air',
                       '\n'.join(l.partition(' -- ')[0] for l in lines),
                       KIND_IRRIGATION_TECHNIQUE, 'WARNING',
                       f'The Water outputs add up to the irrigation, but {to_air / irrigated:.0%} of '
                       f'it goes to air, while {how.split(" (")[0].split(",")[0]} gives '
                       f'{share:.0%} ({how}): the crop consumes that share, the rest runs off and '
                       f'percolates. The outputs as the technique gives them are proposed.',
                       ROW_WATER, proposal='\n'.join(lines), activity=act.name)
            return

    # Water taken from nature or bought, other than the irrigation: the Water
    # outputs beyond the irrigation's are its own.  The animals of a livestock
    # dataset drink theirs -- consumed, no output -- and the water its comment
    # says cleans leaves again.  Water the data do not split, drinking and
    # cleaning water in one input or water of no stated use, releases WFLDB's
    # default share where the dataset gives no Water output: the data say
    # nothing of its release.
    beyond = max(0.0, out - irrigated)
    released = proposed = 0.0
    if livestock:
        def says(pattern, r):
            return bool(pattern.search(r['comment']))
        cleaning = [r for r in taken if says(_CLEANING_RE, r) and not says(_DRINKING_RE, r)]
        unsplit = [r for r in taken if r not in cleaning
                   and (says(_CLEANING_RE, r) or not (says(_DRINKING_RE, r) or says(_CONSUMED_RE, r)))]
        used = sum(_m3(r) or 0.0 for r in unsplit)
        released = used * LIVESTOCK_WATER_RELEASED
        if released and beyond <= released * _WATER_TOLERANCE:
            proposed = released
            names = '; '.join(f"{r['name']} {_fmt(r['amount'])} {r['unit']}" for r in unsplit)
            report(prefix + unsplit[0]['name'], 'no Water output for the water the animals use',
                   f'Water (water / surface water) = {_fmt(released)} m3',
                   KIND_LIVESTOCK_WATER, 'WARNING',
                   f'The activity takes in {names} and gives no Water output: nothing says how '
                   f'much of the water the animals use (drinking and cleaning) leaves the farm '
                   f'again. Where no data are given, WFLDB releases 17 % of it and counts 83 % as '
                   f'consumed ({WFLDB}, section 3.5.5, after Shaffer 2008).',
                   ROW_WATER, activity=act.name,
                   proposal=line('Water', *WATER_SURFACE, released, 'm3',
                                 f'Water the animals use (drinking and cleaning) released: '
                                 f'{_fmt(used)} m3 x 17 % = {_fmt(released)} m3 per {product}, the '
                                 f'WFLDB default where no data are given (after Shaffer 2008); '
                                 f'the other 83 % is consumed ({WFLDB}, section 3.5.5).'))
        taken = cleaning
        other = sum(_m3(r) or 0.0 for r in taken)
    if other > 0 and beyond + proposed < (other + released) * (1 - _WATER_TOLERANCE):
        deficit = other + released - beyond - proposed
        names = '; '.join(f"{r['name']} {_fmt(r['amount'])} {r['unit']}" for r in taken)
        # Water for spraying the chemicals: to air, where the project's
        # models say what is sprayed evaporates.
        sprayed = ((settings.get('water_for_spraying') or {}).get('to_air')
                   and all(_SPRAY_WATER_RE.search(r['comment']) for r in taken))
        report(prefix + taken[0]['name'],
               'no Water output for the cleaning water' if livestock else
               'no Water output for the water taken in',
               f'Water outputs of {_fmt(deficit)} m3 more'
               + (f' than the irrigation\'s {_fmt(irrigated)} m3' if irrigated else '')
               + (f' ({_fmt(out + deficit)} m3 in all)' if out else ''),
               KIND_WATER, 'INFO',
               f'The activity takes in {names}'
               + (', cleaning water by its comment -- not drunk by the animals,' if livestock else '')
               + (' besides the irrigation' if irrigated else '')
               + ' and ' + (f'its Water outputs beyond the irrigation\'s add up to {_fmt(beyond)} m3'
                            if irrigated else
                            f'its Water outputs add up to {_fmt(out)} m3' if out else
                            'emits no water')
               + f': {_fmt(deficit)} m3 leaves without being inventoried. Add a Water output '
                 f'to air for what evaporates and to water for what drains away'
               + ('.' if livestock else
                  ' -- or, where the product takes the water up, say so in the input\'s comment.')
               + (' Proposed: the water the fertilisers and plant protection products are '
                  'sprayed with evaporates from the crop and the soil, to air.' if sprayed else ''),
               ROW_WATER, activity=act.name,
               proposal=line('Water', *WATER_AIR, deficit, 'm3',
                             'Water used to apply the fertilisers and plant protection products, '
                             'assumed to evaporate from the sprayed crop and soil.')
               if sprayed else '')


# ── The project's own nutrient emission model ───────────────────────────────
# The datasets of a project are modelled alike: their nitrogen and phosphorus
# emissions are a few fixed factors per kg of N or P2O5 applied (ILCIDAF:
# 0.1 kg NH3-N per kg mineral N, 0.022 kg N2O and 0.3 kg NO3-N per kg N, 0.21
# x the N2O as NOx, 0.05 kg P per kg P -- the PEF defaults, Zampori and Pant
# 2019).  Read off the datasets that have them -- the same crop's alone where
# it has its own, the project's otherwise -- they give the emissions a dataset
# lacks, and show the ones that stray from them.

P_PER_P2O5 = 2 * 30.974 / 141.944
# The datasets convert with 17/14 and the calculation says so: with the exact
# molar masses the factor read off them is 0.0999, not their 0.1.
NH3_N = 14.0 / 17.0
# What the project's datasets do not show comes from its nutrient models
# (emission_models.json): the organic N's ammonia factor, NOx per N2O, the
# N and P content Master Data leaves out of the manures (kg N per kg dry mass
# times Master Data's dry mass; kg P2O5 per m3 or t, a m3 of liquid manure
# taken as 1 t) -- used only for the emissions computed, never to judge the
# ones a dataset has from its own contents.
_MODEL_SPREAD = 0.05        # datasets agreeing to 5 % share a factor ...
_MODEL_MIN = 3              # ... when at least three do, and three in four of those that have it
_MODEL_OFF = 0.10           # an emission further off its factor is reported
_P_FLOWS = ('Phosphate', 'Phosphorus')
SAMPLES = '_readings'         # the model's key for each crop's own readings


def manure_content(name, nutrient: str, md_props, model=None) -> tuple:
    """(kg N, or kg P2O5, per kg of a manure Master Data gives no such content,
    where it comes from) from the project's nutrient models -- or (None, '')."""
    model = model or {}
    low = name.lower()
    if nutrient == 'n':
        per_dm = (model.get('manure_n_per_dry_mass') or {}).get(low)
        dry = _number(((md_props.get(name) or {}).get('dry mass') or {}).get('amount'))
        if per_dm and dry:
            source = model.get('manure_n_source')
            return per_dm * dry, (f'{per_dm:g} kg N per kg dry mass'
                                  + (f', as {source} give it' if source else '') + ', x its dry mass')
    elif low in (model.get('manure_p2o5') or {}):
        value, per = model['manure_p2o5'][low]
        source = model.get('manure_p2o5_source')
        return value / 1000.0, (f'{value:g} kg P2O5 per {per} of manure'
                                + (f', {source}' if source else '')
                                + (', a m3 taken as 1 t' if per == 'm3' else ''))
    return None, ''


def nutrient_applied(act, md_props, nutrient: str, assume=None) -> tuple:
    """(mineral kg, organic kg, [inputs whose content is unknown]) of the N, or
    the P2O5, an activity applies.  `assume`: the project's nutrient models,
    a manure's content Master Data lacks taken from them (manure_content)."""
    pattern, prop = (_NITROGEN_RE, 'nitrogen content') if nutrient == 'n' else \
        (_PHOSPHORUS_RE, 'phosphorus content')
    mineral = organic = 0.0
    unknown = []
    for r in act.inputs(lambda r: _carrier(r, pattern, nutrient)):
        if f', as {nutrient}' in r['low']:
            content = 1.0
        else:
            content = _number(((md_props.get(r['name']) or {}).get(prop) or {}).get('amount'))
            if content and nutrient == 'p2o5':
                content /= P_PER_P2O5              # Master Data gives P, not P2O5
            if not content and assume:
                content = manure_content(r['name'], nutrient, md_props, assume)[0]
        if not content or r['unit'] != 'kg':
            unknown.append(r['name'])
        elif re.search(_ORGANIC_RE, r['low']) or r['low'].startswith('organic '):
            organic += r['amount'] * content
        else:
            mineral += r['amount'] * content
    return mineral, organic, unknown


def _crop(name: str) -> str:
    match = re.match(r'\s*([a-z]+)', str(name).lower())
    return match.group(1) if match else ''


def nutrient_model(activities, md_props) -> dict:
    """{crop: {factor: {value, count, comment, place, crop}}, '': the
    project's} from the activities of a project.  Factors: 'Ammonia|mineral',
    'Ammonia|organic' (kg NH3-N per kg N), 'Dinitrogen monoxide' (kg per kg
    N), 'Nitrogen oxides' (per kg N2O), 'Nitrate|water|<sub>' (kg per kg N),
    'Phosphate|water|<sub>', 'Phosphorus|water|<sub>' (kg per kg P2O5).  A
    flow the datasets place differently keeps the placing most of them use
    (ground water alone, or ground and surface water together)."""
    samples: dict = {}
    placings: dict = {}
    for act in activities:
        found = []
        n_min, n_org, n_unknown = nutrient_applied(act, md_props, 'n')
        n = n_min + n_org
        if n and not n_unknown:
            nh3 = act.emissions('Ammonia', 'air')
            if nh3 and not (n_min and n_org):
                found.append(('Ammonia|mineral' if n_min else 'Ammonia|organic',
                              sum(r['amount'] for r in nh3) * NH3_N / n, nh3[0]))
            n2o = act.emissions('Dinitrogen monoxide', 'air')
            if n2o:
                found.append(('Dinitrogen monoxide', sum(r['amount'] for r in n2o) / n, n2o[0]))
            found += [(f'Nitrate|water|{r["subcompartment"]}', r['amount'] / n, r)
                      for r in act.emissions('Nitrate', 'water')]
        n2o, nox = act.emissions('Dinitrogen monoxide', 'air'), act.emissions('Nitrogen oxides', 'air')
        if n2o and nox and sum(r['amount'] for r in n2o):
            found.append(('Nitrogen oxides', sum(r['amount'] for r in nox)
                          / sum(r['amount'] for r in n2o), nox[0]))
        p2o5 = sum(nutrient_applied(act, md_props, 'p2o5')[:2])
        if p2o5 and not nutrient_applied(act, md_props, 'p2o5')[2]:
            found += [(f'{r["name"]}|water|{r["subcompartment"]}', r['amount'] / p2o5, r)
                      for r in act.emissions(compartment='water', test=lambda r: r['name'] in _P_FLOWS)]
        placed = collections.defaultdict(set)
        for key, _value, _row in found:
            if '|water|' in key:
                placed[key.split('|')[0]].add(key)
        for scope in {_crop(act.name), ''}:
            for key, value, row in found:
                samples.setdefault(scope, {}).setdefault(key, []).append((value, row))
            for flow, keys in placed.items():
                placings.setdefault(scope, {}).setdefault(flow, collections.Counter())[frozenset(keys)] += 1

    # Every crop's own readings, also of a factor too few of its datasets
    # carry to settle: what decides whether it may take the project's.
    model: dict = {SAMPLES: {scope: {key: [v for v, _r in values] for key, values in factors.items()}
                             for scope, factors in samples.items() if scope}}
    for scope, factors in samples.items():
        usual = {flow: counts.most_common(1)[0][0] for flow, counts in placings.get(scope, {}).items()}
        for key, values in factors.items():
            if '|water|' in key and key not in usual.get(key.split('|')[0], ()):
                continue
            numbers = sorted(v for v, _r in values)
            median = numbers[len(numbers) // 2]
            agree = [(v, r) for v, r in values if median > 0 and abs(v / median - 1) <= _MODEL_SPREAD]
            if len(agree) < _MODEL_MIN or len(agree) < 0.75 * len(values):
                continue
            agreeing = sorted(v for v, _r in agree)
            comments = collections.Counter(r['comment'] for _v, r in agree if r['comment'])
            places = collections.Counter((r['compartment'], r['subcompartment']) for _v, r in agree)
            model.setdefault(scope, {})[key] = {
                'value': agreeing[len(agreeing) // 2], 'count': len(agree), 'crop': scope,
                'comment': comments.most_common(1)[0][0] if comments else '',
                'place': places.most_common(1)[0][0]}
    return model


def model_for(model: dict | None, activity_name: str) -> dict:
    """The factors that hold for one activity: its crop's, else the project's.
    A crop with factors of its own takes one of the project's it lacks only
    where its own datasets show it (two organic lemons at the citrus' organic
    factor) -- a grape is computed as the other grapes are, never with a
    citrus factor no grape shows; the fixed rules fill that (IPCC tier 1 for
    organic N)."""
    model = model or {}
    crop = _crop(activity_name)
    own, project = model.get(crop, {}), model.get('', {})
    if not own:
        return dict(project)
    readings = model.get(SAMPLES, {}).get(crop, {})
    shown = {key: f for key, f in project.items() if key not in own and readings.get(key)
             and all(abs(v / f['value'] - 1) <= _MODEL_SPREAD for v in readings[key])}
    return {**shown, **own}


def _modelled(factors: dict, applied_n: tuple, p2o5: float, p_known: bool, n2o_now: float,
              nmodel=None) -> list:
    """[(name, compartment, subcompartment, amount, calculation, factor)] the
    factors give an activity.  `applied_n` is nutrient_applied()'s; where an
    input's content is unknown the amount is None and the calculation the
    formula, for its content to complete.  `nmodel`: the project's nutrient
    models, for the organic N's ammonia where no dataset shows one."""
    nmodel = nmodel or {}
    n_min, n_org, n_unknown = applied_n
    n, known = n_min + n_org, not n_unknown
    out = []

    def source(f):
        return f'the factor of {f["count"]} other {f["crop"] + " " if f["crop"] else ""}datasets of the project'

    mineral, organic = factors.get('Ammonia|mineral'), factors.get('Ammonia|organic')
    on_organic = organic['value'] if organic else nmodel.get('organic_nh3_n_per_n')
    if (mineral or organic) and (on_organic is not None or not (n_org or n_unknown)):
        on_organic = on_organic or 0.0
        factor = mineral or organic
        organic_source = nmodel.get('organic_nh3_source')
        why = source(factor) + ('' if organic or not (n_org or n_unknown) else
                                f', organic N: {organic_source}' if organic_source else
                                ", organic N: the project's models")
        if known and (mineral or not n_min):
            parts = ([f'{mineral["value"]:.6g} x {_fmt(n_min)} kg mineral N'] if n_min else []) + \
                    ([f'{on_organic:.6g} x {_fmt(n_org)} kg organic N'] if n_org else [])
            out.append(('Ammonia', *factor['place'], ((mineral['value'] if mineral else 0.0) * n_min
                                                     + on_organic * n_org) / NH3_N,
                        f'({" + ".join(parts)}) x 17/14, {why}', factor))
        elif not known:
            out.append(('Ammonia', *factor['place'], None,
                        (f'({mineral["value"]:.6g} x mineral N + ' if mineral else '(')
                        + f'{on_organic:.6g} x organic N) x 17/14, {why}', factor))
    n2o = factors.get('Dinitrogen monoxide')
    n2o_value = n2o['value'] * n if n2o and n and known else None
    if n2o:
        out.append(('Dinitrogen monoxide', *n2o['place'], n2o_value,
                    (f'{n2o["value"]:.6g} kg per kg N x {_fmt(n)} kg N' if known else
                     f'{n2o["value"]:.6g} kg per kg N applied') + f', {source(n2o)}', n2o))
    nox = factors.get('Nitrogen oxides')
    base = n2o_value or (n2o_now if known or not n2o else None) or n2o_now
    if nox:
        out.append(('Nitrogen oxides', *nox['place'], nox['value'] * base if base else None,
                    (f'{nox["value"]:.6g} x the {_fmt(base)} kg Dinitrogen monoxide' if base else
                     f'{nox["value"]:.6g} x the Dinitrogen monoxide') + f', {source(nox)}', nox))
    for key, factor in factors.items():
        if '|water|' not in key:
            continue
        name = key.split('|')[0]
        basis, unit, ok = (n, 'N', known) if name == 'Nitrate' else (p2o5, 'P2O5', p_known)
        out.append((name, *factor['place'], factor['value'] * basis if ok and basis else None,
                    (f'{factor["value"]:.6g} kg per kg {unit} x {_fmt(basis)} kg {unit}' if ok and basis
                     else f'{factor["value"]:.6g} kg per kg {unit} applied') + f', {source(factor)}',
                    factor))
    return out


def _model_line(m, with_model_comment=True, organic=False) -> str:
    """One modelled output as a proposed line, its calculation in the comment
    (after the comment the other datasets give it, for an output added -- not
    calling a manure a synthetic fertiliser)."""
    name, compartment, sub, value, how, factor = m
    said = f'Calculated as {how}.'
    if with_model_comment and factor.get('comment'):
        theirs = factor['comment'].rstrip('. ')
        if organic:
            theirs = re.sub(r'(?i)synthetic\s+(fertili[sz]\w*)', r'\1', theirs)
        said = f'{theirs}. {said}'
    return line(name, compartment, sub, PLACEHOLDER if value is None else value, 'kg', said)


def nutrients(act, report, prefix, md_elem, md_props, model=None, settings=None, animals=False):
    """`model`: the factors the project's own datasets show (nutrient_model);
    `settings`: its emission models, for what the datasets do not show.
    `animals`: the activity keeps animals -- its nitrogen emissions are the
    manure's as much as the fertiliser's, and livestock() checks them by
    WFLDB, never with a crop's factors."""
    nmodel = (settings or {}).get('nutrients') or {}
    nox_per_n2o = nmodel.get('nox_per_n2o')
    product = act.unit_of_product()
    factors = model_for(model, act.name)
    applied_n = nutrient_applied(act, md_props, 'n', assume=nmodel)
    own_n = nutrient_applied(act, md_props, 'n')
    p_min, p_org, p_unknown = applied_p = nutrient_applied(act, md_props, 'p2o5', assume=nmodel)
    own_p = nutrient_applied(act, md_props, 'p2o5')
    n2o_now = sum(r['amount'] for r in act.emissions('Dinitrogen monoxide', 'air'))
    modelled = _modelled(factors, applied_n, p_min + p_org, not p_unknown, n2o_now, nmodel)
    n_modelled = [m for m in modelled if m[0] not in _P_FLOWS]
    p_modelled = [m for m in modelled if m[0] in _P_FLOWS]
    # The emissions a dataset has are judged on its own contents alone.
    judged = modelled if (own_n, own_p) == (applied_n, applied_p) else \
        _modelled(factors, own_n, own_p[0] + own_p[1], not own_p[2], n2o_now, nmodel)
    computed = 'The amounts proposed are computed as the other datasets of the project compute theirs.'

    def assumed(own, applied, nutrient, unit):
        return ''.join(
            f' Master Data gives no {nutrient} content for {name}: {why}, {_fmt(content)} kg {unit} per kg.'
            for name in own[2] if name not in applied[2]
            for content, why in [manure_content(name, 'n' if unit == 'N' else 'p2o5', md_props, nmodel)])

    def content_wanted(unknown, nutrient):
        return (f' The {nutrient} content of {", ".join(unknown)} is not in the Master Data: give it '
                f'(kg {nutrient[0].upper()} per kg) and fill each «amount» from the calculation in '
                f'its comment.' if unknown else '')

    # Nitrogen
    nitrogen = [] if animals else act.inputs(lambda r: _carrier(r, _NITROGEN_RE, 'n'))
    if nitrogen:
        # Missing: neither a row nor said to be zero (with its reason) in the dataset.
        missing = [(n, c, s) for n, c, s in N_EMISSIONS
                   if not act.emissions(n, c) and not act.said_zero(n)]
        if missing:
            n_kg = applied_n[0] + applied_n[1]
            n2o = n2o_now or next((m[3] for m in n_modelled
                                   if m[0] == 'Dinitrogen monoxide' and m[3] is not None), 0.0)
            lines, expected = [], []
            for name, compartment, sub in missing:
                ours = [m for m in n_modelled if m[0] == name]
                if ours:
                    lines += [_model_line(m, organic=bool(applied_n[1] or applied_n[2]))
                              for m in ours]
                    expected += [f'{name}: ' + (f'{_fmt(m[3])} kg ({m[4]})' if m[3] is not None else m[4])
                                 for m in ours]
                    continue
                if name == 'Nitrogen oxides' and n2o and nox_per_n2o:
                    value = nox_per_n2o * n2o
                    nox_source = nmodel.get('nox_source')
                    lines.append(line(name, compartment, sub, value, 'kg',
                                      f'{nox_per_n2o:g} x the Dinitrogen monoxide ({_fmt(n2o)} kg)'
                                      + (f', as in {nox_source}' if nox_source else '') + '.'))
                    expected.append(f'{name}: {_fmt(value)} kg ({nox_per_n2o:g} x Dinitrogen '
                                    f'monoxide, the project\'s model)')
                    continue
                lines.append(line(name, compartment, sub, PLACEHOLDER, 'kg'))
                direct = nmodel.get('n2o_direct_n_per_n')
                if name == 'Dinitrogen monoxide' and n_kg and direct:
                    expected.append(f'{name}: at least {_fmt(n_kg * direct * 44 / 28)} kg '
                                    f'(direct, from the {_fmt(n_kg)} kg of fertiliser N alone, '
                                    f'the project\'s model)')
                elif name == 'Nitrogen oxides' and nox_per_n2o:
                    expected.append(f'{name}: {nox_per_n2o:g} x Dinitrogen monoxide')
                else:
                    expected.append(f'{name}: from an emission model (ammonia: EMEP/EEA; '
                                    f'nitrate: SALCA-NO3 or SQCB-NO3, as WFLDB: {WFLDB}, '
                                    f'sections 3.9.3 and 3.9.7)' if name in ('Ammonia', 'Nitrate')
                                    else name)
            report(prefix + 'nitrogen inputs', 'missing: ' + ', '.join(n for n, _c, _s in missing),
                   '\n'.join(expected), KIND_NITROGEN, 'BLOCKING',
                   f'Nitrogen is applied ({"; ".join(r["name"] for r in nitrogen)}'
                   + (f', {_fmt(n_kg)} kg N per {product}' if n_kg else '')
                   + '), and applied nitrogen volatilises as ammonia, is emitted as nitrous oxide '
                     'and nitrogen oxides and leaches as nitrate: each is an output of the '
                     'field. '
                   + (computed if any(PLACEHOLDER not in l for l in lines) or applied_n[2]
                      and n_modelled else
                      'Fill each «amount» from the emission model used, and name it in the '
                      'exchange comment (checklist agri 21).')
                   + assumed(own_n, applied_n, 'nitrogen', 'N') + content_wanted(applied_n[2], 'nitrogen'),
                   ROW_NITROGEN, proposal='\n'.join(lines), activity=act.name)

    # Phosphorus
    phosphorus = act.inputs(lambda r: _carrier(r, _PHOSPHORUS_RE, 'p2o5'))
    if phosphorus and not act.emissions(compartment='water', test=lambda r: r['name'] in _P_FLOWS):
        report(prefix + 'phosphorus inputs', 'no Phosphate or Phosphorus to water',
               '\n'.join(f'{m[0]} ({m[1]} / {m[2]}): '
                         + (f'{_fmt(m[3])} kg ({m[4]})' if m[3] is not None else m[4])
                         for m in p_modelled)
               or 'Phosphate to ground water (leaching) and to surface water (run-off), Phosphorus '
                  'to surface water (erosion)', KIND_PHOSPHORUS, 'BLOCKING',
               f'Phosphorus is applied ({"; ".join(r["name"] for r in phosphorus)}) and part of '
               f'it reaches water by leaching, run-off and erosion. '
               + (computed if p_modelled else
                  f'Fill each «amount» from the model used (SALCA-P, as WFLDB: {WFLDB}, section '
                  f'3.9.8) and name it in the comment.')
               + assumed(own_p, applied_p, 'phosphorus', 'P2O5') + content_wanted(p_unknown, 'phosphorus'),
               ROW_BALANCE, proposal='\n'.join(_model_line(m, organic=bool(p_org or p_unknown))
                                               for m in p_modelled) or '\n'.join(
                   line(n, c, s, PLACEHOLDER, 'kg') for n, c, s in P_EMISSIONS),
               activity=act.name)

    # Emissions there, but off the factors the rest of the project is computed
    # with -- from part of the nutrient applied, say, or another rate.
    off = []
    for m in [m for m in judged if (m[0] in _P_FLOWS and phosphorus)
              or (m[0] not in _P_FLOWS and nitrogen)]:
        name, compartment, sub, value, _how, _factor = m
        now = sum(r['amount'] for r in act.emissions(name, compartment, sub))
        if now and value and abs(now / value - 1) > _MODEL_OFF:
            off.append((m, now))
    if off:
        report(prefix + 'nutrient emissions',
               '; '.join(f'{m[0]} {_fmt(now)} kg' for m, now in off),
               '; '.join(f'{m[0]} {_fmt(m[3])} kg' for m, _now in off),
               KIND_NUTRIENT_MODEL, 'WARNING',
               'The other datasets of the project compute these emissions from the nutrient '
               'applied with fixed factors; here they are '
               + '; '.join(f'{m[0]} {now / m[3]:.3g} times its factor ({m[4]})' for m, now in off)
               + '. Computed from part of the fertiliser, or with another rate? Correct the '
                 'amounts, or say in the comment why this dataset differs.',
               ROW_NITROGEN, proposal='\n'.join(_model_line(m, False) for m, _now in off),
               activity=act.name)

    # Heavy metals: phosphorus fertilisers and organic fertilisers carry them,
    # and a herd's excreta those of its feed.  A herd on its own grazing land
    # gets one finding for all of them, not one per source.
    carriers = [r for r in phosphorus if not re.search(r', as (?:n|k2o)\b', r['low'])]
    no_metals = not act.emissions(compartment='soil', test=lambda r: any(
        r['name'].startswith(m) for m in HEAVY_METALS))
    grazing_land = animals and any(
        r['group'] == 'FromEnvironment' and r['low'].startswith('occupation')
        and _GRAZING_RE.search(r['low']) for r in act.rows)
    if grazing_land and no_metals:
        report(prefix + 'heavy metals', 'no heavy-metal emission',
               'heavy metals (Cd, Cr, Cu, Hg, Ni, Pb, Zn) to agricultural soil and to water',
               KIND_METALS_HERD, 'WARNING',
               'The excreta deposited on the grazing land of this dataset carry the heavy metals '
               'of the feed and mineral supplements'
               + (f', and {"; ".join(r["name"] for r in carriers)} carry them onto the fodder '
                  f'field' if carriers else '')
               + f'. Part stays in the soil and part reaches water (SALCA heavy metals, as WFLDB: '
                 f'{WFLDB}, section 3.9.9). The calculation needs the metal contents of the feed'
               + (' and of the fertilisers' if carriers else '') + ', which are not given.',
               ROW_BALANCE, activity=act.name)
    elif carriers and no_metals:
        report(prefix + 'fertiliser heavy metals', 'no heavy metal to agricultural soil',
               'heavy metals (Cd, Cr, Cu, Hg, Ni, Pb, Zn) to agricultural soil and to water',
               KIND_METALS, 'WARNING',
               f'{"; ".join(r["name"] for r in carriers)} carry heavy metals onto the field, '
               f'part of which stays in the soil and part reaches water (SALCA heavy metals, '
               f'as WFLDB: {WFLDB}, section 3.9.9).', ROW_BALANCE, activity=act.name)


def _carbon_content(row, md_props):
    """kg C per kg: the IPCC factor for urea and lime, as ecoinvent's crops
    use it; for anything else (a urea-ammonium-nitrate mix, a fuel) Master
    Data's carbon content."""
    low = row['low']
    if 'ammonium nitrate' not in low:
        for word, content in _CARBON_FALLBACK:
            if word in low:
                return content, 'IPCC 2006'
    md = _number(((md_props.get(row['name']) or {}).get('carbon content, fossil') or {}).get('amount'))
    if md:
        return md, 'Master Data carbon content'
    return None, ''


def fossil_carbon(act, report, prefix, md_props):
    sources = act.inputs(lambda r: r['unit'] == 'kg' and (
        bool(_UREA_RE.search(r['low'])) or bool(_LIME_RE.search(r['low']))
        or (bool(_FUEL_RE.search(r['low'])) and 'burned' not in r['low']
            and 'used in' not in r['low'])))
    parts, expected = [], 0.0
    for r in sources:
        content, where = _carbon_content(r, md_props)
        if not content:
            continue
        co2 = r['amount'] * content * CO2_PER_C
        expected += co2
        parts.append(f"{r['name']} {_fmt(r['amount'])} kg x {content:g} C ({where}) x 44/12 "
                     f"= {_fmt(co2)} kg")
    if not expected:
        return
    present = act.emissions('Carbon dioxide, fossil', 'air')
    actual = sum(r['amount'] for r in present)
    if abs(actual / expected - 1) <= _CARBON_TOLERANCE:
        return
    place = (present[0]['compartment'], present[0]['subcompartment']) if len(present) == 1 \
        else FOSSIL_CO2[1:]
    # Less CO2 than the carbon is computed in; more is only flagged: its
    # source may be one this check does not know, so no amount is proposed.
    too_much = actual > expected
    proposal = '' if too_much else line(FOSSIL_CO2[0], *place, expected, 'kg',
                                        'The carbon of ' + ', '.join(r['name'] for r in sources)
                                        + ' emitted as CO2 (IPCC 2006, vol. 4, ch. 11).')
    report(prefix + sources[0]['name'],
           'no Carbon dioxide, fossil to air' if not present else
           f'Carbon dioxide, fossil {_fmt(actual)} kg',
           f'Carbon dioxide, fossil {_fmt(expected)} kg' if too_much else proposal.partition(' -- ')[0],
           KIND_FOSSIL_CO2, 'INFO' if too_much else 'BLOCKING' if not present else 'WARNING',
           'The carbon these inputs carry leaves as CO2 once they are applied or burned: '
           + '; '.join(parts) + '. '
           + ('A fuel bought as such needs its combustion emissions too -- or buy the '
              '"..., burned in agricultural machinery" dataset, which carries them. '
              if any(_FUEL_RE.search(r['low']) for r in sources) else ''),
           ROW_BALANCE, proposal=proposal, activity=act.name)


# Two masses the same application, within OLCA-Pest's own tolerance.
_SAME_MASS = 1e-3


def pesticides(act, report, prefix, md_elem, known, livestock=False):
    applied = act.inputs(lambda r: r['unit'] == 'kg' and not _operation(r) and (
        r['low'] in known or bool(_PLANT_PROTECTION_RE.search(r['low']))))
    if not applied:
        return
    every = {r['low'] for r in act.emissions()}
    emitted = {low for low in every if low in known or low == 'pesticides, unspecified'}

    def named_in_comment(r, names):
        return [n for n in sorted(names, key=len, reverse=True)
                if len(n) > 3 and re.search(rf'\b{re.escape(n)}\b', r['comment'], re.I)]

    # The total of each pesticide emission of the activity: the same rule as
    # OLCA-Pest's -- a pesticide emission carrying exactly the mass applied IS
    # that application under another name ('copper oxide' applied, its
    # 0.000444 kg emitted as "Copper oxychloride"), and is not generated twice.
    totals: dict = {}
    for e in act.emissions():
        if e['low'] in known or e['low'] == 'pesticides, unspecified':
            totals[e['low']] = totals.get(e['low'], 0.0) + e['amount']

    def is_emitted(r):
        # Under its own name, or under the substance its comment names: the
        # product stands for it ('copper oxide' -- "Copper oxychloride";
        # 'pesticide, unspecified' -- "Mineral Oil"), or as that same mass.
        return (r['low'] in every or bool(named_in_comment(r, every))
                or any(abs(t - r['amount']) <= _SAME_MASS * max(abs(r['amount']), 1e-12)
                       for t in totals.values()))

    lines, without = [], []
    # An active ingredient is emitted under its own name; a product named by
    # its class ('[thio]carbamate-compound') under its ingredients' names, so
    # for those any pesticide emission of the activity will do.
    named = [r for r in applied if _md_name(r['name'], md_elem)
             and _placed(_md_name(r['name'], md_elem), 'soil', 'agricultural', md_elem)]
    for r in named:
        if is_emitted(r):
            continue
        without.append(r['name'])
        # The ingredient the comment names, where Master Data has it: that is
        # what was applied ('copper oxide' -- "Cupric hydroxide").
        stated = [n for n in named_in_comment(r, known)
                  if _md_name(n, md_elem) and _placed(_md_name(n, md_elem), 'soil', 'agricultural',
                                                      md_elem)]
        lines.append(line(_md_name(stated[0] if stated else r['name'], md_elem), 'soil',
                          'agricultural', r['amount'], 'kg',
                          'ecoinvent\'s default without a pesticide model: all of the active '
                          'ingredient applied is emitted to agricultural soil.'))
    unnamed = [r for r in applied if r not in named and not is_emitted(r)]
    if unnamed and not emitted:
        without += [r['name'] for r in unnamed]
        lines.append(line('Pesticides, unspecified', 'soil', 'agricultural',
                          sum(r['amount'] for r in unnamed), 'kg',
                          'ecoinvent\'s default without a pesticide model: all of the plant '
                          'protection product applied is emitted to agricultural soil.'))
    if without:
        mapped = [n for n in without if n.lower() in known]
        unmapped = [n for n in without if n not in mapped]
        report(prefix + 'pesticide inputs', 'no emission for: ' + ', '.join(without),
               '\n'.join(l.partition(' -- ')[0] for l in lines), KIND_PESTICIDE, 'BLOCKING',
               ('Every pesticide or veterinary active ingredient applied is emitted. OLCA-Pest '
                '(Nemecek et al. 2022) has no class for animal production and is not applied to '
                'livestock datasets, so the proposed fix is ecoinvent\'s default without a '
                'pesticide model: all of it to agricultural soil.') if livestock else
               ('Every pesticide applied is emitted: OLCA-Pest (step 1) writes the emissions of '
                'each active ingredient it maps, to air, water and soil. '
                + (f'{", ".join(mapped)}: in the mapping tool, yet not emitted -- OLCA-Pest has not '
                   f'run on the dataset as it now reads: a re-check does not run it, a full run '
                   f'(run_pipeline.py) does. '
                   if mapped else '')
                + (f'{", ".join(unmapped)}: not in the mapping tool -- add them and re-run. '
                   if unmapped else '')
                + 'Or take ecoinvent\'s default, all of it to agricultural soil (the proposed fix).'),
               ROW_BALANCE, proposal='\n'.join(lines), activity=act.name)


def packaging(act, report, prefix, known):
    fertilisers = act.inputs(lambda r: r['unit'] == 'kg' and (
        _carrier(r, _NITROGEN_RE, 'n') or _carrier(r, _PHOSPHORUS_RE, 'p2o5')
        or _carrier(r, _POTASSIUM_RE, 'k2o')) and not re.search(_ORGANIC_RE, r['low'], re.I))
    sprayed = act.inputs(lambda r: r['unit'] == 'kg' and not _operation(r) and (
        r['low'] in known or bool(_PLANT_PROTECTION_RE.search(r['low']))))
    missing = []
    if fertilisers and not act.inputs(lambda r: bool(_PACKAGING_FERTILISER_RE.search(r['low']))):
        missing.append(('packaging, for fertilisers', fertilisers))
    if sprayed and not act.inputs(lambda r: bool(_PACKAGING_PESTICIDE_RE.search(r['low']))):
        missing.append(('packaging, for pesticides', sprayed))
    for flow, inputs in missing:
        report(prefix + flow, f'no {flow}', f'{flow}, for the {_fmt(sum(r["amount"] for r in inputs))} '
               f'kg applied', KIND_PACKAGING, 'WARNING',
               f'{"; ".join(r["name"] for r in inputs)} come packed: the packaging is an input '
               f'too (checklist agri 19). Its amount is the packaging material, which the data '
               f'provider knows -- not derivable from the amount applied.', ROW_PACKAGING,
               proposal=f'{flow} = {PLACEHOLDER} kg', activity=act.name)


def stated_yield(act):
    """The yield (kg/ha) the activity's general comment states, or None."""
    found = find_yield(_text(act.meta.get('generalComment')))
    return _number(format_yield(found.group('value'))) if found else None


def cultivation_years(act) -> tuple:
    """(years, the sentence stating them) a perennial plantation is
    cultivated, as the activity's texts -- its metadata, the comments of its
    land occupation and of its planting inputs -- state them; (None, '') when
    none does, or when they state different ones."""
    texts = [_text(act.meta.get(c)) for c in ('generalComment', 'technologyComment',
                                              'includedActivitiesStart', 'includedActivitiesEnd')]
    texts += [r['comment'] for r in act.rows if r['comment'] and (
        r['low'].startswith('occupation,') or _PLANTING_INPUT_RE.search(r['low']))]
    found = {}
    for text in texts:
        for sentence in re.split(r'(?<=[.;])\s+', text):
            if not _PLANTATION_RE.search(sentence) or _MACHINERY_RE.search(sentence):
                continue
            for match in _YEARS_RE.finditer(sentence):
                years = _number((match.group(1) or match.group(2)).replace(',', '.'))
                if years and 2 <= years <= 100:
                    found.setdefault(years, sentence.strip())
    return next(iter(found.items())) if len(found) == 1 else (None, '')


def transformation_lines(act, occupation, md_elem, yield_of=stated_yield) -> tuple:
    """(the Transformation, from and to lines, '') of an activity that occupies
    land and transforms none, as the checklist's FO calculations compute them
    -- or ([], why not).  From and to the land use occupied; 10000 m2 / the
    yield for an annual crop, 10000 m2 / (the yield x the years of
    cultivation) for a perennial one -- per reference product."""
    uses = {re.sub(r'^occupation,\s*', '', r['name'], flags=re.I) for r in occupation}
    if len(uses) != 1:
        return [], 'the land occupied is of several uses: ' + ', '.join(sorted(uses))
    use = next(iter(uses))
    annual, perennial = _ANNUAL_LAND_RE.match(use), _PERENNIAL_LAND_RE.match(use)
    if not annual and not perennial:
        return [], f'{LAND_OTHER_USE} ({use})'
    reference = next((r for r in act.rows if r['group'] == 'ReferenceProduct'), None)
    if not reference or reference['unit'] != 'kg':
        return [], 'the reference product is not in kg, so the yield is not per kg of it'
    crop_yield = yield_of(act)
    if not crop_yield:
        return [], LAND_NO_YIELD
    years, said = (1.0, '') if annual else cultivation_years(act)
    if not years:
        return [], LAND_NO_YEARS
    product = reference['amount'] or 1.0
    area = 10000.0 * product / (crop_yield * years)
    per = f' x {_fmt(product)} kg of product' if product != 1.0 else ''
    why = (f'{ANNUAL_TRANSFORMATION}: 10000 m2{per} / {crop_yield:.2f} kg/ha (the yield in the '
           f'general comment) = {_fmt(area)} m2.' if annual else
           f'{PERENNIAL_TRANSFORMATION}: 10000 m2{per} / ({crop_yield:.2f} kg/ha (the yield in the '
           f'general comment) x {years:g} years of cultivation) = {_fmt(area)} m2.')
    names = [f'Transformation, {side} {use}' for side in ('from', 'to')]
    if md_elem and not all(f'{name}|natural resource|land' in md_elem for name in names):
        return [], f'Master Data has no Transformation, from and to {use}'
    return [line(name, 'natural resource', 'land', f'{area:.9g}', 'm2', why) for name in names], ''


def land(act, report, prefix, md_elem, yield_of=stated_yield, livestock=False):
    def area(rows, units):
        total = 0.0
        for r in rows:
            factor = units.get(r['unit'].lower())
            if factor is None:
                return None
            total += r['amount'] * factor
        return total

    resource = 'FromEnvironment'
    occupation = act.inputs(lambda r: r['low'].startswith('occupation,'), resource)
    t_from = act.inputs(lambda r: r['low'].startswith('transformation, from'), resource)
    t_to = act.inputs(lambda r: r['low'].startswith('transformation, to'), resource)
    occupied = area(occupation, _AREA_TIME)
    a_from, a_to = area(t_from, _AREA), area(t_to, _AREA)

    def land_line(row, value, why):
        return line(row['name'], row['compartment'] or 'natural resource',
                    row['subcompartment'] or 'land', value / _AREA.get(row['unit'].lower(), 1.0),
                    row['unit'], why)

    if t_from and t_to and a_from is not None and a_to is not None and a_from and a_to:
        if abs(a_to / a_from - 1) > _LAND_TOLERANCE:
            # The side that equals the occupation is the one to keep.
            right = None
            if occupied and abs(a_from / occupied - 1) <= _LAND_TOLERANCE:
                right = 'from'
            elif occupied and abs(a_to / occupied - 1) <= _LAND_TOLERANCE:
                right = 'to'
            to_from = (f'Transformation, to = from ({_fmt(a_from)} m2)', land_line(
                t_to[0], a_from, 'Equal to the land transformed from (checklist 22).')) \
                if len(t_to) == 1 else None
            from_to = (f'Transformation, from = to ({_fmt(a_to)} m2)', land_line(
                t_from[0], a_to, 'Equal to the land transformed to (checklist 22).')) \
                if len(t_from) == 1 else None
            fix = to_from if right == 'from' else from_to if right == 'to' else None
            options = [] if right else [o for o in (to_from, from_to) if o]
            wrong = t_from if right == 'to' else t_to
            report(prefix + wrong[0]['name'],
                   f'from {_fmt(a_from)} m2, to {_fmt(a_to)} m2',
                   fix[1].partition(' -- ')[0] if fix else 'equal areas transformed from and to',
                   KIND_LAND_BALANCE, 'BLOCKING',
                   f'The land transformed to a use is the land transformed from the one before: '
                   f'the two areas must match (checklist 22), here {_fmt(a_to / a_from)} times '
                   f'apart. '
                   + (f'The {right} side equals the occupation ({_fmt(occupied)} m2*year), so '
                      f'the other is the one off.' if right else
                      'Which side is off is not derivable: pick one.'),
                   ROW_LAND, proposal=fix[1] if fix else '', options=options,
                   activity=act.name)
    elif t_from and not t_to and a_from:
        target = None
        if occupation:
            kind = re.sub(r'^occupation,\s*', '', occupation[0]['name'], flags=re.I)
            target = f'Transformation, to {kind}'
            if md_elem and not any(k.startswith(target + '|') for k in md_elem):
                target = None
        report(prefix + t_from[0]['name'], 'no Transformation, to',
               f'{target or "Transformation, to «land use»"} {_fmt(a_from)} m2',
               KIND_LAND_PAIR, 'BLOCKING',
               'Land transformed from a use is transformed to another: the Transformation, to '
               'has the same area (checklist 22)'
               + (', and the use it is transformed to is the one it occupies.' if target else '.'),
               ROW_LAND, proposal=line(target or 'Transformation, to «land use»', 'natural resource',
                                       'land', a_from, 'm2',
                                       'Equal to the land transformed from (checklist 22).'),
               activity=act.name)
    elif t_to and not t_from and a_to:
        report(prefix + t_to[0]['name'], 'no Transformation, from',
               f'Transformation, from «previous land use» {_fmt(a_to)} m2',
               KIND_LAND_PAIR, 'BLOCKING',
               'Land transformed to a use was transformed from the one before it: the '
               'Transformation, from has the same area (checklist 22). Name the previous use.',
               ROW_LAND, proposal=line('Transformation, from «previous land use»', 'natural resource',
                                       'land', a_to, 'm2',
                                       'Equal to the land transformed to (checklist 22).'),
               activity=act.name)
    elif occupation and not t_from and not t_to and livestock:
        # A herd has no yield per hectare (livestock related checks, row 2):
        # its land is the herd's, per kg of what it produces, and so is what
        # it transforms -- from the use before to the one it is used for.
        report(prefix + occupation[0]['name'], 'no land transformation',
               'Transformation, from and Transformation, to of the land the herd uses',
               KIND_OCCUPATION, 'WARNING',
               'The herd occupies land but has no land transformation. A herd has no yield per '
               'hectare: the land it transforms follows from the land it uses and the use before '
               'it, per kg of the reference product (the herd\'s land divided by its production), '
               'from that use and to the one occupied (checklist 22).',
               ROW_LAND, activity=act.name)
    elif occupation and not t_from and not t_to:
        # The checklist's FO calculations: an annual crop transforms the
        # hectare once per harvest, a perennial one once per plantation --
        # from and to the land it occupies.  meta_model_new writes it; what
        # is left here lacks the yield or the plantation's years.
        pair, why_not = transformation_lines(act, occupation, md_elem, yield_of)
        report(prefix + occupation[0]['name'], 'no land transformation',
               '\n'.join(l.partition(' -- ')[0] for l in pair) if pair else
               'Transformation, from and Transformation, to of the land occupied',
               KIND_OCCUPATION, 'WARNING',
               'The activity occupies land but has no land transformation. The checklist '
               'computes it from the yield: 10000 m2 / the yield for an annual crop, 10000 m2 / '
               '(the yield x the years of cultivation) for a perennial one, from and to the land '
               'use occupied (checklist 22). '
               + (f'Not computed: {why_not}.' if why_not else 'Computed as the checklist does.'),
               ROW_LAND, proposal='\n'.join(pair), activity=act.name)

    # The land transformed to is the land occupied.
    if occupation and t_to:
        occupied_uses = {re.sub(r'^occupation,\s*', '', r['name'], flags=re.I) for r in occupation}
        for r in t_to:
            use = re.sub(r'^transformation, to\s*', '', r['name'], flags=re.I)
            if len(occupied_uses) != 1:
                continue
            occupied_use = next(iter(occupied_uses))
            # One only qualifying the other ('annual crop, non-irrigated' and
            # '..., intensive') is the same land, more or less precisely named.
            if use.startswith(occupied_use) or occupied_use.startswith(use):
                continue
            target = 'Transformation, to ' + occupied_use
            if md_elem and not any(k.startswith(target + '|') for k in md_elem):
                continue
            # Which of the two names the land rightly is not derivable: both
            # readings are stated, neither is proposed.
            other = f'Occupation, {use}'
            report(prefix + r['name'], r['name'],
                   f'{target}, or the occupation {other}, whichever the land is',
                   KIND_LAND_TYPE, 'WARNING',
                   f'The activity occupies {occupied_use} but transforms land to {use}: the land '
                   f'transformed to is the land then occupied (checklist 22). Correct the '
                   f'transformation or the occupation.', ROW_LAND, activity=act.name)


def _grown(act, value, describe, needs):
    """What the crop built of something, by the growth balance: its products'
    less its seed's -- `value(properties)` per unit of flow, None where a
    property (`needs`) is missing.  (total, [parts]), or None where a product
    lacks it (not derivable); a seed without it is named, not counted."""
    total, parts = 0.0, []
    for r in act.products():
        per_unit = value(act.properties.get((r['name'], r['group'])) or {})
        if per_unit is None:
            return None
        total += r['amount'] * per_unit
        parts.append(f"{r['name']} {_fmt(r['amount'])} {r['unit']} x {describe(per_unit)}")
    for r in act.inputs(lambda r: bool(_SEED_RE.search(r['low']))):
        per_unit = value(act.properties.get((r['name'], r['group'])) or {})
        if per_unit is None:
            parts.append(f"less {r['name']} (not counted: it has no {needs})")
            continue
        total -= r['amount'] * per_unit
        parts.append(f"less {r['name']} {_fmt(r['amount'])} {r['unit']} x {describe(per_unit)}")
    return total, parts


def _carbon_per_unit(props):
    dry, content = _number(props.get('dry mass')), _number(props.get('carbon content, non-fossil'))
    return None if dry is None or content is None else dry * content


def carbon_uptake(act, report, prefix):
    uptake = act.inputs(lambda r: r['name'] == 'Carbon dioxide, in air', 'FromEnvironment')
    if not uptake:
        return
    grown = _grown(act, _carbon_per_unit, lambda c: f'{c:.4g} kg C (dry mass x carbon content)',
                   'dry mass or carbon content')
    if grown is None:
        return
    carbon, parts = grown
    for r in act.emissions(test=lambda r: r['name'] in _BIOGENIC_C):
        carbon += r['amount'] * _BIOGENIC_C[r['name']]
        parts.append(f"{r['name']} {_fmt(r['amount'])} kg")
    expected = carbon * CO2_PER_C
    actual = sum(r['amount'] for r in uptake)
    if expected <= 0 or abs(actual / expected - 1) <= _CARBON_TOLERANCE:
        return
    row = uptake[0]
    proposal = line(row['name'], row['compartment'] or 'natural resource',
                    row['subcompartment'] or 'in air', expected, 'kg',
                    'The carbon of the products (dry mass x carbon content, non-fossil) and of '
                    'the biogenic emissions, less that of the seed, x 44/12.') if len(uptake) == 1 else ''
    report(prefix + row['name'], f'{_fmt(actual)} kg', f'{_fmt(expected)} kg', KIND_CO2_UPTAKE,
           'INFO',
           f'The CO2 taken up is the carbon that leaves in the products and the biogenic '
           f'emissions, less the carbon the seed brings: {"; ".join(parts)}, x 44/12 = '
           f'{_fmt(expected)} kg -- the dataset takes up {_fmt(actual)} kg ({actual / expected:.3g} '
           f'times). Residues left on the field are not counted, unless their carbon is given as '
           f'Organic carbon to soil.', ROW_BALANCE, proposal=proposal, activity=act.name)


def energy_uptake(act, report, prefix):
    """The energy the crop takes up is the energy its products carry (their
    heating value, net, as the LCIA team's growth balance has it), less the
    seed's."""
    uptake = act.inputs(lambda r: r['name'] == ENERGY_UPTAKE, 'FromEnvironment')
    if not uptake:
        return
    grown = _grown(act, lambda p: _number(p.get('heating value, net')),
                   lambda e: f'{e:.4g} MJ (heating value, net)', 'heating value')
    if grown is None:
        return
    expected, parts = grown
    actual = sum(r['amount'] for r in uptake)
    if expected <= 0 or abs(actual / expected - 1) <= _CARBON_TOLERANCE:
        return
    row = uptake[0]
    proposal = line(row['name'], row['compartment'] or 'natural resource',
                    row['subcompartment'] or 'biotic', expected, 'MJ',
                    'The heating value, net of the products, less that of the seed.') \
        if len(uptake) == 1 else ''
    report(prefix + row['name'], f'{_fmt(actual)} MJ', f'{_fmt(expected)} MJ', KIND_ENERGY_UPTAKE,
           'INFO',
           f'The energy taken up is the energy that leaves in the products, less the energy the '
           f'seed brings: {"; ".join(parts)} = {_fmt(expected)} MJ -- the dataset takes up '
           f'{_fmt(actual)} MJ ({actual / expected:.3g} times).', ROW_BALANCE, proposal=proposal,
           activity=act.name)


def _pct(share) -> str:
    return f'{share * 100:.3g} %'


def _animal(act):
    """WFLDB's figures for the animals of an activity (_ANIMALS), or None."""
    product = next((r['name'] for r in act.rows if r['group'] == 'ReferenceProduct'), '')
    text = f'{act.name or _text(act.meta.get("activityName"))} {product}'.lower()
    for entry in _ANIMALS:
        if re.search(entry[1], text):
            return entry
    isic = re.search(r'\b(014\d)', _text(act.meta.get('ISIC')))
    label = _ISIC_ANIMALS.get(isic.group(1)) if isic else None
    return next((e for e in _ANIMALS if e[0] == label), None)


def _grazes(act) -> bool:
    """The animals graze: land occupied for it, or the activity says so."""
    return any(r['group'] == 'FromEnvironment' and r['low'].startswith('occupation')
               and _GRAZING_RE.search(r['low']) for r in act.rows) \
        or bool(_GRAZING_RE.search(act.name or _text(act.meta.get('activityName'))))


def _housed(act) -> bool:
    """The manure is stored: the activity houses the animals, or has manure to give."""
    return bool(_HOUSED_RE.search(act.text())) or any(
        'manure' in r['low'] and (r['group'] == 'ByProduct' or r['amount'] < 0) for r in act.rows)


def _cpc(row, md_inter) -> str:
    return _text((md_inter.get(row['name']) or {}).get('cpc'))


def feed_intake(act, md_props, md_inter) -> dict:
    """The animals' gross energy intake (GE) per unit of the product, from the
    dataset alone: {'ge': MJ, or None; 'how': its calculation, or why there is
    none; 'concentrate': the share of cereals and compound feed in the dry
    matter, or None}.  From an "energy feed, gross" input, or from the feed
    inputs' dry matter (Master Data's) x 18.45 MJ per kg (section 3.9.6.1) --
    only where the feed inputs are the whole intake: not of animals grazing
    grass that is no input."""
    feed, energy = [], []
    for r in act.inputs(lambda r: r['amount'] > 0):
        if r['low'].startswith('energy feed'):
            energy.append(r)
        elif 'for sowing' in r['low'] or (re.search(r'\bseeds?\b', r['low'])
                                          and not re.search(r'meal|cake|expeller', r['low'])):
            continue
        elif _FEED_CPC_RE.match(_cpc(r, md_inter)) or (not _cpc(r, md_inter) and _FEED_RE.search(r['low'])):
            feed.append(r)
    none = {'ge': None, 'concentrate': None}
    if energy and feed:
        return {**none, 'how': f'it takes in both "energy feed, gross" and feed '
                               f'({", ".join(r["name"] for r in feed)}), so which of them is the '
                               f'intake is not derivable'}
    if energy:
        if any(r['unit'] != 'MJ' for r in energy):
            return {**none, 'how': '"energy feed, gross" is not given in MJ'}
        ge = sum(r['amount'] for r in energy)
        return {'ge': ge, 'concentrate': None, 'how': f'the {_fmt(ge)} MJ of "energy feed, gross" '
                                                      f'it takes in'}
    if not feed:
        return {**none, 'how': 'no feed is an input'}
    if _grazes(act) and not any(_GRAZED_FEED_RE.search(r['low']) for r in feed):
        return {**none, 'how': 'the animals graze, and the grass they eat is no input, so the feed '
                               'inputs are not their whole intake'}
    dry, concentrate, parts, unknown = 0.0, 0.0, [], []
    for r in feed:
        props = md_props.get(r['name']) or {}
        dm, wet = (_number((props.get(p) or {}).get('amount')) for p in ('dry mass', 'wet mass'))
        if r['unit'] != 'kg' or not dm or not wet:
            unknown.append(r['name'])
            continue
        dry += r['amount'] * dm / wet
        if _CONCENTRATE_CPC_RE.match(_cpc(r, md_inter)):
            concentrate += r['amount'] * dm / wet
        parts.append(f'{r["name"]}, {dm / wet:.0%} dry matter')
    if unknown:
        return {**none, 'how': f'Master Data gives no dry mass of {", ".join(unknown)}'}
    ge = dry * GE_PER_KG_DM
    return {'ge': ge, 'concentrate': concentrate / dry,
            'how': f'{_fmt(dry)} kg feed dry matter x 18.45 MJ per kg = {_fmt(ge)} MJ, the dry '
                   f'matter as Master Data gives it ({"; ".join(parts)})'}


def _ym(animal, act, intake) -> tuple:
    """(Ym, how WFLDB gives it) for the animals (Tab. 10, Fig. 6)."""
    label, ym = animal[0], animal[2]
    if label not in ('cattle', 'dairy cows'):
        return ym, f'{_pct(ym)} for {label}'
    share = intake.get('concentrate')
    if share is not None:
        ym = YM_CATTLE - (YM_CATTLE - YM_FEEDLOT) * min(share, FULL_CONCENTRATE) / FULL_CONCENTRATE
        return ym, (f'{_pct(ym)} for cattle with {share:.0%} cereals and compound feed in the '
                    f'dry matter, linearised from 6.5 % to 3.0 % at 90 % or more (Fig. 6)')
    if 'feedlot' in (act.name or _text(act.meta.get('activityName'))).lower():
        return YM_FEEDLOT, '3.0 % for feedlot cattle'
    return YM_CATTLE, '6.5 % for cattle not fed in a feedlot'


def _newer_method(rows) -> bool:
    """A row's comment names a method newer than WFLDB, or the data's own."""
    return any(_NEWER_METHOD_RE.search(r['comment']) or _NEWER_SOURCE_RE.search(r['comment'])
               for r in rows)


def _manure_formulas(animal, grazing, housed, fertiliser_n) -> dict:
    """{flow: WFLDB's formula for it, with its section} -- for the manure
    stored, on pasture, or both where the dataset says neither or both."""
    label = animal[0] if animal else 'animals'
    bo, n_dm, prp = (animal[3], animal[4], animal[5]) if animal else (None, None, None)
    stored, pasture = housed or not grazing, grazing or not housed

    def where(store, field):
        return '; '.join(p for p, on in ((f'the manure stored: {store}', stored),
                                         (f'the manure on pasture: {field}', pasture)) if on)
    excreted = (f'N excreted: the manure dry matter x {n_dm:g} kg N per kg ({label}, Tab. 9)' if n_dm
                else f'N excreted: the manure dry matter x its N content (Tab. 9 has none for {label})')
    fertiliser = fertiliser_n > 0
    return {
        'Methane, non-fossil': (
            'manure management: VS x Bo x 0.67 x MCF, the volatile solids excreted VS from the gross '
            'energy intake GE (GE x (1 - digestibility) + 0.04 GE, x (1 - ash) / 18.45; urinary '
            'energy 0.02 GE for pigs or rations of 85 % grain, ash 0.08 for cattle), '
            + (f'Bo {bo:g} m3 CH4 per kg VS for {label} (Tab. 11)' if bo else
               f'Bo of the {label} (Tab. 11 has none: IPCC 2006, Tab. 10A)')
            + ', MCF of the manure system and climate (Tab. 12'
            + ('; on pasture 1.0 %, 1.5 % or 2.0 % in a cool, temperate or warm climate' if pasture else '')
            + f') ({WFLDB}, section 3.9.6.2).'),
        'Ammonia': (
            'Ammonia from the N the animals excrete, '
            + where('0.60 x FracGasMS kg NH3-N per kg N (IPCC 2006, Tab. 10.22)',
                    '0.072 kg NH3-N per kg N (0.12 per kg TAN, TAN 0.6 of the N)')
            + f', x 17/14. {excreted} ({WFLDB}, section 3.9.3.2).'
            + (f' The fertiliser N applied: EMEP/EEA 2016 Tier 2, by the soil pH ({WFLDB}, section '
               f'3.9.3.1, Tab. 8).' if fertiliser else '')),
        'Dinitrogen monoxide': (
            'Dinitrogen monoxide, direct: '
            + where('the N excreted x EF3 of the manure system (IPCC 2006, Tab. 10.21)',
                    f'{prp:g} kg N2O-N per kg N excreted (IPCC 2006, Tab. 11.1)' if prp else
                    'the N excreted x EF3PRP (IPCC 2006, Tab. 11.1)')
            + '; induced: 0.01 kg N2O-N per kg NH3-N and NOx-N, 0.0075 per kg NO3-N; x 44/28. '
            + f'{excreted} ({WFLDB}, section 3.9.5.2).'
            + (f' The fertiliser N applied: 0.01 kg N2O-N per kg N, IPCC 2006 Tier 1 ({WFLDB}, '
               f'section 3.9.5.1).' if fertiliser else '')),
        'Nitrogen oxides': (
            'Nitrogen oxides from the N the animals excrete, '
            + where('0.40 x FracGasMS kg NOx-N per kg N (IPCC 2006, Tab. 10.22)',
                    '0.048 kg NOx-N per kg N (0.08 per kg TAN, TAN 0.6 of the N)')
            + f', x 46/14, as NO2. {excreted} ({WFLDB}, section 3.9.4).'
            + (' The fertiliser N applied: 0.012 kg NOx-N per kg N, less its NH3-N.' if fertiliser else '')),
        'Nitrate': (
            'Nitrate leached from the N the animals excrete, '
            + where('the leached fraction of FAO 2010 (Tab. A2.4) in the 20 % (temperate) or 40 % '
                    '(tropical) of cases with excess water',
                    'FracLEACH 0.30 of the N (IPCC 2006, Tab. 11.3), none in a dry climate')
            + f', x 62/14. {excreted} ({WFLDB}, section 3.9.5.2).'
            + (f' The fertiliser N applied: SALCA-NO3 in Europe, SQCB-NO3 elsewhere ({WFLDB}, '
               f'section 3.9.7).' if fertiliser else '')),
    }


def livestock(act, report, prefix, md_props=None, md_inter=None) -> bool:
    """The animals' emissions by WFLDB (Nemecek et al. 2019, v3.5): each
    missing one proposed with WFLDB's formula and section in its comment --
    the enteric methane computed where the feed intake is known, the nitrogen
    oxides from the manure's ammonia -- and the amounts there checked with
    the same calculations, unless their comment names a newer method.  True
    where the activity keeps animals: they eat feed, or it is animal farming
    (ISIC 014x).  A grass crop named for the cattle that graze it does not."""
    md_props, md_inter = md_props or {}, md_inter or {}
    feed = act.inputs(lambda r: bool(_FEED_RE.search(r['low'])) and 'seed' not in r['low'])
    if not feed and not re.search(r'\b014\d', _text(act.meta.get('ISIC'))):
        return False
    animal = _animal(act)
    label = animal[0] if animal else 'animals'
    product = act.unit_of_product()
    intake = feed_intake(act, md_props, md_inter)
    ym, ym_how = _ym(animal, act, intake) if animal else (None, '')
    enteric = intake['ge'] * ym / CH4_MJ_PER_KG if intake['ge'] and ym else None
    # The fertiliser N of the fodder: its N where Master Data gives the
    # content; at most the input's mass where it does not (urea has none).
    n_min, n_org, n_unknown = nutrient_applied(act, md_props, 'n')
    fertiliser_n = n_min + n_org
    at_most = fertiliser_n + sum(r['amount'] if r['unit'] == 'kg' else float('inf')
                                 for r in act.inputs(lambda r: r['name'] in n_unknown))
    formulas = _manure_formulas(animal, _grazes(act), _housed(act), at_most)
    methane = act.emissions('Methane, non-fossil', 'air')
    nh3, nox = act.emissions('Ammonia', 'air'), act.emissions('Nitrogen oxides', 'air')
    enteric_line = line('Methane, non-fossil', *_AIR, enteric, 'kg',
                        f'Enteric fermentation of the {label}: {_fmt(intake["ge"])} MJ x {_pct(ym)} '
                        f'/ 55.65 MJ per kg CH4 = {_fmt(enteric)} kg per {product}. Gross energy '
                        f'intake: {intake["how"]}. Ym: {ym_how} ({WFLDB}, section 3.9.6.1, '
                        f'Tab. 10).') if enteric else ''

    # The nitrogen oxides that go with the manure's ammonia: 0.015 kg NOx-N
    # for each 0.197 kg NH3-N -- where the fertiliser N is too little to
    # matter, so the ammonia is the manure's.
    nh3_n = sum(r['amount'] for r in nh3) * NH3_N
    nox_a = nox_b = nh3_b = None
    total_share = NH3_N_PER_N + NOX_N_PER_N
    if nh3_n and at_most <= _FERTILISER_SHARE * nh3_n:
        nox_a = (nh3_n * NOX_N_PER_NH3_N + fertiliser_n * NOX_N_PER_FERTILISER_N) * NO2_PER_N
        nh3_b = sum(r['amount'] for r in nh3) * NH3_N_PER_N / total_share
        nox_b = (nh3_n * NOX_N_PER_N / total_share
                 + fertiliser_n * NOX_N_PER_FERTILISER_N) * NO2_PER_N
    fertiliser = (f' + {_fmt(fertiliser_n)} kg fertiliser N x 0.012' if fertiliser_n else '')
    split = f'({IPCC_8A1})'
    nox_line = line('Nitrogen oxides', *_AIR, nox_a, 'kg',
                    'The nitrogen volatilised from the manure, 0.015 kg NOx-N for each 0.197 kg '
                    'NH3-N: '
                    + (f'({_fmt(nh3_n)} kg NH3-N x 0.015 / 0.197{fertiliser}) x 46 / 14 = '
                       f'{_fmt(nox_a)} kg' if fertiliser_n else
                       f'{_fmt(nh3_n)} kg NH3-N in the ammonia x 0.015 / 0.197 x 46 / 14 = '
                       f'{_fmt(nox_a)} kg')
                    + f' as NO2 per {product} {split}.') if nox_a else ''

    # The enteric methane, missing: computed and written.
    if not methane and enteric and not act.said_zero('Methane, non-fossil'):
        report(prefix + 'Methane, non-fossil', 'no methane', f'{_fmt(enteric)} kg', KIND_ENTERIC,
               'WARNING',
               f'The {label} emit methane from enteric fermentation. Computed from their feed '
               f'intake as WFLDB does, GE x Ym / 55.65: {_fmt(enteric)} kg per {product} '
               f'({WFLDB}, section 3.9.6.1, Tab. 10). The methane of the manure is still to add.',
               ROW_NITROGEN, proposal=enteric_line, activity=act.name)

    # The flows missing, each with WFLDB's formula -- the methane of an
    # activity whose only methane is the enteric fermentation's too.
    texts = [r['comment'] for r in act.rows] + [_text(act.meta.get(c)) for c in (
        'generalComment', 'technologyComment', 'includedActivitiesEnd')]
    enteric_rows = [r for r in methane if 'enteric' in r['comment'].lower()
                    and 'manure' not in r['comment'].lower()]
    # (No figure of the enteric fermentation's in a total's comment: the
    # comment checks would read it as the amount, a little off.)
    missing, lines, notes = [], [], []
    for name, compartment, sub in LIVESTOCK_EMISSIONS:
        if name == 'Methane, non-fossil' and methane and len(enteric_rows) == len(methane):
            missing.append(f'{name} (manure management)')
            lines.append(line(name, compartment, sub, PLACEHOLDER, 'kg',
                              'Enteric fermentation, as the dataset has it, and ' + formulas[name]))
            notes.append(f' The dataset\'s methane, {_fmt(sum(r["amount"] for r in methane))} kg, '
                         f'is the enteric fermentation\'s alone: the manure\'s is to add to it, in '
                         f'the one row.')
            continue
        if act.emissions(name, compartment) or act.said_zero(name) or (
                name == 'Nitrate' and any(_NO_LEACHING_RE.search(t) for t in texts if t)):
            continue
        missing.append(name)
        if name == 'Methane, non-fossil':
            enteric_how = (f'Enteric fermentation, as computed from the feed ({WFLDB}, section '
                           f'3.9.6.1)' if enteric else
                           'Enteric fermentation: GE x Ym / 55.65, GE the gross energy intake '
                           '(18.45 MJ per kg feed dry matter), Ym '
                           + (f'{_pct(ym)} for {label}' if ym else 'of the animals')
                           + f' ({WFLDB}, section 3.9.6.1, Tab. 10)')
            lines.append(line(name, compartment, sub, PLACEHOLDER, 'kg',
                              f'{enteric_how}; and {formulas[name]}'))
        elif name == 'Nitrogen oxides' and nox_line:
            lines.append(nox_line)
        else:
            lines.append(line(name, compartment, sub, PLACEHOLDER, 'kg', formulas[name]))
    if missing:
        report(prefix + 'livestock emissions', 'missing: ' + ', '.join(missing),
               ', '.join(f'{m} to {"ground water" if m == "Nitrate" else "air"}' for m in missing),
               KIND_LIVESTOCK, 'WARNING',
               f'Animals emit methane (enteric fermentation, manure management) and their manure '
               f'ammonia, nitrous oxide, nitrogen oxides and nitrate, whether it is stored or left '
               f'on the pasture ({WFLDB}, section 3.12.2). Each missing flow is proposed with '
               f'WFLDB\'s formula and section in its comment'
               + ('; the nitrogen oxides computed from the dataset\'s ammonia'
                  if 'Nitrogen oxides' in missing and nox_line else '')
               + ': fill each «amount» from the herd\'s data (feed intake, N excreted, manure '
                 'management, climate).'
               + (f' The enteric methane is not computed: {intake["how"]}.'
                  if 'Methane, non-fossil' in missing and not enteric else
                  f' The enteric fermentation, computed from the feed, is {_fmt(enteric)} kg: the '
                  f'methane is it and the manure\'s together.'
                  if 'Methane, non-fossil' in missing else '')
               + ''.join(notes),
               ROW_NITROGEN, proposal='\n'.join(lines), activity=act.name)

    # The calculations checked: the enteric methane against the feed intake,
    # the nitrogen oxides against the ammonia -- unless a newer method is named.
    if enteric and methane and not _newer_method(methane):
        if enteric_rows:
            now = sum(r['amount'] for r in enteric_rows)
            if abs(now / enteric - 1) > _MODEL_OFF:
                report(prefix + 'Methane, non-fossil', f'{_fmt(now)} kg (enteric fermentation)',
                       f'{_fmt(enteric)} kg', KIND_LIVESTOCK_CALC, 'WARNING',
                       f'Computed from the feed intake as WFLDB does, GE x Ym / 55.65, the enteric '
                       f'fermentation of the {label} is {_fmt(enteric)} kg CH4 per {product} '
                       f'({WFLDB}, section 3.9.6.1, Tab. 10); the dataset has {_fmt(now)} kg '
                       f'({now / enteric:.3g} times it). Gross energy intake: {intake["how"]}. '
                       f'Ym: {ym_how}. Correct the amount, or name the method it was computed '
                       f'with in its comment.', ROW_NITROGEN,
                       proposal=enteric_line if len(methane) == 1 else '', activity=act.name)
        elif sum(r['amount'] for r in methane) < enteric * (1 - _MODEL_OFF):
            now = sum(r['amount'] for r in methane)
            report(prefix + 'Methane, non-fossil', f'{_fmt(now)} kg', f'at least {_fmt(enteric)} kg',
                   KIND_LIVESTOCK_CALC, 'WARNING',
                   f'The dataset\'s methane, {_fmt(now)} kg per {product}, is less than the enteric '
                   f'fermentation alone: computed from the feed intake as WFLDB does, GE x Ym / '
                   f'55.65, it is {_fmt(enteric)} kg ({WFLDB}, section 3.9.6.1, Tab. 10). Gross '
                   f'energy intake: {intake["how"]}. Ym: {ym_how}. Correct the amount, or name the '
                   f'method it was computed with in its comment.', ROW_NITROGEN, activity=act.name)
    if nox and nox_a and not _newer_method(nox):
        now = sum(r['amount'] for r in nox)
        if abs(now / nox_a - 1) > _MODEL_OFF:
            options = []
            if len(nox) == 1:
                options.append(('The ammonia is the NH3 part of the N volatilised: NOx from it',
                                nox_line))
            if len(nox) == 1 and len(nh3) == 1:
                options.append((
                    'The ammonia stands for all the N volatilised (NH3 and NOx): split it',
                    '; '.join((
                        line('Ammonia', *_AIR, nh3_b, 'kg',
                             f'The NH3 part of the N volatilised from the manure, 0.197 of 0.212: '
                             f'the {_fmt(nh3[0]["amount"])} kg of ammonia it stood for x 0.197 / '
                             f'0.212 = {_fmt(nh3_b)} kg {split}.'),
                        line('Nitrogen oxides', *_AIR, nox_b, 'kg',
                             'The NOx part of the N volatilised from the manure, 0.015 of 0.212: '
                             + (f'({_fmt(nh3_n)} kg N x 0.015 / 0.212{fertiliser}) x 46 / 14'
                                if fertiliser_n else f'{_fmt(nh3_n)} kg N x 0.015 / 0.212 x 46 / 14')
                             + f' = {_fmt(nox_b)} kg as NO2 {split}.')))))
            report(prefix + 'Nitrogen oxides', f'{_fmt(now)} kg', f'{_fmt(nox_a)} kg',
                   KIND_LIVESTOCK_CALC, 'WARNING',
                   f'IPCC 2019 gives 0.197 kg NH3-N and 0.015 kg NOx-N per kg of manure N '
                   f'volatilised {split}: with the dataset\'s '
                   f'{_fmt(sum(r["amount"] for r in nh3))} kg of ammonia ({_fmt(nh3_n)} kg N), the '
                   f'nitrogen oxides are {_fmt(nox_a)} kg as NO2 per {product}, and the dataset has '
                   f'{_fmt(now)} kg ({now / nox_a:.3g} times it). Where its ammonia stands for all '
                   f'the nitrogen volatilised (NH3 and NOx together), the split gives '
                   f'{_fmt(nh3_b)} kg of ammonia and {_fmt(nox_b)} kg of nitrogen oxides instead.'
                   + (' The dataset derives the nitrogen oxides from the dinitrogen monoxide, a '
                      'ratio taken from crop datasets that does not describe emissions from '
                      'manure.' if any(
                       re.search(r'dinitrogen monoxide|\bN2O\b', r['comment'], re.I) for r in nox) else ''),
                   ROW_NITROGEN, proposal=nox_line if len(nox) == 1 else '',
                   options=tuple(options), activity=act.name)
    return True


# ── Running them ────────────────────────────────────────────────────────────

def _product_properties(properties) -> dict:
    """{(name, group): {property: amount}} of the products, per sheet row."""
    out = {}
    if properties is None or properties.empty or not {'name', 'propertyName'} <= set(properties.columns):
        return out
    for _, p in properties.iterrows():
        key = (_text(p.get('name')), _text(p.get('group')))
        out.setdefault(key, {})[_text(p.get('propertyName')).lower()] = p.get('amount')
    return out


def activities(sheets: dict):
    """Each activity of one dataset, its exchanges read once (_Activity)."""
    exchanges = sheets.get('exchanges')
    if exchanges is None or exchanges.empty or 'name' not in exchanges.columns \
            or 'group' not in exchanges.columns:
        return
    meta = sheets.get('meta')
    properties = sheets.get('properties')
    if 'activityName' in exchanges.columns and exchanges['activityName'].map(_text).any():
        groups = list(exchanges.groupby(exchanges['activityName'].map(_text), sort=False))
    else:
        groups = [('', exchanges)]
    for name, frame in groups:
        meta_row = None
        if meta is not None and not meta.empty:
            same = meta[meta['activityName'].map(_text) == name] \
                if 'activityName' in meta.columns else meta.iloc[0:0]
            meta_row = (same if not same.empty else meta).iloc[0]
        own = properties
        if properties is not None and not properties.empty and name \
                and 'activityName' in properties.columns:
            mine = properties[properties['activityName'].map(_text) == name]
            own = mine if not mine.empty else properties
        yield _Activity(name, frame, meta_row, _product_properties(own))


def check(sheets: dict, report, prefix: str, livestock_dataset: bool = False,
          known_pesticides=frozenset(), model=None, settings=None) -> None:
    """Every rule, on every activity of one dataset.  `report` is skill_checks'
    (it takes the activity the finding is for, so an answer reaches it);
    `model` is the project's nutrient_model(), `settings` its emission models
    (emission_settings) -- without them every rule still reports, but
    computes no amount from a model -- but the livestock rules, WFLDB's in
    every project."""
    index = master_data()
    md_elem, md_props = index.get('elementary', {}), index.get('properties', {})
    md_inter = index.get('intermediate', {})
    for act in activities(sheets):
        known = frozenset(known_pesticides)
        animals = livestock_dataset and livestock(act, report, prefix, md_props, md_inter)
        _balance(water, act, report, prefix, settings, livestock_dataset)
        nutrients(act, report, prefix, md_elem, md_props, model, settings, animals)
        _balance(fossil_carbon, act, report, prefix, md_props)
        pesticides(act, report, prefix, md_elem, known, livestock_dataset)
        packaging(act, report, prefix, known)
        land(act, report, prefix, md_elem, livestock=livestock_dataset)
        _balance(carbon_uptake, act, report, prefix)
        _balance(energy_uptake, act, report, prefix)
        machinery(act, report, prefix)


def machinery(act, report, prefix):
    """A machine given in kg where ecoinvent models its field operation per
    hectare (MACHINERY_OPERATIONS), and a field operation whose passes were
    calculated from such a machine: the provider is asked what each
    represents -- the operations, their passes, their diesel."""
    for r in act.inputs(lambda r: r['unit'] == 'kg'):
        machine = re.sub(r'\s+production$', '', r['low'])
        operation = MACHINERY_OPERATIONS.get(machine)
        if operation:
            report(prefix + r['name'], f'{machine}, {_fmt(r["amount"])} kg', operation,
                   KIND_MACHINERY, 'ACCEPTABLE_FOR_NOW',
                   f'"{r["name"]}" is the {machine} used on the farm, {_fmt(r["amount"])} kg per '
                   f'unit of product. ecoinvent models this work as the field operation '
                   f'"{operation}" per ha, which includes the machine, the tractor and the diesel.',
                   ROW_BALANCE, activity=act.name)
    for r in act.inputs(lambda r: r['unit'] == 'ha'):
        derived = _FROM_MACHINERY_RE.search(r['comment'])
        if derived:
            passes, kind, source = derived.groups()
            report(prefix + r['name'], f'{passes} {kind} passes per ha, from the {source}', '',
                   KIND_MACHINERY, 'ACCEPTABLE_FOR_NOW',
                   f'"{r["name"]}" was calculated from the {source} the data give: {passes} {kind} '
                   f'passes per ha.', ROW_BALANCE, activity=act.name)


def _balance(rule, act, *args) -> None:
    """A balance is a flag, never a stop: one that cannot be computed says so
    and the review goes on."""
    try:
        rule(act, *args)
    except Exception as exc:
        print(f'  WARNING: {act.name}: the {rule.__name__.replace("_", " ")} balance was not '
              f'checked ({exc.__class__.__name__}: {exc})')
