"""Ingesta MQTT (TLS/mTLS) con cola persistente en Redis y reenvío SSE/WebSocket."""
import json, asyncio
import paho.mqtt.client as mqtt
import redis.asyncio as aioredis

class TwinIngester:
    def __init__(self, broker: str, port: int, redis_url: str):
        self.r = aioredis.from_url(redis_url)
        self.clients: set[asyncio.Queue] = set()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id="digital-twin")
        self.client.tls_set(ca_certs="/certs/ca.crt",
                            certfile="/certs/twin.crt", keyfile="/certs/twin.key")
        self.client.on_message = self._on_message
        self.client.connect(broker, port)

    def _on_message(self, c, u, msg):
        payload = json.loads(msg.payload)
        envelope = {"topic": msg.topic, "ts": payload.get("ts"),
                    "value": payload.get("v"), "device": msg.topic.split("/")[1]}
        asyncio.get_event_loop().create_task(self._persist_and_fanout(envelope))

    async def _persist_and_fanout(self, env: dict) -> None:
        # cola persistente (nodo): lista en Redis; telemetría time-series
        await self.r.lpush("twin:queue", json.dumps(env))
        await self.r.lpush(f"twin:ts:{env['device']}", json.dumps(env))
        for q in list(self.clients):
            await q.put(env)

    async def stream(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=1000)
        self.clients.add(q)
        return q
