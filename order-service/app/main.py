import os
import time
import uuid

import httpx
from fastapi import FastAPI, HTTPException
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field

from app.telemetry import setup_telemetry

app = FastAPI(title="Order Service", version="1.0.0")
logger, tracer, app_metrics = setup_telemetry(app, "order-service")

INVENTORY_SERVICE_URL = os.getenv("INVENTORY_SERVICE_URL", "http://inventory-service:8002").rstrip("/")


class OrderRequest(BaseModel):
    user_id: str = Field(min_length=1, example="user-101")
    product_id: str = Field(min_length=1, example="laptop")
    quantity: int = Field(default=1, gt=0, example=1)
    slow: bool = False


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "order-service"}


@app.post("/orders")
async def create_order(req: OrderRequest) -> dict:
    order_id = f"ord-{uuid.uuid4().hex[:8]}"
    start = time.perf_counter()
    attrs = {"service": "order-service", "product_id": req.product_id}

    with tracer.start_as_current_span("order.process") as span:
        span.set_attribute("order.id", order_id)
        span.set_attribute("user.id", req.user_id)
        span.set_attribute("product.id", req.product_id)
        span.set_attribute("order.quantity", req.quantity)

        ctx = trace.get_current_span().get_span_context()
        trace_id = format(ctx.trace_id, "032x") if ctx and ctx.is_valid else "0" * 32

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{INVENTORY_SERVICE_URL}/inventory/reserve",
                    json={
                        "order_id": order_id,
                        "user_id": req.user_id,
                        "product_id": req.product_id,
                        "quantity": req.quantity,
                        "slow": req.slow,
                    },
                )

            latency_ms = round((time.perf_counter() - start) * 1000, 2)

            if resp.status_code >= 400:
                detail = resp.json().get("detail", resp.text)
                raise RuntimeError(f"inventory-service respondió {resp.status_code}: {detail}")

            inventory_data = resp.json()
            status_label = "completed_slow" if latency_ms >= 1500 else "completed"
            extra = {
                "order_id": order_id,
                "user_id": req.user_id,
                "product_id": req.product_id,
                "quantity": req.quantity,
                "status": status_label,
                "latency_ms": latency_ms,
            }

            app_metrics["requests"].add(1, {**attrs, "status": "ok"})
            app_metrics["latency"].record(latency_ms, {**attrs, "status": "ok"})

            if latency_ms >= 1500:
                logger.warning("Pedido completado con latencia alta en inventario", extra=extra)
            else:
                logger.info("Pedido procesado exitosamente", extra=extra)

            return {
                "order_id": order_id,
                "user_id": req.user_id,
                "status": status_label,
                "latency_ms": latency_ms,
                "trace_id": trace_id,
                "inventory": inventory_data,
            }

        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))

            app_metrics["requests"].add(1, {**attrs, "status": "error"})
            app_metrics["errors"].add(1, {**attrs, "error_type": type(exc).__name__})
            app_metrics["latency"].record(latency_ms, {**attrs, "status": "error"})

            logger.error(
                f"Error procesando el pedido: {exc}",
                extra={
                    "order_id": order_id,
                    "user_id": req.user_id,
                    "product_id": req.product_id,
                    "quantity": req.quantity,
                    "status": "error",
                    "latency_ms": latency_ms,
                },
            )
            status_code = resp.status_code if "resp" in locals() and resp.status_code >= 400 else 502
            raise HTTPException(status_code=status_code, detail={"order_id": order_id, "trace_id": trace_id, "error": str(exc)}) from exc
