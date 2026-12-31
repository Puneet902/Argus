# `bus`

Kafka event backbone implementing `contracts.EventBus`, including idempotent topic setup, schema-validating producer with retries, consumer base class with dead-letter topic routing, replay tool, and a contract-identical `LocalOrderedEventBus` for offline testing.
