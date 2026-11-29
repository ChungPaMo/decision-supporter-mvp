"""CPU research models for field meaning and table structure on frozen mapping data."""
from dataclasses import dataclass
import re

import numpy as np
import torch
from sklearn.feature_extraction.text import HashingVectorizer
from torch import nn
from torch.nn import functional as F

from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import doc_groups, profile
from mapping_research_features import CATALOG


SCOPES = ('bom', 'inventory')
FIELDS = (*sorted(set().union(*(CATALOG[s] for s in SCOPES))), NON, TRANSFORM)
FIELD_INDEX = {f: i for i, f in enumerate(FIELDS)}
MODES = ('header', 'value', 'definition', 'neighbors', 'table', 'joint', 'crf')
WIDTH = 512
HIDDEN = 64
MAX_COLUMNS = 32
VALUE_ROWS = 12
GRAD_SEED = 261127
VECTORIZER = HashingVectorizer(analyzer='char', ngram_range=(2, 4), n_features=WIDTH,
                               alternate_sign=True, norm='l2', dtype=np.float32)
NO_GUESS = -1e4

# Field cards distinguish business meaning from accepted units or value syntax.
ROLE = {
    'bom_id': ('BOM bill composition document recipe formula key docket 자재명세 식별자 문서번호',
               'item stock order operator code 품목코드 발주코드 승인자'),
    'product_id': ('finished parent assembly output produced item code 상위 모품목 완제품 산출 품번',
                   'component raw material input 구성품 자재 하위'),
    'component_id': ('child consumed part raw ingredient input material code 하위 구성품 소모 투입 부품 코드',
                     'finished parent customer warehouse employee 완제품 상위 고객 창고'),
    'bom_version': ('bill recipe BOM revision issue edition 판본 레시피 개정 자재명세 버전',
                    'item drawing document unrelated version 품목 도면 판번'),
    'status': ('BOM release approval lifecycle status 승인 상태 유효 상태',
               'operator or timestamp 승인자 등록일'),
    'is_active': ('enabled active use boolean 활성 사용 플래그',
                  'workflow state 상태 처리결과'),
    'valid_from': ('effectivity begins validity start effective from 적용 유효 시작 날짜',
                   'end transaction snapshot 종료일 거래일 재고일'),
    'valid_to': ('effectivity expires validity end effective until 적용 유효 종료 날짜',
                 'start transaction snapshot 시작일 거래일 재고일'),
    'base_qty': ('base production output lot batch yield quantity 기준 생산량 배치 산출 수량',
                 'material quantity per unit input 구성품 투입 단위당 소요'),
    'line_no': ('BOM line sequence ordinal position item entry number 항번 순번 번호',
                'consumption amount ratio 투입 수량 손실률'),
    'component_type': ('BOM ingredient component type material or product 구성품 유형 자재 제품 구분',
                       'inventory status unit 재고상태 단위'),
    'qty_per': ('input per output component quantity usage per unit 단위당 구성품 투입 소요량',
                'base batch total loss planned receipt 일괄 기준 총량 손실률 예정입고'),
    'unit': ('measurement UOM quantity unit physical units 단위 계량 수량단위',
             'text description item code 코드 설명'),
    'scrap_rate': ('loss waste scrap ratio proportion discarded fraction 손실률 폐기율 불량 비율',
                   'unit consumption absolute quantity 단위 소요 수량'),
    'item_type': ('inventory item type material or product 재고 품목 자재 제품 구분',
                  'location code stock status 창고 위치 상태'),
    'item_id': ('physical stocked counted material product item identifier 품목 상품 자재 재고 코드',
                'warehouse employee vendor transaction code 창고 담당자 업체 주문 코드'),
    'as_of_date': ('inventory snapshot count reference date 재고 기준일 실사일',
                   'expiry time forecast period 입고일 적용 종료 계획기간'),
    'on_hand_qty': ('physical actual counted stock quantity 현재고 실사 수량 보유 수량',
                    'available allocated expected receipt planned stock 가용 할당 입고예정 계획'),
    'allocated_qty': ('reserved committed assigned inventory quantity 할당 배정 예약 확정 재고',
                      'available physical planned receipt 가용 실사 예정 입고'),
    'available_qty': ('free usable uncommitted inventory quantity 가용 여유 자유 재고',
                      'physical gross committed expected receipt 총 실사 할당 입고예정'),
    NON: ('unrelated approval employee counterparty location note unrelated identifier 문서 비대상 관리자 위치 거래처',
          'direct business correspondence'),
    TRANSFORM: ('requires aggregate pivot conversion derived planned vs actual monthly or multi-block 변환 집계 계산 표준화 필요',
                'native direct column'),
}
RELATED = (
    ('product_id','component_id'), ('bom_id','bom_version'), ('bom_id','product_id'),
    ('product_id','base_qty'), ('base_qty','qty_per'), ('component_id','qty_per'),
    ('qty_per','unit'), ('qty_per','scrap_rate'), ('item_id','on_hand_qty'),
    ('item_id','as_of_date'), ('on_hand_qty','available_qty'),
    ('on_hand_qty','allocated_qty'), ('available_qty','allocated_qty'),
)
RELATED_SET = {frozenset(pair) for pair in RELATED}


