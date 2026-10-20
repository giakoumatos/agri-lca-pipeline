"""
Tests for writing a .spold-input dataset from the provider's own file
(spold/spold_template.py), and for the reader keeping the provider's words
apart (spold/spold_reader_new.py).

A small provider file is read the way the pipeline reads one, turned back into
the converter's XML, and merged onto the provider's file -- unchanged, and
with the kinds of change the pipeline makes.

    python tests/test_spold_template.py
"""

import os
import shutil
import sys
import tempfile

from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'spold'))

import spold_converter_new as C     # noqa: E402
import spold_reader_new as READER   # noqa: E402
import spold_template as T          # noqa: E402
from pyecospold.config import Defaults   # noqa: E402

NS = {'e': 'http://www.EcoInvent.org/EcoSpold02', 'u': 'http://www.EcoInvent.org/UsedUserMasterData'}
SCHEMA = etree.XMLSchema(file=Defaults.SCHEMA_V2_FILE)
ACT_ID, NAME_ID = '11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'
DIESEL_ID, SOY_ID, N2O_ID = ('33333333-3333-4333-8333-333333333333', '55555555-5555-4555-8555-555555555555',
                             '44444444-4444-4444-8444-444444444444')
KG = '487df68b-4994-4027-8fdc-a4dc298257b7'
COMPANY = '6ff3f0f7-7ca1-46af-89e6-a30ccf570116'
GEO = '0c29d73a-7d7e-11de-9ae2-0019e336be3a'
AIR = 'non-urban air or from high stacks'
SOY_FLOW = C._STANDARD_INTERMEDIATE_ID_MAP.get('soybean', '66666666-6666-4666-8666-666666666666')
N2O_FLOW = C._STANDARD_ELEMENTARY_ID_MAP.get(f'Dinitrogen monoxide|air|{AIR}', '77777777-7777-4777-8777-777777777777')
AIR_SUB = C._SUBCOMPARTMENT_ID_MAP.get(f'air|{AIR}', '88888888-8888-4888-8888-888888888888')

