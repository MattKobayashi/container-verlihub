#!/usr/bin/env python3
"""Script for initialising the Verlihub server."""

import os
import shutil
import sys

try:
    import mysql.connector  # type: ignore[import-not-found]
    from mysql.connector import Error  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    mysql = None
    Error = Exception


def execute_query(query_connection, query, params=None, error_cls=Error):
    """Executes a query on the database."""
    cursor = query_connection.cursor()
    try:
        cursor.execute(query, params)
        query_connection.commit()
        print("Query executed successfully")
    except error_cls as e:
        print(f"The error '{e}' occurred")


def split_host_port(host_value):
    """Splits optional port from host[:port] for mysql-connector."""
    if host_value.startswith("[") and "]:" in host_value:
        host_part, port_part = host_value.rsplit(":", 1)
        if port_part.isdigit():
            return host_part[1:-1], int(port_part)
    elif host_value.count(":") == 1:
        host_part, port_part = host_value.split(":", 1)
        if port_part.isdigit():
            return host_part, int(port_part)
    return host_value, 3306


def copy_default_configs(src_dir, dst_dir):
    """Copies missing default Verlihub config/help files into config dir."""
    if not os.path.isdir(src_dir):
        return
    for root, _, files in os.walk(src_dir):
        rel_root = os.path.relpath(root, src_dir)
        target_root = dst_dir if rel_root == "." else os.path.join(dst_dir, rel_root)
        os.makedirs(target_root, exist_ok=True)
        for name in files:
            src_file = os.path.join(root, name)
            dst_file = os.path.join(target_root, name)
            if not os.path.exists(dst_file):
                shutil.copy2(src_file, dst_file)


def read_file_stripped(directory, filename):
    """Reads and strips a UTF-8 file from directory."""
    file_path = os.path.join(directory, filename)
    with open(file_path, "r", encoding="utf-8") as file:
        return file.read().strip()


