"""洗护交班单 · 场区当日查票与当班分工。

The handover is composed from the published wardrobe index.  The cabinet comes
from the storage condition on the published inspection ticket, the wash method
from the physical garment label, and the crew from the two-crew shift roster.
Every costume whose ticket is valid on the service day belongs to one crew.

A shift is signed once.  A withdrawal that arrives after signing leaves the
original crew and cabinet on record, marks that garment stopped, and reports the
remaining isolate bags from the still-washable count.  The whole roster is read
in one joined query so a repeated shift lookup stays inside the latency budget.
"""
from datetime import date
from hashlib import sha256

from domain.contract import require_int, require_text
from domain import stages
from runtime.errors import BusinessError

METHODS = ('standard', 'isolate-solvent')
METHOD_RANK = {'standard': 0, 'isolate-solvent': 1}
DEFAULT_CREWS = ('甲班', '乙班')
DEFAULT_SHIFT = '当班'


def _day(body, name='on'):
    value = require_text(body, name, limit=10)
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise BusinessError('Expected a real service day', 400, code='invalid_field') from None


def _crews(body):
    supplied = body.get('crews', DEFAULT_CREWS)
    if not isinstance(supplied, (list, tuple)) or len(supplied) != 2:
        raise BusinessError('A shift has exactly two crews', 400, code='invalid_field')
    names = []
    for crew in supplied:
        names.append(require_text({'crew': crew} if isinstance(crew, str) else {'crew': None}, 'crew'))
    if names[0] == names[1]:
        raise BusinessError('The two crews must differ', 400, code='invalid_field')
    return names


def _published(conn, stage, day):
    """Read every published costume for one stage in a single query."""
    rows = conn.execute(
        '''SELECT e.garment, e.proof, e.proof_revision, e.policy, e.mark,
                  c.revision AS c_rev, c.withdrawn AS c_withdrawn, c.pass_mark,
                  c.issued_on, c.valid_until, c.inspection,
                  c.garments_revision AS c_garments_revision,
                  g.revision AS g_rev, g.withdrawn AS g_withdrawn, g.handling,
                  g.stages_ref AS g_stages_ref, g.stages_revision AS g_stages_revision,
                  p.revision AS p_rev, p.withdrawn AS p_withdrawn, p.subject,
                  p.checks_ref AS p_checks_ref, p.checks_revision AS p_checks_revision,
                  p.stages_ref AS p_stages_ref, p.stages_revision AS p_stages_revision,
                  k.revision AS k_rev, k.withdrawn AS k_withdrawn, k.proof_state,
                  k.shelf_rules_ref AS k_shelf_rules_ref,
                  k.shelf_rules_revision AS k_shelf_rules_revision,
                  s.revision AS s_rev, s.withdrawn AS s_withdrawn
           FROM wardrobe_changes e
           JOIN checks_current c ON c.ref=e.proof
           JOIN garments_current g ON g.ref=c.garments_ref
           JOIN shelf_rules_current p ON p.ref=e.policy
           JOIN index_marks_current k ON k.ref=e.mark
           JOIN stages_current s ON s.ref=e.stage
           WHERE e.stage=?
             AND e.generation <= COALESCE((SELECT generation FROM wardrobe_head WHERE slot=1), 0)
             AND NOT EXISTS(
               SELECT 1 FROM wardrobe_changes newer
               WHERE newer.garment=e.garment AND newer.generation>e.generation)
           ORDER BY e.garment''',
        (stage,),
    ).fetchall()
    entries = []
    for row in rows:
        if _live(row, stage, day):
            entries.append({
                'garment': row['garment'],
                'check': row['proof'],
                'inspection': row['inspection'],
                'check_revision': row['proof_revision'],
                'garment_revision': row['g_rev'],
                'cabinet': row['subject'],
                'method': row['handling'],
                'isolate': 1 if row['handling'] == 'isolate-solvent' else 0,
            })
    return entries


def _live(row, stage, day):
    if row['c_withdrawn'] or row['g_withdrawn'] or row['p_withdrawn'] or row['k_withdrawn'] or row['s_withdrawn']:
        return False
    if row['c_rev'] != row['proof_revision'] or not row['pass_mark']:
        return False
    try:
        if not date.fromisoformat(row['issued_on']) <= date.fromisoformat(day) <= date.fromisoformat(row['valid_until']):
            return False
    except ValueError:
        return False
    if row['g_rev'] != row['c_garments_revision'] or row['handling'] not in METHODS:
        return False
    if row['g_stages_ref'] != stage or row['g_stages_revision'] != row['s_rev']:
        return False
    if row['p_checks_ref'] != row['proof'] or row['p_checks_revision'] != row['c_rev']:
        return False
    if row['p_stages_ref'] != stage or row['p_stages_revision'] != row['s_rev']:
        return False
    if row['k_shelf_rules_ref'] != row['policy'] or row['k_shelf_rules_revision'] != row['p_rev']:
        return False
    return row['proof_state'] == 'ready'


