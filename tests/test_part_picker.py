# -*- coding: utf-8 -*-
"""
Part Name / Machine Name on the kaizen form (2026-12-25): ONE search box (same size as the Department box) with the
list under it - click shows the names of the department, typing narrows the list, only a name from the list can be
chosen. The hidden <select> carries the value, so the server and the form checks work as before.
Same day: the same search box on every Department list (kaizen form, filters, dashboard, settings) and on Pillar,
Theme and Supervisor.
"""
import unittest

import test_smoke
import test_ui
import test_voice


@unittest.skipUnless(test_voice.browser(), "No Chrome / Edge that can run headless here – browser test skipped")
class PartPickerTest(test_smoke.PortalTest):
    run_page = test_ui.UiBrowserTest.run_page

    def setUp(self):
        super().setUp()
        self.alpha = self.machine("Zz Pump Alpha", self.e1_cell)
        self.beta = self.machine("Zz Pump Beta", self.other_cell)
        self.gear = self.machine("Zz Gearbox", self.e1_cell)

    def test_one_search_box_with_the_list_under_it(self):
        html = self.client_for("E1").get("/kaizen/new").get_data(as_text=True)
        R = self.run_page(html, r"""
          var inp = document.getElementById('machine_id_search'), sel = document.getElementById('machine_id');
          var cell = document.getElementById('cell_id'), list = document.getElementById('machine_id_search_list');
          var texts = function () { return [].map.call(list.querySelectorAll('.picker-opt'), function (li) { return li.textContent; }); };
          var key = function (k) { inp.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true })); };
          var type = function (t) { inp.value = t; inp.dispatchEvent(new Event('input', { bubbles: true })); };
          R.selectHidden = sel.hidden && sel.offsetHeight === 0;
          R.noOldSearch = !document.querySelector('.picker-search');
          R.heights = [Math.round(inp.getBoundingClientRect().height), Math.round((cell.pickerInput || cell).getBoundingClientRect().height)];
          R.label = !!document.querySelector('label[for="machine_id_search"]');
          cell.value = '%(e1)s'; cell.dispatchEvent(new Event('change', { bubbles: true }));
          inp.focus(); await wait(30);
          R.openOnFocus = !list.hidden;
          R.deptNames = texts();
          R.hint = document.querySelector('.picker-hint').textContent;
          type('pump'); await wait(10);
          R.typed = texts();
          R.marked = list.querySelector('mark') && list.querySelector('mark').textContent;
          key('Enter'); await wait(10);
          R.chosen = sel.value; R.shows = inp.value; R.closed = list.hidden;
          inp.focus(); type('no such part'); await wait(10);
          R.nothing = list.textContent;
          inp.blur(); await wait(30);
          R.backToChoice = [inp.value, sel.value];
          inp.focus(); type('zz gearbox'); inp.blur(); await wait(30);
          R.exactName = sel.value;
          inp.focus(); await wait(10);
          document.querySelector('.picker-hint .js-show-all').click(); await wait(10);
          R.allNames = texts();
          key('Escape'); await wait(10);
          R.escClosed = list.hidden;
          inp.focus(); type(''); inp.blur(); await wait(30);
          R.cleared = sel.value;
          var form = document.getElementById('kaizenForm');
          form.addEventListener('submit', function (e) { R.sent = !e.defaultPrevented; e.preventDefault(); });
          form.requestSubmit(form.querySelector('button[name=action][value=submit]'));
          R.markedInvalid = inp.classList.contains('is-invalid');
        """ % {"e1": self.e1_cell})
        self.assertTrue(R["selectHidden"])
        self.assertTrue(R["noOldSearch"], "no separate drop-down under the search box any more")
        self.assertLessEqual(abs(R["heights"][0] - R["heights"][1]), 1, R["heights"])   # same size as Department
        self.assertTrue(R["label"])
        self.assertTrue(R["openOnFocus"])
        self.assertIn("Zz Pump Alpha", R["deptNames"])
        self.assertIn("Zz Gearbox", R["deptNames"])
        self.assertNotIn("Zz Pump Beta", R["deptNames"])                      # other department hidden ...
        self.assertIn("Show all departments", R["hint"])
        self.assertEqual(R["typed"], ["Zz Pump Alpha"])
        self.assertEqual(R["marked"].lower(), "pump")
        self.assertEqual(R["chosen"], str(self.alpha))
        self.assertEqual(R["shows"], "Zz Pump Alpha")
        self.assertTrue(R["closed"])
        self.assertIn("Nothing matches", R["nothing"])
        self.assertEqual(R["backToChoice"], ["Zz Pump Alpha", str(self.alpha)])  # free text is never taken
        self.assertEqual(R["exactName"], str(self.gear))
        self.assertIn("Zz Pump Beta", R["allNames"])                          # ... until "Show all departments"
        self.assertTrue(R["escClosed"])
        self.assertEqual(R["cleared"], "")
        self.assertFalse(R["sent"])
        self.assertTrue(R["markedInvalid"], "the empty required box is marked red")

    def test_saved_choice_shows_and_fits_a_phone(self):
        html = self.client_for("E1").get("/kaizen/new").get_data(as_text=True)
        html = html.replace(f'value="{self.gear}" ', f'value="{self.gear}" selected ', 1)
        R = self.run_page(html, test_ui.OVERFLOW + r"""
          var inp = document.getElementById('machine_id_search');
          R.shows = inp.value;
          inp.focus(); await wait(30);
          var list = document.getElementById('machine_id_search_list').getBoundingClientRect();
          R.listInside = list.right <= document.documentElement.clientWidth + 1 && list.width > 200;
          R.overflow2 = document.documentElement.scrollWidth - document.documentElement.clientWidth;
        """, phone=True)
        self.assertEqual(R["shows"], "Zz Gearbox")
        self.assertLessEqual(R["overflow"], 0, R["wide"])
        self.assertTrue(R["listInside"])
        self.assertLessEqual(R["overflow2"], 0)

    def test_department_box_is_the_same_search_box(self):
        html = self.client_for("admin").get("/kaizen/new").get_data(as_text=True)
        R = self.run_page(html, r"""
          var cell = document.getElementById('cell_id'), dept = cell.pickerInput, part = document.getElementById('machine_id').pickerInput;
          R.boxes = [!!dept, !!part, !!document.getElementById('pillar_id').pickerInput, !!document.getElementById('theme_id').pickerInput];
          R.heights = [Math.round(dept.getBoundingClientRect().height), Math.round(part.getBoundingClientRect().height)];
          R.label = !!document.querySelector('label[for="cell_id_search"]');
          dept.focus(); dept.value = 'test b'; dept.dispatchEvent(new Event('input', { bubbles: true })); await wait(10);
          R.deptList = [].map.call(document.querySelectorAll('#cell_id_search_list .picker-opt'), function (li) { return li.textContent; });
          dept.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); await wait(10);
          R.deptValue = cell.value; R.deptText = dept.value;
          part.focus(); await wait(10);
          R.parts = [].map.call(document.querySelectorAll('#machine_id_search_list .picker-opt'), function (li) { return li.textContent; });
          part.blur();
          cell.value = '%(other)s'; await wait(10);                     // value set from code shows at once
          R.fromCode = dept.value;
        """ % {"other": self.other_cell})
        self.assertEqual(R["boxes"], [True, True, True, True])
        self.assertLessEqual(abs(R["heights"][0] - R["heights"][1]), 1, R["heights"])
        self.assertTrue(R["label"])
        self.assertEqual(R["deptList"], ["Test Bay"])
        self.assertEqual(R["deptValue"], str(self.e1_cell))
        self.assertEqual(R["deptText"], "Test Bay")
        self.assertIn("Zz Pump Alpha", R["parts"])                 # the part list follows the chosen department
        self.assertNotIn("Zz Pump Beta", R["parts"])
        self.assertEqual(R["fromCode"], "Fettling")

    def test_register_filter_search_box(self):
        html = self.client_for("admin").get("/register").get_data(as_text=True)
        R = self.run_page(html, r"""
          var sel = document.querySelector('select[name=cell]'), inp = sel.pickerInput, form = sel.form, sent = 0;
          form.requestSubmit = function () { sent++; };
          R.box = !!inp; R.start = inp.value;
          R.small = !document.querySelector('select[name=status]').pickerInput;     // short fixed lists stay as they are
          inp.focus(); await wait(10);
          R.first = document.querySelector('#' + inp.id + '_list .picker-opt').textContent;
          inp.value = 'fett'; inp.dispatchEvent(new Event('input', { bubbles: true })); await wait(10);
          R.sentWhileTyping = sent;
          inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); await wait(10);
          R.sentAfterChoice = sent; R.value = sel.value;
          inp.focus(); inp.value = ''; inp.dispatchEvent(new Event('input', { bubbles: true })); inp.blur(); await wait(30);
          R.backToAll = [sel.value, inp.value, sent];
        """)
        self.assertTrue(R["box"])
        self.assertEqual(R["start"], "All cells")
        self.assertTrue(R["small"])
        self.assertEqual(R["first"], "All cells")                  # "All ..." can be chosen again
        self.assertEqual(R["sentWhileTyping"], 0)
        self.assertEqual(R["sentAfterChoice"], 1)
        self.assertEqual(R["value"], str(self.other_cell))
        self.assertEqual(R["backToAll"], ["", "All cells", 2])


if __name__ == "__main__":
    unittest.main()
