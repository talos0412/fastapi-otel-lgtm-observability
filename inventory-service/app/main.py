import asyncio
import time
from fastapi import FastAPI, HTTPException
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field

from app.telemetry import setup_telemetry

app = FastAPI(title="Inventory Service", version="1.0.0")
logger, tracer, app_metrics = setup_telemetry(app, "inventory-service")

CATALOG = {
    "laptop": {"name": "Laptop Pro 14", "price": 1250.0, "stock": 500},
    "mouse": {"name": "Mouse Inalámbrico", "price": 35.0, "stock": 500},
    "teclado": {"name": "Teclado Mecánico", "price": 90.0, "stock": 500},
    "monitor": {"name": "Monitor 27 4K", "price": 420.0, "stock": 5},
}


class ReserveRequest(BaseModel):
    order_id: str
    user_id: str
    product_id: str
    quantity: int = Field(gt=0)
    slow: bool = False


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "inventory-service"}


@app.get("/inventory")
async def list_inventory() -> dict:
    return {"catalog": CATALOG}


@app.post("/inventory/reserve")
async def reserve_stock(req: ReserveRequest) -> dict:
    start = time.perf_counter()
    attrs = {"service": "inventory-service", "product_id": req.product_id}

    with tracer.start_as_current_span("inventory.reserve") as span:
        span.set_attribute("order.id", req.order_id)
        span.set_attribute("user.id", req.user_id)
        span.set_attribute("product.id", req.product_id)
        span.set_attribute("order.quantity", req.quantity)

        try:
            # 1) Simulated database/dependency failure
            if req.product_id == "error-db":
                raise RuntimeError("Error simulado de conexión con el almacén de inventario")

            product = CATALOG.get(req.product_id)
            if not product:
                raise LookupError(f"Producto '{req.product_id}' no encontrado en el catálogo")

            # 2) Simulated latency (slow=true or product_id='monitor')
            if req.slow or req.product_id == "monitor":
                with tracer.start_as_current_span("inventory.slow_warehouse_check"):
                    await asyncio.sleep(2.2)

            if product["stock"] < req.quantity:
                raise ValueError(
                    f"Stock insuficiente para '{req.product_id}': disponible={product['stock']}, solicitado={req.quantity}"
                )

            product["stock"] -= req.quantity
            # Keep monitor at low stock (<= 5) for repeatable demo warnings
            if req.product_id == "monitor" and product["stock"] <= 1:
                product["stock"] = 4

            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            extra = {
                "order_id": req.order_id,
                "user_id": req.user_id,
                "product_id": req.product_id,
                "quantity": req.quantity,
                "status": "reserved",
                "latency_ms": latency_ms,
            }

            app_metrics["requests"].add(1, {**attrs, "status": "ok"})
            app_metrics["latency"].record(latency_ms, {**attrs, "status": "ok"})

            if req.slow or req.product_id == "monitor" or product["stock"] <= 5:
                logger.warning(
                    "Reserva completada con latencia elevada o stock bajo",
                    extra=extra,
                )
            else:
                logger.info("Stock reservado correctamente", extra=extra)

            return {
                "product_id": req.product_id,
                "product_name": product["name"],
                "reserved_quantity": req.quantity,
                "remaining_stock": product["stock"],
                "unit_price": product["price"],
                "total_price": round(product["price"] * req.quantity, 2),
            }

        except (RuntimeError, LookupError, ValueError) as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))

            status_code = 503 if isinstance(exc, RuntimeError) else (404 if isinstance(exc, LookupError) else 409)
            app_metrics["requests"].add(1, {**attrs, "status": "error"})
            app_metrics["errors"].add(1, {**attrs, "error_type": type(exc).__name__})
            app_metrics["latency"].record(latency_ms, {**attrs, "status": "error"})

            logger.error(
                f"Fallo al reservar inventario: {exc}",
                extra={
                    "order_id": req.order_id,
                    "user_id": req.user_id,
                    "product_id": req.product_id,
                    "quantity": req.quantity,
                    "status": "error",
                    "latency_ms": latency_ms,
                },
            )
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc
