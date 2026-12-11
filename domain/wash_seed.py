"""Install the forty wash-day costumes used by the handover example.

The default seed stays minimal; this installer adds a second stage area with two
cabinets of twenty costumes each (ten standard, ten solvent-isolated).  Ordinary
costumes are numbered before the isolated ones, so a search that stops at the
twenty-fifth ticket shows only five isolated costumes even though half of the
forty are isolated.  Everything is installed through the ordinary domain
handlers, so the published index, checks and storage rules stay consistent.
"""
from domain import stages, garments, checks, shelf_rules, index_marks
from domain import wardrobe_search

STAGE = {'ref': 'wash-call', 'hall': '河岸黑匣', 'rig_height': 4, 'audience': False}
REVIEW_DAY = '2026-12-11'
ISSUED = '2026-12-11'
VALID_UNTIL = '2027-01-11'
SLOTS = ('左前', '左后', '右前', '右后', '吊杆')
CABINETS = ('东柜', '西柜')
STANDARD_TERMS = '棉麻 外套 戏服 干式'
ISOLATE_TERMS = '丝绒 戏服 隔离 湿式'

# (cabinet, solvent_sensitive, ordinal) -> ticket 001..040, ordinary first.
def _rows():
    layout = []
    number = 1
    for isolated in (False, True):
        for cabinet in CABINETS:
            for ordinal in range(1, 11):
                layout.append((number, cabinet, isolated, ordinal))
                number += 1
    return layout


def install(conn):
    source = 'laundry-seed'
    if stages.current(conn, STAGE['ref']) is None:
        stages.apply(conn, STAGE, source)
    made = 0
    for number, cabinet, isolated, ordinal in _rows():
        proof = f'wash-ticket-{number:03d}'
        if checks.current(conn, proof) is not None:
            continue
        garment_ref = f'g-w{number:03d}'
        garment = {
            'ref': garment_ref,
            'tag': f'W{number:03d}-{cabinet[0]}',
            'weave': '丝绒' if isolated else '棉麻',
            'slot': SLOTS[(number - 1) % len(SLOTS)],
            'solvent_sensitive': isolated,
            'stages': STAGE['ref'],
            'source': source,
        }
        garments.apply(conn, garment, source)
        checks.apply(conn, {
            'ref': proof,
            'inspection': f'2026-W-{number:03d}',
            'terms': ISOLATE_TERMS if isolated else STANDARD_TERMS,
            'issued_on': ISSUED,
            'valid_until': VALID_UNTIL,
            'pass_mark': True,
            'garments': garment_ref,
            'source': source,
        }, source)
        rule_ref = f'wash-rule-{number:03d}'
        shelf_rules.apply(conn, {
            'ref': rule_ref,
            'classification': 'rehearsal',
            'storage_limit': 30,
            'compartment': cabinet,
            'checks': proof,
            'stages': STAGE['ref'],
            'source': source,
        }, source)
        mark_ref = f'wash-ready-{number:03d}'
        index_marks.apply(conn, {
            'ref': mark_ref,
            'review_date': REVIEW_DAY,
            'marker': '洗护席',
            'approved': True,
            'shelf_rules': rule_ref,
            'source': source,
        }, source)
        previous = conn.execute('SELECT max(generation) FROM wardrobe_changes').fetchone()[0] or 0
        wardrobe_search.publish(conn, {'mark': mark_ref, 'previous': previous}, 'admin')
        made += 1
    return {'installed': made, 'stage': STAGE['ref'], 'tickets': 40}


def seed(conn):
    return install(conn)
