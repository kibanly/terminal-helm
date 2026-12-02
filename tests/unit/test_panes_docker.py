# The docker tab: secrets never reach the screen (mask_secrets, hide_args, hide_inline, to_yaml),
# compose's own error is shown, and docker runs without a terminal (an ssh:// context cannot ask).
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import plain
import common
import docker_details as dd

SECRET = "hunter2"


class MaskSecrets(unittest.TestCase):
    def masked(self, text):
        out = dd.mask_secrets(text)
        self.assertNotIn(SECRET, out, f"{text!r} → {out!r}")
        return out

    def test_plain_values(self):
        self.assertEqual(self.masked("POSTGRES_PASSWORD: hunter2"), "POSTGRES_PASSWORD: •••• (hidden)")
        self.assertEqual(self.masked("  - DB_PASSWORD=hunter2"), "  - DB_PASSWORD=•••• (hidden)")
        self.assertEqual(self.masked('  - "API_TOKEN=hunter2"'), '  - "API_TOKEN=•••• (hidden)"')
        self.assertEqual(self.masked("ENV API_KEY hunter2"), "ENV API_KEY •••• (hidden)")
        self.masked("ENV A=1 API_KEY=hunter2 B=2")
        self.masked("ARG SECRET=hunter2")
        self.assertEqual(dd.mask_secrets("  PORT: 5432"), "  PORT: 5432")
        self.assertEqual(dd.mask_secrets("PASSWORD: ''"), "PASSWORD: ''")      # empty: nothing to hide

    def test_bare_references_stay(self):
        for line in ("POSTGRES_PASSWORD: ${PG_PASS}", "POSTGRES_PASSWORD: $PG_PASS", "  - DB_PASSWORD=${X}",
                     'API_TOKEN: "${T}"', "ARG SECRET=$X"):
            self.assertEqual(dd.mask_secrets(line), line)

    def test_defaults_are_hidden(self):
        # every form of ${VAR<op>value}: the value is written in the file (often the password itself)
        for op in (":-", "-", ":=", "=", ":?", "?", ":+", "+"):
            out = self.masked(f"POSTGRES_PASSWORD: ${{PG_PASS{op}hunter2}}")
            self.assertEqual(out, f"POSTGRES_PASSWORD: ${{PG_PASS{op}••••}}")
        self.assertEqual(self.masked("  - DB_PASSWORD=${X:-hunter2}"), "  - DB_PASSWORD=${X:-••••}")
        self.assertEqual(self.masked('  - "DB_PASSWORD=${X:-hunter2}"'), '  - "DB_PASSWORD=${X:-••••}"')
        self.assertEqual(self.masked('API_TOKEN: "${T-hunter2}"'), 'API_TOKEN: "${T-••••}"')
        self.assertEqual(self.masked("ENV API_KEY ${K:-hunter2}"), "ENV API_KEY ${K:-••••}")
        self.masked("SECRET: ${S:?hunter2 is missing}")
        self.masked("ENV A=1 API_KEY=${K:-hunter2} B=2")
        self.masked("ENV A=1 API_KEY=${K:-hunter 2} B=2")
        self.masked("SECRET: prefix${S}hunter2")           # not only a name: hidden whole

    def test_pairs_inside_a_line(self):
        out = self.masked("RUN ./configure API_KEY=hunter2 NAME=x")
        self.assertIn("NAME=x", out)
        out = self.masked("RUN ./configure API_KEY=${K:-hunter2} NAME=x")
        self.assertIn("NAME=x", out)

    def test_exec_form_and_commands(self):
        self.assertEqual(self.masked('    command: ["--password=hunter2"]'), '    command: ["--password=••••"]')
        self.assertEqual(self.masked('    command: ["--password=${P:-hunter2}"]'), '    command: ["--password=••••"]')
        self.assertEqual(self.masked('test: ["CMD", "redis-cli", "-a", "hunter2", "ping"]'),
                         'test: ["CMD", "redis-cli", "-a", "••••", "ping"]')
        self.masked("command: redis-server --requirepass ${R:-hunter2}")
        self.masked("command: mysqladmin ping -phunter2")
        self.masked("DATABASE_URL: postgres://app:hunter2@db:5432/app")

    def test_block_values(self):
        out = self.masked("PRIVATE_KEY: |\n  -----BEGIN\n  hunter2\nNEXT: 1")
        self.assertEqual(out.splitlines()[-1], "NEXT: 1")


