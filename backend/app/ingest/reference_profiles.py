"""Canonical fields for external manufacturing source tables."""
from dataclasses import dataclass
from typing import Literal

from app.ingest.mapping import norm_header


ReferenceKind = Literal[
    'BOM_COMPONENT', 'PRODUCTION_SCHEDULE', 'MATERIAL_PLAN', 'MATERIAL_EVENT',
    'CAPACITY_LOAD', 'RESOURCE_REQUIREMENT', 'CAPACITY_OPERATION',
    'PRODUCTION_CONFIRMATION', 'PRODUCTION_SUMMARY', 'EQUIPMENT_EFFICIENCY',
    'SALES_ORDER', 'PURCHASE_ORDER', 'STOCK_BALANCE',
]


@dataclass(frozen=True)
class Profile:
    document: str
    kind: ReferenceKind
    required: tuple[str, ...]
    fields: dict[str, str]
    wide: bool = False


def profile(document, kind, required, definitions, *, wide=False):
    fields = dict(entry.split('=', 1) for entry in definitions.split(';'))
    return Profile(document, kind, tuple(required.split()), fields, wide)


PROFILES = (
    profile('BOM', 'BOM_COMPONENT', 'parent_item component_item qty',
            'parent_item=상위품목코드|Upper-part-id;component_item=하위품목코드|Lower-part-id;qty=Quantity'),
    profile('BOM', 'BOM_COMPONENT', 'level position component_item qty unit',
            'level=Level;position=Item;component_item=Component number;qty=Comp. Qty (CUn);unit=Un;category=ICt'),
    profile('BOM', 'BOM_COMPONENT', 'component_item qty unit',
            'component_item=품목번호|자재코드|자품번|자품목코드;qty=소요량|필요수량|정미수량;unit=단위;position=No;loss_pct=LOSS율(%)|손실률(%)|로스율'),
    profile('MPS', 'PRODUCTION_SCHEDULE', 'item date qty',
            'item=Item;date=Schedule Date;end_date=Rate End Date;qty=Quantity;daily_qty=Daily Quantity'),
    profile('MPS', 'PRODUCTION_SCHEDULE', 'item unit', 'item=품번;unit=단위', wide=True),
    profile('MPS', 'PRODUCTION_SCHEDULE', 'metric', 'metric=Week', wide=True),
    profile('MRP', 'MATERIAL_PLAN', 'item gross_qty stock_qty net_qty',
            'item=품목번호|품번;unit=단위;gross_qty=총 소요량;stock_qty=현 보유재고|현재고;safety_qty=안전재고;'
            'reserved_qty=재고 할당량|할당량;order_qty=기발주주문량|기발주량;net_qty=순 소요량;order_suggestion_qty=발주량|발주예정량;lead_days=리드타임|L/T(일)'),
    profile('MRP', 'MATERIAL_EVENT', 'date event_kind net_change_qty available_qty',
            'date=Date;event_kind=MRP element;order=MRP element data;reschedule_date=Rescheduling date;'
            'net_change_qty=Receipt/Reqmt;available_qty=Available qty'),
    profile('MRP', 'MATERIAL_PLAN', 'metric', 'metric=Period|Week', wide=True),
    profile('RCCP', 'RESOURCE_REQUIREMENT', 'item operation resource required_hours',
            'item=Item;operation=Op Seq;resource=Res;required_hours=Reqd Hrs;run_qty=Usage Qty;'
            'time_basis=Basis;total_hours=Total Hrs;parent_item=Source Item'),
    profile('RCCP', 'RESOURCE_REQUIREMENT', 'item date qty required_hours',
            'item=Item;date=Master Schedule Date;required_date=Required Date;qty=Master Schedule Qty;required_hours=Required Hours'),
    profile('RCCP', 'CAPACITY_LOAD', 'week_start resource required_hours',
            'week_start=Week Start Date;resource=Resource;required_hours=Required Hours'),
    profile('RCCP', 'CAPACITY_LOAD', 'week_start required_hours available_hours',
            'week_start=Week Start Date;required_hours=Required Hours;available_hours=Available Hours;load_pct=Load Ratio'),
    profile('RCCP', 'CAPACITY_LOAD', 'resource metric', 'resource=설비;metric=구분', wide=True),
    profile('CRP', 'CAPACITY_LOAD', 'bucket required_hours available_hours unit',
            'bucket=Week;required_hours=Requirements;available_hours=AvailCap.;remaining_hours=RemAvailCap;load_pct=CapLoad;unit=Unit'),
    profile('CRP', 'CAPACITY_OPERATION', 'order item operation setup_hours run_hours',
            'order=제조오더|작업지시번호;item=품번;operation=공정번호|공정순서;setup_hours=셋업(h)|준비시간;run_hours=작업(h)|가공시간;'
            'required_hours=소요공수|부하시간;date=시작일|착수예정일;end_date=종료일|완료예정일'),
    profile('CRP', 'CAPACITY_OPERATION', 'order item operation setup_hours run_hours',
            'order=Order;item=Material;operation=Operation;setup_hours=Setup reqmts;run_hours=Proc. reqmts;'
            'date=Earl. start;end_date=Latest finish;unit=Unit'),
    profile('MES', 'PRODUCTION_CONFIRMATION', 'order item good_qty scrap_qty date',
            'order=Order;operation=Activity;item=Material;resource=Work center;good_qty=Yield;'
            'scrap_qty=Scrap;unit=Unit;date=Posting date'),
    profile('MES', 'PRODUCTION_CONFIRMATION', 'reported_time item_name qty operation',
            'reported_time=작업시간;item_name=품명;qty=수량;operation=공정명'),
    profile('MES', 'PRODUCTION_SUMMARY', 'bucket qty scrap_qty item_name',
            'bucket=월;qty=생산량;scrap_qty=불량수량;defect_pct=불량율;item_name=제품명'),
    profile('MES', 'PRODUCTION_SUMMARY', 'bucket good_qty scrap_qty',
            'bucket=주간;good_qty=정품수량;scrap_qty=불량수량;defect_pct=불량률'),
    profile('MES', 'EQUIPMENT_EFFICIENCY', 'resource load_duration run_duration idle_duration',
            'resource=설비코드;load_duration=부하시간;run_duration=가동시간;idle_duration=정지시간;'
            'availability_pct=시간가동률;performance_pct=성능가동률;quality_pct=양품률;oee_pct=설비종합효율'),
    profile('ERP', 'SALES_ORDER', 'order item date qty',
            'order=수주번호;item=품번;date=수주일자;required_date=납기일;qty=수량'),
    profile('ERP', 'PURCHASE_ORDER', 'order item date qty unit',
            'order=발주번호;item=품번;date=발주일자;required_date=납기일;qty=수량;unit=단위;order_status=진행'),
    profile('ERP', 'STOCK_BALANCE', 'item location opening_qty stock_qty',
            'item=품번;location=창고;unit=단위;opening_qty=기초수량;received_qty=입고수량;issued_qty=출고수량;stock_qty=재고수량'),
    profile('ERP', 'STOCK_BALANCE', 'item stock_qty',
            'item=Part;stock_qty=Physical inventory;floor_qty=Shop-floor stock;reserved_qty=Reserved stock;'
            'order_qty=Open order quantity;reorder_qty=Reorder level;safety_qty=Safety stock'),
)

NUMBER_FIELDS = frozenset(
    field for profile_ in PROFILES for field in profile_.fields
    if field.endswith(('_qty', '_pct', '_hours', '_days', '_duration')) or field in {'qty', 'level'}
)
DATE_FIELDS = frozenset({'date', 'end_date', 'required_date', 'reschedule_date'})
FIELDS = frozenset(field for profile_ in PROFILES for field in profile_.fields)


def aliases(profile_):
    return {norm_header(name): field for field, names in profile_.fields.items() for name in names.split('|')}