def main(
    env=None,
    secrets_dir="/run/secrets",
    default_reglist_path="/usr/local/share/verlihub/sql/default_reglist.sql",
    default_config_dir="/usr/local/share/verlihub/config",
    env_file_path="/opt/verlihub/verlihub.env",
    connector=None,
):
    """Initialises the Verlihub database and configuration files."""
    if env is None:
        env = os.environ
    if connector is None:
        if mysql is None:
            print("mysql-connector-python is not installed.")
            sys.exit(1)
        connector = mysql.connector

    db_error = getattr(connector, "Error", Error)

    # Get the configuration from environment variables and secrets
    try:
        mysql_db_host = env["VH_MYSQL_DB_HOST"]
        mysql_db_name = env.get("VH_MYSQL_DB_NAME", "verlihub")
        mysql_user = env.get("VH_MYSQL_USER", "verlihub")
        try:
            mysql_password = read_file_stripped(secrets_dir, "VH_MYSQL_PASSWORD")
        except FileNotFoundError:
            print("VH_MYSQL_PASSWORD secret not found.")
            sys.exit(1)
        hub_config_dir = (
            env.get("VH_HUB_CONFIG_DIR", "/opt/verlihub/.config/verlihub").rstrip("/")
            or "/"
        )
        hub_host = env["VH_HUB_HOST"]
        hub_port = env.get("VH_HUB_PORT", "4111")
        hub_name = env.get("VH_HUB_NAME", "Verlihub")
        hub_master_name = env["VH_HUB_MASTER_NAME"]
        try:
            hub_master_password = read_file_stripped(
                secrets_dir, "VH_HUB_MASTER_PASSWORD"
            )
        except FileNotFoundError:
            print("VH_HUB_MASTER_PASSWORD secret not found.")
            sys.exit(1)
    except KeyError:
        print("One or more environment variables not set.")
        sys.exit(1)

    mysql_host, mysql_port = split_host_port(mysql_db_host)

    # Connect to the MySQL database
    try:
        connection = connector.connect(
            host=mysql_host,
            port=mysql_port,
            user=mysql_user,
            passwd=mysql_password,
            database=mysql_db_name,
            charset="utf8mb4",
            collation="utf8mb4_general_ci",
        )
        print("Connection to MySQL DB successful")
    except db_error as e:
        print(f"The error '{e}' occurred")
        sys.exit(1)

    hub_host_val = hub_host if str(hub_port) == "411" else f"{hub_host}:{hub_port}"

    # Define the configuration queries
    config_queries = [
        (
            """CREATE TABLE IF NOT EXISTS SetupList (
            file varchar(30),
            var varchar(50),
            val text,
            PRIMARY KEY(file, var)
        );""",
            None,
        ),
        (
            """INSERT INTO SetupList (file, var, val)
        VALUES ('config', 'hub_host', %s)
        ON DUPLICATE KEY UPDATE val = VALUES(val);""",
            (hub_host_val,),
        ),
        (
            """INSERT INTO SetupList (file, var, val)
        VALUES ('config', 'listen_port', %s)
        ON DUPLICATE KEY UPDATE val = VALUES(val);""",
            (str(hub_port),),
        ),
        (
            """INSERT INTO SetupList (file, var, val)
        VALUES ('config', 'hub_name', %s)
        ON DUPLICATE KEY UPDATE val = VALUES(val);""",
            (hub_name,),
        ),
        (
            """INSERT IGNORE INTO SetupList (file, var, val)
        VALUES ('config', 'tls_cert_host', %s);""",
            (hub_host,),
        ),
        (
            """CREATE TABLE IF NOT EXISTS reglist (
            nick varchar(64) NOT NULL,
            class int(2) DEFAULT 1,
            class_protect int(2) DEFAULT 0,
            class_hidekick int(2) DEFAULT 0,
            hide_kick tinyint(1) DEFAULT 0,
            hide_keys tinyint(1) DEFAULT 0,
            show_keys tinyint(1) DEFAULT 0,
            hide_share tinyint(1) DEFAULT 0,
            hide_chat tinyint(1) DEFAULT 0,
            hide_ctmmsg tinyint(1) DEFAULT 0,
            reg_date int(11),
            reg_op varchar(64),
            pwd_change tinyint(1) DEFAULT 1,
            pwd_crypt tinyint(1) DEFAULT 1,
            login_pwd varchar(60),
            login_last int(11) DEFAULT 0,
            logout_last int(11) DEFAULT 0,
            login_cnt int(11) DEFAULT 0,
            login_ip varchar(15),
            error_last int(11),
            error_cnt int(11) DEFAULT 0,
            error_ip varchar(15),
            enabled tinyint(1) DEFAULT 1,
            note_op varchar(255),
            note_usr varchar(255),
            auth_ip varchar(15),
            alternate_ip varchar(15),
            fake_ip varchar(15),
            PRIMARY KEY(nick),
            INDEX login_index (login_last),
            INDEX logout_index (logout_last)
        );""",
            None,
        ),
    ]

    # Execute the configuration queries
    for config_query, params in config_queries:
        execute_query(connection, config_query, params, error_cls=db_error)

    # Create the master user
    master_query = """
INSERT IGNORE INTO reglist (nick, class, login_pwd, pwd_change, pwd_crypt)
VALUES (%s, 10, %s, 0, 0);
"""
    execute_query(
        connection,
        master_query,
        (hub_master_name, hub_master_password),
        error_cls=db_error,
    )

    # Import the contents of default_reglist.sql
    try:
        with open(default_reglist_path, "r", encoding="utf-8") as sql_file:
            sql_script = sql_file.read()
            cursor = connection.cursor()
            cursor.execute(sql_script)
            connection.commit()
    except OSError as e:
        print(f"An error occurred while reading the file: {e}")
    except db_error as e:
        print(f"The error '{e}' occurred")

    # Close the MySQL database connection
    connection.close()

    # Ensure configuration directory exists and populate missing default files
    os.makedirs(hub_config_dir, exist_ok=True)
    copy_default_configs(default_config_dir, hub_config_dir)

    # Generate the configuration file (0600 since Verlihub's dbconfig holds db_pass)
    dbconfig_path = os.path.join(hub_config_dir, "dbconfig")
    try:
        fd = os.open(dbconfig_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as config_file:
            config_content = (
                f"db_host = {mysql_db_host}\n"
                f"db_data = {mysql_db_name}\n"
                f"db_user = {mysql_user}\n"
                f"db_pass = {mysql_password}\n"
                "db_charset = utf8mb4\n"
            )
            config_file.write(config_content)
        os.chmod(dbconfig_path, 0o600)
        print(f"Configuration file created at {dbconfig_path}")
    except OSError as e:
        print("An error occurred while writing to the file", f"{dbconfig_path}: {e}")

    # Export the configuration directory as an environment variable
    try:
        with open(env_file_path, "w", encoding="utf-8") as env_file:
            env_file.write(f"VERLIHUB_CFG={hub_config_dir}\n")
        print(f"Environment file created at {env_file_path}")
    except OSError as e:
        print(
            "An error occurred while writing to the file",
            f"{env_file_path}: {e}",
        )


if __name__ == "__main__":
    main()
