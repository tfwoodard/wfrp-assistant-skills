"""options.py (what a character can buy, priced) and apply.py (writing a purchase), on the invented
library of test_build_character.

Run: python3 -m unittest discover tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_build_character import SCRIPTS, CreationGrants, library, record  # noqa: E402

sys.path.insert(0, SCRIPTS)
import build_character as bc  # noqa: E402
import options  # noqa: E402
from library import Library  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        library(self.root)
        self.path = os.path.join(self.root, 'mara.json')

    def tearDown(self):
        self.tmp.cleanup()

    def rules(self, *house_rules):
        p = os.path.join(self.root, 'campaigns', 'rock', 'campaign.json')
        with open(p) as f:
            c = json.load(f)
        c['house_rules'] = list(house_rules)
        with open(p, 'w') as f:
            json.dump(c, f)

    def write(self, rec):
        with open(self.path, 'w') as f:
            json.dump(rec, f)

    def apply(self, *args):
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, 'apply.py'), self.path, '--library', self.root,
                               '--campaign', 'rock', *args], capture_output=True, text=True)

    def saved(self):
        with open(self.path) as f:
            return json.load(f)


class Options(Case):
    def report(self, rec):
        return options.report(rec, Library(self.root, 'rock'))

    def test_a_level_one_character_sees_its_careers_wares_priced(self):
        o = self.report(record())
        self.assertEqual(o['xp'], {'total': 100, 'spent': 0, 'current': 100})
        self.assertEqual([(c['code'], c['advances'], c['next']) for c in o['characteristics']], [('I', 0, 20), ('T', 0, 20)])
        self.assertEqual([(s['name'], s['advances'], s['next'], s.get('choose', False)) for s in o['skills']],
                         [('Watch', 5, 12, False), ('Tending (Wicks)', 3, 8, False), ('Tending (Any)', 0, 8, True), ('Rowing', 0, 8, False)])
        self.assertEqual([(t['name'], t['times'], t['max'], t['next']) for t in o['talents']],
                         [('Steady', 1, 4, 200), ('Far Sight', 1, 2, 200)])

    def test_completing_the_level_counts_each_skill_once_and_gives_the_least_xp(self):
        c = self.report(record())['complete_level']
        self.assertEqual((c['level'], c['advances_each'], c['skills_done']), (1, 3, 2))       # Watch 5, Tending (Wicks) 3
        self.assertEqual(c['needs'], [{'what': 'Initiative: 3 more advances', 'xp': 60}, {'what': 'Toughness: 3 more advances', 'xp': 60},
                                      {'what': 'Rowing: 3 more advances', 'xp': 24}, {'what': 'Tending (Any): 3 more advances', 'xp': 24}])
        self.assertEqual(c['least_xp'], 168)

    def test_a_higher_level_sells_its_own_talents_and_counts_the_levels_below(self):
        r = record(careers=[{'ref': 'careers/warden', 'level': 2}])
        o = self.report(r)
        self.assertEqual([t['name'] for t in o['talents']], ['Quick'])
        self.assertEqual([c['code'] for c in o['characteristics']], ['I', 'T', 'WP'])
        self.assertIn('Signals (Flag or Horn)', [s['name'] for s in o['skills']])
        self.assertEqual(o['complete_level']['advances_each'], 6)
        self.assertEqual([n['what'] for n in o['complete_level']['needs']][:3],
                         ['Initiative: 6 more advances', 'Toughness: 6 more advances', 'Willpower: 6 more advances'])
        self.assertEqual(o['unfinished'][0]['level'], 1)

    def test_house_rules_change_what_is_on_sale_and_its_price(self):
        self.rules({'id': 'flat', 'text': 'Flat talents', 'set': {'talent_cost': 'flat'}},
                   {'id': 'open', 'text': 'Earlier levels open', 'set': {'talents_from': 'levels-reached'}})
        r = record(careers=[{'ref': 'careers/warden', 'level': 2}])
        r['advances'] += [{'talent': 'talents/far-sight', 'how': 'free'}]
        o = self.report(r)
        t = {x['name']: x for x in o['talents']}
        self.assertEqual(sorted(t), ['Far Sight', 'Quick', 'Steady'])
        self.assertEqual((t['Steady']['next'], t['Quick']['next']), (100, 100))
        self.assertEqual((t['Far Sight']['at_max'], t['Far Sight']['next']), (True, None))
        self.assertIn('House rule: Flat talents', options.text(o))
        self.assertIn('Far Sight: 2 of 2; at its Max', options.text(o))


class Apply(Case):
    def test_a_purchase_is_priced_written_and_logged(self):
        self.write(record())
        r = self.apply('buy', '--skill', 'watch', '--count', '2', '--session', '4', '--date', '2026-01-02')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('watch x2: 24 XP', r.stdout)
        self.assertIn('XP to spend: 100 -> 76', r.stdout)
        self.assertIn('Watch 40 -> 42', r.stdout)
        rec = self.saved()
        self.assertEqual(rec['advances'][-1], {'skill': 'skills/watch', 'count': 2, 'how': 'xp', 'session': 4})
        self.assertNotIn('spent', rec['xp'])                               # worked out from the purchases
        self.assertEqual(rec['changelog'][-1], {'date': '2026-01-02', 'session': 4, 'text': 'Spent 24 XP on watch x2'})
        self.assertEqual(bc.build(rec, Library(self.root, 'rock'))['xp']['current'], 76)

    def test_a_characteristic_moves_everything_that_hangs_on_it(self):
        self.write(record(xp={'total': 500}))
        r = self.apply('buy', '--characteristic', 'toughness', '--count', '8')
        self.assertIn('Toughness x8: 205 XP', r.stdout)
        self.assertIn('Toughness 42 -> 50 (bonus 4 -> 5)', r.stdout)
        self.assertIn('Wounds 14 -> 16', r.stdout)
        self.assertIn('Corruption threshold 7 -> 8', r.stdout)

    def test_what_a_purchase_brings_with_it_is_said_and_it_is_still_written(self):
        self.write(record(xp={'total': 150}))
        r = self.apply('buy', '--talent', 'Far Sight')                     # the 2nd: 200 XP of 150
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Far Sight: 200 XP', r.stdout)
        self.assertIn('`xp-overspent`', r.stdout)
        self.assertIn('Far Sight carries no formula. Read it (LAMP, ch. 2 › Far Sight, p. 12)', r.stdout)
        self.assertEqual(self.saved()['advances'][-1], {'talent': 'talents/far-sight', 'how': 'xp'})
        r = self.apply('buy', '--talent', 'Far Sight', '--how', 'free', '--notes', 'A gift of the sea')
        self.assertIn('given in play, no XP', r.stdout)
        self.assertIn('`talent-max:far-sight`', r.stdout)
        self.assertEqual(self.saved()['advances'][-1]['notes'], 'A gift of the sea')

    def test_an_imported_record_keeps_its_spent_total_by_hand(self):
        rec = record(xp={'total': 100, 'spent': 40})
        rec['advances'] += [{'skill': 'skills/rowing', 'count': 4, 'how': 'imported'}]
        self.write(rec)
        r = self.apply('buy', '--skill', 'Rowing')
        self.assertIn('Rowing: 8 XP', r.stdout)
        self.assertIn('XP to spend: 60 -> 52', r.stdout)
        self.assertEqual(self.saved()['xp']['spent'], 48)

    def test_a_purchase_can_clear_a_difference_and_a_dry_run_writes_nothing(self):
        rec = record(careers=[{'ref': 'careers/warden', 'level': 2}], xp={'total': 1000})
        rec['advances'] += [{'characteristic': 'I', 'count': 3, 'how': 'xp'}, {'skill': 'skills/rowing', 'count': 3, 'how': 'xp'}]
        self.write(rec)
        r = self.apply('--dry-run', 'buy', '--characteristic', 'T', '--count', '3')
        self.assertIn("No longer differs: Warden level 1 (Lamp Boy) isn't complete", r.stdout)
        self.assertIn('nothing written', r.stdout)
        self.assertEqual(self.saved(), rec)

    def test_a_name_that_is_not_an_entry_is_refused_with_near_ones(self):
        self.write(record())
        r = self.apply('buy', '--talent', 'Stead')
        self.assertEqual(r.returncode, 1)
        self.assertIn("'Stead' isn't one entry among the talents in play: did you mean Steady?", r.stderr)
        self.assertEqual(self.apply('buy', '--characteristic', 'Luck').returncode, 1)
        self.assertEqual(self.saved(), record())

    def test_a_spell_is_priced_by_how_many_are_known_and_written_among_the_spells(self):
        rec = record(xp={'total': 500}, spells=[{'ref': 'spells/glow', 'how': 'talent'}])
        rec['advances'] += [{'talent': 'talents/glow-magic', 'how': 'free'}, {'talent': 'talents/lamp-magic', 'specialisation': 'Lamps', 'how': 'free'}]
        self.write(rec)
        o = options.report(rec, Library(self.root, 'rock'))
        self.assertEqual(o['spells'], [{'what': 'a Petty spell', 'known': 1, 'next': 30}, {'what': 'a spell of Lamps', 'known': 0, 'next': 80}])
        self.assertIn('  a Petty spell: 1; 30 XP', options.text(o))
        r = self.apply('buy', '--spell', 'beam', '--session', '2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('beam: 80 XP', r.stdout)
        self.assertIn('Beam learned (CN 4, Touch, Instant)', r.stdout)
        self.assertEqual(self.saved()['spells'][-1], {'ref': 'spells/beam', 'how': 'xp', 'session': 2})
        r = self.apply('buy', '--spell', 'Glint', '--how', 'talent')
        self.assertIn('comes with the talent, no XP', r.stdout)
        self.assertEqual(self.apply('buy', '--spell', 'Gl').returncode, 1)
        self.assertEqual(self.apply('buy', '--talent', 'Quick', '--how', 'talent').returncode, 1)

    def test_an_advance_bought_after_a_spell_is_priced_as_itself(self):
        rec = record(xp={'total': 500, 'spent': 0})
        rec['advances'] += [{'talent': 'talents/lamp-magic', 'specialisation': 'Lamps', 'how': 'free'}]
        self.write(rec)
        self.assertIn('beam: 80 XP', self.apply('buy', '--spell', 'beam').stdout)
        r = self.apply('buy', '--talent', 'Quick')                           # spells are priced after advances
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Quick: 100 XP', r.stdout)
        self.assertNotIn('xp-spent', r.stdout)
        self.assertEqual(self.saved()['xp']['spent'], 180)

    def test_xp_earned_in_play_adds_to_the_total_and_is_logged(self):
        rec = record(xp={'total': 100, 'spent': 140})                      # owes 40, as an imported record can
        self.write(rec)
        r = self.apply('earn', '75', '--session', '3', '--date', '2026-02-01', '--notes', 'party short-term Ambition')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Earned 75 XP (party short-term Ambition)', r.stdout)
        self.assertIn('XP total: 100 -> 175', r.stdout)
        self.assertIn('XP to spend: -40 -> 35', r.stdout)
        self.assertIn('No longer differs', r.stdout)                       # no longer overspent
        saved = self.saved()
        self.assertEqual(saved['xp'], {'total': 175, 'spent': 140})
        self.assertEqual(saved['changelog'][-1], {'date': '2026-02-01', 'session': 3, 'text': 'Earned 75 XP (party short-term Ambition)'})
        r = self.apply('earn', '-5')
        self.assertIn('Took back 5 XP', r.stdout)
        self.assertEqual(self.saved()['xp']['total'], 170)
        self.assertEqual(self.apply('earn', '0').returncode, 1)
        self.assertEqual(self.saved()['xp']['total'], 170)

    def test_a_record_keeps_its_own_indentation(self):
        with open(self.path, 'w') as f:
            json.dump(dict(record(xp={'total': 100}), changelog=[{'date': '2026-01-01', 'text': 'Made'}]), f, indent=2)
            f.write('\n')
        with open(self.path) as f:
            before = f.read()
        self.assertEqual(self.apply('earn', '10', '--date', '2026-02-01').returncode, 0)
        with open(self.path) as f:
            after = f.read()
        self.assertEqual(after, json.dumps(json.loads(after), indent=2) + '\n')
        self.assertEqual(len(after.split('\n')) - len(before.split('\n')), 4)    # the changelog line, nothing else

    def test_outside_the_career_costs_double_and_log_only_logs(self):
        self.write(record())
        r = self.apply('buy', '--skill', 'Tide Lore')
        self.assertIn('Tide Lore: 16 XP', r.stdout)
        self.assertIn("isn't in the career, so it costs double", r.stdout)
        r = self.apply('log', 'Lost the lamp overboard', '--date', '2026-01-03')
        self.assertEqual(self.saved()['changelog'][-1], {'date': '2026-01-03', 'text': 'Lost the lamp overboard'})


class Creating(Case):
    def setUp(self):
        super().setUp()
        for slug, gs in CreationGrants.GRANTS.items():
            p = os.path.join(self.root, 'library-data', 'rules', slug + '.json')
            with open(p) as f: e = json.load(f)
            e['fields'] = {'grants': gs}
            with open(p, 'w') as f: json.dump(e, f)
        p = os.path.join(self.root, 'library-data', 'rules', 'characteristics.json')
        with open(p) as f: e = json.load(f)
        e['fields'] = {'effects': [{'on': 'xp', 'add': 30, 'at': 0, 'applies': {'how': ['rearranged']}}]}
        with open(p, 'w') as f: json.dump(e, f)

    def test_a_character_is_made_step_by_step_and_options_says_what_is_left(self):
        r = self.apply('start', '--name', 'Ida Ness', '--species', 'Keepers', '--origin', 'North Isle',
                       '--species-how', 'rolled', '--career', 'Warden', '--career-how', 'chosen')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Started Ida Ness: Keepers (North Isle), Warden 1', r.stdout)
        self.assertIn('Next: initial', r.stdout)
        rec = self.saved()
        self.assertEqual((rec['slug'], rec['species'], rec['careers']),
                         ('ida-ness', {'ref': 'species/keepers', 'origin': 'rules/keepers-of-the-isles#North Isle', 'how': 'rolled'},
                          [{'ref': 'careers/warden', 'level': 1, 'how': 'chosen'}]))
        self.assertEqual(self.apply('start', '--name', 'Ida', '--species', 'Keepers', '--species-how', 'rolled',
                                    '--career', 'Warden', '--career-how', 'chosen').returncode, 1)          # the file exists
        r = self.apply('initial', 'WS=30', 'BS=30', 'S=31', 'T=42', 'I=35', 'Ag=30', 'Dex=28', 'Int=33', 'WP=39', 'Fel=25', '--how', 'rearranged')
        self.assertIn('XP from creation: 45', r.stdout)                  # a folk rolled 15, numbers rearranged 30
        self.assertEqual(self.saved()['xp'], {'total': 45})
        self.assertEqual(self.apply('initial', 'WS=30', '--how', 'rolled').returncode, 1)
        self.assertIn('Extra points: Fate 1, Resilience 1', self.apply('points', '--fate', '1', '--resilience', '1').stdout)
        r = self.apply('buy', '--skill', 'Rowing', '--count', '5', '--how', 'species')
        self.assertIn('Rowing x5: from the species at creation', r.stdout)
        self.assertIn('Still to give from species-skills-and-talents (skills): 1 at 3', r.stdout)
        r = self.apply('buy', '--skill', 'Tide Lore', '--count', '3', '--how', 'species')
        self.assertIn('creation:species-skills-and-talents/skills:tide-lore', r.stdout)
        self.assertEqual(self.apply('buy', '--spell', 'Glow', '--how', 'career').returncode, 1)
        self.apply('buy', '--talent', 'Quick', '--how', 'species')
        o = options.report(self.saved(), Library(self.root, 'rock'))
        c = {(g['how'], g['kind']): g for g in o['creation']}
        self.assertEqual(c[('species', 'talent')]['to_take'], ['Far Sight'])
        self.assertEqual((c[('career', 'skill')]['left'], c[('career', 'talent')]['left'], c[('career', 'characteristic')]['left']), (10, 1, 3))
        self.assertEqual(c[('career', 'characteristic')]['from'], ['Initiative', 'Toughness'])
        self.assertEqual(c[('species', 'skill')]['left'], {3: 1})      # Tide Lore is from the wrong list: not counted
        text = options.text(o)
        self.assertIn('Talents from the species', text)
        self.assertIn('to take: Far Sight', text)

    def test_starting_trappings_and_money_are_listed_while_creating_and_finish_says_what_is_left(self):
        self.apply('start', '--name', 'Ida', '--species', 'Keepers', '--species-how', 'rolled', '--career', 'Warden', '--career-how', 'chosen')
        self.assertTrue(self.saved()['creating'])
        self.assertIn('trappings/satchel', self.apply('item', 'Satchel', '--id', 'bag').stdout)
        r = self.apply('item', 'Wicks', '--qty', '7', '--in', 'bag')
        self.assertIn("no one trapping in play is named 'Wicks'", r.stdout)
        self.assertEqual(self.apply('item', 'Flint', '--in', 'nowhere').returncode, 1)
        self.apply('item', 'Lamp')
        self.assertEqual(self.saved()['trappings'], [{'ref': 'trappings/satchel', 'id': 'bag'}, {'name': 'Wicks', 'qty': 7, 'in': 'bag'}, {'ref': 'trappings/lamp'}])
        st = options.report(self.saved(), Library(self.root, 'rock'))['starting']
        bag = st['class']['items'][1]
        self.assertEqual([(i['name'], i['have']) for i in st['class']['items']], [('Coat', False), ('Satchel', True)])
        self.assertEqual([(c['name'], c.get('qty'), c.get('choose_one'), c['have']) for c in bag['contains']],   # to the list's end
                         [('Wicks', '1d10', None, True), ('Flint or Steel', None, ['Flint', 'Steel'], False), ('Oilcan', None, None, False)])
        self.assertEqual([(i['name'], i.get('ref'), i['have']) for i in st['career']['items']], [('Lamp', 'trappings/lamp', True)])
        self.assertEqual({k: st['money'][k] for k in ('status', 'coin', 'roll')}, {'status': 'Brass 2', 'coin': 'd', 'roll': '4d10'})
        text = options.text(options.report(self.saved(), Library(self.root, 'rock')))
        self.assertIn('in it: [to add] a Flint or Steel: choose one: Flint or Steel', text)
        self.assertIn('roll 4d10 (2d10 brass pennies per Status Level) into `money.d`', text)
        self.assertIn('Money: 0 gc, 0 ss, 23 d', self.apply('money', '--d', '23').stdout)
        r = self.apply('finish')
        self.assertIn('Not among the trappings: Coat (class)', r.stdout)
        self.assertIn('Left ungiven (career-skills-and-talents, skills): 10', r.stdout)
        self.assertNotIn('purse is empty', r.stdout)
        self.assertNotIn('creating', self.saved())
        self.assertNotIn('starting', options.report(self.saved(), Library(self.root, 'rock')))

    def test_an_origin_is_found_by_its_heading_or_given_in_full(self):
        r = self.apply('start', '--name', 'Ida', '--species', 'Keepers', '--origin', 'South Isle', '--species-how', 'rolled',
                       '--career', 'Warden', '--career-how', 'chosen')
        self.assertEqual(r.returncode, 1)
        self.assertIn("'South Isle' is the heading of 0 origins", r.stderr)


if __name__ == '__main__':
    unittest.main()