def _assign(entries, crews):
    """Give each cabinet wholly to one crew, balancing the total across the roster.

    A cabinet stays with one crew so neither has to wait for the other's key; the
    larger cabinet goes first and lands on the least-loaded crew.
    """
    grouped = {}
    for entry in entries:
        grouped.setdefault(entry['cabinet'], []).append(entry)
    loads = {crew: 0 for crew in crews}
    mapping = {}
    for cabinet in sorted(grouped, key=lambda name: (-len(grouped[name]), name)):
        target = min(crews, key=lambda crew: (loads[crew], crew))
        for entry in grouped[cabinet]:
            mapping[entry['garment']] = target
        loads[target] += len(grouped[cabinet])
    return mapping


def _arrange(entries, mapping):
    cabinet_order = {name: position for position, name in enumerate(sorted({e['cabinet'] for e in entries}))}
    ordered = sorted(entries, key=lambda e: (cabinet_order[e['cabinet']], METHOD_RANK[e['method']], e['garment']))
    items = []
    for position, entry in enumerate(ordered, start=1):
        items.append({
            'position': position,
            'garment': entry['garment'],
            'check': entry['check'],
            'inspection': entry['inspection'],
            'check_revision': entry['check_revision'],
            'garment_revision': entry['garment_revision'],
            'cabinet': entry['cabinet'],
            'method': entry['method'],
            'isolate': entry['isolate'],
            'crew': mapping[entry['garment']],
            'status': 'washable',
        })
    return items


def _costs(items):
    """Count shared-cabinet key waits and within-crew wash-method changeovers."""
    key_waits = 0
    by_cabinet = {}
    for item in items:
        by_cabinet.setdefault(item['cabinet'], []).append(item)
    for cabinet in by_cabinet:
        crew = None
        for item in by_cabinet[cabinet]:
            if crew is not None and item['crew'] != crew:
                key_waits += 1
            crew = item['crew']
    commits = 0
    by_crew = {}
    for item in items:
        by_crew.setdefault(item['crew'], []).append(item)
    for crew in by_crew:
        method = None
        for item in by_crew[crew]:
            if method is not None and item['method'] != method:
                # A within-crew method switch clears the station and starts again.
                commits += 1
            method = item['method']
    return key_waits, commits


def _digest(stage, day, shift, crews, items):
    from runtime import dispatch
    body = {'stage': stage, 'on': day, 'shift': shift, 'crews': list(crews),
            'items': sorted([item['garment'], item['crew'], item['cabinet'], item['method'], item['check']]
                            for item in items)}
    return sha256(dispatch.canonical(body).encode()).hexdigest()


def _reference(stage, day, shift):
    return f'{stage}/{day}/{shift}'


def _group(items, crews):
    groups = {crew: {'crew': crew, 'items': 0, 'isolate_bags': 0, 'cabinets': [], 'stopped_items': 0}
              for crew in crews}
    for item in items:
        group = groups.setdefault(item['crew'], {'crew': item['crew'], 'items': 0, 'isolate_bags': 0,
                                                 'cabinets': [], 'stopped_items': 0})
        group['items'] += 1
        if item['cabinet'] not in group['cabinets']:
            group['cabinets'].append(item['cabinet'])
        if item['status'] == 'washable':
            group['isolate_bags'] += item['isolate']
        else:
            group['stopped_items'] += 1
    for group in groups.values():
        group['cabinets'].sort()
    return groups


def _compose(conn, body):
    stage = require_text(body, 'stage', limit=80)
    day = _day(body)
    shift = require_text(body, 'shift', limit=80, default=DEFAULT_SHIFT)
    crews = _crews(body)
    entries = _published(conn, stage, day)
    reference = _reference(stage, day, shift)
    if not entries:
        return {'status': 'no_proof', 'sheet': reference, 'shift': shift, 'stage': stage,
                'on_date': day, 'crews': list(crews), 'items': [], 'assignments': _group([], crews),
                'isolate_bags': 0, 'stopped_items': 0, 'item_count': 0,
                'key_waits': 0, 'changeovers': 0, 'signed': False, 'digest': None}
    mapping = _assign(entries, crews)
    items = _arrange(entries, mapping)
    key_waits, changeovers = _costs(items)
    return {'status': 'planned', 'sheet': reference, 'shift': shift, 'stage': stage,
            'on_date': day, 'crews': list(crews), 'items': items,
            'assignments': _group(items, crews),
            'isolate_bags': sum(item['isolate'] for item in items),
            'stopped_items': 0, 'item_count': len(items),
            'key_waits': key_waits, 'changeovers': changeovers,
            'signed': False, 'digest': _digest(stage, day, shift, crews, items)}


