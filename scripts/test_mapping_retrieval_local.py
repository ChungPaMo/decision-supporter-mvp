"""Research retrieval regressions independent of the frozen evaluation panels."""

import numpy as np

from mapping_retrieval_local import IDS, ROLES, ranked
from train_mapping_retrieval_local import free_picks, shortlist_rank


def test_catalog_search_ignores_other_business_roles_and_abstention_channels():
    values = np.zeros(len(ROLES))
    values[IDS['bom_id']] = 2.
    values[IDS['item_id']] = 1.
    assert ranked({'scope':'inventory'}, values)[0]=='item_id'
    assert 'bom_id' not in ranked({'scope':'inventory'}, values)
    scores = np.arange(len(ROLES),dtype=float)[None,:]
    shortlist = shortlist_rank(scores,scores)
    assert (shortlist[0,:-2] >= 0).sum()==10
    assert tuple(shortlist[0,-2:])==(-100.,-100.)


def test_raw_top_role_can_be_found_but_cannot_bypass_registration_guard():
    rows=[{'scope':'bom','id':'fixture:0','header':'Assembly key', 'sample':['ID-15','ID-16'],
           'guard':{'bom_id':'OBSERVED_ROLE_CONTRADICTION','component_id':None}}]
    v=np.zeros((1,len(ROLES)))
    v[0,IDS['bom_id']]=.99
    v[0,IDS['component_id']]=.87
    assert ranked(rows[0],v[0])[0]=='bom_id'
    assert free_picks(rows,[None],v,.85)==[None]


def test_clashing_local_picks_respect_uniqueness_and_missing_floor():
    rows=[{'scope':'bom','id':f'fixture:{i}','header':'Assembly key','sample':['ID-15','ID-16'],
           'guard':{'bom_id':None}} for i in range(2)]
    v=np.zeros((2,len(ROLES)))
    v[:,IDS['bom_id']]=[.991,.970]
    assert free_picks(rows,[None,None],v,.93)==['bom_id',None]
    assert free_picks(rows,[None,None],v,None)==[None,None]
