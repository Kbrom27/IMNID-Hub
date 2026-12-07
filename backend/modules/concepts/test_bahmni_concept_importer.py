# -*- coding: utf-8 -*-
"""Unit tests for bahmni_concept_importer.py (standard library only).

Run:  python -m unittest -v test_bahmni_concept_importer
"""
import csv
import os
import tempfile
import unittest

try:
    import backend.modules.concepts.bahmni_concept_importer as B
except ImportError:
    import bahmni_concept_importer as B

U = "00000000-0000-4000-8000-%012d"          # helper to build readable UUIDs


def uid(n):
    return U % n


# ---------------------------------------------------------------- fixtures
def export_of(rows):
    """rows: (name, datatype, answers_string, uuid)"""
    return B.ServerExport.from_rows([
        {"EMR Concept Fully Specified Name": n, "EMR concept Data Type": d,
         "EMR Options (Answers)": a, "EMR Concept UUID": u} for (n, d, a, u) in rows])


def write_file(root, rel, kind, rows):
    """rows: dicts with uuid,name,datatype,(answers|children list), class ..."""
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    n = max([len(r.get("refs", [])) for r in rows] + [1])
    if kind == "concept":
        head = ["uuid", "name", "description", "class", "shortname", "datatype", "units",
                "High Normal", "Low Normal", "Allow Decimal", "locale", "synonym.1"]
        head += ["answer.%d" % i for i in range(1, n + 1)]
    else:
        head = ["uuid", "name", "description", "class", "shortname"]
        head += ["child.%d" % i for i in range(1, n + 1)]
    head += ["reference-term-source", "reference-term-code", "reference-term-relationship"]
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        for r in rows:
            line = []
            for h in head:
                if h.startswith(("answer.", "child.")):
                    i = int(h.split(".")[1]) - 1
                    refs = r.get("refs", [])
                    line.append(refs[i] if i < len(refs) else "")
                else:
                    line.append(r.get({"High Normal": "high", "Low Normal": "low",
                                       "Allow Decimal": "allow"}.get(h, h), ""))
            w.writerow(line)
    return path


def C(n, name, dt="Text", refs=(), **kw):
    d = {"uuid": uid(n), "name": name, "datatype": dt, "class": "Misc", "refs": list(refs)}
    d.update(kw)
    return d


def S(n, name, refs=(), **kw):
    d = {"uuid": uid(n), "name": name, "class": "Misc", "refs": list(refs)}
    d.update(kw)
    return d


class Live:
    """Fake live-read backend."""

    def __init__(self, data=None):
        self.data = data or {}
        self.calls = []

    def __call__(self, uuid):
        self.calls.append(uuid)
        return self.data.get(uuid)


def plan_for(tree, export_rows, live=None, cap=200, strict=False):
    with tempfile.TemporaryDirectory() as td:
        for rel, (kind, rows) in tree.items():
            write_file(td, rel, kind, rows)
        rows = B.scan_folder(td)
    lv = B.LiveReads(live, cap)
    return B.Plan(rows, export_of(export_rows), lv, strict), lv


def by_name(plan, name):
    return next(r for r in plan.recs if r.name == name)


# ---------------------------------------------------------------- tests
class NameHelpers(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(B.norm("  Cafe\u0301   Latte "), B.norm("CAFÉ LATTE"))
        self.assertEqual(B.clean("a \t b\u00a0c"), "a b c")


class Scanning(unittest.TestCase):
    def test_walk_order_case_insensitive_and_dynamic_columns(self):
        with tempfile.TemporaryDirectory() as td:
            write_file(td, "b/Concepts.CSV", "concept", [C(1, "B1")])
            write_file(td, "a/concept_sets.csv", "set", [S(2, "A set", ["x"])])
            write_file(td, "a/concepts.csv", "concept", [C(3, "A1", "Coded", ["p", "q", "r"])])
            write_file(td, "a/sub/concepts.csv", "concept", [C(4, "A-sub")])
            write_file(td, "concepts.csv", "concept", [C(5, "Root")])
            write_file(td, "a/other.csv", "concept", [C(6, "Ignored")])
            rows = B.scan_folder(td)
        # root files first, then a (concepts, sets, then sub), then b
        self.assertEqual([r.name for r in rows], ["Root", "A1", "A set", "A-sub", "B1"])
        self.assertEqual(rows[1].refs, ["p", "q", "r"])

    def test_malformed_rows_are_errors_and_blank_rows_skipped(self):
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Ok"), dict(C(2, ""), name=""), dict(C(3, "NoUuid"), uuid=""),
            C(4, "BadType", "Weird"), {"uuid": "", "name": "", "datatype": ""}])}
        plan, _ = plan_for(tree, [])
        self.assertEqual(plan.counts()["ERROR"], 3)
        self.assertEqual(by_name(plan, "Ok").action, "CREATE")


