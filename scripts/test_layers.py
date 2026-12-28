import unittest

from check_layers import check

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


if __name__ == "__main__":
    unittest.main()
