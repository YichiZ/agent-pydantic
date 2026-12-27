"""Payer prior-auth rules: which procedures need prior auth, and with which documents."""

import re

from agents.intake.criteria import has_criteria

CPT_DESCRIPTIONS = {
    '72148': 'MRI lumbar spine without contrast',
    '70551': 'MRI brain without contrast',
    '73721': 'MRI knee without contrast',
    '71250': 'CT chest without contrast',
    '74176': 'CT abdomen and pelvis without contrast',
}

PROCEDURE_ALIASES = {
    'mri lumbar spine without contrast': '72148',
    'mri l-spine w/o contrast': '72148',
    'mri l-spine': '72148',
    'lumbar mri': '72148',
    'lumbar mri without contrast': '72148',
    'mri brain without contrast': '70551',
    'mri brain w/o contrast': '70551',
    'brain mri': '70551',
    'mri knee without contrast': '73721',
    'mri knee w/o contrast': '73721',
    'knee mri': '73721',
    'mri right knee without contrast': '73721',
    'mri left knee without contrast': '73721',
    'mri of the right knee without contrast': '73721',
    'mri of the left knee without contrast': '73721',
    'ct chest without contrast': '71250',
    'ct chest w/o contrast': '71250',
    'chest ct': '71250',
    'ct abdomen and pelvis without contrast': '74176',
    'ct abdomen/pelvis w/o contrast': '74176',
    'ct a/p w/o contrast': '74176',
    'ct abd/pelvis': '74176',
}

CONSERVATIVE_THERAPY = ('conservative therapy notes',)
_COMMERCIAL = {
    '72148': (True, CONSERVATIVE_THERAPY),
    '73721': (True, CONSERVATIVE_THERAPY),
    '70551': (True, ()),
    '71250': (False, ()),
    '74176': (False, ()),
}
PAYER_RULES: dict[tuple[str, str], tuple[bool, tuple[str, ...]]] = {
    **{('aetna', cpt): rule for cpt, rule in _COMMERCIAL.items()},
    **{('unitedhealthcare', cpt): rule for cpt, rule in _COMMERCIAL.items()},
    **{('medicare', cpt): (False, ()) for cpt in CPT_DESCRIPTIONS},
}

# Substring in the normalised payer name -> payer key. 'medicare' does not match 'medicaid'.
PAYER_NAMES = {
    'aetna': 'aetna',
    'unitedhealthcare': 'unitedhealthcare',
    'united healthcare': 'unitedhealthcare',
    'uhc': 'unitedhealthcare',
    'medicare': 'medicare',
}


def _normalise(text: str) -> str:
    return re.sub(r'\s+', ' ', text).strip().lower().rstrip('.,;:!? ')


def payer_key(payer: str) -> str | None:
    text = _normalise(payer)
    return next((key for name, key in PAYER_NAMES.items() if name in text), None)


def cpt_code(procedure: str) -> str | None:
    """The CPT code of a procedure: the only code in the text, if known, or a wording the table knows."""
    codes = set(re.findall(r'(?<!\d)\d{5}(?!\d)', procedure))
    if codes:
        return codes.pop() if len(codes) == 1 and codes <= CPT_DESCRIPTIONS.keys() else None
    return PROCEDURE_ALIASES.get(re.sub(r'^cpt\W+', '', _normalise(procedure)))


def payer_rule(payer: str, procedure: str) -> dict:
    """Look up the prior-auth rule for a payer and a procedure (wording or CPT code)."""
    cpt = cpt_code(procedure)
    key = payer_key(payer)
    rule = PAYER_RULES.get((key, cpt)) if key and cpt else None
    return {
        'cpt': cpt,
        'description': CPT_DESCRIPTIONS.get(cpt) if cpt else None,
        'payer': key or _normalise(payer),
        'rule_found': rule is not None,
        'requires_prior_auth': rule[0] if rule else None,
        'required_documents': list(rule[1]) if rule else [],
        'criteria': has_criteria(key, cpt),
    }
