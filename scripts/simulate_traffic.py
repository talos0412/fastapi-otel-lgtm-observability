#!/usr/bin/env python3
"""Generates INFO, WARNING, and ERROR traffic against order-service for Grafana LGTM."""

import json
import time
import urllib.error
import urllib.request

ORDER_URL = "http://localhost:8001/orders"

SCENARIOS = [
    ("INFO - Compra normal (laptop)", {"user_id": "usr-01", "product_id": "laptop", "quantity": 1, "slow": False}),
    ("INFO - Compra normal (mouse)", {"user_id": "usr-02", "product_id": "mouse", "quantity": 2, "slow": False}),
    ("INFO - Compra normal (teclado)", {"user_id": "usr-03", "product_id": "teclado", "quantity": 1, "slow": False}),
    ("WARNING - Latencia alta y stock bajo (monitor)", {"user_id": "usr-04", "product_id": "monitor", "quantity": 1, "slow": False}),
    ("WARNING - Latencia artificial (slow=true)", {"user_id": "usr-05", "product_id": "laptop", "quantity": 1, "slow": True}),
    ("ERROR - Fallo simulado en base de datos (error-db)", {"user_id": "usr-06", "product_id": "error-db", "quantity": 1, "slow": False}),
    ("ERROR - Stock insuficiente", {"user_id": "usr-07", "product_id": "laptop", "quantity": 9999, "slow": False}),
    ("INFO - Compra final (mouse)", {"user_id": "usr-08", "product_id": "mouse", "quantity": 1, "slow": False}),
]


def send_order(label: str, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(ORDER_URL, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8")
            print(f"[{resp.status}] {label} -> {body}")
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8")
        print(f"[{err.code}] {label} -> {body}")
    except Exception as exc:
        print(f"[FAIL] {label} -> {exc}")


if __name__ == "__main__":
    print("Enviando tráfico de prueba a order-service...\n")
    for label, payload in SCENARIOS:
        send_order(label, payload)
        time.sleep(0.4)
    print("\nTráfico completado. Abre Grafana en http://localhost:3000 para inspeccionar Tempo, Loki y Mimir.")