class ConceptRules(unittest.TestCase):
    def test_reuse_same_name_and_datatype_even_if_uuid_differs(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "Pulse", "Numeric")])}
        plan, lv = plan_for(tree, [("pulse", "Numeric", "", uid(900))])
        r = by_name(plan, "Pulse")
        self.assertEqual((r.action, r.final_uuid, r.final_name), ("REUSE", uid(900), "pulse"))
        self.assertEqual(lv.count, 0)

    def test_datatype_differs_gets_question_mark(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "Pulse", "Numeric")])}
        plan, _ = plan_for(tree, [("Pulse", "Text", "", uid(900))])
        r = by_name(plan, "Pulse")
        self.assertEqual((r.action, r.final_name), ("CREATE_RENAMED", "Pulse?"))
        self.assertEqual(r.final_uuid, uid(1))             # keeps its file UUID

    def test_answer_role_na_gets_dot(self):
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Yes", "N/A"), C(2, "Smoker", "Coded", ["Yes"])])}
        plan, _ = plan_for(tree, [("Yes", "Text", "", uid(900))])
        self.assertEqual(by_name(plan, "Yes").final_name, "Yes.")
        smoker = by_name(plan, "Smoker")
        self.assertEqual([f.name for f in smoker.final_refs], ["Yes."])

    def test_repeat_until_free_or_equivalent(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "X", "Numeric")])}
        ex = [("X", "Text", "", uid(900)), ("X?", "Text", "", uid(901)),
              ("X??", "Numeric", "", uid(902))]
        plan, _ = plan_for(tree, ex)
        r = by_name(plan, "X")
        self.assertEqual((r.action, r.final_uuid), ("REUSE", uid(902)))     # X?? is equivalent
        plan, _ = plan_for(tree, ex[:2])
        self.assertEqual(by_name(plan, "X").final_name, "X??")

    def test_uuid_taken_by_other_name_gets_deterministic_new_uuid(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "Fresh", "Text")])}
        plan, _ = plan_for(tree, [("Other", "Text", "", uid(1))])
        r = by_name(plan, "Fresh")
        self.assertEqual(r.action, "CREATE")
        self.assertNotEqual(r.final_uuid, uid(1))
        plan2, _ = plan_for(tree, [("Other", "Text", "", uid(1))])
        self.assertEqual(by_name(plan2, "Fresh").final_uuid, r.final_uuid)
        self.assertTrue(any(l["code"] == "NEW_UUID_ASSIGNED" for l in plan.logs))

    def test_coded_equal_answers_reuse_regardless_of_order(self):
        ex = [("Colour", "Coded", "Red; Blue", uid(900)), ("Red", "N/A", "", uid(901)),
              ("Blue", "N/A", "", uid(902))]
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Blue", "N/A"), C(2, "Red", "N/A"), C(3, "Colour", "Coded", ["Blue", "Red"])])}
        plan, lv = plan_for(tree, ex)
        self.assertEqual(by_name(plan, "Colour").action, "REUSE")
        self.assertEqual(lv.count, 0)

    def test_coded_different_answers_renamed_and_cascade(self):
        ex = [("Colour", "Coded", "Red; Blue", uid(900)), ("Red", "N/A", "", uid(901)),
              ("Blue", "N/A", "", uid(902)), ("Form", "N/A", "", uid(903))]
        tree = {"f/concepts.csv": ("concept", [
            C(2, "Red", "N/A"), C(3, "Colour", "Coded", ["Red"]),
            C(4, "Q", "Coded", ["Colour"])])}
        plan, _ = plan_for(tree, ex)
        self.assertEqual(by_name(plan, "Colour").final_name, "Colour?")
        # Q does not exist on the server, but it now points at the renamed concept
        q = by_name(plan, "Q")
        self.assertEqual(q.action, "CREATE")
        self.assertEqual([f.name for f in q.final_refs], ["Colour?"])

    def test_cascade_makes_existing_parent_differ(self):
        ex = [("Yes", "Text", "", uid(900)), ("Smoker", "Coded", "Yes", uid(901))]
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Yes", "N/A"), C(2, "Smoker", "Coded", ["Yes"])])}
        plan, _ = plan_for(tree, ex)
        self.assertEqual(by_name(plan, "Smoker").final_name, "Smoker?")

    def test_semicolon_names_fall_back_to_live_read(self):
        ex = [("Pace; fast", "N/A", "", uid(901)), ("Pace", "N/A", "", uid(902)),
              ("fast", "N/A", "", uid(903)),
              ("Speech", "Coded", "Pace; fast", uid(900))]
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Pace", "N/A"), C(2, "fast", "N/A"), C(3, "Speech", "Coded", ["Pace", "fast"])])}
        live = Live({uid(900): {"datatype": {"name": "Coded"},
                                "answers": [{"uuid": uid(901)}]}})
        plan, lv = plan_for(tree, ex, live)
        self.assertEqual(lv.count, 1)                         # ambiguity -> one live read
        self.assertEqual(by_name(plan, "Speech").final_name, "Speech?")   # live answers differ
        live = Live({uid(900): {"datatype": {"name": "Coded"},
                                "answers": [{"uuid": uid(902)}, {"uuid": uid(903)}]}})
        plan, lv = plan_for(tree, ex, live)
        self.assertEqual(by_name(plan, "Speech").action, "REUSE")

    def test_live_read_cap_and_offline_are_conservative(self):
        ex = [("S", "N/A", "", uid(900)), ("a", "N/A", "", uid(901))]
        tree = {"f/concepts.csv": ("concept", [C(1, "a", "N/A")]),
                "f/concept_sets.csv": ("set", [S(2, "S", ["a"])])}
        live = Live({uid(900): {"set": True, "setMembers": [{"uuid": uid(901)}]}})
        plan, lv = plan_for(tree, ex, live)
        self.assertEqual(by_name(plan, "S").action, "REUSE")
        self.assertEqual(lv.count, 1)
        plan, lv = plan_for(tree, ex, live, cap=0)
        self.assertEqual(by_name(plan, "S").final_name, "S form")
        self.assertEqual(lv.capped, 1)
        plan, lv = plan_for(tree, ex, None)
        self.assertEqual(by_name(plan, "S").final_name, "S form")
        self.assertEqual(lv.unavailable, 1)

    def test_strict_set_check_reads_plain_na_concepts(self):
        ex = [("a", "N/A", "", uid(900))]
        tree = {"f/concepts.csv": ("concept", [C(1, "a", "N/A")])}
        plan, lv = plan_for(tree, ex, Live({uid(900): {"set": False}}))
        self.assertEqual((by_name(plan, "a").action, lv.count), ("REUSE", 0))
        plan, lv = plan_for(tree, ex, Live({uid(900): {"set": False}}), strict=True)
        self.assertEqual((by_name(plan, "a").action, lv.count), ("REUSE", 1))
        plan, lv = plan_for(tree, ex, Live({uid(900): {"set": True}}), strict=True)
        self.assertEqual(by_name(plan, "a").final_name, "a?")

    def test_non_set_concept_renames_with_question_mark_when_server_same_datatype_is_set(self):
        ex = [
            ("Notes", "Text", "", uid(900)),
            ("PlainText", "Text", "", uid(901)),
            ("Score", "Numeric", "", uid(902)),
            ("Yes", "N/A", "", uid(903)),
            ("Flag", "Coded", "Yes", uid(904)),
        ]
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Notes", "Text"),
            C(2, "PlainText", "Text"),
            C(3, "Score", "Numeric"),
            C(4, "Yes", "N/A"),
            C(5, "Flag", "Coded", ["Yes"]),
        ])}
        live = Live({
            uid(900): {"datatype": {"name": "Text"}, "set": True, "setMembers": []},
            uid(901): {"datatype": {"name": "Text"}, "set": False, "setMembers": []},
            uid(902): {"datatype": {"name": "Numeric"}, "set": True, "setMembers": []},
            uid(904): {"datatype": {"name": "Coded"}, "set": True, "answers": [{"uuid": uid(903)}], "setMembers": []},
        })
        plan, lv = plan_for(tree, ex, live, strict=False)
        self.assertEqual((by_name(plan, "Notes").action, by_name(plan, "Notes").final_name),
                         ("CREATE_RENAMED", "Notes?"))
        self.assertIn("server concept is a set", by_name(plan, "Notes").reason)
        self.assertEqual((by_name(plan, "PlainText").action, by_name(plan, "PlainText").final_name),
                         ("REUSE", "PlainText"))
        self.assertEqual((by_name(plan, "Score").action, by_name(plan, "Score").final_name),
                         ("CREATE_RENAMED", "Score?"))
        self.assertEqual((by_name(plan, "Flag").action, by_name(plan, "Flag").final_name),
                         ("CREATE_RENAMED", "Flag?"))
        # Offline mode without is_set column keeps existing REUSE behavior
        plan_off, lv_off = plan_for(tree, ex, None, strict=False)
        self.assertEqual((by_name(plan_off, "Notes").action, lv_off.count), ("REUSE", 0))
        # Export CSV carrying optional is_set=True works even offline with 0 live reads
        ex_with_flag = B.ServerExport.from_rows([
            {"EMR Concept Fully Specified Name": "Notes", "EMR concept Data Type": "Text",
             "EMR Options (Answers)": "", "EMR Concept UUID": uid(900), "EMR Concept Is Set": "true"},
        ])
        with tempfile.TemporaryDirectory() as td:
            write_file(td, "f/concepts.csv", "concept", [C(1, "Notes", "Text")])
            rows = B.scan_folder(td)
        lv_csv = B.LiveReads(None)
        plan_csv = B.Plan(rows, ex_with_flag, lv_csv, False)
        self.assertEqual((by_name(plan_csv, "Notes").action, by_name(plan_csv, "Notes").final_name, lv_csv.count),
                         ("CREATE_RENAMED", "Notes?", 0))

    def test_time_datatype_mapped_to_text_and_avoids_broken_server_time(self):
        tree = {"f/concepts.csv": ("concept", [
            C(1, "Time of Birth", "Time"),
            C(2, "Time APH", "Time"),
            C(3, "Time Existing Text", "Time"),
        ])}
        ex = [
            ("Time APH", "Time", "", uid(900)),
            ("Time Existing Text", "Text", "", uid(901)),
        ]
        plan, _ = plan_for(tree, ex)
        # New Time concept -> created as Text
        r_new = by_name(plan, "Time of Birth")
        self.assertEqual((r_new.action, r_new.dtype), ("CREATE", "Text"))
        # Server has broken Time concept -> NOT reused; creates working Text concept with '?'
        r_broken = by_name(plan, "Time APH")
        self.assertEqual((r_broken.action, r_broken.dtype, r_broken.final_name),
                         ("CREATE_RENAMED", "Text", "Time APH?"))
        # Server already has Text concept -> REUSED cleanly
        r_ok = by_name(plan, "Time Existing Text")
        self.assertEqual((r_ok.action, r_ok.dtype, r_ok.final_uuid), ("REUSE", "Text", uid(901)))
        self.assertTrue(any(l["code"] == "TIME_MAPPED_TO_TEXT" for l in plan.logs))


