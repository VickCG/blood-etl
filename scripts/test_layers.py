import unittest

from check_layers import check, check_boundary, check_manifests

CORE = "namespace etl\n\npub struct Plan {\n    pub input: str\n}\n"
RUNNER = "namespace etl\n\nfn run_pipeline(plan: Plan) {}\n"


def problems(path, source):
    sources = {"src/core/plan.blood": CORE, "src/runner/pipeline_run.blood": RUNNER, path: source}
    return list(check(sources))


class BloodLayerTest(unittest.TestCase):
    def test_allows_declared_dependencies(self):
        source = "namespace etl\n\nfn main(plan: Plan) { run_pipeline(plan) }\n"
        self.assertEqual([], problems("src/cli/main.blood", source))

    def test_rejects_a_dependency_in_the_wrong_direction(self):
        source = "namespace etl\n\nfn load(plan: Plan) { run_pipeline(plan) }\n"
        self.assertEqual(["src/config/load.blood: config cannot use run_pipeline from runner"],
                         problems("src/config/load.blood", source))

    def test_ignores_strings_members_and_field_names(self):
        source = '''namespace etl

fn describe(job: Plan) {
    let label = "run_pipeline(job)"
    job.run_pipeline()
}
'''
        self.assertEqual([], problems("src/config/load.blood", source))

    def test_rejects_effects_in_pure_layers(self):
        source = "namespace etl\n\nfn read() needs { std.sys.Fs } {}\n"
        self.assertIn("pure", problems("src/transforms/casts.blood", source)[0])

    def test_rejects_files_outside_a_layer(self):
        source = "namespace etl\n"
        for path in ("src/helpers.blood", "src/utils/text.blood"):
            with self.subTest(path=path):
                self.assertIn("put the file in", problems(path, source)[0])


class BloodPackageBoundaryTest(unittest.TestCase):
    def test_keeps_each_package_to_itself(self):
        sources = {
            "src/cli/main.blood": 'namespace etl\n\nfn main() { print_result("site.main") }\n',
            "site/src/main.blood": "namespace site\n\nfn main() { entry.etl.run() }\n",
        }
        self.assertEqual([], list(check_boundary(sources)))

    def test_rejects_the_cli_using_the_site(self):
        sources = {"src/cli/main.blood": "namespace etl\n\nfn main() { site.render_page([]) }\n"}
        self.assertEqual(["src/cli/main.blood: the etl and site packages cannot use each other"],
                         list(check_boundary(sources)))

    def test_rejects_the_site_using_the_cli(self):
        sources = {"site/src/main.blood": "namespace site\n\nfn main() { etl.run_usage() }\n"}
        self.assertEqual(["site/src/main.blood: the site and etl packages cannot use each other"],
                         list(check_boundary(sources)))

    def test_rejects_the_other_namespace(self):
        for path, source in (("src/cli/main.blood", "namespace site\n"),
                             ("site/src/main.blood", "namespace etl\n")):
            with self.subTest(path=path):
                self.assertIn("declare namespace", next(check_boundary({path: source})))

    def test_rejects_a_manifest_dependency_in_either_direction(self):
        manifests = {
            "package.blood": 'Dep { name: "site", source: .Path { path: "site" } }',
            "site/package.blood": 'Dep { name: "etl", source: .Path { path: ".." } }',
        }
        self.assertEqual(2, len(list(check_manifests(manifests))))


if __name__ == "__main__":
    unittest.main()
