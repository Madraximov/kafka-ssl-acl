# Kafka SSL + ACL demo

## Описание
Локальный Kafka кластер (3 брокера + Zookeeper) с SSL-шифрованием и ACL. Включены примеры создания топиков и прав доступа.

## Как запустить
1. Клонировать репозиторий.
2. (Опционально) Сгенерировать сертификаты:
   cd scripts && ./generate-certs.sh
3. Запустить docker-compose:
   docker-compose up -d
4. Создать топики и ACL:
   ./scripts/create-topics-and-acls.sh
5. Тест:
   # Producer
   kafka-console-producer.sh --topic topic-1 --producer.config certs/clients/producer1/producer.properties --bootstrap-server localhost:9093
   # Consumer
   kafka-console-consumer.sh --topic topic-1 --consumer.config certs/clients/consumer1/consumer.properties --bootstrap-server localhost:9093 --from-beginning

## Что в репозитории
- docker-compose.yml — сервисы
- brokers/*/server.properties — конфиги брокеров
- scripts/generate-certs.sh — скрипт генерации CA и ключей
- certs/ — все keystore/truststore/ pem файлы (если присутствуют)
