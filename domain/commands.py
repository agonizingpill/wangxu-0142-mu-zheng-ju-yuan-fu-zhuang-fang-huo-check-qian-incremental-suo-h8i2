"""CLI and HTTP command table for 幕证 · 剧院服装防火检查签增量索引."""
from domain import stages, garments, checks, shelf_rules, index_marks

ALL = ("viewer", "operator", "admin")
TEAM = ("operator", "admin")
ADMIN = ("admin",)

OPERATIONS = {
    'stage-area': (stages.apply, TEAM),
    'inspect-stage-area': (stages.inspect, ALL),
    'history-stage-area': (stages.history, TEAM),
    'withdraw-stage-area': (stages.withdraw, ADMIN),
    'list-stage-area': (stages.available, ALL),
    'garment-tag': (garments.apply, TEAM),
    'inspect-garment-tag': (garments.inspect, ALL),
    'history-garment-tag': (garments.history, TEAM),
    'withdraw-garment-tag': (garments.withdraw, ADMIN),
    'list-garment-tag': (garments.available, ALL),
    'fire-check': (checks.apply, TEAM),
    'inspect-fire-check': (checks.inspect, ALL),
    'history-fire-check': (checks.history, TEAM),
    'withdraw-fire-check': (checks.withdraw, ADMIN),
    'list-fire-check': (checks.available, ALL),
    'shelf-rule': (shelf_rules.apply, TEAM),
    'inspect-shelf-rule': (shelf_rules.inspect, ALL),
    'history-shelf-rule': (shelf_rules.history, TEAM),
    'withdraw-shelf-rule': (shelf_rules.withdraw, ADMIN),
    'list-shelf-rule': (shelf_rules.available, ALL),
    'wardrobe-index-mark': (index_marks.apply, TEAM),
    'inspect-wardrobe-index-mark': (index_marks.inspect, ALL),
    'history-wardrobe-index-mark': (index_marks.history, TEAM),
    'withdraw-wardrobe-index-mark': (index_marks.withdraw, ADMIN),
    'list-wardrobe-index-mark': (index_marks.available, ALL),
}

# Reads and policy-sensitive outcomes observe the newest upstream versions.
NO_REPLAY = frozenset({
    'inspect-stage-area',
    'history-stage-area',
    'withdraw-stage-area',
    'list-stage-area',
    'garment-tag',
    'inspect-garment-tag',
    'history-garment-tag',
    'withdraw-garment-tag',
    'list-garment-tag',
    'fire-check',
    'inspect-fire-check',
    'history-fire-check',
    'withdraw-fire-check',
    'list-fire-check',
    'shelf-rule',
    'inspect-shelf-rule',
    'history-shelf-rule',
    'withdraw-shelf-rule',
    'list-shelf-rule',
    'wardrobe-index-mark',
    'inspect-wardrobe-index-mark',
    'history-wardrobe-index-mark',
    'withdraw-wardrobe-index-mark',
    'list-wardrobe-index-mark',
})


from domain import wardrobe_search
OPERATIONS['search-installation-proofs'] = (wardrobe_search.search, ('viewer', 'operator', 'admin'))
NO_REPLAY = NO_REPLAY | {'search-installation-proofs'}


OPERATIONS['publish-wardrobe-index'] = (wardrobe_search.publish, ADMIN)
OPERATIONS['rollback-wardrobe-index'] = (wardrobe_search.rollback, ADMIN)
NO_REPLAY = NO_REPLAY | {'publish-wardrobe-index','rollback-wardrobe-index'}


from domain import wash_handover
OPERATIONS['wash-roster'] = (wash_handover.roster, ALL)
OPERATIONS['wash-handover'] = (wash_handover.handover, ALL)
OPERATIONS['sign-wash-handover'] = (wash_handover.sign, TEAM)
OPERATIONS['inspect-wash-handover'] = (wash_handover.inspect, ALL)
OPERATIONS['crew-wash-handover'] = (wash_handover.crew, ALL)
OPERATIONS['history-wash-handover'] = (wash_handover.history, TEAM)
OPERATIONS['list-wash-handover'] = (wash_handover.available, ALL)
OPERATIONS['withdraw-wash-handover'] = (wash_handover.withdraw, ADMIN)
NO_REPLAY = NO_REPLAY | {'wash-roster','wash-handover','inspect-wash-handover',
                         'crew-wash-handover','sign-wash-handover','withdraw-wash-handover',
                         'history-wash-handover','list-wash-handover'}

# Pure reads never acquire a write transaction.  They still observe committed
# state, but they do not append to the audit chain, so a repeated shift lookup
# avoids the per-command write and WAL checkpoint.
READ_OPERATIONS = frozenset({
    'inspect-stage-area', 'list-stage-area',
    'inspect-garment-tag', 'list-garment-tag',
    'inspect-fire-check', 'list-fire-check',
    'inspect-shelf-rule', 'list-shelf-rule',
    'inspect-wardrobe-index-mark', 'list-wardrobe-index-mark',
    'search-installation-proofs',
    'wash-roster', 'wash-handover', 'inspect-wash-handover', 'crew-wash-handover',
    'history-wash-handover', 'list-wash-handover',
})
