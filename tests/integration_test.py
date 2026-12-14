"""Integration tests for the running Verlihub Docker Compose stack."""

import re
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE_PATH = REPO_ROOT / "Dockerfile"
MYSQL_SECRET_PATH = REPO_ROOT / "secrets" / "VH_MYSQL_PASSWORD"


def run_cmd(args, check=True):
    """Runs a subprocess command and returns its CompletedProcess."""
    return subprocess.run(
        args,
        cwd=REPO_ROOT,
        check=check,
        capture_output=True,
        text=True,
    )


def expected_verlihub_version():
    """Extracts VERLIHUB_VERSION from Dockerfile."""
    dockerfile = DOCKERFILE_PATH.read_text(encoding="utf-8")
    match = re.search(r'^ARG VERLIHUB_VERSION="([^"]+)"', dockerfile, re.MULTILINE)
    assert match, "VERLIHUB_VERSION ARG not found in Dockerfile"
    return match.group(1)


def wait_for_nmdc_banner(host="127.0.0.1", port=411, timeout=60):
    """Polls until Verlihub accepts a plain NMDC connection and sends $Lock."""
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=5) as sock:
                sock.settimeout(5)
                data = sock.recv(4096)
                if b"$Lock " in data:
                    return data
                last_error = f"Unexpected banner: {data!r}"
        except OSError as exc:
            last_error = str(exc)
        time.sleep(1)
    raise AssertionError(f"Timed out waiting for NMDC banner: {last_error}")