class SetRules(unittest.TestCase):
    def test_set_and_concept_same_name_set_renamed_and_new_uuid_if_equal(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "Pain", "Text")]),
                "f/concept_sets.csv": ("set", [dict(S(1, "Pain", ["Pain"]))])}
        plan, _ = plan_for(tree, [])
        s = next(r for r in plan.recs if r.kind == "set")
        self.assertEqual(s.final_name, "Pain form")
        self.assertNotEqual(s.final_uuid, uid(1))
        # inside its own member list, the same name refers to the CONCEPT
        self.assertEqual([f.name for f in s.final_refs], ["Pain"])
        self.assertEqual(s.final_refs[0].rec.kind, "concept")

    def test_child_prefers_set_over_concept(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "Vitals", "Text"), C(2, "T", "Text")]),
                "f/concept_sets.csv": ("set", [S(3, "Vitals", ["T"]), S(4, "Top", ["Vitals"])])}
        plan, _ = plan_for(tree, [])
        top = next(r for r in plan.recs if r.name == "Top")
        self.assertEqual([f.name for f in top.final_refs], ["Vitals set"])

    def test_set_name_free_on_server_creates_in_file_order(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "a"), C(2, "b")]),
                "f/concept_sets.csv": ("set", [S(3, "G", ["b", "a"])])}
        plan, _ = plan_for(tree, [])
        g = by_name(plan, "G")
        self.assertEqual([f.name for f in g.final_refs], ["b", "a"])
        self.assertEqual(g.action, "CREATE")

    def test_set_name_on_server_as_non_set_datatype_renamed_without_read(self):
        # Top-level form G -> "G form"; nested section Sec -> "Sec set"
        tree = {"f/concepts.csv": ("concept", [C(1, "a")]),
                "f/concept_sets.csv": ("set", [S(2, "Sec", ["a"]), S(3, "G", ["Sec"])])}
        plan, lv = plan_for(tree, [("G", "Text", "", uid(900)), ("Sec", "Text", "", uid(901))])
        self.assertEqual(by_name(plan, "Sec").final_name, "Sec set")
        self.assertEqual(by_name(plan, "G").final_name, "G form")
        self.assertEqual(lv.count, 0)

    def test_form_and_section_server_clash_number_subsequent_attempts_and_reuse_match(self):
        # Ancestor-folder form Stage contains subfolder section Sec (CM-15 layout)
        tree = {
            "Stage/Sec/concepts.csv": ("concept", [C(1, "a", "N/A")]),
            "Stage/Sec/concept_sets.csv": ("set", [S(2, "Sec", ["a"])]),
            "Stage/concept_sets.csv": ("set", [S(3, "Stage", ["Sec"])]),
        }
        ex = [
            ("a", "N/A", "", uid(901)),
            ("Sec", "Text", "", uid(902)),
            ("Sec set", "Text", "", uid(903)),
            ("Stage", "Text", "", uid(904)),
            ("Stage form", "Text", "", uid(905)),
        ]
        plan, _ = plan_for(tree, ex)
        self.assertEqual(by_name(plan, "Sec").final_name, "Sec set 2")
        self.assertEqual(by_name(plan, "Stage").final_name, "Stage form 2")
        # If Sec set 2 exists on server as an identical set -> REUSE Sec set 2
        ex_with_match = ex + [("Sec set 2", "N/A", "", uid(906))]
        live = Live({uid(906): {"set": True, "setMembers": [{"uuid": uid(901)}]}})
        plan2, _ = plan_for(tree, ex_with_match, live)
        r_sec = by_name(plan2, "Sec")
        self.assertEqual((r_sec.action, r_sec.final_name, r_sec.final_uuid), ("REUSE", "Sec set 2", uid(906)))

    def test_form_and_concept_clash_in_import_plus_server_clash_becomes_form_2(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "Pain", "Text")]),
                "f/concept_sets.csv": ("set", [S(2, "Pain", ["Pain"])])}
        ex = [("Pain form", "Text", "", uid(900))]
        plan, _ = plan_for(tree, ex)
        s = next(r for r in plan.recs if r.kind == "set")
        self.assertEqual(s.final_name, "Pain form 2")

    def test_two_forms_same_name_when_on_server_reuses_match_and_renames_other(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "a", "N/A"), C(2, "b", "N/A")]),
                "f/concept_sets.csv": ("set", [S(3, "G", ["a"]), S(4, "G", ["b"])])}
        # Server has set G with member a -> S(3) reuses G, S(4) becomes G form
        ex = [("a", "N/A", "", uid(901)), ("b", "N/A", "", uid(902)), ("G", "N/A", "", uid(900))]
        live = Live({uid(900): {"set": True, "setMembers": [{"uuid": uid(901)}]}})
        plan, _ = plan_for(tree, ex, live)
        sets = [r for r in plan.primaries() if r.kind == "set"]
        self.assertEqual([(r.action, r.final_name) for r in sets],
                         [("REUSE", "G"), ("CREATE_RENAMED", "G form")])
        # Server has non-set concept G -> S(3) gets G form, S(4) gets G form 2
        ex_concept = [("a", "N/A", "", uid(901)), ("b", "N/A", "", uid(902)), ("G", "Text", "", uid(900))]
        plan2, _ = plan_for(tree, ex_concept)
        sets2 = [r for r in plan2.primaries() if r.kind == "set"]
        self.assertEqual([r.final_name for r in sets2], ["G form", "G form 2"])

    def test_same_file_inner_section_and_outer_form_share_name(self):
        # Dubti pattern (e.g. Discharge Summary / kick chart): inner section + outer form
        tree = {
            "f/concepts.csv": ("concept", [C(1, "Date"), C(2, "Notes")]),
            "f/concept_sets.csv": ("set", [
                S(3, "Discharge Summary", ["Notes"]),
                S(4, "Discharge Summary", ["Date", "Discharge Summary"]),
            ]),
        }
        plan, _ = plan_for(tree, [])
        sets = [r for r in plan.primaries() if r.kind == "set"]
        self.assertEqual([(r.is_form, r.final_name) for r in sets],
                         [(False, "Discharge Summary set"), (True, "Discharge Summary")])
        # When "Discharge Summary" ALSO clashes on server -> section="... set", form="... form"
        plan2, _ = plan_for(tree, [("Discharge Summary", "Text", "", uid(900))])
        sets2 = [r for r in plan2.primaries() if r.kind == "set"]
        self.assertEqual([(r.is_form, r.final_name) for r in sets2],
                         [(False, "Discharge Summary set"), (True, "Discharge Summary form")])
        # Outer form links directly to the inner section set (not dropped as unresolved)
        outer_form = next(r for r in sets2 if r.is_form)
        self.assertEqual([f.name for f in outer_form.final_refs], ["Date", "Discharge Summary set"])

    def test_unrelated_folder_set_does_not_hijack_server_concept(self):
        # Partograph has a local section set 'Temperature' -> renamed 'Temperature set'.
        # Another form 'APH CHART' references 'Temperature' expecting the server's Numeric concept!
        tree = {
            "Partograph/concepts.csv": ("concept", [C(1, "Hours Measured", "Numeric")]),
            "Partograph/concept_sets.csv": ("set", [
                S(2, "Temperature", ["Temperature", "Hours Measured"]),
                S(3, "Partograph", ["Temperature"]),
            ]),
            "APH/concepts.csv": ("concept", [C(4, "Bleeding", "Text")]),
            "APH/concept_sets.csv": ("set", [S(5, "APH CHART", ["Temperature", "Bleeding"])]),
        }
        ex = [("Temperature", "Numeric", "", uid(900))]
        plan, _ = plan_for(tree, ex)
        parto = by_name(plan, "Partograph")
        temp_set = next(r for r in plan.primaries() if r.kind == "set" and r.name == "Temperature")
        aph = by_name(plan, "APH CHART")
        # Partograph links to its own local 'Temperature set', which itself contains server 'Temperature'
        self.assertEqual(temp_set.final_name, "Temperature set")
        self.assertEqual([f.name for f in parto.final_refs], ["Temperature set"])
        self.assertEqual([f.uuid for f in temp_set.final_refs], [uid(900), uid(1)])
        # APH CHART (repeatable) wraps into 'APH CHART Section', which links directly to server
        # 'Temperature' (Numeric), NOT Partograph's 'Temperature set'
        self.assertEqual([f.name for f in aph.final_refs], ["APH CHART Section"])
        aph_sec = by_name(plan, "APH CHART Section")
        self.assertEqual([(f.name, f.uuid) for f in aph_sec.final_refs],
                         [("Temperature", uid(900)), ("Bleeding", uid(4))])

    def test_each_form_links_to_its_own_local_same_named_section_set(self):
        tree = {
            "FormA/concepts.csv": ("concept", [C(1, "A1")]),
            "FormA/concept_sets.csv": ("set", [S(2, "CVS", ["A1"]), S(3, "FormA", ["CVS"])]),
            "FormB/concepts.csv": ("concept", [C(4, "B1")]),
            "FormB/concept_sets.csv": ("set", [S(5, "CVS", ["B1"]), S(6, "FormB", ["CVS"])]),
        }
        plan, _ = plan_for(tree, [])
        fa = by_name(plan, "FormA")
        fb = by_name(plan, "FormB")
        self.assertEqual([f.name for f in fa.final_refs], ["CVS set 1"])
        self.assertEqual([f.name for f in fb.final_refs], ["CVS set 2"])


