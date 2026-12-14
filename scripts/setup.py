#!/usr/bin/env python3
"""Script for initialising the Verlihub server."""
import os
import shutil
import sys
import mysql.connector
from mysql.connector import Error


def execute_query(query_connection, query, params=None):
    """Executes a query on the database."""
    cursor = query_connection.cursor()
    try:
        cursor.execute(query, params)
        query_connection.commit()
        print("Query executed successfully")
    except Error as e:
        print(f"The error '{e}' occurred")


def split_host_port(host_value):
    """Splits optional port from host[:port] for mysql-connector."""
    if host_value.startswith('[') and ']:' in host_value:
        host_part, port_part = host_value.rsplit(':', 1)
        if port_part.isdigit():
            return host_part[1:-1], int(port_part)
    elif host_value.count(':') == 1:
        host_part, port_part = host_value.split(':', 1)
        if port_part.isdigit():
            return host_part, int(port_part)
    return host_value, 3306


def copy_default_configs(src_dir, dst_dir):
    """Copies missing default Verlihub config/help files into config dir."""
    if not os.path.isdir(src_dir):
        return
    for root, _, files in os.walk(src_dir):
        rel_root = os.path.relpath(root, src_dir)
        target_root = dst_dir if rel_root == '.' else os.path.join(dst_dir, rel_root)
        os.makedirs(target_root, exist_ok=True)
        for name in files:
            src_file = os.path.join(root, name)
            dst_file = os.path.join(target_root, name)
            if not os.path.exists(dst_file):
                shutil.copy2(src_file, dst_file)


# Get the configuration from environment variables and secrets
try:
    VH_MYSQL_DB_HOST = os.environ['VH_MYSQL_DB_HOST']
    VH_MYSQL_DB_NAME = os.environ.get('VH_MYSQL_DB_NAME', 'verlihub')
    VH_MYSQL_USER = os.environ.get('VH_MYSQL_USER', 'verlihub')
    try:
        with open(
            '/run/secrets/VH_MYSQL_PASSWORD', 'r', encoding='utf-8'
        ) as file:
            VH_MYSQL_PASSWORD = file.read().strip()
    except FileNotFoundError:
        print("VH_MYSQL_PASSWORD secret not found.")
        sys.exit(1)
    VH_HUB_CONFIG_DIR = os.environ.get(
        'VH_HUB_CONFIG_DIR', '/opt/verlihub/.config/verlihub'
    ).rstrip('/') or '/'
    VH_HUB_HOST = os.environ['VH_HUB_HOST']
    VH_HUB_PORT = os.environ.get('VH_HUB_PORT', '4111')
    VH_HUB_NAME = os.environ.get('VH_HUB_NAME', 'Verlihub')
    VH_HUB_MASTER_NAME = os.environ['VH_HUB_MASTER_NAME']
    try:
        with open(
            '/run/secrets/VH_HUB_MASTER_PASSWORD', 'r', encoding='utf-8'
        ) as file:
            VH_HUB_MASTER_PASSWORD = file.read().strip()
    except FileNotFoundError:
        print("VH_HUB_MASTER_PASSWORD secret not found.")
        sys.exit(1)
except KeyError:
    print("One or more environment variables not set.")
    sys.exit(1)

mysql_host, mysql_port = split_host_port(VH_MYSQL_DB_HOST)

# Connect to the MySQL database
try:
    connection = mysql.connector.connect(
        host=mysql_host,
        port=mysql_port,
        user=VH_MYSQL_USER,
        passwd=VH_MYSQL_PASSWORD,
        database=VH_MYSQL_DB_NAME,
        charset='utf8mb4',
        collation='utf8mb4_general_ci'
    )
    print("Connection to MySQL DB successful")
except mysql.connector.Error as e:
    print(f"The error '{e}' occurred")
    sys.exit(1)

hub_host_val = (
    VH_HUB_HOST if str(VH_HUB_PORT) == '411' else f"{VH_HUB_HOST}:{VH_HUB_PORT}"
)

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
        (str(VH_HUB_PORT),),
    ),
    (
        """INSERT INTO SetupList (file, var, val)
        VALUES ('config', 'hub_name', %s)
        ON DUPLICATE KEY UPDATE val = VALUES(val);""",
        (VH_HUB_NAME,),
    ),
    (
        """INSERT IGNORE INTO SetupList (file, var, val)
        VALUES ('config', 'tls_cert_host', %s);""",
        (VH_HUB_HOST,),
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
    execute_query(connection, config_query, params)

# Create the master user
master_query = """
INSERT IGNORE INTO reglist (nick, class, login_pwd, pwd_change, pwd_crypt)
VALUES (%s, 10, %s, 0, 0);
"""
execute_query(
    connection,
    master_query,
    (VH_HUB_MASTER_NAME, VH_HUB_MASTER_PASSWORD),
)

# Import the contents of default_reglist.sql
try:
    with open(
        '/usr/local/share/verlihub/sql/default_reglist.sql',
        'r',
        encoding='utf-8'
    ) as sql_file:
        sql_script = sql_file.read()
        cursor = connection.cursor()
        cursor.execute(sql_script)
        connection.commit()
except IOError as e:
    print(f"An error occurred while reading the file: {e}")
except Error as e:
    print(f"The error '{e}' occurred")

# Close the MySQL database connection
connection.close()

# Ensure configuration directory exists and populate missing default files
os.makedirs(VH_HUB_CONFIG_DIR, exist_ok=True)
copy_default_configs('/usr/local/share/verlihub/config', VH_HUB_CONFIG_DIR)

# Generate the configuration file
dbconfig_path = os.path.join(VH_HUB_CONFIG_DIR, 'dbconfig')
try:
    with open(dbconfig_path, 'w', encoding='utf-8') as config_file:
        config_content = (
            f"db_host = {VH_MYSQL_DB_HOST}\n"
            f"db_data = {VH_MYSQL_DB_NAME}\n"
            f"db_user = {VH_MYSQL_USER}\n"
            f"db_pass = {VH_MYSQL_PASSWORD}\n"
            "db_charset = utf8mb4\n"
        )
        config_file.write(config_content)
    print(f"Configuration file created at {dbconfig_path}")
except IOError as e:
    print(
        "An error occurred while writing to the file",
        f"{dbconfig_path}: {e}"
    )

# Export the configuration directory as an environment variable
try:
    with open('/opt/verlihub/verlihub.env', 'w', encoding='utf-8') as env_file:
        env_file.write(f"VERLIHUB_CFG={VH_HUB_CONFIG_DIR}\n")
    print("Environment file created at /opt/verlihub/verlihub.env")
except IOError as e:
    print(
        "An error occurred while writing to the file",
        f"/opt/verlihub/verlihub.env: {e}"
    )