def roster(conn, body, role):
    """查票接口: the day's washable costumes for a stage area, all of them."""
    stage = require_text(body, 'stage', limit=80)
    day = _day(body)
    if stages.read_live(conn, stage) is None:
        return {'status': 'unavailable', 'reason': 'no_stage_or_terms', 'stage': stage,
                'on_date': day, 'entries': [], 'item_count': 0, 'isolate_count': 0,
                'cabinet_count': 0}
    entries = _published(conn, stage, day)
    return {'status': 'matched' if entries else 'no_proof', 'stage': stage, 'on_date': day,
            'entries': entries, 'item_count': len(entries),
            'isolate_count': sum(entry['isolate'] for entry in entries),
            'cabinet_count': len({entry['cabinet'] for entry in entries})}


def handover(conn, body, role):
    """当班分工: the shift's handover sheet, signed if it has been signed.

    Reopening the signed sheet is what a repeated lookup does, so it reads the
    stored rows and live statuses directly instead of recomposing the roster.
    """
    stage = require_text(body, 'stage', limit=80)
    day = _day(body)
    shift = require_text(body, 'shift', limit=80, default=DEFAULT_SHIFT)
    reference = _reference(stage, day, shift)
    row = _sheet_row(conn, reference)
    if row is not None:
        return _view(conn, row)
    return _compose(conn, body)


def sign(conn, body, role):
    """Sign the shift's handover once. A repeated identical submission returns that sheet."""
    draft = _compose(conn, body)
    if draft['status'] != 'planned':
        raise BusinessError('No washable costumes for this day', code='no_proof')
    reference = draft['sheet']
    existing = _sheet_row(conn, reference)
    if existing is not None:
        if existing['digest'] != draft['digest']:
            raise BusinessError('A handover is already signed for this shift', code='already_signed')
        return _view(conn, existing)
    cursor = conn.execute(
        'INSERT OR IGNORE INTO wash_handover_sheets(sheet,shift,stage,on_date,crews,source,digest,'
        'key_waits,changeovers,item_count,cabinet_list) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        (reference, draft['shift'], draft['stage'], draft['on_date'], ','.join(draft['crews']), role,
         draft['digest'], draft['key_waits'], draft['changeovers'], draft['item_count'],
         ','.join(sorted({item['cabinet'] for item in draft['items']}))),
    )
    if cursor.rowcount == 0:
        current = _sheet_row(conn, reference)
        if current is None or current['digest'] != draft['digest']:
            raise BusinessError('A handover is already signed for this shift', code='already_signed')
        return _view(conn, current)
    conn.executemany(
        'INSERT INTO wash_handover_items(sheet,position,garment,garment_revision,check_ref,check_revision,'
        'inspection,cabinet,method,isolate,crew) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
        [(reference, item['position'], item['garment'], item['garment_revision'], item['check'],
          item['check_revision'], item['inspection'], item['cabinet'], item['method'], item['isolate'],
          item['crew']) for item in draft['items']],
    )
    return _view(conn, _sheet_row(conn, reference))


def _sheet_row(conn, reference):
    return conn.execute('SELECT * FROM wash_handover_sheets WHERE sheet=?', (reference,)).fetchone()


def _view(conn, row):
    items = conn.execute('SELECT * FROM wash_handover_items WHERE sheet=? ORDER BY position',
                         (row['sheet'],)).fetchall()
    stopped = _stopped(conn, row['sheet'], row['on_date'])
    view_items = []
    for item in items:
        view_items.append({
            'position': item['position'],
            'garment': item['garment'],
            'check': item['check_ref'],
            'inspection': item['inspection'],
            'cabinet': item['cabinet'],
            'method': item['method'],
            'isolate': item['isolate'],
            'crew': item['crew'],
            'status': 'stopped' if item['position'] in stopped else 'washable',
        })
    groups = _group(view_items, row['crews'].split(','))
    return {'status': 'signed', 'sheet': row['sheet'], 'shift': row['shift'], 'stage': row['stage'],
            'on_date': row['on_date'], 'crews': row['crews'].split(','), 'signed_at': row['signed_at'],
            'signed_by': row['source'], 'digest': row['digest'], 'item_count': row['item_count'],
            'items': view_items, 'assignments': groups,
            'isolate_bags': sum(group['isolate_bags'] for group in groups.values()),
            'stopped_items': len(stopped), 'key_waits': row['key_waits'],
            'changeovers': row['changeovers'], 'signed': True}


