import pytest

from agents.intake.rules import CPT_DESCRIPTIONS, PAYER_RULES, PROCEDURE_ALIASES, cpt_code, payer_key, payer_rule


def test_alias_maps_lumbar_mri():
    rule = payer_rule('Aetna', 'MRI L-spine w/o contrast')
    assert rule == {
        'cpt': '72148', 'description': 'MRI lumbar spine without contrast', 'payer': 'aetna',
        'rule_found': True, 'requires_prior_auth': True, 'required_documents': ['conservative therapy notes'],
        'criteria': True,
    }


def test_cpt_code_accepted():
    rule = payer_rule('UnitedHealthcare', ' 70551. ')
    assert rule['cpt'] == '70551'
    assert rule['requires_prior_auth'] is True
    assert rule['required_documents'] == []
    assert payer_rule('aetna', '71250')['requires_prior_auth'] is False


def test_medicare_never_requires():
    for cpt in CPT_DESCRIPTIONS:
        rule = payer_rule('Medicare Part B', cpt)
        assert rule['payer'] == 'medicare'
        assert rule['rule_found'] is True
        assert rule['requires_prior_auth'] is False


def test_unknown_procedure():
    rule = payer_rule('Aetna', 'PET scan')
    assert rule['cpt'] is None
    assert rule['description'] is None
    assert rule['rule_found'] is False
    assert rule['requires_prior_auth'] is None
    assert rule['required_documents'] == []


def test_unknown_payer():
    rule = payer_rule('Humana', 'lumbar MRI')
    assert rule['cpt'] == '72148'
    assert rule['rule_found'] is False
    assert rule['requires_prior_auth'] is None


def test_payer_name_variant():
    assert payer_rule('Aetna Choice POS II', '72148')['payer'] == 'aetna'
    assert payer_rule('United  Healthcare Choice Plus.', '73721')['payer'] == 'unitedhealthcare'
    assert payer_rule('UHC', '73721')['rule_found'] is True
    assert payer_rule('Texas Medicaid', '72148')['rule_found'] is False


def test_table_covers_every_code():
    for cpt in CPT_DESCRIPTIONS:
        assert sum(1 for code in PROCEDURE_ALIASES.values() if code == cpt) >= 3
        for payer in ('aetna', 'unitedhealthcare', 'medicare'):
            assert (payer, cpt) in PAYER_RULES


def test_knee_side_wordings():
    for wording in ('MRI of the right knee without contrast', 'MRI left knee without contrast'):
        assert payer_rule('UnitedHealthcare', wording)['cpt'] == '73721'


@pytest.mark.parametrize('wording', ['72148', ' 72148. ', 'CPT 72148', 'cpt: 72148', 'CPT code 72148', 'Lumbar  MRI',
                                     '72148 - MRI lumbar spine without contrast', '72148-26',
                                     'CPT: MRI L-spine w/o contrast', '72148 (CPT 72148)'])
def test_cpt_code_of_a_wording(wording):
    assert cpt_code(wording) == '72148'
    assert payer_rule('Aetna', wording)['cpt'] == '72148'


@pytest.mark.parametrize('text', ['72148 and 73721', '72148 and 72149', '72149, not 72148', '1721480', '99999', ''])
def test_no_cpt_code_unless_exactly_one_is_known(text):
    assert cpt_code(text) is None


def test_payer_key_normalises():
    assert payer_key(' AETNA  Choice POS II.') == 'aetna'
    assert payer_key('United  Healthcare') == 'unitedhealthcare'
    assert payer_key('Humana') is None


def test_criteria_only_for_aetna_spine_and_knee():
    found = {(payer, cpt) for payer in ('Aetna', 'UHC', 'Medicare', 'Humana') for cpt in CPT_DESCRIPTIONS
             if payer_rule(payer, cpt)['criteria']}
    assert found == {('Aetna', '72148'), ('Aetna', '73721')}
    assert payer_rule('Aetna', 'PET scan')['criteria'] is False
