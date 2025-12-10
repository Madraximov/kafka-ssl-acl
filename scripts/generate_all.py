#!/usr/bin/env python3
"""
generate_all.py

Generates:
- CA
- broker certs, p12, keystore.jks, truststore.jks (for broker1, broker2, broker3)
- client certs (producer1, consumer1), p12, keystore.jks, truststore.jks
- docker-compose.yml (3 brokers + zookeeper) configured to use SSL listeners (example)
- server.properties for each broker (minimal)
- clients/*.properties files (producer/consumer)
- scripts/create-topics-and-acls.sh (commands to create topics and ACLs)

Requirements:
- openssl in PATH
- keytool (JDK) in PATH
- python3
"""
import os
import subprocess
import shutil
from pathlib import Path
import textwrap
import sys

ROOT = Path(__file__).resolve().parent.parent if Path(__file__).parent.parent.exists() else Path.cwd()
SCRIPTS_DIR = ROOT / "scripts"
CERTS_DIR = ROOT / "certs"
BROKERS_DIR = ROOT / "brokers"
CLIENTS_DIR = CERTS_DIR / "clients"

BROKER_NAMES = ["broker1", "broker2", "broker3"]
CLIENT_NAMES = ["producer1", "consumer1"]

# Password templates (change as desired)
PASSWORDS = {
    "ca": "capass",
}

# We will use simple per-entity passwords derived from names for demo; change in production.
def ks_pass(name): return f"{name}keystorepass"
def key_pass(name): return f"{name}keypass"
def p12_pass(name): return f"{name}p12pass"
def trust_pass(name): return f"{name}truststorepass"

def run(cmd, cwd=None):
    print("RUN:", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=cwd)

def ensure_dirs():
    for d in [SCRIPTS_DIR, CERTS_DIR, BROKERS_DIR]:
        d.mkdir(parents=True, exist_ok=True)
    (CERTS_DIR / "ca").mkdir(parents=True, exist_ok=True)
    (CLIENTS_DIR).mkdir(parents=True, exist_ok=True)
    for b in BROKER_NAMES:
        (CERTS_DIR / b).mkdir(parents=True, exist_ok=True)
        (BROKERS_DIR / b).mkdir(parents=True, exist_ok=True)
    for c in CLIENT_NAMES:
        (CLIENTS_DIR / c).mkdir(parents=True, exist_ok=True)

def check_tools():
    for tool in ["openssl", "keytool"]:
        if shutil.which(tool) is None:
            print(f"ERROR: '{tool}' not found in PATH. Install it before running this script.")
            sys.exit(1)
    print("openssl and keytool found.")

def create_ca():
    ca_key = CERTS_DIR / "ca" / "ca.key.pem"
    ca_cert = CERTS_DIR / "ca" / "ca.cert.pem"
    if ca_key.exists() and ca_cert.exists():
        print("CA already exists, skipping CA generation.")
        return ca_key, ca_cert
    # Generate CA key
    run(["openssl", "genrsa", "-out", str(ca_key), "4096"])
    # Generate self-signed cert
    run([
        "openssl", "req", "-x509", "-new", "-nodes", "-key", str(ca_key),
        "-sha256", "-days", "3650", "-out", str(ca_cert),
        "-subj", "/CN=Kafka-Root-CA"
    ])
    print("Created CA:", ca_key, ca_cert)
    return ca_key, ca_cert

