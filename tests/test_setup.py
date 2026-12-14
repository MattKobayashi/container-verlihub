"""Unit tests for scripts/setup.py."""

import importlib.util
import io
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SETUP_PATH = REPO_ROOT / "scripts" / "setup.py"

SPEC = importlib.util.spec_from_file_location("verlihub_setup", SETUP_PATH)
assert SPEC is not None
assert SPEC.loader is not None
setup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setup)


class FakeDBError(Exception):
    """Fake database error matching mysql.connector.Error."""


class FakeCursor:
    """Records executed SQL statements and optional failure behavior."""

    def __init__(self, executed, fail_on=None):
        self.executed = executed
        self.fail_on = fail_on

    def execute(self, query, params=None):
        if self.fail_on and self.fail_on in query:
            raise FakeDBError("simulated query error")
        self.executed.append((query, params))


class FakeConnection:
    """Fake DB connection recording queries, commits, and close."""

    def __init__(self, fail_on=None):
        self.executed = []
        self.commits = 0
        self.closed = False
        self.fail_on = fail_on

    def cursor(self):
        return FakeCursor(self.executed, fail_on=self.fail_on)

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True


class FakeConnector:
    """Fake mysql.connector module."""

    Error = FakeDBError

    def __init__(self, connection=None, fail_connect=False):
        self.connection = connection or FakeConnection()
        self.fail_connect = fail_connect
        self.connect_kwargs = None

    def connect(self, **kwargs):
        self.connect_kwargs = kwargs
        if self.fail_connect:
            raise FakeDBError("connection refused")
        return self.connection


class SplitHostPortTests(unittest.TestCase):
    """Tests for split_host_port."""

    def test_hostname_without_port_uses_default(self):
        self.assertEqual(
            setup.split_host_port("verlihub_mysql"), ("verlihub_mysql", 3306)
        )

    def test_hostname_with_numeric_port(self):
        self.assertEqual(
            setup.split_host_port("db.internal:3307"), ("db.internal", 3307)
        )

    def test_hostname_with_non_numeric_port_falls_back(self):
        self.assertEqual(
            setup.split_host_port("db.internal:abc"), ("db.internal:abc", 3306)
        )

    def test_bracketed_ipv6_with_port(self):
        self.assertEqual(setup.split_host_port("[::1]:3308"), ("::1", 3308))

    def test_unbracketed_ipv6_without_port(self):
        self.assertEqual(setup.split_host_port("2001:db8::1"), ("2001:db8::1", 3306))


