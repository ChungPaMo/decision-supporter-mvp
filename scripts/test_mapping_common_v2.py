"""Focused checks for the optional research policy. Run with the handoff dependencies."""

from mapping_common_v2 import apply_typed, decide, enforce_observed_roles, structural_anchors


def column(i, scope, header, sample, fields):
    return {'id': f'table:{i}', 'scope': scope, 'header': header, 'sample': sample,
            'guard': dict.fromkeys(fields)}


def test_stock_sum_needs_role_polarity_and_preserves_format_rejection():
    fields = ('on_hand_qty', 'available_qty', 'allocated_qty')
    rows = [column(0, 'inventory', 'Physical count', ['9', '11', '13', '15'], fields),
            column(1, 'inventory', 'Units not tied to a shipment', ['5', '8', '9', '10'], fields),
            column(2, 'inventory', 'Tagged to outbound shipments', ['4', '3', '4', '5'], fields)]
    signals = [{'on_hand_qty': .8}, {'allocated_qty': .95}, {'available_qty': .95}]
    assert structural_anchors(rows, [None]*3, signals, signals) == list(fields)
    anonymous = [rows[0], rows[1] | {'header': 'Amount A'}, rows[2] | {'header': 'Amount B'}]
    assert structural_anchors(anonymous, [None]*3, signals, signals) == [None]*3
    blocked = rows.copy()
    blocked[1] = rows[1] | {'guard': rows[1]['guard'] | {'available_qty': 'LOCALE_NEEDS_CONFIRMATION'}}
    assert structural_anchors(blocked, [None]*3, signals, signals) == [None]*3


def test_bom_document_order_and_rated_output_remain_distinct():
    fields = ('bom_id', 'product_id', 'component_id', 'base_qty', 'qty_per', 'line_no')
    rows = [column(0, 'bom', 'Work order ticket', ['O1','O1','O2','O2'], fields),
            column(1, 'bom', 'Rated tray output', ['20','20','35','35'], fields),
            column(2, 'bom', 'Finished item', ['P1','P1','P2','P2'], fields),
            column(3, 'bom', 'Subassembly depth', ['1','2','1','2'], fields)]
    prepared = enforce_observed_roles(rows)
    assert rows[0]['guard']['bom_id'] is None
    assert prepared[0]['guard']['bom_id'] == 'OBSERVED_ROLE_CONTRADICTION'
    assert prepared[3]['guard']['line_no'] == 'OBSERVED_ROLE_CONTRADICTION'
    signals = [{'bom_id': .8}, {'product_id': .93}, {'product_id': .82}, {'line_no': .9}]
    assert structural_anchors(prepared, [None]*4, signals, signals) == [None,'base_qty','product_id',None]


def test_exact_and_competing_roles_require_distinct_model_families():
    roles = ('available_qty', 'allocated_qty')
    rows = [column(0, 'inventory', 'Residual balance', ['2','3','4','5'], roles)]
    neural = [{'available_qty': .7, 'allocated_qty': .3}]
    verifier = [{'available_qty': .8, 'allocated_qty': .2}]
    repeat = [('preview', {0: 'available_qty'}), ('preview', {0: 'available_qty'})]
    independent = [*repeat, ('mini', {0: 'available_qty'})]
    assert decide(rows, ['allocated_qty'], [None], neural, verifier, repeat, [0])[0] == ['allocated_qty']
    assert decide(rows, ['allocated_qty'], [None], neural, verifier, independent, [0])[0] == ['available_qty']
    assert decide(rows, ['allocated_qty'], ['allocated_qty'], neural, verifier, independent, [0])[0] == ['allocated_qty']
    typed = {'0:available_qty': 'DIRECT', '0:allocated_qty': 'CONTRADICTED'}
    assert apply_typed(rows, ['allocated_qty'], [None], neural, verifier, [], [0], typed) == ['allocated_qty']
