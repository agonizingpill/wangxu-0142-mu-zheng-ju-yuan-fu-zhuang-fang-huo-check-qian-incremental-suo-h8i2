"""洗护交班单: 查票、当班分工、并发签字与签后撤票."""
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from domain import wash_handover, wash_seed, wardrobe_search, checks
from runtime import dispatch, storage
from runtime.errors import BusinessError

DAY = '2026-12-11'
STAGE = 'wash-call'
SHIFT = {'stage': STAGE, 'on': DAY}


class WashCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory) / 'wash.sqlite3'
        with storage.transaction(self.path) as conn:
            wash_seed.install(conn)
        self.conn = self.enterContext(storage.transaction(self.path))

    def plan(self, **extra):
        return wash_handover.handover(self.conn, {**SHIFT, **extra}, 'operator')


class RosterTests(WashCase):
    def test_search_reports_all_forty_costumes(self):
        result = wardrobe_search.search(self.conn, {'terms': '棉麻 丝绒 戏服', 'stage': STAGE, 'on': DAY}, 'viewer')
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(result['count'], 40)
        self.assertEqual(len(result['proofs']), 40)
        isolated = 0
        for proof in result['proofs']:
            handling = self.conn.execute(
                'SELECT handling FROM garments_current WHERE ref=(SELECT garments_ref FROM checks_current WHERE ref=?)',
                (proof['check'],)).fetchone()['handling']
            isolated += handling == 'isolate-solvent'
        self.assertEqual(isolated, 20)

    def test_search_reports_the_isolated_share_over_the_whole_day(self):
        result = wardrobe_search.search(self.conn, {'terms': '丝绒', 'stage': STAGE, 'on': DAY}, 'viewer')
        self.assertEqual(result['count'], 20)
        self.assertEqual(len(result['proofs']), 20)
        # Ordinary tickets were numbered first; without the whole-day report the
        # generic term would stop at 25 costumes and show only 5 isolated ones.
        generic = wardrobe_search.search(self.conn, {'terms': '戏服', 'stage': STAGE, 'on': DAY}, 'viewer')
        self.assertEqual(generic['count'], 40)
        self.assertEqual(len(generic['proofs']), 40)

    def test_roster_returns_twenty_isolated_of_forty(self):
        roster = wash_handover.roster(self.conn, SHIFT, 'viewer')
        self.assertEqual(roster['item_count'], 40)
        self.assertEqual(roster['isolate_count'], 20)
        self.assertEqual(roster['cabinet_count'], 2)
        self.assertEqual({entry['cabinet'] for entry in roster['entries']}, {'东柜', '西柜'})
        self.assertEqual({entry['method'] for entry in roster['entries']}, {'standard', 'isolate-solvent'})


class HandoverTests(WashCase):
    def test_two_crews_take_twenty_each(self):
        plan = self.plan()
        self.assertEqual(plan['status'], 'planned')
        self.assertEqual(plan['item_count'], 40)
        self.assertEqual(plan['assignments']['甲班']['items'], 20)
        self.assertEqual(plan['assignments']['乙班']['items'], 20)
        covered = {item['garment'] for item in plan['items']}
        self.assertEqual(len(covered), 40)
        # A whole cabinet stays with one crew, so neither waits for the key.
        self.assertEqual(plan['key_waits'], 0)
        for crew in ('甲班', '乙班'):
            self.assertEqual(len(plan['assignments'][crew]['cabinets']), 1)

    def test_isolate_bags_are_one_per_isolated_costume(self):
        plan = self.plan()
        self.assertEqual(plan['isolate_bags'], 20)
        self.assertEqual(sum(group['isolate_bags'] for group in plan['assignments'].values()), 20)

    def test_method_changeover_is_staged_within_a_crew(self):
        plan = self.plan()
        for crew in ('甲班', '乙班'):
            methods = [item['method'] for item in plan['items'] if item['crew'] == crew]
            clean = [method for i, method in enumerate(methods) if i == 0 or method != methods[i - 1]]
            self.assertEqual(len(clean), 2, methods)

    def test_signed_sheet_is_readable_by_crew_number(self):
        sheet = wash_handover.sign(self.conn, {**SHIFT, 'crews': ['甲班', '乙班']}, 'operator')
        self.assertEqual(sheet['status'], 'signed')
        self.assertEqual(sheet['isolate_bags'], 20)
        first = wash_handover.crew(self.conn, {'sheet': sheet['sheet'], 'crew': '甲班'}, 'viewer')
        second = wash_handover.crew(self.conn, {'sheet': sheet['sheet'], 'crew': '乙班'}, 'viewer')
        self.assertEqual(first['items_count'], 20)
        self.assertEqual(second['items_count'], 20)
        self.assertEqual(first['isolate_bags'] + second['isolate_bags'], 20)
        self.assertEqual({item['garment'] for item in first['items']} & {item['garment'] for item in second['items']}, set())
        for item in first['items']:
            self.assertEqual(item['cabinet'], first['cabinets'][0])

    def test_repeat_signature_is_idempotent(self):
        first = wash_handover.sign(self.conn, SHIFT, 'operator')
        again = wash_handover.sign(self.conn, SHIFT, 'operator')
        self.assertEqual(first['digest'], again['digest'])
        self.assertEqual(self.conn.execute('SELECT count(*) FROM wash_handover_sheets').fetchone()[0], 1)

    def test_signing_the_same_shift_with_a_changed_plan_is_rejected(self):
        wash_handover.sign(self.conn, SHIFT, 'operator')
        with self.assertRaises(BusinessError) as failure:
            wash_handover.sign(self.conn, {**SHIFT, 'crews': ['丙班', '丁班']}, 'operator')
        self.assertEqual(failure.exception.code, 'already_signed')