class CopyDefaultConfigsTests(unittest.TestCase):
    """Tests for copy_default_configs."""

    def test_copies_missing_files_and_preserves_existing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "src"
            dst = Path(tmpdir) / "dst"
            (src / "ru").mkdir(parents=True)
            (src / "motd").write_text("default motd\n", encoding="utf-8")
            (src / "rules").write_text("default rules\n", encoding="utf-8")
            (src / "ru" / "help_usr").write_text("russian help\n", encoding="utf-8")

            dst.mkdir()
            (dst / "motd").write_text("custom motd\n", encoding="utf-8")

            setup.copy_default_configs(str(src), str(dst))

            self.assertEqual(
                (dst / "motd").read_text(encoding="utf-8"), "custom motd\n"
            )
            self.assertEqual(
                (dst / "rules").read_text(encoding="utf-8"), "default rules\n"
            )
            self.assertEqual(
                (dst / "ru" / "help_usr").read_text(encoding="utf-8"), "russian help\n"
            )

    def test_missing_source_directory_is_noop(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "does-not-exist"
            dst = Path(tmpdir) / "dst"
            setup.copy_default_configs(str(missing), str(dst))
            self.assertFalse(dst.exists())


class ExecuteQueryTests(unittest.TestCase):
    """Tests for execute_query."""

    def test_executes_and_commits_with_params(self):
        conn = FakeConnection()
        buf = io.StringIO()
        with redirect_stdout(buf):
            setup.execute_query(conn, "SELECT %s", ("ok",), error_cls=FakeDBError)
        self.assertEqual(conn.executed, [("SELECT %s", ("ok",))])
        self.assertEqual(conn.commits, 1)
        self.assertIn("Query executed successfully", buf.getvalue())

    def test_handles_database_error(self):
        conn = FakeConnection(fail_on="BAD")
        buf = io.StringIO()
        with redirect_stdout(buf):
            setup.execute_query(conn, "BAD SQL", error_cls=FakeDBError)
        self.assertEqual(conn.commits, 0)
        self.assertIn("simulated query error", buf.getvalue())


class MainInitializationTests(unittest.TestCase):
    """Tests for main() environment parsing, DB queries, and generated files."""

    def _create_secrets(
        self,
        secrets_dir: Path,
        mysql_pw: str | None = "sqlpw\n",
        master_pw: str | None = "hubpw\n",
    ) -> None:
        if mysql_pw is not None:
            (secrets_dir / "VH_MYSQL_PASSWORD").write_text(mysql_pw, encoding="utf-8")
        if master_pw is not None:
            (secrets_dir / "VH_HUB_MASTER_PASSWORD").write_text(
                master_pw, encoding="utf-8"
            )

    def test_minimal_required_env_uses_defaults_and_writes_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            secrets_dir = base / "secrets"
            secrets_dir.mkdir()
            self._create_secrets(secrets_dir, "  secret_sql\n", "secret_master\n")

            default_sql = base / "default_reglist.sql"
            default_sql.write_text(
                "INSERT IGNORE INTO reglist (nick) VALUES ('pinger');",
                encoding="utf-8",
            )
            default_cfg = base / "default_cfg"
            default_cfg.mkdir()
            (default_cfg / "faq").write_text("FAQ content\n", encoding="utf-8")

            hub_cfg = base / "hub_cfg"
            env_file = base / "verlihub.env"
            connector = FakeConnector()

            env = {
                "VH_MYSQL_DB_HOST": "db.local:3307",
                "VH_HUB_HOST": "hub.example.org",
                "VH_HUB_MASTER_NAME": "AdminNick",
                "VH_HUB_CONFIG_DIR": f"{hub_cfg}///",
            }

            with redirect_stdout(io.StringIO()):
                setup.main(
                    env=env,
                    secrets_dir=str(secrets_dir),
                    default_reglist_path=str(default_sql),
                    default_config_dir=str(default_cfg),
                    env_file_path=str(env_file),
                    connector=connector,
                )

            self.assertEqual(
                connector.connect_kwargs,
                {
                    "host": "db.local",
                    "port": 3307,
                    "user": "verlihub",
                    "passwd": "secret_sql",
                    "database": "verlihub",
                    "charset": "utf8mb4",
                    "collation": "utf8mb4_general_ci",
                },
            )
            self.assertTrue(connector.connection.closed)

            queries_by_param = [
                (query, params) for query, params in connector.connection.executed
            ]
            # Default port is 4111 so hub_host includes :4111
            self.assertTrue(
                any(
                    "'hub_host'" in q and p == ("hub.example.org:4111",)
                    for q, p in queries_by_param
                )
            )
            self.assertTrue(
                any(
                    "'listen_port'" in q and p == ("4111",) for q, p in queries_by_param
                )
            )
            self.assertTrue(
                any(
                    "'hub_name'" in q and p == ("Verlihub",)
                    for q, p in queries_by_param
                )
            )
            self.assertTrue(
                any(
                    "'tls_cert_host'" in q
                    and "INSERT IGNORE" in q
                    and p == ("hub.example.org",)
                    for q, p in queries_by_param
                )
            )
            self.assertTrue(
                any(
                    "INSERT IGNORE INTO reglist" in q
                    and p == ("AdminNick", "secret_master")
                    for q, p in queries_by_param
                )
            )
            self.assertTrue(any("VALUES ('pinger')" in q for q, _ in queries_by_param))

            self.assertEqual(
                (hub_cfg / "faq").read_text(encoding="utf-8"), "FAQ content\n"
            )
            self.assertEqual(
                (hub_cfg / "dbconfig").read_text(encoding="utf-8"),
                (
                    "db_host = db.local:3307\n"
                    "db_data = verlihub\n"
                    "db_user = verlihub\n"
                    "db_pass = secret_sql\n"
                    "db_charset = utf8mb4\n"
                ),
            )
            self.assertEqual(stat.S_IMODE((hub_cfg / "dbconfig").stat().st_mode), 0o600)
            self.assertEqual(
                env_file.read_text(encoding="utf-8"),
                f"VERLIHUB_CFG={hub_cfg}\n",
            )

    def test_port_411_omits_port_suffix_from_hub_host(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            secrets_dir = base / "secrets"
            secrets_dir.mkdir()
            self._create_secrets(secrets_dir)
            default_sql = base / "default_reglist.sql"
            default_sql.write_text("SELECT 1;", encoding="utf-8")

            connector = FakeConnector()
            env = {
                "VH_MYSQL_DB_HOST": "verlihub_mysql",
                "VH_HUB_HOST": "verlihub",
                "VH_HUB_PORT": "411",
                "VH_HUB_NAME": "Verlihub Test",
                "VH_HUB_MASTER_NAME": "MattK",
                "VH_HUB_CONFIG_DIR": str(base / "cfg"),
            }

            with redirect_stdout(io.StringIO()):
                setup.main(
                    env=env,
                    secrets_dir=str(secrets_dir),
                    default_reglist_path=str(default_sql),
                    default_config_dir=str(base / "missing_cfg"),
                    env_file_path=str(base / "verlihub.env"),
                    connector=connector,
                )

            self.assertTrue(
                any(
                    "'hub_host'" in q and p == ("verlihub",)
                    for q, p in connector.connection.executed
                )
            )
            self.assertTrue(
                any(
                    "'hub_name'" in q and p == ("Verlihub Test",)
                    for q, p in connector.connection.executed
                )
            )

    def test_missing_required_env_exits_with_1(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            secrets_dir = Path(tmpdir)
            self._create_secrets(secrets_dir)
            buf = io.StringIO()
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                setup.main(
                    env={"VH_MYSQL_DB_HOST": "db"},
                    secrets_dir=str(secrets_dir),
                    connector=FakeConnector(),
                )
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("One or more environment variables not set.", buf.getvalue())

    def test_missing_mysql_secret_exits_with_1(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            secrets_dir = Path(tmpdir)
            self._create_secrets(secrets_dir, mysql_pw=None, master_pw="pw")
            buf = io.StringIO()
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                setup.main(
                    env={
                        "VH_MYSQL_DB_HOST": "db",
                        "VH_HUB_HOST": "hub",
                        "VH_HUB_MASTER_NAME": "op",
                    },
                    secrets_dir=str(secrets_dir),
                    connector=FakeConnector(),
                )
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("VH_MYSQL_PASSWORD secret not found.", buf.getvalue())

    def test_missing_master_secret_exits_with_1(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            secrets_dir = Path(tmpdir)
            self._create_secrets(secrets_dir, mysql_pw="pw", master_pw=None)
            buf = io.StringIO()
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                setup.main(
                    env={
                        "VH_MYSQL_DB_HOST": "db",
                        "VH_HUB_HOST": "hub",
                        "VH_HUB_MASTER_NAME": "op",
                    },
                    secrets_dir=str(secrets_dir),
                    connector=FakeConnector(),
                )
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("VH_HUB_MASTER_PASSWORD secret not found.", buf.getvalue())

    def test_database_connection_error_exits_with_1(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            secrets_dir = Path(tmpdir)
            self._create_secrets(secrets_dir)
            buf = io.StringIO()
            with redirect_stdout(buf), self.assertRaises(SystemExit) as ctx:
                setup.main(
                    env={
                        "VH_MYSQL_DB_HOST": "db",
                        "VH_HUB_HOST": "hub",
                        "VH_HUB_MASTER_NAME": "op",
                    },
                    secrets_dir=str(secrets_dir),
                    connector=FakeConnector(fail_connect=True),
                )
            self.assertEqual(ctx.exception.code, 1)
            self.assertIn("connection refused", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
