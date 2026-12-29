"""Offline parity checks for the panel and the generated Clash script."""

import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

CHECK = """
const profiles = JSON.parse(require("fs").readFileSync(0, "utf8"));
const results = profiles.map(config => {
    const p = plan(config, LOCAL_FLAGS);
    const first = main(config, "test");
    const snapshot = JSON.stringify(first);
    if (JSON.stringify(main(first, "test")) !== snapshot) throw Error("main is not idempotent");
    return [{rules: p.extra, groups: p.added, chosen: p.chosen,
             conflict: p.conflict, directConflict: p.directConflict}, first];
});
process.stdout.write(JSON.stringify(results));
"""


def profile(*names, provider=False):
    links = {"use": ["pool"]} if provider else {"proxies": ["sample"]}
    return {
        "proxies": [] if provider else [{"name": "sample", "type": "vless"}],
        "proxy-providers": {"pool": {}} if provider else {},
        "proxy-groups": [{"name": name, "type": "select", **links} for name in names],
        "rules": ["MATCH,DIRECT"],
    }


class RouteTests(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("node"), "Install Node.js to compare the JavaScript and Python planners"
    )
    def test_generated_routes(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ, {key: tmp for key in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "CODEX_HOME")}
            ),
            patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "src"), *sys.path]),
        ):
            import panel

            cases = {
                "alias": (profile("Other", "Chat-GPT"), "Chat-GPT"),
                "provider": (profile("Proxy", provider=True), "Proxy"),
                "ambiguous": (profile("East", "West"), ""),
                "reserved proxy": (profile(panel.LA, "Proxy"), "Proxy"),
                "reserved direct": (profile(panel.SC, "Proxy"), "Proxy"),
            }
            sets = [panel.group_record("Test", ["DOMAIN-SUFFIX,example.org", "IP-CIDR,192.0.2.1/32"])]
            entries = panel.merged_sites(sets)
            data = json.dumps([c for c, _ in cases.values()]).encode()
            for bits in itertools.product((False, True), repeat=3):
                flags = dict(zip(panel.KEYS, bits))
                source = panel.script(flags, sets).decode() + "\n" + CHECK
                results = json.loads(
                    subprocess.check_output(
                        ["node", "-e", source],
                        input=data,
                        timeout=10,
                        env={
                            k: v for k, v in os.environ.items() if k not in ("NODE_OPTIONS", "NODE_PATH")
                        },
                    )
                )
                self.assertEqual(len(results), len(cases))
                for (key, (cfg, choice)), (plan, actual) in zip(cases.items(), results):
                    with self.subTest(profile=key, flags=flags):
                        expected = panel.plan_routes(cfg, flags, entries)
                        self.assertEqual(expected["chosen"], choice)
                        self.assertEqual(plan, expected)
                        self.assertEqual(
                            actual,
                            {
                                **cfg,
                                "rules": expected["rules"] + cfg["rules"],
                                "proxy-groups": cfg["proxy-groups"] + expected["groups"],
                            },
                        )


if __name__ == "__main__":
    unittest.main()