class InImportAnalysis(unittest.TestCase):
    def test_identical_rows_same_uuid_are_one_record(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "X")]),
                "b/concepts.csv": ("concept", [C(1, "X")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual(len(plan.recs), 1)
        self.assertEqual(len(plan.recs[0].dup_rows), 1)
        self.assertEqual(len(B.plan_rows(plan)), 2)               # nothing silently dropped

    def test_identical_rows_different_uuid_merge_and_alias(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "X")]),
                "b/concepts.csv": ("concept", [C(2, "x")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual(plan.counts()["CREATE"], 1)
        rows = B.uuid_map_rows(plan)
        self.assertEqual({r[0] for r in rows}, {uid(1), uid(2)})
        self.assertEqual({r[2] for r in rows}, {uid(1)})

    def test_same_uuid_different_identity_later_gets_new_uuid(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "X", "Text")]),
                "b/concepts.csv": ("concept", [C(1, "Y", "Text")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual(by_name(plan, "X").final_uuid, uid(1))
        self.assertNotEqual(by_name(plan, "Y").final_uuid, uid(1))

    def test_question_type_keeps_name_na_nonanswer_gets_question_mark(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "Z", "N/A")]),
                "b/concepts.csv": ("concept", [C(2, "Z", "Numeric")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual([r.final_name for r in plan.recs], ["Z?", "Z"])

    def test_two_types_later_gets_suffix(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "Z", "Text")]),
                "b/concepts.csv": ("concept", [C(2, "Z", "Numeric")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual([r.final_name for r in plan.recs], ["Z", "Z?"])

    def test_sets_same_name_identical_members_merge_else_set_numbered(self):
        # Two differing section sets under two parent forms -> "Sec set 1", "Sec set 2"
        tree = {
            "f1/concepts.csv": ("concept", [C(1, "a"), C(2, "b")]),
            "f1/concept_sets.csv": ("set", [S(3, "Sec", ["a"]), S(4, "Sec", ["a"]), S(5, "Form1", ["Sec"])]),
            "f2/concept_sets.csv": ("set", [S(6, "Sec", ["b"]), S(7, "Form2", ["Sec"])]),
        }
        plan, _ = plan_for(tree, [])
        sec_names = sorted(r.final_name for r in plan.primaries() if r.kind == "set" and r.name == "Sec")
        self.assertEqual(sec_names, ["Sec set 1", "Sec set 2"])
        # Two differing top-level forms with the same name (not on server) -> "G form 1", "G form 2"
        tree2 = {"f/concepts.csv": ("concept", [C(1, "a"), C(2, "b")]),
                 "f/concept_sets.csv": ("set", [S(3, "G", ["a"]), S(4, "G", ["a"]), S(5, "G", ["b"])])}
        plan2, _ = plan_for(tree2, [])
        form_names = sorted(r.final_name for r in plan2.primaries() if r.kind == "set")
        self.assertEqual(form_names, ["G form 1", "G form 2"])

    def test_unresolved_reference_skipped_parent_continues(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "a"), C(2, "P", "Coded", ["a", "ghost"])])}
        plan, _ = plan_for(tree, [])
        p = by_name(plan, "P")
        self.assertEqual(p.action, "CREATE")
        self.assertEqual([f.name for f in p.final_refs], ["a"])
        self.assertTrue(any(l["code"] == "UNRESOLVED_REFERENCE" for l in plan.logs))

    def test_reference_found_on_server_is_used_read_only(self):
        tree = {"f/concepts.csv": ("concept", [C(2, "P", "Coded", ["Existing"])])}
        plan, _ = plan_for(tree, [("existing", "Text", "", uid(900))])
        self.assertEqual(by_name(plan, "P").final_refs[0].uuid, uid(900))

    def test_cycle_is_error_dependents_continue(self):
        tree = {"f/concepts.csv": ("concept", [
            C(1, "A", "Coded", ["B"]), C(2, "B", "Coded", ["A"]),
            C(3, "D", "Coded", ["A", "E"]), C(4, "E")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual(by_name(plan, "A").action, "ERROR")
        self.assertEqual(by_name(plan, "B").action, "ERROR")
        d = by_name(plan, "D")
        self.assertEqual(d.action, "CREATE")
        self.assertEqual([f.name for f in d.final_refs], ["E"])

    def test_name_too_long_is_error(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "x" * 256), C(2, "y" * 255, "Numeric")])}
        plan, _ = plan_for(tree, [("y" * 255, "Text", "", uid(900))])
        self.assertEqual(by_name(plan, "x" * 256).action, "ERROR")
        self.assertEqual(by_name(plan, "y" * 255).action, "ERROR")   # '?' would make it 256