PROVIDER = f'''<?xml version="1.0" encoding="utf-8"?>
<ecoSpold xmlns="http://www.EcoInvent.org/EcoSpold02">
  <activityDataset>
    <activityDescription>
      <activity id="{ACT_ID}" activityNameId="{NAME_ID}" inheritanceDepth="0" type="1" specialActivityType="0">
        <activityName xml:lang="en">soybean production</activityName>
        <synonym xml:lang="en">beans</synonym>
        <includedActivitiesStart xml:lang="en">This activity starts with sowing.</includedActivitiesStart>
        <includedActivitiesEnd xml:lang="en">This activity ends with the harvest.</includedActivitiesEnd>
        <generalComment>
          <text xml:lang="en" index="1">About farm sizes, the  values are of  35 ha.</text>
        </generalComment>
      </activity>
      <classification classificationId="e2e1f67d-3393-4182-86f6-1ada2f77c3e5">
        <classificationSystem xml:lang="en">ISIC rev.4 ecoinvent</classificationSystem>
        <classificationValue xml:lang="en">0111:Growing of cereals (except rice), leguminous crops and oil seeds</classificationValue>
      </classification>
      <geography geographyId="{GEO}">
        <shortname xml:lang="en">CD</shortname>
        <comment><text xml:lang="en" index="1">Two farms.</text></comment>
      </geography>
      <technology technologyLevel="3">
        <comment><text xml:lang="en" index="1">Mechanised.</text></comment>
      </technology>
      <timePeriod startDate="2025-01-01" endDate="2025-12-31" isDataValidForEntirePeriod="true">
        <comment><text xml:lang="en" index="1">One season.</text></comment>
      </timePeriod>
      <macroEconomicScenario macroEconomicScenarioId="d9f57f0a-a01f-42eb-a57b-8f18d6635801">
        <name xml:lang="en">Business-as-Usual</name>
      </macroEconomicScenario>
    </activityDescription>
    <flowData>
      <intermediateExchange id="{DIESEL_ID}" unitId="{KG}" casNumber="068476-34-6" amount="0.02" intermediateExchangeId="b80eb2d5-1256-41bb-a61d-83252d0dfd4d">
        <name xml:lang="en">diesel, low-sulfur</name>
        <unitName xml:lang="en">kg</unitName>
        <comment xml:lang="en">30  litres per ha</comment>
        <uncertainty>
          <lognormal meanValue="0.02" mu="-3.912" variance="0.0006" varianceWithPedigreeUncertainty="0.0016" />
          <pedigreeMatrix reliability="2" completeness="3" temporalCorrelation="1" geographicalCorrelation="1" furtherTechnologyCorrelation="2" />
        </uncertainty>
        <classification classificationId="6b88c2d8-c66a-48d7-95b7-a20d266f6bf1">
          <classificationSystem xml:lang="en">CPC</classificationSystem>
          <classificationValue xml:lang="en">33360: Gas oil</classificationValue>
        </classification>
        <inputGroup>5</inputGroup>
      </intermediateExchange>
      <intermediateExchange id="{SOY_ID}" unitId="{KG}" amount="1" intermediateExchangeId="{SOY_FLOW}">
        <name xml:lang="en">soybean</name>
        <unitName xml:lang="en">kg</unitName>
        <outputGroup>0</outputGroup>
      </intermediateExchange>
      <elementaryExchange id="{N2O_ID}" unitId="{KG}" amount="0.0006" elementaryExchangeId="{N2O_FLOW}">
        <name xml:lang="en">Dinitrogen monoxide</name>
        <unitName xml:lang="en">kg</unitName>
        <comment xml:lang="en">Modelled.</comment>
        <synonym xml:lang="en">nitrous oxide</synonym>
        <compartment subcompartmentId="{AIR_SUB}">
          <compartment xml:lang="en">air</compartment>
          <subcompartment xml:lang="en">{AIR}</subcompartment>
        </compartment>
        <outputGroup>4</outputGroup>
      </elementaryExchange>
    </flowData>
    <modellingAndValidation>
      <representativeness percent="1" systemModelId="8b738ea0-f89e-4627-8679-433616064e82">
        <systemModelName xml:lang="en">Undefined</systemModelName>
        <samplingProcedure xml:lang="en">Two farms.</samplingProcedure>
        <extrapolations xml:lang="en">All the  two farms.</extrapolations>
      </representativeness>
    </modellingAndValidation>
    <administrativeInformation>
      <dataEntryBy personId="788d0176-a69c-4de0-a5d3-259866b6b100" isActiveAuthor="false" personName="[Current User]" personEmail="no@email.com" />
      <dataGeneratorAndPublication personId="788d0176-a69c-4de0-a5d3-259866b6b100" personName="[Current User]" personEmail="no@email.com" isCopyrightProtected="true" accessRestrictedTo="1" companyId="{COMPANY}" companyCode="ETH" />
      <fileAttributes majorRelease="3" minorRelease="0" majorRevision="0" minorRevision="19" internalSchemaVersion="2.0.12" defaultLanguage="en" creationTimestamp="2025-12-11T14:54:32" lastEditTimestamp="2026-07-06T11:28:01" fileGenerator="EcoEditor 3.13.8000.19479" fileTimestamp="2026-07-06T11:28:01" contextId="de659012-50c4-4e96-b54a-fc781bf987ab">
        <contextName xml:lang="en">ecoinvent</contextName>
      </fileAttributes>
    </administrativeInformation>
  </activityDataset>
  <usedUserMasterData xmlns="http://www.EcoInvent.org/UsedUserMasterData">
    <company id="{COMPANY}" code="ETH" website="www.ethz.ch"><name xml:lang="en">ETH Zurich</name></company>
    <activityIndexEntry id="{ACT_ID}" activityNameId="{NAME_ID}" geographyId="{GEO}" startDate="2025-01-01" endDate="2025-12-31" specialActivityType="0" systemModelId="8b738ea0-f89e-4627-8679-433616064e82" />
  </usedUserMasterData>
</ecoSpold>
'''

CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


class Provider:
    """The provider file in a project's input folder, read as the pipeline reads it."""

    def __enter__(self):
        self.root = tempfile.mkdtemp(prefix='spold_template_')
        folder = os.path.join(self.root, 'input datasets', 'P')
        os.makedirs(folder)
        self.path = os.path.join(folder, 'soybean.spold')
        with open(self.path, 'w', encoding='utf-8') as fh:
            fh.write(PROVIDER)
        self.output_dir = os.path.join(self.root, 'output', 'P', 'spold_output')
        self.sheets = READER.read_spold(self.path)
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.root, ignore_errors=True)

    def merged(self):
        s = self.sheets
        name = s['meta'].iloc[0]['activityName']
        rows = s['exchanges'].copy()
        rows['activityName'] = name
        props = s['properties'].copy()
        if not props.empty:
            props['activityName'] = name
        ours = C._build_spold(s['meta'].iloc[0], rows, s['review'], props)
        xml, counts = T.merge((self.path, 0), ours)
        tree = etree.fromstring(xml.encode('utf-8'))
        assert SCHEMA.validate(etree.ElementTree(tree)), [e.message for e in SCHEMA.error_log][:3]
        return tree, counts


def exchange_by_name(tree, name):
    return next(e for e in tree.iterfind('.//e:flowData/*', NS)
                if e.findtext('e:name', namespaces=NS) == name)


@check
def reader_keeps_the_providers_words_apart():
    with Provider() as p:
        meta = p.sheets['meta'].iloc[0]
        assert meta['generalComment'] == 'About farm sizes, the values are of 35 ha.', meta['generalComment']
        assert meta['modellingAndValidation_extrapolations'] == 'All the two farms.'
        diesel = p.sheets['exchanges'].set_index('name').loc['diesel, low-sulfur']
        assert diesel['comment'] == '30 litres per ha', diesel['comment']


@check
def unchanged_dataset_reproduces_the_provider():
    with Provider() as p:
        tree, counts = p.merged()
        act = tree.find('.//e:activity', NS)
        assert (act.get('id'), act.get('activityNameId')) == (ACT_ID, NAME_ID)
        assert counts == {'kept': 3, 'added': 0, 'dropped': 0, 'activity': 'kept'}, counts
        ids = {e.get('id') for e in tree.iterfind('.//e:flowData/*', NS)}
        assert ids == {DIESEL_ID, SOY_ID, N2O_ID}, ids
        diesel = exchange_by_name(tree, 'diesel, low-sulfur')
        assert diesel.get('casNumber') == '068476-34-6'
        assert diesel.find('e:classification', NS).get('classificationId') == '6b88c2d8-c66a-48d7-95b7-a20d266f6bf1'
        assert exchange_by_name(tree, 'Dinitrogen monoxide').findtext('e:synonym', namespaces=NS) == 'nitrous oxide'
        # The provider's own text, spacing and all, where the workbook says the same.
        assert tree.findtext('.//e:generalComment/e:text', namespaces=NS) == 'About farm sizes, the  values are of  35 ha.'
        assert tree.find('.//e:dataGeneratorAndPublication', NS).get('companyId') == COMPANY
        umd = tree.find('u:usedUserMasterData', NS)
        assert [(etree.QName(c).localname, c.get('id')) for c in umd] == [
            ('company', COMPANY), ('activityIndexEntry', ACT_ID)]