def characters(texts):
    return torch.from_numpy(VECTORIZER.transform(texts).toarray())


def sample_text(values):
    # Normalize transient digit sequences in example values, retaining lexical
    # and formatting shapes. Source row order remains available to numeric features.
    return ' I '.join(re.sub(r'\d+', '0', str(v).strip().casefold())[:36] for v in values[:VALUE_ROWS])


@dataclass
class Tables:
    groups: list
    header: torch.Tensor
    sample: torch.Tensor
    neighbor: torch.Tensor
    numeric: torch.Tensor
    truth: torch.Tensor
    possible: torch.Tensor
    sizes: list
    has_scope: torch.Tensor


def table_data(rows, *, targets=False):
    # Indexing by column and family is used to form batches. No ID or family
    # value is passed to the classifier as a feature.
    groups = list(doc_groups(rows).values())
    if not groups or max(map(len,groups)) > MAX_COLUMNS:
        raise ValueError('Invalid table width for literature research')
    header = characters([r['header'][:120] for r in rows])
    sample = characters([sample_text(r['sample']) for r in rows])
    neighbor = characters([' I '.join(q['header'][:50] for q in r['neighbors'][:5]) for r in rows])
    numeric = torch.tensor(np.asarray([profile(r)[1] for r in rows]),dtype=torch.float32)
    truth = torch.tensor([FIELD_INDEX[r['gold'] if r['state']==DIRECT else r['state']] for r in rows]
                         if targets else [-100]*len(rows))
    possible = torch.tensor([[f in CATALOG[r['scope']] or f in (NON,TRANSFORM) for f in FIELDS]
                             for r in rows],dtype=torch.bool)
    has_scope = torch.tensor([SCOPES.index(r['scope']) for r in rows])
    return Tables(groups,header,sample,neighbor,numeric,truth,possible,[len(x) for x in groups],has_scope)


def batch(data, indices):
    groups = [data.groups[i] for i in indices]
    n = max(map(len,groups))
    mask = torch.arange(n)[None,:] < torch.tensor([len(g) for g in groups])[:,None]
    indexes = torch.tensor([g+[g[0]]*(n-len(g)) for g in groups])
    return (data.header[indexes],data.sample[indexes],data.neighbor[indexes],data.numeric[indexes],
            data.truth[indexes].masked_fill(~mask,-100),data.possible[indexes],mask,data.has_scope[indexes])


class TableMatcher(nn.Module):
    """Field-card dual encoder optionally trained with table attention/relations."""
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.header = nn.Linear(WIDTH,HIDDEN)
        self.sample = nn.Linear(WIDTH,HIDDEN)
        self.neighbor = nn.Linear(WIDTH,HIDDEN)
        self.numeric = nn.Linear(10,HIDDEN)
        self.sides = nn.Embedding(len(SCOPES),HIDDEN)
        self.lex = nn.Linear(WIDTH,HIDDEN)
        self.norm = nn.LayerNorm(HIDDEN)
        self.dropout = nn.Dropout(.12)
        self.target_delta = nn.Parameter(torch.empty(len(FIELDS),HIDDEN).normal_(std=.08))
        self.bias = nn.Parameter(torch.zeros(len(FIELDS)))
        self.register_buffer('target_text', characters([
            (f+' '+ROLE[f][0]) if mode not in ('header','value') else f for f in FIELDS
        ]))
        self.register_buffer('contrasts', characters([ROLE[f][1] for f in FIELDS]))
        if mode in ('table','joint','crf'):
            self.table = nn.TransformerEncoderLayer(HIDDEN,4,dim_feedforward=128,dropout=.1,batch_first=True)
        if mode=='joint':
            self.relation = nn.Sequential(nn.Linear(2*HIDDEN,48),nn.GELU(),nn.Linear(48,1))
        if mode=='crf':
            self.transition = nn.Parameter(torch.zeros(len(FIELDS),len(FIELDS)))

    def forward(self, inputs):
        head, values, near, nums, _, pool, mask, scope = inputs
        hidden = self.header(head)
        if self.mode!='header':
            hidden = hidden+self.sample(values)+self.numeric(nums)
        if self.mode in ('neighbors','table','joint','crf'):
            hidden = hidden+self.neighbor(near)+self.sides(scope)
        hidden = self.norm(self.dropout(hidden))
        if hasattr(self,'table'):
            hidden = self.table(hidden,src_key_padding_mask=~mask)
        encoded = F.normalize(hidden,dim=-1)
        cards = self.lex(self.target_text)+self.target_delta
        if self.mode in ('definition','neighbors','table','joint','crf'):
            cards = cards-.25*self.lex(self.contrasts)
        cards = F.normalize(cards,dim=-1)
        cos = encoded@cards.T
        scores = (9*cos+self.bias).masked_fill(~pool,NO_GUESS)
        return scores,encoded,cos.masked_fill(~pool,NO_GUESS)

    def relation_scores(self, encoded):
        width = encoded.shape[1]
        a = encoded[:,:,None,:].expand(-1,-1,width,-1)
        b = encoded[:,None,:,:].expand(-1,width,-1,-1)
        return self.relation(torch.cat((a,b),dim=-1)).squeeze(-1)