class Ordering(unittest.TestCase):
    def test_dependency_from_later_folder_created_right_before_dependent(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "Parent", "Coded", ["Late"]), C(2, "Other")]),
                "z/concepts.csv": ("concept", [C(3, "Late", "N/A")])}
        plan, _ = plan_for(tree, [])
        self.assertEqual([r.final_name for r in plan.execution_order()],
                         ["Late", "Parent", "Other"])


class Determinism(unittest.TestCase):
    def test_plan_is_identical_on_rerun(self):
        tree = {"a/concepts.csv": ("concept", [C(1, "Yes", "N/A"), C(2, "Q", "Coded", ["Yes"]),
                                               C(3, "Z", "Text")]),
                "a/concept_sets.csv": ("set", [S(4, "Z", ["Q"])])}
        ex = [("Yes", "Text", "", uid(900)), ("Z", "Text", "", uid(1))]
        p1, _ = plan_for(tree, ex)
        p2, _ = plan_for(tree, ex)
        self.assertEqual(B.plan_rows(p1), B.plan_rows(p2))
        self.assertEqual(B.uuid_map_rows(p1), B.uuid_map_rows(p2))


class CsvMode(unittest.TestCase):
    def test_upload_files_only_new_records_ordered_and_chunked(self):
        tree = {"a/concepts.csv": ("concept", [
            C(1, "Old", "Text"), C(2, "A", "N/A"), C(3, "B", "N/A"),
            C(4, "P", "Coded", ["A", "B", "Old"])]),
            "a/concept_sets.csv": ("set", [S(5, "G", ["P"])])}
        plan, _ = plan_for(tree, [("Old", "Text", "", uid(900))])
        with tempfile.TemporaryDirectory() as out:
            files = B.write_upload_files(plan, out, chunk_size=2)
            self.assertEqual(files, ["001_concepts.csv", "002_concepts.csv", "003_concept_sets.csv"])
            with open(os.path.join(out, "001_concepts.csv"), encoding="utf-8") as fh:
                first = list(csv.DictReader(fh))
            with open(os.path.join(out, "002_concepts.csv"), encoding="utf-8") as fh:
                second = list(csv.DictReader(fh))
            with open(os.path.join(out, "003_concept_sets.csv"), encoding="utf-8") as fh:
                sets = list(csv.DictReader(fh))
            self.assertEqual([r["name"] for r in first], ["A", "B"])
            self.assertEqual([r["name"] for r in second], ["P"])
            self.assertEqual(second[0]["answer.3"], "Old")            # server concept referenced by name
            self.assertNotIn("Old", [r["name"] for r in first + second])   # never re-created
            self.assertEqual(sets[0]["child.1"], "P")
            with open(os.path.join(out, "upload_order.txt"), encoding="utf-8") as fh:
                text = fh.read()
            self.assertLess(text.index("001_"), text.index("003_"))
            self.assertTrue(os.path.exists(os.path.join(out, "consolidated_review_not_for_upload.csv")))


class FakeApi:
    """Stands in for ApiClient.  Honours client-supplied UUIDs unless told not to."""

    def __init__(self, honour_uuid=True, taken_names=(), fail_names=()):
        self.store = {}
        self.posts = []
        self.honour = honour_uuid
        self.taken = {B.norm(n) for n in taken_names}
        self.fail = {B.norm(n) for n in fail_names}

    def get(self, path):
        uuid = path.split("/concept/")[1].split("?")[0]
        if uuid in self.store:
            return B.Resp(200, {"uuid": uuid})
        return B.Resp(404)

    def post(self, path, body):
        self.posts.append((path, body))
        if path != "/concept":
            return B.Resp(200, {})
        name = body["names"][0]["name"]
        if B.norm(name) in self.fail:
            return B.Resp(500 if False else 400, None, "some other validation error")
        if B.norm(name) in self.taken:
            return B.Resp(400, None, "Duplicate concept name '%s'" % name)
        uuid = body["uuid"] if self.honour else "ffffffff-0000-4000-8000-000000000001"
        self.store[uuid] = body
        return B.Resp(201, {"uuid": uuid})