@check
def changed_values_go_on_the_providers_elements():
    with Provider() as p:
        x = p.sheets['exchanges']
        row = x.index[x['name'] == 'diesel, low-sulfur'][0]
        x.at[row, 'amount'] = 0.025
        x.at[row, 'comment'] = '37.5 litres per ha (corrected).'
        diesel = exchange_by_name(p.merged()[0], 'diesel, low-sulfur')
        assert diesel.get('id') == DIESEL_ID
        assert float(diesel.get('amount')) == 0.025
        assert diesel.findtext('e:comment', namespaces=NS) == '37.5 litres per ha (corrected).'
        assert diesel.get('casNumber') == '068476-34-6'
        assert diesel.find('e:classification', NS) is not None


@check
def renamed_activity_gets_its_own_declared_identity():
    with Provider() as p:
        p.sheets['meta'].at[0, 'activityName'] = 'soybean production, conventional, rainfed'
        tree, counts = p.merged()
        act = tree.find('.//e:activity', NS)
        assert counts['activity'] == 'renamed'
        assert act.get('id') != ACT_ID and act.get('activityNameId') != NAME_ID
        umd = tree.find('u:usedUserMasterData', NS)
        names = umd.findall('u:activityName', NS)
        assert [(n.get('id'), n.findtext('u:name', namespaces=NS)) for n in names] == [
            (act.get('activityNameId'), 'soybean production, conventional, rainfed')]
        entries = umd.findall('u:activityIndexEntry', NS)
        assert len(entries) == 1 and entries[0].get('id') == act.get('id')
        assert entries[0].get('activityNameId') == act.get('activityNameId')
        assert entries[0].get('geographyId') == GEO
        assert umd.find('u:company', NS).get('id') == COMPANY
        # Exchanges keep their ids: the activity's identity is not theirs.
        assert exchange_by_name(tree, 'diesel, low-sulfur').get('id') == DIESEL_ID


@check
def rows_added_and_removed_follow_the_workbook():
    with Provider() as p:
        x = p.sheets['exchanges']
        n2o = x.index[x['name'] == 'Dinitrogen monoxide'][0]
        added = x.loc[n2o].copy()
        added['name'], added['amount'], added['comment'] = 'Carbon dioxide, fossil', 0.06, 'From diesel.'
        x.loc[len(x)] = added
        p.sheets['exchanges'] = x.drop(index=n2o).reset_index(drop=True)
        tree, counts = p.merged()
        assert (counts['kept'], counts['added'], counts['dropped']) == (2, 1, 1), counts
        names = [e.findtext('e:name', namespaces=NS) for e in tree.iterfind('.//e:flowData/*', NS)]
        assert 'Dinitrogen monoxide' not in names and 'Carbon dioxide, fossil' in names, names
        assert exchange_by_name(tree, 'diesel, low-sulfur').get('id') == DIESEL_ID


@check
def the_providers_file_is_found_by_activity_id():
    with Provider() as p:
        assert T.find_template(p.output_dir, ACT_ID.upper()) == (p.path, 0)
        assert T.find_template(p.output_dir, '99999999-9999-4999-8999-999999999999') is None
        assert T.find_template(os.path.join(p.root, 'output', 'Q', 'spold_output'), ACT_ID) is None
        assert T.find_template(p.output_dir, '') is None


@check
def converter_writes_tags_last():
    with Provider() as p:
        meta = p.sheets['meta'].iloc[0].copy()
        meta['tags'] = 'soybean'
        xml = C._build_spold(meta, p.sheets['exchanges'].assign(activityName=meta['activityName']),
                             p.sheets['review'], p.sheets['properties'])
        assert SCHEMA.validate(etree.ElementTree(etree.fromstring(xml.encode('utf-8')))), \
            [e.message for e in SCHEMA.error_log][:3]


if __name__ == '__main__':
    failed = 0
    for fn in CHECKS:
        try:
            fn()
            print(f'  ok    {fn.__name__}')
        except Exception as exc:
            failed += 1
            print(f'  FAIL  {fn.__name__}: {exc.__class__.__name__}: {exc}')
    print(f'\n{len(CHECKS) - failed}/{len(CHECKS)} passed')
    sys.exit(1 if failed else 0)
