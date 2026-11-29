"""Focused safety and routing tests for the offline candidate selector."""

from mapping_candidate_selection import applicability, assign, leaf_headers, review


def test_only_shared_caption_can_recover_hierarchical_money_guard():
    rows = [{'scope': 'bom', 'header': f'Quarterly costing / {leaf}', 'guard': {'base_qty': reason}}
            for leaf, reason in (('Reference output', 'MONEY_ROLE'), ('Unit price', 'MONEY_ROLE'),
                                 ('Target count', 'MONEY_AS_QUANTITY'))]
    leaves = leaf_headers(rows)
    assert leaves == ['Reference output', 'Unit price', 'Target count']
    assert applicability(rows[0], leaves[0])[0]['base_qty'] is None
    assert applicability(rows[1], leaves[1])[0]['base_qty'] == 'MONEY_ROLE'
    assert applicability(rows[2], leaves[2])[0]['base_qty'] == 'MONEY_AS_QUANTITY'


def observation(index, roles, words, stat, *, local=None, anchor=None, transform=False):
    return {'row': {'id': f'fixture:{index}', 'scope': 'bom', 'guard': dict.fromkeys(roles)},
            'roles': roles, 'words': words, 'stat': stat, 'typed': set(), 'local': local, 'exact': anchor,
            'nonmap': False, 'transform': transform}


def test_high_local_confidence_can_be_reexamined_and_schema_anchor_is_retained():
    table = [observation(0, ('bom_id', 'component_id'), {'bom_id': .4, 'component_id': 0.},
                         {'bom_id': .1, 'component_id': 1.}, local='component_id'),
             observation(1, ('product_id', 'component_id'), {'product_id': 1., 'component_id': 0.},
                         {'product_id': .9, 'component_id': .2}, anchor='product_id')]
    options = {'mode': 'listwise', 'local_floor': .84, 'provider_floor': .42}
    free, _, offers = assign(table, [], **options)
    assert free == ['component_id', 'product_id']
    assert review(table, free, offers) == [0]
    revised, states, _ = assign(table, [{0: 'bom_id', 1: 'component_id'}, {0: 'bom_id'}], **options)
    assert revised == ['bom_id', 'product_id'] and states == ['DIRECT', 'DIRECT']


def test_global_assignment_prefers_positive_evidence_and_separates_transform_from_review():
    table = [observation(0, ('bom_id',), {'bom_id': 1.}, {'bom_id': .9}),
             observation(1, ('bom_id',), {'bom_id': .05}, {'bom_id': .45}),
             observation(2, ('qty_per',), {'qty_per': 1.}, {'qty_per': 1.}, transform=True)]
    votes = [{0: 'bom_id', 1: 'bom_id', 2: 'qty_per'}]
    kwargs = {'local_floor': .84, 'provider_floor': .42}
    picks, states, _ = assign(table, votes, mode='listwise', **kwargs)
    assert picks == ['bom_id', None, None]
    assert states == ['DIRECT', 'REVIEW_CANDIDATE', 'TRANSFORM_REQUIRED']
    pairwise, _, _ = assign(table, votes, mode='pairwise', **kwargs)
    assert pairwise == [None, None, None]


def test_nondirect_counterevidence_is_not_treated_as_provider_support():
    row = observation(0, ('bom_id',), {'bom_id': .8}, {'bom_id': .9})
    picks, states, _ = assign([row], [{0: 'bom_id'}, {0: 'NON_MAPPING'}], mode='listwise',
                             local_floor=.84, provider_floor=.42)
    assert picks == [None] and states == ['NON_MAPPING']


def test_business_scope_separates_output_quality_from_consumed_material_loss():
    row = {'scope': 'bom', 'header': '', 'guard': {'scrap_rate': None, 'base_qty': None}}
    assert applicability(row, 'Finished parts defect ratio', scoped=True)[1:]==(True, False)
    assert applicability(row, 'Ingredient loss ratio', scoped=True)[1:]==(False, False)
    assert applicability(row, 'Ingredient discard (%)', scoped=True)[1:]==(False, True)
    assert applicability(row, 'Shift total material consumption', scoped=True)[2]