class HideArgs(unittest.TestCase):
    def test_args(self):
        self.assertEqual(dd.hide_args(["--password=hunter2", "--token", "hunter2", "TOKEN=x", "run"]),
                         ["--password=••••", "--token", "••••", "TOKEN=••••", "run"])
        self.assertEqual(dd.hide_args(["--password=${P:-hunter2}"]), ["--password=••••"])
        self.assertEqual(dd.hide_args(["redis-cli", "-a", "hunter2", "ping"]), ["redis-cli", "-a", "••••", "ping"])
        self.assertEqual(dd.hide_args(["mysqladmin", "ping", "-phunter2"]), ["mysqladmin", "ping", "-p••••"])
        self.assertEqual(dd.hide_args(["curl", "-u", "me:hunter2", "http://x"]), ["curl", "-u", "me:••••", "http://x"])
        self.assertEqual(dd.hide_args(["sh", "-c", "redis-server --requirepass hunter2"]),
                         ["sh", "-c", "redis-server --requirepass ••••"])
        self.assertEqual(dd.hide_args(["nginx", "-g", "daemon off;"]), ["nginx", "-g", "daemon off;"])
        self.assertEqual(dd.hide_args(["--no-password", "x"]), ["--no-password", "x"])

    def test_inline(self):
        self.assertEqual(dd.hide_inline("postgres://u:hunter2@h/db"), "postgres://u:••••@h/db")
        self.assertEqual(dd.hide_inline("JAVA_OPTS=-Ddb.password=hunter2 -Xmx1g"), "JAVA_OPTS=-Ddb.password=•••• -Xmx1g")
        self.assertEqual(dd.hide_inline('["--token=hunter2"]'), '["--token=••••"]')    # quote and bracket stay
        self.assertEqual(dd.hide_inline("mongosh -p hunter2"), "mongosh -p ••••")
        self.assertEqual(dd.hide_inline("plain text"), "plain text")
        self.assertEqual(dd.hide_inline(dd.hide_inline("--password=x")), "--password=••••")   # twice: the same

    def test_inline_quoted(self):
        """A quoted value goes as a whole, quotes and all (it once showed: the value started with a quote)."""
        self.assertEqual(dd.hide_inline('redis-server --requirepass "s3cr3t"'), "redis-server --requirepass ••••")
        self.assertEqual(dd.hide_inline('app --token="abc"'), "app --token=••••")
        self.assertEqual(dd.hide_inline('app --db-password "a b c"'), "app --db-password ••••")
        self.assertEqual(dd.hide_inline("app --secret='abc' --port 1"), "app --secret=•••• --port 1")
        self.assertEqual(dd.hide_inline('curl --user bob:"pw" https://x'), "curl --user bob:•••• https://x")
        self.assertEqual(dd.hide_inline('JAVA_OPTS=-Ddb.password="a b" -Xmx1g'), "JAVA_OPTS=-Ddb.password=•••• -Xmx1g")
        self.assertEqual(dd.mask_secrets('command: redis-server --requirepass "s3cr3t"'),
                         "command: redis-server --requirepass ••••")
        self.assertEqual(dd.hide_args(["sh", "-c", 'redis-server --requirepass "s3cr3t"']),
                         ["sh", "-c", "redis-server --requirepass ••••"])


class ToYaml(unittest.TestCase):
    def test_service(self):
        cfg = {"db": {"image": "postgres:16", "environment": {"POSTGRES_PASSWORD": SECRET, "POSTGRES_DB": "app",
                                                              "DATABASE_URL": f"postgres://a:{SECRET}@db/app",
                                                              "EMPTY": None},
                      "command": ["redis-server", "--requirepass", SECRET],
                      "healthcheck": {"test": ["CMD", "redis-cli", "-a", SECRET, "ping"]},
                      "ports": [{"target": 5432, "published": "5432"}], "read_only": True}}
        text = "\n".join(dd.to_yaml(cfg))
        self.assertNotIn(SECRET, text)
        self.assertIn("POSTGRES_PASSWORD: •••• (hidden)", text)
        self.assertIn("POSTGRES_DB: app", text)
        self.assertIn("EMPTY: null", text)
        self.assertIn("read_only: true", text)
        self.assertIn("- target: 5432", text)
        self.assertIn("published: 5432", text)


class ComposeError(unittest.TestCase):
    def test_first_error_line(self):
        err = ('time="2026-01-01T00:00:00Z" level=warning msg="the attribute `version` is obsolete"\n'
               "env file /srv/app/.env not found: stat /srv/app/.env: no such file or directory\n")
        self.assertEqual(dd.compose_error(err), "env file /srv/app/.env not found: stat /srv/app/.env: no such file or directory")
        self.assertEqual(dd.compose_error('level=error msg="bad url postgres://u:hunter2@h"'), "bad url postgres://u:••••@h")
        self.assertEqual(dd.compose_error(""), "")


class ShowText(unittest.TestCase):
    def test_without_bat(self):
        with mock.patch.object(dd, "bat_lines", return_value=None):
            self.assertEqual([plain(l) for l in dd.show_text("a\nb", "yaml", 80)], ["   1 a", "   2 b"])


class NoTerminal(unittest.TestCase):
    def test_env(self):
        with mock.patch.dict(os.environ, {"DISPLAY": ":0", "SSH_ASKPASS_REQUIRE": "force"}):
            env = common.quiet_env()
        self.assertEqual(env["SSH_ASKPASS_REQUIRE"], "never")
        self.assertNotIn("DISPLAY", env)

    def test_no_controlling_terminal(self):
        """What ssh would do to ask: open /dev/tty · it must fail (no controlling terminal)."""
        code = "import os\ntry:\n    os.open('/dev/tty', os.O_RDWR)\n    print('tty')\nexcept OSError:\n    print('none')"
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10, **common.no_tty())
        self.assertEqual(res.stdout.strip(), "none")

    def test_docker_missing_or_slow(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"PATH": d}):
                self.assertIsNone(common.docker("version"))            # not installed
            fake = os.path.join(d, "docker")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\nsleep 30 &\nwait\n")             # hangs, with a child of its own
            os.chmod(fake, 0o755)
            with mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ.get("PATH", "")}):
                self.assertIsNone(common.docker("ps", timeout=0.5))   # no answer in time: None, group killed


if __name__ == "__main__":
    unittest.main()