class WithdrawalTests(WashCase):
    def test_late_withdrawal_keeps_crew_and_stops_the_costume(self):
        sheet = wash_handover.sign(self.conn, SHIFT, 'operator')
        first = wash_handover.crew(self.conn, {'sheet': sheet['sheet'], 'crew': '甲班'}, 'viewer')
        victim = next(item for item in first['items'] if item['isolate'])
        checks.withdraw(self.conn, {'ref': victim['check'], 'expected_revision': 1, 'reason': '晚到撤票'}, 'admin')
        after = wash_handover.crew(self.conn, {'sheet': sheet['sheet'], 'crew': '甲班'}, 'viewer')
        signed = wash_handover.inspect(self.conn, {'sheet': sheet['sheet']}, 'viewer')
        stopped = next(item for item in after['items'] if item['garment'] == victim['garment'])
        self.assertEqual(stopped['status'], 'stopped')
        self.assertEqual(stopped['crew'], '甲班')
        self.assertEqual(stopped['cabinet'], victim['cabinet'])
        self.assertEqual(after['isolate_bags'], first['isolate_bags'] - 1)
        self.assertEqual(signed['isolate_bags'], sheet['isolate_bags'] - 1)
        self.assertEqual(signed['stopped_items'], 1)
        self.assertEqual(after['stopped_items'], 1)

    def test_withdraw_keeps_remaining_count_not_original_count(self):
        sheet = wash_handover.sign(self.conn, SHIFT, 'operator')
        first = wash_handover.crew(self.conn, {'sheet': sheet['sheet'], 'crew': '乙班'}, 'viewer')
        victims = [item for item in first['items'] if item['isolate']][:2]
        for item in victims:
            checks.withdraw(self.conn, {'ref': item['check'], 'expected_revision': 1, 'reason': '晚到撤票'}, 'admin')
        after = wash_handover.crew(self.conn, {'sheet': sheet['sheet'], 'crew': '乙班'}, 'viewer')
        self.assertEqual(after['isolate_bags'], first['isolate_bags'] - 2)
        self.assertEqual(after['stopped_items'], 2)


class ConcurrencyTests(unittest.TestCase):
    def test_two_seats_signing_the_same_shift_produce_one_sheet(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'race.sqlite3'
            with storage.transaction(path) as conn:
                wash_seed.install(conn)
            outcomes = []

            def seat():
                try:
                    outcomes.append(('ok', dispatch.invoke('sign-wash-handover', SHIFT, 'operator', path)))
                except BusinessError as error:
                    outcomes.append(('error', error.code))

            threads = [threading.Thread(target=seat) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            with storage.transaction(path) as conn:
                rows = conn.execute('SELECT count(*) FROM wash_handover_sheets').fetchone()[0]
                items = conn.execute('SELECT count(*) FROM wash_handover_items').fetchone()[0]
            self.assertEqual(rows, 1)
            self.assertEqual(items, 40)
            digests = [payload['digest'] for status, payload in outcomes if status == 'ok']
            self.assertEqual(len(set(digests)), 1)


class LatencyTests(unittest.TestCase):
    def test_fifty_shift_lookups_stay_under_eight_ms(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'fast.sqlite3'
            with storage.transaction(path) as conn:
                wash_seed.install(conn)
            dispatch.invoke('sign-wash-handover', SHIFT, 'operator', path)
            elapsed = []
            for _ in range(50):
                start = time.perf_counter()
                dispatch.invoke('wash-handover', SHIFT, 'viewer', path)
                elapsed.append((time.perf_counter() - start) * 1000)
            within = sum(1 for value in elapsed if value <= 8)
            self.assertGreaterEqual(within, 48, elapsed)
