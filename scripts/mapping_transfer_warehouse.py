"""Supplementary, separately frozen footwear WMS evaluation on the same policy."""
import argparse
import csv
from hashlib import sha256
from itertools import islice
import json

from threadpoolctl import threadpool_limits

from evaluate_mapping_research import write
from evaluate_mapping_transfer import freeze_isolation, read_panel, scored_metrics
from mapping_generalization_data import NON, OUT as PARENT, TRANSFORM, UNKNOWN, freeze
from mapping_research_data import csv_bytes, sha
from mapping_transfer_data import OUT, PUBLIC, spec
from mapping_transfer_rank import SemanticTransfer, training_corpora
from mapping_transfer_templates import RouteModel, case, summarize, template_training
from mapping_generalization_templates import catalog, reference_signatures

ORIGIN='https://data.mendeley.com/datasets/pf2w725pw3/1'


def policies():
    provenance={r['filename']:r['content_details'] for r in json.loads((PUBLIC/'footwear-files.json').read_bytes())}
    specs=[
        ('Product.csv','product','Footwear WMS product descriptions','product',
         [('Reference','product_id'),('ABCCOD',NON),('Sector',UNKNOWN)]),
        ('Customer_Order.csv','monthly_demand','Footwear WMS customer order detail','sales_ledger',
         [('orderNumber',NON),('orderToCollect',NON),('Reference','product_id'),('Size (US)',NON),
          ('quantity (units)',TRANSFORM),('creationDate',TRANSFORM),('waveNumber',NON)]),
        ('Picking_Wave.csv','inventory','Footwear warehouse picking wave',None,
         [('waveNumber',NON),('reference','item_id'),('Size (US)',NON),('quantityToPick (units)',NON),('locations',NON)]),
    ]
    docs=[]
    sources={}
    for name in ['README.txt',*[r[0] for r in specs]]:
        source=PUBLIC/('footwear-'+name)
        record=provenance[name]
        digest=sha256(source.read_bytes()).hexdigest()
        if digest!=record['sha256_hash']:
            raise ValueError(f'Footwear published file checksum differs: {name}')
        sources[name]={'url':record['download_url'],'sha256':digest,'license':'CC BY 4.0','publisher':ORIGIN}
    for name,entity,title,template,fields in specs:
        path=PUBLIC/('footwear-'+name)
        with path.open(encoding='utf-8-sig',newline='') as stream:
            reader=csv.DictReader(stream,delimiter=';')
            values=[[row[h] for h,_ in fields] for row in islice(reader,64)]
        docs.append(spec('footwear-'+name.removesuffix('.csv'),entity,title,fields,values,
                         family='footwear-wms-v1',source_file=name,source_sha256=sources[name]['sha256'],
                         sheet='CSV',template_expected=template,
                         note='Anonymized/randomized WMS export. Customer and operator columns were excluded. Pick quantities are not stock holdings.'))
    freeze(sources,OUT/'footwear-provenance.json')
    return docs


def main(stage):
    docs=policies()
    digest=freeze(docs,OUT/'public_wms-panel.json')
    if stage=='freeze':
        print(digest)
        return
    policy=json.loads((OUT/'frozen-policy.json').read_bytes())
    assert sha(policy['data'])==policy['sha256']
    engine=SemanticTransfer()
    mem,train=training_corpora(engine,PARENT)
    assert sha(mem)==policy['data']['memory_sha256'] and sha(train)==policy['data']['fit_sha256']
    guard=freeze_isolation({'public_wms':docs},mem,train,read_panel(PARENT,'workbook'))
    engine.fit(mem,train)
    metrics,columns=scored_metrics(engine,docs,engine.score(docs),policy['data']['method'])
    tmpl_training,controls=template_training()
    router=RouteModel(tmpl_training)
    forms,refs=catalog(),reference_signatures()
    templates=[case(d,router,forms,refs,controls) for d in docs]
    result={'policy_sha256':policy['sha256'],'data_sha256':digest,'metrics':metrics,'columns':columns,
            'template_summary':summarize(templates),'templates':templates,'isolation':guard}
    write(OUT/'public-wms-results.json',result)
    print(metrics['baseline'],metrics['selected'],result['template_summary'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('freeze','evaluate'))
    with threadpool_limits(limits=2):
        main(parser.parse_args().stage)
