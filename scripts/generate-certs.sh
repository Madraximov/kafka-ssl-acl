#!/bin/bash
set -e

OUT_DIR=./certs
mkdir -p $OUT_DIR/ca

CA_KEY="$OUT_DIR/ca/ca.key.pem"
CA_CERT="$OUT_DIR/ca/ca.cert.pem"
CA_DAYS=3650
PASSWORD_CA="capass"

# 1) Create CA
echo "Generating CA..."
openssl genrsa -out "$CA_KEY" 4096
openssl req -x509 -new -nodes -key "$CA_KEY" -sha256 -days $CA_DAYS -out "$CA_CERT" -subj "/CN=Kafka-Root-CA"

create_broker() {
  name=$1
  cn=$2
  out=$OUT_DIR/$name
  mkdir -p $out

  echo "Generating cert for $name..."

  openssl req -newkey rsa:2048 -nodes -keyout "$out/$name.key.pem" -out "$out/$name.csr.pem" -subj "/CN=$cn"

  openssl x509 -req -in "$out/$name.csr.pem" -CA "$CA_CERT" -CAkey "$CA_KEY" -CAcreateserial \
    -out "$out/$name.cert.pem" -days 1825 -sha256

  openssl pkcs12 -export -in "$out/$name.cert.pem" -inkey "$out/$name.key.pem" \
    -certfile "$CA_CERT" -out "$out/$name.p12" -password pass:${name}p12pass

  keytool -importkeystore \
    -deststorepass ${name}keystorepass \
    -destkeypass ${name}keypass \
    -destkeystore "$out/$name.server.keystore.jks" \
    -srckeystore "$out/$name.p12" \
    -srcstoretype PKCS12 \
    -srcstorepass ${name}p12pass \
    -alias 1

  keytool -keystore "$out/$name.server.truststore.jks" \
    -storepass ${name}truststorepass \
    -alias CARoot \
    -import -file "$CA_CERT" -noprompt
}

# Brokers
create_broker broker1 broker1
create_broker broker2 broker2
create_broker broker3 broker3

# Clients
create_broker producer1 producer1
create_broker consumer1 consumer1

echo "All certificates generated successfully in $OUT_DIR"