def fetch_tls_nmdc_banner(host="127.0.0.1", port=411):
    """Connects over TLS to Verlihub on the shared NMDC port and reads $Lock."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with (
        socket.create_connection((host, port), timeout=5) as raw_sock,
        ctx.wrap_socket(raw_sock, server_hostname="verlihub") as tls_sock,
    ):
        tls_sock.settimeout(5)
        return tls_sock.recv(4096)


def query_mariadb(sql):
    """Executes a MariaDB query inside the verlihub_mysql container."""
    mysql_pw = MYSQL_SECRET_PATH.read_text(encoding="utf-8").strip()
    result = run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub_mysql",
            "mariadb",
            "-uverlihub",
            f"-p{mysql_pw}",
            "-N",
            "-B",
            "verlihub",
            "-e",
            sql,
        ]
    )
    return result.stdout.strip()


def assert_clean_logs():
    """Checks verlihub container logs for s6 deprecation or setup.py errors."""
    logs = run_cmd(["docker", "compose", "logs", "verlihub"]).stdout
    for forbidden in (
        "warning: defining user bundles",
        "The error",
        "An error occurred",
    ):
        assert forbidden not in logs, f"Found {forbidden!r} in verlihub logs:\n{logs}"


def main():
    version = expected_verlihub_version()

    # 1. Wait for plain NMDC handshake
    plain_banner = wait_for_nmdc_banner()
    assert f"Pk=Verlihub {version}|".encode() in plain_banner, (
        f"Expected Verlihub {version} in plain banner, got {plain_banner!r}"
    )

    # 2. Verify TLS NMDC handshake on the same port and certificate SAN
    tls_banner = fetch_tls_nmdc_banner()
    assert (
        b"$Lock " in tls_banner and f"Pk=Verlihub {version}|".encode() in tls_banner
    ), f"Expected Verlihub {version} in TLS banner, got {tls_banner!r}"
    cert_text = run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub",
            "openssl",
            "x509",
            "-in",
            "/opt/verlihub/.config/verlihub/hub.crt",
            "-noout",
            "-text",
        ]
    ).stdout
    assert "DNS:verlihub" in cert_text, (
        f"Expected DNS:verlihub SAN in cert:\n{cert_text}"
    )

    # 3. Verify binary version, shared library resolution, and non-root execution
    ver_out = run_cmd(
        ["docker", "compose", "exec", "-T", "verlihub", "verlihub", "--version"]
    ).stdout
    assert f"Verlihub: {version}" in ver_out, f"Unexpected version output:\n{ver_out}"

    ldd_out = run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub",
            "ldd",
            "/usr/local/bin/verlihub",
            "/usr/local/lib/libverlihub.so",
        ]
    ).stdout
    assert "not found" not in ldd_out, f"Unresolved shared libraries:\n{ldd_out}"

    proc_owner_script = (
        "import os, pwd\n"
        "uid = pwd.getpwnam('verlihub').pw_uid\n"
        "found = []\n"
        "for pid in os.listdir('/proc'):\n"
        "    if not pid.isdigit():\n"
        "        continue\n"
        "    try:\n"
        "        with open(f'/proc/{pid}/comm', encoding='utf-8') as f:\n"
        "            comm = f.read().strip()\n"
        "        if comm == 'verlihub':\n"
        "            with open(f'/proc/{pid}/status', encoding='utf-8') as f:\n"
        "                for line in f:\n"
        "                    if line.startswith('Uid:'):\n"
        "                        found.append((pid, int(line.split()[1]) == uid))\n"
        "    except OSError:\n"
        "        pass\n"
        "assert found, 'verlihub process not found in /proc'\n"
        "assert all(ok for _, ok in found), f'verlihub not running as verlihub uid: {found}'\n"
    )
    run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub",
            "python3",
            "-c",
            proc_owner_script,
        ]
    )

    # 4. Verify database initialization (SetupList and reglist)
    setup_rows = dict(
        line.split("\t", 1)
        for line in query_mariadb(
            "SELECT var, val FROM SetupList WHERE file='config' "
            "AND var IN ('hub_host','listen_port','hub_name','tls_cert_host');"
        ).splitlines()
    )
    assert setup_rows == {
        "hub_host": "verlihub",
        "listen_port": "411",
        "hub_name": "Verlihub Test",
        "tls_cert_host": "verlihub",
    }, f"Unexpected SetupList rows: {setup_rows}"

    reg_rows = dict(
        line.split("\t", 1)
        for line in query_mariadb("SELECT nick, class FROM reglist;").splitlines()
    )
    for nick, expected_class in (
        ("MattK", "10"),
        ("pinger", "-1"),
        ("TEPinger", "-1"),
        ("PWiAM_Pinger", "-1"),
    ):
        assert reg_rows.get(nick) == expected_class, (
            f"Expected {nick} class={expected_class} in reglist, got {reg_rows}"
        )

    assert_clean_logs()

    # 5. Verify restart persistence (TLS cert, custom config files, INSERT IGNORE DB rows)
    fingerprint_before = run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub",
            "openssl",
            "x509",
            "-in",
            "/opt/verlihub/.config/verlihub/hub.crt",
            "-noout",
            "-fingerprint",
            "-sha256",
        ]
    ).stdout.strip()

    custom_motd = "Custom MOTD preserved across restart"
    run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "-u",
            "verlihub",
            "verlihub",
            "sh",
            "-c",
            f"printf '%s\\n' '{custom_motd}' > /opt/verlihub/.config/verlihub/motd",
        ]
    )
    query_mariadb(
        "UPDATE SetupList SET val='custom.example.org' "
        "WHERE file='config' AND var='tls_cert_host';"
    )

    run_cmd(["docker", "compose", "restart", "verlihub"])
    wait_for_nmdc_banner()
    tls_banner_after = fetch_tls_nmdc_banner()
    assert b"$Lock " in tls_banner_after

    fingerprint_after = run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub",
            "openssl",
            "x509",
            "-in",
            "/opt/verlihub/.config/verlihub/hub.crt",
            "-noout",
            "-fingerprint",
            "-sha256",
        ]
    ).stdout.strip()
    assert fingerprint_before == fingerprint_after, (
        f"TLS certificate regenerated on restart: {fingerprint_before} != {fingerprint_after}"
    )

    motd_after = run_cmd(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "verlihub",
            "cat",
            "/opt/verlihub/.config/verlihub/motd",
        ]
    ).stdout.strip()
    assert motd_after == custom_motd, f"Custom motd overwritten: {motd_after!r}"

    tls_cert_host_after = query_mariadb(
        "SELECT val FROM SetupList WHERE file='config' AND var='tls_cert_host';"
    )
    assert tls_cert_host_after == "custom.example.org", (
        f"tls_cert_host was overwritten on restart: {tls_cert_host_after!r}"
    )

    assert_clean_logs()
    print("All integration checks passed.")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as err:
        print(f"Integration test failed: {err}", file=sys.stderr)
        sys.exit(1)