def create_entity(name, cn, out_dir, ca_key, ca_cert, is_broker=True):
    out_dir = Path(out_dir)
    key = out_dir / f"{name}.key.pem"
    csr = out_dir / f"{name}.csr.pem"
    cert = out_dir / f"{name}.cert.pem"
    p12 = out_dir / f"{name}.p12"
    keystore = out_dir / f"{name}.keystore.jks"
    truststore = out_dir / f"{name}.truststore.jks"

    # 1. create key + csr
    run(["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(csr), "-subj", f"/CN={cn}"])
    # 2. sign cert with CA
    run(["openssl", "x509", "-req", "-in", str(csr), "-CA", str(ca_cert), "-CAkey", str(ca_key), "-CAcreateserial",
         "-out", str(cert), "-days", "1825", "-sha256"])
    # 3. create PKCS12
    run(["openssl", "pkcs12", "-export", "-in", str(cert), "-inkey", str(key), "-certfile", str(ca_cert),
         "-out", str(p12), "-password", f"pass:{p12_pass(name)}"])

    # 4. import to JKS
    # If keystore exists, overwrite by deleting then importing
    if keystore.exists():
        keystore.unlink()
    run([
        "keytool", "-importkeystore",
        "-deststorepass", ks_pass(name),
        "-destkeypass", key_pass(name),
        "-destkeystore", str(keystore),
        "-srckeystore", str(p12),
        "-srcstoretype", "PKCS12",
        "-srcstorepass", p12_pass(name),
        "-alias", "1"
    ])

    # 5. create truststore and import CA cert
    # Create truststore containing CA
    if truststore.exists():
        truststore.unlink()
    run([
        "keytool", "-keystore", str(truststore),
        "-storepass", trust_pass(name),
        "-alias", "CARoot",
        "-import", "-file", str(ca_cert),
        "-noprompt"
    ])

    print(f"Created entity {name} in {out_dir}")
    return {
        "key": key,
        "csr": csr,
        "cert": cert,
        "p12": p12,
        "keystore": keystore,
        "truststore": truststore
    }

def write_docker_compose():
    dc = textwrap.dedent(f"""\
    version: '3.8'
    services:
      zookeeper:
        image: confluentinc/cp-zookeeper:7.4.1
        hostname: zookeeper
        container_name: zookeeper
        environment:
          ZOOKEEPER_CLIENT_PORT: 2181
          ZOOKEEPER_TICK_TIME: 2000
        ports:
          - "2181:2181"

    """)
    # For each broker create service entry
    port_map = {"broker1": 9093, "broker2": 9094, "broker3": 9095}
    for i, b in enumerate(BROKER_NAMES, start=1):
        port = port_map[b]
        dc += textwrap.dedent(f"""\
          {b}:
            image: confluentinc/cp-kafka:7.4.1
            hostname: {b}
            container_name: {b}
            depends_on:
              - zookeeper
            ports:
              - "{port}:{port}"
            volumes:
              - ./brokers/{b}/server.properties:/etc/kafka/server.properties:ro
              - ./certs/{b}:/certs:ro
            environment:
              KAFKA_BROKER_ID: {i}
              KAFKA_ZOOKEEPER_CONNECT: zookeeper:2181
              KAFKA_LISTENERS: SSL://0.0.0.0:{port}
              KAFKA_ADVERTISED_LISTENERS: SSL://localhost:{port}
              KAFKA_LISTENER_SECURITY_PROTOCOL_MAP: SSL:SSL
              KAFKA_INTER_BROKER_LISTENER_NAME: SSL
              KAFKA_SSL_KEYSTORE_LOCATION: /certs/{b}.keystore.jks
              KAFKA_SSL_KEYSTORE_PASSWORD: {ks_pass(b)}
              KAFKA_SSL_KEY_PASSWORD: {key_pass(b)}
              KAFKA_SSL_TRUSTSTORE_LOCATION: /certs/{b}.truststore.jks
              KAFKA_SSL_TRUSTSTORE_PASSWORD: {trust_pass(b)}
              KAFKA_SSL_CLIENT_AUTH: required
            command: ["bash", "-c", "cat /etc/kafka/server.properties > /tmp/unused && /etc/confluent/docker/run"]

    """)
    (ROOT / "docker-compose.yml").write_text(dc)
    print("Wrote docker-compose.yml")

def write_server_properties():
    template = """broker.id={id}
    listeners=SSL://0.0.0.0:{port}
    advertised.listeners=SSL://localhost:{port}
    listener.security.protocol.map=SSL:SSL
    inter.broker.listener.name=SSL
    zookeeper.connect=zookeeper:2181
    log.dirs=/var/lib/kafka/data
    ssl.keystore.location=/certs/{name}.keystore.jks
    ssl.keystore.password={ks_pass}
    ssl.key.password={key_pass}
    ssl.truststore.location=/certs/{name}.truststore.jks
    ssl.truststore.password={trust_pass}
    ssl.client.auth=required
    authorizer.class.name=kafka.security.auth.SimpleAclAuthorizer
    allow.everyone.if.no.acl.found=false
    super.users=User:CN=admin
    log.retention.hours=168
    """
    port_map = {"broker1": 9093, "broker2": 9094, "broker3": 9095}
    for i, b in enumerate(BROKER_NAMES, start=1):
        props = template.format(
            id=i, port=port_map[b], name=b,
            ks_pass=ks_pass(b), key_pass=key_pass(b), trust_pass=trust_pass(b)
        )
        p = BROKERS_DIR / b / "server.properties"
        p.write_text(props)
        print("Wrote", p)

def write_client_properties():
    # Note: these client properties are examples; paths are host paths — when using inside container adjust mounts
    for c in CLIENT_NAMES:
        content = textwrap.dedent(f"""\
        security.protocol=SSL
        ssl.truststore.location={str(CLIENTS_DIR / c / f"{c}.truststore.jks")}
        ssl.truststore.password={trust_pass(c)}
        ssl.keystore.location={str(CLIENTS_DIR / c / f"{c}.keystore.jks")}
        ssl.keystore.password={ks_pass(c)}
        ssl.key.password={key_pass(c)}
        """)
        (CLIENTS_DIR / c / f"{c}.properties").write_text(content)
        print("Wrote client properties for", c)

def write_create_topics_and_acls():
    script = textwrap.dedent(f"""\
    #!/bin/bash
    # Modify KAFKA_BIN to point to your kafka bin dir (kafka-topics.sh, kafka-acls.sh)
    KAFKA_BIN=/path/to/kafka/bin
    PROD_CONF=../certs/clients/producer1/producer1.properties
    CONS_CONF=../certs/clients/consumer1/consumer1.properties
    BOOTSTRAP=localhost:9093

    # create topics
    $KAFKA_BIN/kafka-topics.sh --create --topic topic-1 --partitions 3 --replication-factor 3 --command-config $PROD_CONF --bootstrap-server $BOOTSTRAP
    $KAFKA_BIN/kafka-topics.sh --create --topic topic-2 --partitions 3 --replication-factor 3 --command-config $PROD_CONF --bootstrap-server $BOOTSTRAP

    # Setup ACLs:
    # producer1 -> write to both topics
    $KAFKA_BIN/kafka-acls.sh --authorizer-properties zookeeper.connect=zookeeper:2181 \\
      --add --allow-principal User:CN=producer1 --producer --topic topic-1
    $KAFKA_BIN/kafka-acls.sh --authorizer-properties zookeeper.connect=zookeeper:2181 \\
      --add --allow-principal User:CN=producer1 --producer --topic topic-2

    # consumer1 -> read topic-1 only
    $KAFKA_BIN/kafka-acls.sh --authorizer-properties zookeeper.connect=zookeeper:2181 \\
      --add --allow-principal User:CN=consumer1 --consumer --topic topic-1 --group '*'

    # grant describe to allow discovery
    $KAFKA_BIN/kafka-acls.sh --authorizer-properties zookeeper.connect=zookeeper:2181 \\
      --add --allow-principal User:CN=producer1 --operation Describe --topic topic-1 --topic topic-2
    $KAFKA_BIN/kafka-acls.sh --authorizer-properties zookeeper.connect=zookeeper:2181 \\
      --add --allow-principal User:CN=consumer1 --operation Describe --topic topic-1

    echo "Done. Please edit KAFKA_BIN variable and run this script on the machine with kafka binaries."
    """)
    path = SCRIPTS_DIR / "create-topics-and-acls.sh"
    path.write_text(script)
    path.chmod(0o755)
    print("Wrote", path)

def main():
    ensure_dirs()
    check_tools()
    ca_key, ca_cert = create_ca()
    # create brokers
    for b in BROKER_NAMES:
        create_entity(b, b, CERTS_DIR / b, ca_key, ca_cert, is_broker=True)
    # create clients
    for c in CLIENT_NAMES:
        create_entity(c, c, CLIENTS_DIR / c, ca_key, ca_cert, is_broker=False)

    write_docker_compose()
    write_server_properties()
    write_client_properties()
    write_create_topics_and_acls()

    print("\nAll done. Files written to:\n", ROOT)
    print("Next steps:")
    print("1. Inspect ./docker-compose.yml, adjust any passwords/advertised.listeners if needed.")
    print("2. Start the cluster: docker-compose up -d")
    print("3. On a machine with kafka binaries, run scripts/create-topics-and-acls.sh (edit KAFKA_BIN first).")
    print("4. Use client properties (certs/clients/*/*.properties) for kafka-console-producer/consumer.")

if __name__ == "__main__":
    main()
