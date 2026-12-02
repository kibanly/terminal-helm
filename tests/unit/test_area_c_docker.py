# The docker tab, more cases: secrets in YAML flow mappings and in plain multi-line values,
# a daemon that does not answer in time (not "not running"), and the state line of a container
# that never exited.
import types
import unittest
from unittest import mock

from helpers import plain
import docker as dk
import docker_details as dd
import docker_logs

SECRET = "hunter2"


class FlowAndPlainSecrets(unittest.TestCase):
    def masked(self, text):
        out = dd.mask_secrets(text)
        self.assertNotIn(SECRET, out, f"{text!r} → {out!r}")
        return out

    def test_flow_mapping(self):
        self.assertEqual(self.masked("environment: {POSTGRES_PASSWORD: hunter2, USER: x}"),
                         "environment: {POSTGRES_PASSWORD: ••••, USER: x}")
        self.assertEqual(self.masked('environment: { "API_TOKEN": "hunter2" }'), 'environment: { "API_TOKEN": •••• }')
        self.assertEqual(self.masked("env: {A: 1, SECRET_KEY: 'hunter2'}"), "env: {A: 1, SECRET_KEY: ••••}")
        self.masked('labels: {traefik.http.middlewares.a.basicauth.users: "admin:hunter2"}')
        self.masked("y: {a: {TOKEN: hunter2}}")
        # a ${VAR} stays a name, its default is hidden; the braces of ${…} are not a mapping
        self.assertEqual(self.masked("x: {PASSWORD: ${P:-hunter2}, B: ${C}, TOKEN: ${T}}"),
                         "x: {PASSWORD: ${P:-••••}, B: ${C}, TOKEN: ${T}}")
        self.assertEqual(dd.mask_secrets("POSTGRES_PASSWORD: ${PG_PASS}"), "POSTGRES_PASSWORD: ${PG_PASS}")
        self.assertEqual(dd.mask_secrets('command: sh -c "echo {a: b}"'), 'command: sh -c "echo {a: b}"')

    def test_value_on_the_next_lines(self):
        out = self.masked("environment:\n  PASSWORD:\n    hunter2\n\n    more\n  USER: x")
        self.assertEqual(out.splitlines(), ["environment:", "  PASSWORD:", "    •••• (hidden)", "",
                                            "    •••• (hidden)", "  USER: x"])
        self.assertEqual(self.masked("PASSWORD:\n  # the db one\n  hunter2\nNEXT: 1"),
                         "PASSWORD:\n  # the db one\n  •••• (hidden)\nNEXT: 1")
        # what is nested below a secret-looking key is a mapping, not its value: it stays
        text = "secrets:\n  db_password:\n    file: ./db_password.txt\n  other:\n    external: true"
        self.assertEqual(dd.mask_secrets(text), text)


class DaemonNotAnswering(unittest.TestCase):
    def pane(self, had_rows):
        return types.SimpleNamespace(arch_cache={}, error="", had_rows=had_rows)

    def test_timeout_is_not_answering(self):
        """common.docker gives None when docker did not answer in time (a hung daemon, an ssh://
        context): the last rows stay and it says so · it once said "not running" and emptied the list."""
        with mock.patch.object(dk, "docker", return_value=None), \
                mock.patch.object(dk.shutil, "which", return_value="/usr/bin/docker"):
            app = self.pane(had_rows=True)
            with self.assertRaises(OSError):                     # Background keeps the last answer
                dk.Containers.read(app)
            self.assertIn("not answering", app.error)
            app = self.pane(had_rows=False)
            self.assertEqual(dk.Containers.read(app)["found"], [])
            self.assertIn("not answering", app.error)

    def test_not_installed(self):
        with mock.patch.object(dk, "docker", return_value=None), mock.patch.object(dk.shutil, "which", return_value=None):
            app = self.pane(had_rows=True)
            self.assertEqual(dk.Containers.read(app)["found"], [])
            self.assertIn("not installed", app.error)


class StateLine(unittest.TestCase):
    def state_line(self, status, code=0):
        c = {"Config": {"Image": "alpine:3", "Entrypoint": None, "Cmd": ["sleep", "1"]}, "Image": "sha256:x",
             "State": {"Status": status, "ExitCode": code, "StartedAt": "0001-01-01T00:00:00Z",
                       "FinishedAt": "0001-01-01T00:00:00Z"},
             "RestartCount": 0, "HostConfig": {"RestartPolicy": {"Name": ""}}, "Created": "2026-01-01T00:00:00Z",
             "NetworkSettings": {}, "Mounts": []}
        with mock.patch.object(dd, "docker", return_value=None):
            lines = dd.Details.details(None, c, {})
        return next(plain(l) for l in lines if "State" in plain(l))

    def test_exit_code_only_once_it_exited(self):
        self.assertNotIn("exit code", self.state_line("paused"))
        self.assertNotIn("exit code", self.state_line("created"))
        self.assertNotIn("exit code", self.state_line("running"))
        self.assertIn("exit code 3", self.state_line("exited", 3))
        self.assertIn("exit code 1", self.state_line("restarting", 1))



class LogOrder(unittest.TestCase):
    def test_a_line_that_fails_keeps_its_place(self):
        """A line whose reading raises (or that has no stamp) once sorted to the top of the log."""
        def entry(raw):
            if "boom" in raw:
                raise ValueError("no format")
            return docker_logs.Logs.entry(raw)
        lines = ["2026-01-01T00:00:02Z second", "2026-01-01T00:00:03.5Z boom third",
                 "2026-01-01T00:00:01.25Z first", "no stamp, after first", "2026-01-01T00:00:04Z fourth"]
        got = [e[3] for e in docker_logs.in_order(lines, entry)]
        self.assertEqual(got, ["first", "no stamp, after first", "second", "boom third", "fourth"])


if __name__ == "__main__":
    unittest.main()