def _stopped(conn, sheet, day):
    rows = conn.execute(
        '''SELECT i.position, c.revision AS c_rev, c.withdrawn AS c_withdrawn, c.pass_mark,
                  c.issued_on, c.valid_until, g.revision AS g_rev, g.withdrawn AS g_withdrawn,
                  g.handling
           FROM wash_handover_items i
           LEFT JOIN checks_current c ON c.ref=i.check_ref
           LEFT JOIN garments_current g ON g.ref=i.garment
           WHERE i.sheet=?''',
        (sheet,),
    ).fetchall()
    stopped = set()
    for row in rows:
        if row['c_rev'] is None or row['g_rev'] is None:
            stopped.add(row['position'])
            continue
        if row['c_withdrawn'] or row['g_withdrawn'] or not row['pass_mark']:
            stopped.add(row['position'])
            continue
        if row['handling'] not in METHODS:
            stopped.add(row['position'])
            continue
        try:
            if not date.fromisoformat(row['issued_on']) <= date.fromisoformat(day) <= date.fromisoformat(row['valid_until']):
                stopped.add(row['position'])
        except ValueError:
            stopped.add(row['position'])
    return stopped


def inspect(conn, body, role):
    reference = require_text(body, 'sheet', limit=160)
    row = _sheet_row(conn, reference)
    if row is None:
        raise BusinessError('Reference does not exist', 404, code='not_found')
    return _view(conn, row)


def crew(conn, body, role):
    """凭班号查询: each costume this crew holds, its cabinet, and isolate bags."""
    reference = require_text(body, 'sheet', limit=160)
    name = require_text(body, 'crew', limit=80)
    row = _sheet_row(conn, reference)
    if row is None:
        raise BusinessError('Reference does not exist', 404, code='not_found')
    view = _view(conn, row)
    group = view['assignments'].get(name)
    if group is None:
        raise BusinessError('This crew is not on the shift roster', code='crew_not_roster')
    items = [item for item in view['items'] if item['crew'] == name]
    return {'sheet': reference, 'shift': row['shift'], 'crew': name, 'on_date': row['on_date'],
            'cabinets': group['cabinets'], 'items': items, 'items_count': group['items'],
            'isolate_bags': group['isolate_bags'], 'stopped_items': group['stopped_items']}


def history(conn, body, role):
    day = _day(body)
    stage = require_text(body, 'stage', limit=80, default='', allow_empty=True)
    if stage:
        rows = conn.execute('SELECT * FROM wash_handover_sheets WHERE on_date=? AND stage=? '
                            'ORDER BY signed_at,sheet', (day, stage)).fetchall()
    else:
        rows = conn.execute('SELECT * FROM wash_handover_sheets WHERE on_date=? '
                            'ORDER BY signed_at,sheet', (day,)).fetchall()
    return {'on_date': day, 'sheets': [_summary(row) for row in rows]}


def available(conn, body, role):
    cursor = require_text(body, 'after', limit=160, default='', allow_empty=True)
    maximum = require_int(body, 'limit', 1, 100, default=25)
    rows = conn.execute('SELECT * FROM wash_handover_sheets WHERE sheet>? ORDER BY sheet LIMIT ?',
                        (cursor, maximum)).fetchall()
    entries = [_summary(row) for row in rows]
    return {'entries': entries, 'after': entries[-1]['sheet'] if len(entries) == maximum else None}


def withdraw(conn, body, role):
    reference = require_text(body, 'ref', limit=160)
    reason = require_text(body, 'reason', limit=80)
    row = _sheet_row(conn, reference)
    if row is None:
        raise BusinessError('Reference does not exist', 404, code='not_found')
    conn.execute('DELETE FROM wash_handover_items WHERE sheet=?', (reference,))
    conn.execute('DELETE FROM wash_handover_sheets WHERE sheet=?', (reference,))
    return {'ref': reference, 'status': 'withdrawn', 'reason': reason}


def _summary(row):
    return {'sheet': row['sheet'], 'shift': row['shift'], 'stage': row['stage'],
            'on_date': row['on_date'], 'signed_at': row['signed_at'],
            'item_count': row['item_count']}
