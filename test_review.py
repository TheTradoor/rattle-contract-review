import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest

import review


class ClauseTests(unittest.TestCase):
    def test_opaque_tokens_and_nested_braces(self):
        source = '''
/* ensures nope { } /* nested */ */
fn thing<'a>() requires { ok } always io { Own io.log }
    ensures named { pair { value } "}" b'}' r##"{"## }
{ let s = br#"ensures { nope }"#; } // requires { nope }
'''
        got = review.clauses(source)
        self.assertEqual([c.text.split()[0] for c in got], ["requires", "always", "ensures"])
        self.assertEqual([c.function for c in got], ["thing"] * 3)
        self.assertEqual(got[-1].line, 4)
        self.assertTrue(got[-1].text.endswith('"## }'))

    def test_unclosed_clause(self):
        with self.assertRaisesRegex(ValueError, "Rattle item syntax error"):
            review.clauses("fn f() ensures { record { field }")

    def test_repeated_function_names(self):
        src = "impl A { fn run() ensures { a } {} } impl B { fn run() ensures { b } {} }"
        self.assertEqual(len(review.clauses(src)), 2)

    def test_starred_contracts_keep_the_original_spelling(self):
        src = "fn copy() requires* space { owns } ensures* { owns } {}"
        self.assertEqual([c.text for c in review.clauses(src)],
                         ["requires* space { owns }", "ensures* { owns }"])

    def test_closure_and_nested_function_keep_their_owner(self):
        src = """// π uses two bytes
fn outer() ensures { a } {
    fn inner() ensures { b } {}
    let x = || ensures { c } { 7 };
}
"""
        self.assertEqual([(c.function, c.line, c.text) for c in review.clauses(src)], [
            ("outer", 2, "ensures { a }"), ("inner", 3, "ensures { b }"),
            ("outer", 4, "ensures { c }"),
        ])

    def test_macro_token_tree_is_not_a_declaration(self):
        src = "macro_rules! emit { () => { fn fake() ensures { nope } {} }; }"
        self.assertEqual(review.clauses(src), [])

    def test_body_parse_failure_is_visible(self):
        with self.assertRaisesRegex(ValueError, "Rattle body or span error"):
            review.clauses("fn ok() ensures { yes } {} fn bad() { let = ; }")


class GitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.git("init", "-q")
        self.write("vendor/core", "fn f() ensures size { 56 ≤ n } { 7 }\n")
        self.write("demo/specs/Main.antt", "claim = strict\n")
        self.write("demo/proofs/Main.antt", "proof = p\n")
        (self.repo / "demo/linked.rt").symlink_to("../vendor/core")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], stderr=subprocess.PIPE)

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "user.name=Reviewer", "-c", "user.email=local@example.invalid",
                 "commit", "-qm", "fixture")

    def run_tool(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = review.main(["--repo", str(self.repo), *args])
        return status, output.getvalue(), errors.getvalue()

    def test_external_target_only_and_dirty_worktree(self):
        self.write("vendor/core", "fn f() { 7 }\n")
        self.commit()
        self.write("vendor/core", "fn f() requires { dirty } {}")
        self.assertEqual(self.git("diff", "--name-only", "HEAD^", "HEAD", "--", "demo"), b"")
        status, out, _ = self.run_tool("diff", "HEAD^", "HEAD", "demo")
        self.assertEqual(status, 0)
        self.assertIn("-   ensures size { 56 ≤ n }", out)
        self.assertIn("modified  demo/linked.rt", out)
        self.assertNotIn("dirty", out)

    def test_specs_proofs_and_body_remain_visible(self):
        self.write("vendor/core", "fn f() ensures size { 56 ≤ n } { 8 }\n")
        self.write("demo/specs/Main.antt", "claim = loose\n")
        self.write("demo/proofs/Main.antt", "proof = q\n")
        self.commit()
        status, out, _ = self.run_tool("diff", "HEAD^", "HEAD", "demo")
        self.assertEqual(status, 0)
        for expected in ("Extracted clauses match", "+claim = loose", "[proof]", "in scope: 3"):
            self.assertIn(expected, out)

    def test_chain_and_missing_target(self):
        p = self.repo / "demo/linked.rt"
        p.unlink()
        p.symlink_to("alias")
        (self.repo / "demo/alias").symlink_to("../vendor/core")
        self.commit()
        self.assertIn("ensures size", self.run_tool("map", "HEAD", "demo")[1])
        (self.repo / "vendor/core").unlink()
        self.commit()
        status, _, err = self.run_tool("map", "HEAD", "demo")
        self.assertEqual(status, 2)
        self.assertIn("missing tracked", err)

    def test_cycle_and_escape(self):
        p = self.repo / "demo/linked.rt"
        for target, error in [("linked.rt", "cycle"), ("../../outside", "leaves repository")]:
            p.unlink()
            p.symlink_to(target)
            self.commit()
            status, _, err = self.run_tool("map", "HEAD", "demo")
            self.assertEqual(status, 2)
            self.assertIn(error, err)

    def test_added_deleted_and_no_changes(self):
        self.write("demo/new.rt", "fn g() requires { yes } {}")
        (self.repo / "demo/linked.rt").unlink()
        self.commit()
        status, out, _ = self.run_tool("diff", "HEAD^", "HEAD", "demo")
        self.assertEqual(status, 0)
        self.assertIn("+   requires { yes }", out)
        self.assertIn("-   ensures size", out)
        self.assertIn("in scope: 0", self.run_tool("diff", "HEAD", "HEAD", ".")[1])

    def test_unknown_ref_and_scope(self):
        for args in [("map", "missing-ref", "."), ("map", "HEAD", "absent")]:
            self.assertEqual(self.run_tool(*args)[0], 2)


if __name__ == "__main__":
    unittest.main()