class ApiExecution(unittest.TestCase):
    def setUp(self):
        self.tree = {"f/concepts.csv": ("concept", [
            C(1, "A", "N/A"), C(2, "P", "Coded", ["A"]), C(3, "N", "Numeric",
                                                          units="mmHg", high="140", low="90",
                                                          allow="true")]),
            "f/concept_sets.csv": ("set", [S(4, "G", ["P", "N"])])}
        self.maps = {"datatypes": {"coded": "dt-coded"}, "classes": {}}

    def run_exec(self, api, state_path):
        plan, _ = plan_for(self.tree, [])
        return plan, B.execute_api(plan, api, B.State(state_path), self.maps, 25, 0,
                                   sleep=lambda s: None)

    def test_creates_in_order_with_final_uuids_and_resumes_without_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            sp = os.path.join(td, "state.jsonl")
            api = FakeApi()
            plan, res = self.run_exec(api, sp)
            self.assertEqual(res.created, 4)
            self.assertEqual([p[1]["names"][0]["name"] for p in api.posts if p[0] == "/concept"],
                             ["A", "P", "N", "G"])
            g = api.posts[-1][1]
            self.assertTrue(g["set"])
            self.assertEqual(g["setMembers"], [uid(2), uid(3)])
            self.assertEqual(api.posts[1][1]["answers"], [uid(1)])
            self.assertEqual(api.posts[2][1]["units"], "mmHg")
            # second run: same plan, nothing created again
            api2 = FakeApi()
            plan2, res2 = self.run_exec(api2, sp)
            self.assertEqual((res2.created, res2.already, len(api2.posts)), (0, 4, 0))
            self.assertEqual(B.plan_rows(plan), B.plan_rows(plan2))

    def test_uuid_not_honoured_stops(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(B.StopRun) as cm:
                self.run_exec(FakeApi(honour_uuid=False), os.path.join(td, "s.jsonl"))
            self.assertIn("csv", str(cm.exception).lower())

    def test_duplicate_name_requests_replan_and_replan_renames(self):
        with tempfile.TemporaryDirectory() as td:
            api = FakeApi(taken_names=["P"])
            plan, res = self.run_exec(api, os.path.join(td, "s.jsonl"))
            self.assertEqual(res.replan_name, "p")
            rows, _ = None, None
            with tempfile.TemporaryDirectory() as t2:
                for rel, (kind, rws) in self.tree.items():
                    write_file(t2, rel, kind, rws)
                rows = B.scan_folder(t2)
            plan2 = B.Plan(rows, export_of([]), B.LiveReads(None), False, {"p"})
            self.assertEqual(by_name(plan2, "P").final_name, "P?")
            self.assertEqual(by_name(plan2, "G").final_refs[0].name, "P?")

    def test_failed_dependency_skips_dependents_and_continues(self):
        with tempfile.TemporaryDirectory() as td:
            api = FakeApi(fail_names=["A"])
            plan, res = self.run_exec(api, os.path.join(td, "s.jsonl"))
            self.assertEqual([r.name for r, _ in res.failed], ["A"])
            self.assertEqual({r.name for r in res.skipped}, {"P", "G"})
            self.assertEqual(res.created, 1)                     # N is independent


class CheckOnly(unittest.TestCase):
    def test_check_only_reports_matches_and_missing(self):
        tree = {"f/concepts.csv": ("concept", [C(1, "A", "Text"), C(2, "B", "Numeric")])}
        plan, _ = plan_for(tree, [])
        with tempfile.TemporaryDirectory() as out:
            B.write_reports(plan, out)
            fresh = os.path.join(out, "fresh.csv")
            with open(fresh, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(["EMR Concept Fully Specified Name", "EMR Concept UUID",
                            "EMR concept Data Type", "EMR Options (Answers)"])
                w.writerow(["A", uid(1), "Text", ""])
            args = B.build_parser().parse_args(["--check-only", "--export", fresh, "--out-dir", out])
            self.assertEqual(B.run_check_only(args), 1)           # B is missing
            with open(fresh, "a", newline="", encoding="utf-8-sig") as fh:
                csv.writer(fh).writerow(["B", uid(2), "Numeric", ""])
            self.assertEqual(B.run_check_only(args), 0)


class Misc(unittest.TestCase):
    def test_base_url_normalisation(self):
        for u in ("https://h", "https://h/", "https://h/openmrs", "https://h/openmrs/ws/rest/v1"):
            self.assertEqual(B.normalize_base_url(u), "https://h/openmrs/ws/rest/v1")

    def test_run_window(self):
        import datetime
        w = B.parse_window("22:00-06:00")
        self.assertTrue(B.in_window(w, datetime.datetime(2026, 1, 1, 23, 0)))
        self.assertTrue(B.in_window(w, datetime.datetime(2026, 1, 1, 5, 59)))
        self.assertFalse(B.in_window(w, datetime.datetime(2026, 1, 1, 12, 0)))

    def test_answer_segmentation_ambiguity(self):
        ex = export_of([("A; B", "N/A", "", uid(1)), ("A", "N/A", "", uid(2)),
                        ("B", "N/A", "", uid(3)), ("C", "Coded", "A; B", uid(4)),
                        ("D", "Coded", "A; Z", uid(5))])
        self.assertIsNone(ex.answer_uuids(ex.by_uuid[uid(4)]))        # 2 segmentations
        self.assertIsNone(ex.answer_uuids(ex.by_uuid[uid(5)]))        # unknown name
        ex2 = export_of([("A", "N/A", "", uid(2)), ("B", "N/A", "", uid(3)),
                         ("C", "Coded", "B; A", uid(4))])
        self.assertEqual(ex2.answer_uuids(ex2.by_uuid[uid(4)]), [uid(3), uid(2)])


class FakeObsTemplatesApi(FakeApi):
    """FakeApi extended with All Observation Templates lookup and setMembers update."""

    def __init__(self, aot_uuid=None, aot_members=(), extra_search_results=(), **kwargs):
        super().__init__(**kwargs)
        self.aot_uuid = aot_uuid
        self.aot_members = list(aot_members)
        self.extra_search_results = list(extra_search_results)
        self.gets = []

    def _aot_payload(self):
        return {
            "uuid": self.aot_uuid,
            "display": "All Observation Templates",
            "name": {"name": "All Observation Templates"},
            "set": True,
            "setMembers": [{"uuid": u, "display": f"Member {u}"} for u in self.aot_members],
        }

    def get(self, path):
        self.gets.append(path)
        if path.startswith("/concept?q="):
            results = list(self.extra_search_results)
            if self.aot_uuid:
                results.append(self._aot_payload())
            return B.Resp(200, {"results": results})
        if self.aot_uuid and path.startswith(f"/concept/{self.aot_uuid}"):
            return B.Resp(200, self._aot_payload())
        return super().get(path)

    def post(self, path, body):
        if self.aot_uuid and path == f"/concept/{self.aot_uuid}":
            self.posts.append((path, body))
            self.aot_members = list(body.get("setMembers", []))
            return B.Resp(200, self._aot_payload())
        return super().post(path, body)


class ObsTemplatesRegistration(unittest.TestCase):
    def test_adds_only_top_level_forms_preserving_existing_members_and_idempotent(self):
        aot_uuid = uid(950)
        hosp_1, hosp_2 = uid(951), uid(952)
        existing_linked_uuid = uid(953)
        reused_unlinked_uuid = uid(954)
        c_bp_srv = uid(955)
        c_hr_srv = uid(956)

        tree = {
            "f/concepts.csv": ("concept", [
                C(1, "BP", "Numeric"),
                C(2, "HR", "Numeric"),
                C(3, "New Note", "Text"),
            ]),
            "f/concept_sets.csv": ("set", [
                S(10, "Vitals Section", ["New Note"]),          # child section (is_form=False)
                S(11, "ANC Form", ["Vitals Section"]),          # top-level CREATE (is_form=True)
                S(12, "Existing Linked Form", ["BP"]),          # top-level REUSE already in AOT
                S(13, "Reused Unlinked Form", ["HR"]),          # top-level REUSE not yet in AOT
            ]),
        }
        ex_rows = [
            ("All Observation Templates", "N/A", "", aot_uuid),
            ("BP", "Numeric", "", c_bp_srv),
            ("HR", "Numeric", "", c_hr_srv),
            ("Existing Linked Form", "N/A", "", existing_linked_uuid),
            ("Reused Unlinked Form", "N/A", "", reused_unlinked_uuid),
        ]
        live = Live({
            existing_linked_uuid: {"set": True, "setMembers": [{"uuid": c_bp_srv}]},
            reused_unlinked_uuid: {"set": True, "setMembers": [{"uuid": c_hr_srv}]},
        })
        plan, _ = plan_for(tree, ex_rows, live)
        ex = export_of(ex_rows)
        api = FakeObsTemplatesApi(
            aot_uuid=aot_uuid,
            aot_members=[hosp_1, existing_linked_uuid, hosp_2],
        )
        maps = {"datatypes": {}, "classes": {}}
        with tempfile.TemporaryDirectory() as td:
            exec_res = B.execute_api(plan, api, B.State(os.path.join(td, "s.jsonl")), maps, 25, 0,
                                     sleep=lambda s: None)
            self.assertEqual(exec_res.created, 3)  # New Note, Vitals Section, ANC Form
            exec_logs = list(exec_res.logs)
            msg = B.register_forms_in_obs_templates(plan, ex, api, apply=True, mode="api", exec_logs=exec_logs)

        self.assertIn("added 2 form(s) (3 existing -> 5 total, 1 already present)", msg)
        self.assertIn("ANC Form", msg)
        self.assertIn("Reused Unlinked Form", msg)
        self.assertNotIn("Vitals Section", msg)

        aot_posts = [b for p, b in api.posts if p == f"/concept/{aot_uuid}"]
        self.assertEqual(len(aot_posts), 1)
        self.assertEqual(
            aot_posts[0]["setMembers"],
            [hosp_1, existing_linked_uuid, hosp_2, uid(11), reused_unlinked_uuid],
        )
        self.assertTrue(any(l["code"] == "OBS_TEMPLATES_UPDATED" for l in exec_logs))

        # Re-running is idempotent: makes 0 additional POSTs
        exec_logs_2 = []
        msg2 = B.register_forms_in_obs_templates(plan, ex, api, apply=True, mode="api", exec_logs=exec_logs_2)
        self.assertIn("already present", msg2)
        self.assertEqual(len([b for p, b in api.posts if p == f"/concept/{aot_uuid}"]), 1)

    def test_skips_failed_forms_and_never_posts_when_aot_missing(self):
        aot_uuid = uid(960)
        tree = {
            "f/concepts.csv": ("concept", [C(1, "BadConcept", "Text"), C(2, "GoodConcept", "Text")]),
            "f/concept_sets.csv": ("set", [
                S(10, "Failed Form", ["BadConcept"]),
                S(11, "Good Form", ["GoodConcept"]),
            ]),
        }
        ex = export_of([("All Observation Templates", "N/A", "", aot_uuid)])
        plan, _ = plan_for(tree, [("All Observation Templates", "N/A", "", aot_uuid)])
        api = FakeObsTemplatesApi(aot_uuid=aot_uuid, aot_members=[uid(961)], fail_names=["BadConcept"])
        with tempfile.TemporaryDirectory() as td:
            exec_res = B.execute_api(plan, api, B.State(os.path.join(td, "s.jsonl")),
                                     {"datatypes": {}, "classes": {}}, 25, 0, sleep=lambda s: None)
            exec_logs = list(exec_res.logs)
            B.register_forms_in_obs_templates(plan, ex, api, apply=True, mode="api", exec_logs=exec_logs)
        aot_posts = [b for p, b in api.posts if p == f"/concept/{aot_uuid}"]
        self.assertEqual(len(aot_posts), 1)
        # Only Good Form added; Failed Form (skipped due to failed dep) is NOT added
        self.assertEqual(aot_posts[0]["setMembers"], [uid(961), uid(11)])

        # Missing All Observation Templates on server -> 0 POSTs + warning logged
        api_missing = FakeObsTemplatesApi(aot_uuid=None)
        logs_missing = []
        msg_missing = B.register_forms_in_obs_templates(
            plan, export_of([]), api_missing, apply=True, mode="api", exec_logs=logs_missing
        )
        self.assertIn("WARNING", msg_missing)
        self.assertEqual(api_missing.posts, [])
        self.assertTrue(any(l["code"] == "OBS_TEMPLATES_NOT_FOUND" for l in logs_missing))

    def test_dry_run_csv_mode_and_search_fallback(self):
        aot_uuid = uid(970)
        tree = {
            "f/concepts.csv": ("concept", [C(1, "A", "Text")]),
            "f/concept_sets.csv": ("set", [S(2, "My Form", ["A"])]),
        }
        plan, _ = plan_for(tree, [])
        ex = export_of([])  # AOT not in export CSV -> must fall back to ?q= search
        api = FakeObsTemplatesApi(
            aot_uuid=aot_uuid,
            aot_members=[uid(971)],
            extra_search_results=[
                {"uuid": uid(979), "display": "All Observation Templates Backup",
                 "name": {"name": "All Observation Templates Backup"}, "set": True, "setMembers": []}
            ],
        )

        # Connected dry-run: reads via ?q= fallback, makes 0 POSTs
        logs_dry = []
        msg_dry = B.register_forms_in_obs_templates(plan, ex, api, apply=False, mode="api", exec_logs=logs_dry)
        self.assertIn("dry-run", msg_dry)
        self.assertIn("would add 1 form(s)", msg_dry)
        self.assertIn("My Form", msg_dry)
        self.assertEqual(api.posts, [])
        self.assertTrue(any(p.startswith("/concept?q=") for p in api.gets))

        # Offline dry-run: 0 server calls
        msg_off = B.register_forms_in_obs_templates(plan, ex, None, apply=False, mode="api", exec_logs=[])
        self.assertIn("offline dry-run", msg_off)
        self.assertIn("My Form", msg_off)

        # CSV mode: 0 server calls
        msg_csv = B.register_forms_in_obs_templates(plan, ex, api, apply=True, mode="csv", exec_logs=[])
        self.assertIn("CSV mode", msg_csv)
        self.assertEqual(api.posts, [])

    def test_main_preserves_config_rewriting_and_merging_alongside_obs_templates(self):
        """Verify CM-13 main() keeps config rewriting, config merging, and obs templates working together."""
        with tempfile.TemporaryDirectory() as td:
            pkg = os.path.join(td, "pkg")
            out_dir = os.path.join(td, "out")
            write_file(pkg, "f/concepts.csv", "concept", [C(1, "Note", "Text")])
            write_file(pkg, "f/concept_sets.csv", "set", [S(2, "New Clinical Form", ["Note"])])
            exp_csv = os.path.join(td, "export.csv")
            with open(exp_csv, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["EMR Concept Fully Specified Name", "EMR Concept UUID",
                            "EMR concept Data Type", "EMR Options (Answers)"])
                w.writerow(["All Observation Templates", uid(980), "N/A", ""])
            ex_app = os.path.join(td, "app.json")
            with open(ex_app, "w", encoding="utf-8") as fh:
                fh.write('{"id":"bahmni.clinical","config":{"conceptSetUI":{"Existing":{"allowAddMore":true}}}}')
            ex_fc = os.path.join(td, "formConditions.js")
            with open(ex_fc, "w", encoding="utf-8") as fh:
                fh.write("Bahmni.ConceptSet.FormConditions.rules = {\n  'Existing': function(){ return {}; }\n};\n")

            rc = B.main([
                "--export", exp_csv,
                "--folder", pkg,
                "--out-dir", out_dir,
                "--existing-app-json", ex_app,
                "--existing-form-conditions", ex_fc,
            ])
            self.assertEqual(rc, 0)
            summary = open(os.path.join(out_dir, "summary.txt"), encoding="utf-8").read()
            self.assertIn("All Observation Templates (offline dry-run): 1 form(s)", summary)
            self.assertIn("New Clinical Form", summary)
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "config", "conceptSetUI.json")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "config", "formConditions.js")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "config", "merged", "app.json")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "config", "merged", "formConditions.js")))

    def test_http_500_retired_concept_duplicate_triggers_replan_and_creates_all_forms(self):
        """HTTP 500 DuplicateConceptNameException or generic 500 against a retired server concept
        (like 'other' / 'Subcutaneous') must preserve HTTP 500, probe includeAll=true, trigger
        replan_name ('other' -> 'other.', 'Subcutaneous' -> 'Subcutaneous.'), and succeed with 0 skipped forms."""
        tree = {
            "f/concepts.csv": ("concept", [
                C(1, "other", "N/A"),
                C(2, "Subcutaneous", "N/A"),
                C(3, "Number of Newborns", "Coded", ["other"]),
                C(4, "Medication Adminstration route", "Coded", ["Subcutaneous"]),
            ]),
            "f/concept_sets.csv": ("set", [
                S(10, "Delivery summary", ["Number of Newborns"]),
                S(11, "Medication Administration record", ["Medication Adminstration route"]),
            ]),
        }

        class RetiredCollisionApi:
            def __init__(self):
                self.created = {}
                self.gets = []
                self.posts = []

            def post(self, path, body):
                self.posts.append((path, body))
                nm = body["names"][0]["name"]
                if nm == "other":
                    # OpenMRS 2.1 HTTP 500 with DuplicateConceptNameException in body
                    return B.Resp(500, None, '{"error":{"message":"[DuplicateConceptNameException: other is already in use]"}}')
                if nm == "Subcutaneous":
                    # Generic HTTP 500 without 'duplicate' text -> triggers includeAll=true probe
                    return B.Resp(500, None, '{"error":{"message":"Unable to save concept"}}')
                u = body["uuid"]
                self.created[u] = {"uuid": u, "name": {"name": nm}}
                return B.Resp(201, {"uuid": u})

            def get(self, path):
                self.gets.append(path)
                if path.startswith("/concept?q=") and "includeAll=true" in path:
                    if "Subcutaneous" in path:
                        return B.Resp(200, {
                            "results": [{
                                "uuid": "retired-subq-uuid",
                                "display": "Subcutaneous",
                                "retired": True,
                                "names": [{"name": "Subcutaneous", "voided": False, "conceptNameType": "FULLY_SPECIFIED"}],
                            }]
                        })
                    return B.Resp(200, {"results": []})
                for u, obj in self.created.items():
                    if path.startswith(f"/concept/{u}"):
                        return B.Resp(200, obj)
                return B.Resp(404, None, "not found")

        api = RetiredCollisionApi()
        maps = {"datatypes": {}, "classes": {}}
        extra_taken = set()
        with tempfile.TemporaryDirectory() as td:
            pkg = os.path.join(td, "pkg")
            for rel, (kind, rows_data) in tree.items():
                write_file(pkg, rel, kind, rows_data)
            scanned = B.scan_folder(pkg, [])
            ex = export_of([])
            state = B.State(os.path.join(td, "state.jsonl"))
            for _ in range(5):
                plan = B.Plan(scanned, ex, B.LiveReads(None, 0), False, extra_taken)
                exec_res = B.execute_api(plan, api, state, maps, 25, 0, sleep=lambda s: None)
                if exec_res.replan_name:
                    extra_taken.add(exec_res.replan_name)
                    continue
                break

        self.assertEqual(exec_res.failed, [])
        self.assertEqual(exec_res.skipped, [])
        self.assertIn("other", extra_taken)
        self.assertIn("subcutaneous", extra_taken)
        created_names = {v["name"]["name"] for v in api.created.values()}
        self.assertIn("other.", created_names)
        self.assertIn("Subcutaneous.", created_names)
        self.assertIn("Delivery summary", created_names)
        self.assertIn("Medication Administration record", created_names)
        self.assertTrue(any("includeAll=true" in g for g in api.gets))

    def test_transient_502_not_created_retries_once_and_succeeds(self):
        tree = {
            "f/concepts.csv": ("concept", [C(1, "Pulse Note", "Text")]),
            "f/concept_sets.csv": ("set", [S(2, "Quick Form", ["Pulse Note"])]),
        }

        class FlakyGatewayApi:
            def __init__(self):
                self.attempts = 0
                self.created = {}

            def post(self, path, body):
                nm = body["names"][0]["name"]
                if nm == "Pulse Note" and self.attempts == 0:
                    self.attempts += 1
                    return B.Resp(502, None, "Bad Gateway")
                u = body["uuid"]
                self.created[u] = {"uuid": u, "name": {"name": nm}}
                return B.Resp(201, {"uuid": u})

            def get(self, path):
                for u, obj in self.created.items():
                    if path.startswith(f"/concept/{u}"):
                        return B.Resp(200, obj)
                return B.Resp(404, None, "not found")

        plan, _ = plan_for(tree, [])
        api = FlakyGatewayApi()
        with tempfile.TemporaryDirectory() as td:
            res = B.execute_api(plan, api, B.State(os.path.join(td, "s.jsonl")),
                                {"datatypes": {}, "classes": {}}, 25, 0, sleep=lambda s: None)
        self.assertEqual(res.failed, [])
        self.assertEqual(res.skipped, [])
        self.assertEqual(res.created, 2)


if __name__ == "__main__":
    unittest.main()