def hard_triplet(embeddings, cosines, labels, valid):
    e,y,s = embeddings[valid],labels[valid],cosines[valid]
    if not len(y):
        return embeddings.sum()*0
    pair = e@e.T
    same = (y[:,None]==y[None,:]) & ~torch.eye(len(y),dtype=torch.bool)
    row = torch.arange(len(y))
    # Supervised positive source views of the same role make batch-hard
    # positives. The target card is always available as a positive.
    positive = torch.minimum(s[row,y],pair.masked_fill(~same,1.).min(dim=1).values)
    rival = s.masked_fill(F.one_hot(y,len(FIELDS)).bool(),NO_GUESS).max(dim=1).values
    return F.relu(.5+rival-positive).mean()


def crf_loglik(emissions, transitions, labels, mask):
    """Linear-chain conditional log likelihood. Every valid row has a state."""
    bounded_labels = labels.clamp(min=0)
    alpha = emissions[:,0]
    numerator = emissions[:,0].gather(1,bounded_labels[:,0,None]).squeeze(1)
    for t in range(1,emissions.shape[1]):
        value = torch.logsumexp(alpha[:,:,None]+transitions[None,:,:],dim=1)+emissions[:,t]
        alpha = torch.where(mask[:,t,None],value,alpha)
        term = transitions[bounded_labels[:,t-1],bounded_labels[:,t]]
        term = term+emissions[:,t].gather(1,bounded_labels[:,t,None]).squeeze(1)
        numerator = numerator+torch.where(mask[:,t],term,0.)
    return (torch.logsumexp(alpha,dim=1)-numerator).sum()/mask.sum()


def crf_marginals(emissions, transitions):
    forward = [emissions[0]]
    backward = [torch.zeros_like(emissions[0])]
    for vector in emissions[1:]:
        forward.append(torch.logsumexp(forward[-1][:,None]+transitions,dim=0)+vector)
    for vector in reversed(emissions[1:]):
        backward.append(torch.logsumexp(transitions+(backward[-1]+vector)[None,:],dim=1))
    return (torch.stack(forward)+torch.stack(list(reversed(backward)))).softmax(dim=-1)


def train_epoch(model, inputs, relation_gold, *, contrastive):
    logits, embedding, cosines = model(inputs)
    labels, mask = inputs[4],inputs[6]
    valid = mask & (labels<FIELD_INDEX[NON])
    objective = F.cross_entropy(logits.flatten(0,1),labels.flatten())
    if contrastive:
        objective = objective+.20*hard_triplet(embedding,cosines,labels,valid)
    if model.mode=='joint':
        pair_mask = mask[:,:,None] & mask[:,None,:] & ~torch.eye(labels.shape[1],dtype=torch.bool)
        expected = relation_gold[labels.clamp(min=0)[:,:,None],labels.clamp(min=0)[:,None,:]]
        if pair_mask.any():
            objective = objective+.28*F.binary_cross_entropy_with_logits(
                model.relation_scores(embedding)[pair_mask],expected[pair_mask],pos_weight=torch.tensor(3.))
    if model.mode=='crf':
        objective = .55*objective+.45*crf_loglik(logits,model.transition,labels,mask)
    return objective


def fit(data, mode, *, epochs=22, seed=GRAD_SEED, contrastive=True):
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    model = TableMatcher(mode)
    optimizer = torch.optim.AdamW(model.parameters(),lr=.0025,weight_decay=.003)
    relation_gold = torch.tensor([[float(frozenset((a,b)) in RELATED_SET) for b in FIELDS] for a in FIELDS])
    losses = []
    model.train()
    for _ in range(epochs):
        seen = []
        order = rng.permutation(len(data.groups))
        for start in range(0,len(order),24):
            chosen = order[start:start+24]
            objective = train_epoch(model,batch(data,chosen),relation_gold,contrastive=contrastive)
            optimizer.zero_grad(set_to_none=True)
            objective.backward()
            nn.utils.clip_grad_norm_(model.parameters(),2.)
            optimizer.step()
            seen.append(float(objective.detach()))
        losses.append(float(np.mean(seen)))
    return model.eval(),losses


@torch.inference_mode()
def infer(model, data):
    probabilities = np.empty((len(data.truth),len(FIELDS)),dtype=np.float32)
    relations = {}
    for start in range(0,len(data.groups),24):
        ids = list(range(start,min(start+24,len(data.groups))))
        inputs = batch(data,ids)
        outputs, embeddings, _ = model(inputs)
        rel = model.relation_scores(embeddings).sigmoid() if hasattr(model,'relation') else None
        for k,idx in enumerate(ids):
            group = data.groups[idx]
            logits = outputs[k,:len(group)]
            scores = crf_marginals(logits,model.transition) if model.mode=='crf' else logits.softmax(dim=-1)
            probabilities[group] = scores.numpy()
            if rel is not None:
                relations[group[0]] = rel[k,:len(group),:len(group)].numpy()
    return probabilities,relations
