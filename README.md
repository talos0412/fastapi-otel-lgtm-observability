# Observabilidad distribuida con OpenTelemetry y Grafana LGTM Stack

Proyecto de demostración de observabilidad distribuida basado en dos microservicios escritos en Python con FastAPI (`order-service` e `inventory-service`), instrumentados con **OpenTelemetry** y conectados a la imagen oficial `grafana/otel-lgtm` (OpenTelemetry Collector, Loki, Tempo, Mimir y Grafana).

## Arquitectura

```text
+-------------------+       HTTP (httpx)       +-----------------------+
|   order-service   | -----------------------> |   inventory-service   |
|    (puerto 8001)  |  propagación W3C Trace   |     (puerto 8002)     |
+---------+---------+                          +-----------+-----------+
          |                                                |
          |  OTLP/HTTP (puerto 4318): trazas, métricas y logs JSON
          +-----------------------+------------------------+
                                  |
                                  v
                    +---------------------------+
                    |   OpenTelemetry Collector |
                    |  (dentro de otel-lgtm)    |
                    +------+------+------+------+
                           |      |      |
             +-------------+      |      +-------------+
             v                    v                    v
      +------------+       +------------+       +------------+
      |    Loki    |       |   Tempo    |       |   Mimir    |
      |   (Logs)   |       |  (Trazas)  |       | (Métricas) |
      +-----+------+       +-----+------+       +-----+------+
            |                    |                    |
            +--------------------+--------------------+
                                 |
                                 v
                     +-----------------------+
                     |        Grafana        |
                     | http://localhost:3000 |
                     +-----------------------+
```

## Requisitos previos

- Docker Desktop o Docker Engine con Docker Compose v2 (`docker compose`).
- Python 3 (opcional en el host si deseas ejecutar el script de simulación localmente; también puedes usar `curl`).

## Instalación y ejecución

1. Clona o abre la carpeta del proyecto:
   ```bash
   cd pry
   ```

2. Construye y levanta los tres contenedores (`lgtm`, `inventory-service` y `order-service`):
   ```bash
   docker compose up -d --build
   ```

3. Verifica que los contenedores estén activos y saludables:
   ```bash
   docker compose ps
   curl http://localhost:8001/health
   curl http://localhost:8002/health
   ```

4. Para detener todo al finalizar:
   ```bash
   docker compose down
   ```

## Generación de tráfico y escenarios de prueba

El proyecto incluye tres escenarios para observar distintos niveles de severidad y comportamiento en Grafana:

- **Operación exitosa (`INFO`)**: pedido válido con stock suficiente (`product_id="laptop"`, `quantity=1`).
- **Latencia y stock bajo (`WARNING`)**: demora artificial de ~2.2 segundos y/o advertencia de pocas unidades (`product_id="monitor"` o `slow=true`).
- **Excepción y error (`ERROR`)**: fallo controlado de base de datos (`product_id="error-db"`) o stock insuficiente (`quantity=9999`), registrando la excepción en el span (`record_exception`) y marcándolo con `StatusCode.ERROR`.

### Opción A: Script automático

```bash
python scripts/simulate_traffic.py
```

### Opción B: Comandos `curl` individuales

**1. Operación exitosa (`INFO`)**
```bash
curl -X POST http://localhost:8001/orders \
  -H "Content-Type: application/json" \
  -d '{"user_id": "usr-01", "product_id": "laptop", "quantity": 1, "slow": false}'
```

**2. Latencia alta y advertencia (`WARNING`)**
```bash
curl -X POST http://localhost:8001/orders \
  -H "Content-Type: application/json" \
  -d '{"user_id": "usr-04", "product_id": "monitor", "quantity": 1, "slow": true}'
```

**3. Error simulado (`ERROR`)**
```bash
curl -X POST http://localhost:8001/orders \
  -H "Content-Type: application/json" \
  -d '{"user_id": "usr-06", "product_id": "error-db", "quantity": 1, "slow": false}'
```

## Guía paso a paso en Grafana (`http://localhost:3000`)

Al abrir `http://localhost:3000`, el acceso anónimo como administrador ya está habilitado. En el menú lateral izquierdo, entra a **Explore** (icono de brújula).

### 1. Trazas distribuidas en Tempo

1. En **Explore**, selecciona el datasource **Tempo** en el menú superior.
2. Ve a la pestaña **Search** y haz clic en **Run query** (puedes filtrar por `Service Name = order-service`).
3. Haz clic en el **Trace ID** de cualquier petición para ver la cascada padre-hijo: `order-service` -> `order.process` -> `HTTP POST` -> `inventory-service` -> `inventory.reserve`.
4. Para ver una **traza lenta**, busca trazas con duración mayor a `2s` (las peticiones con `monitor` o `slow=true` muestran el span hijo `inventory.slow_warehouse_check`).
5. Para ver una **traza con error**, busca trazas con `Status = Error` (peticiones con `error-db`), abre el span marcado en rojo y revisa la pestaña **Events** para ver el stack trace capturado con `record_exception`.

### 2. Logs estructurados y correlación por `trace_id` en Loki

1. En **Explore**, cambia el datasource a **Loki**.
2. Selecciona **Code** y filtra por servicio:
   ```logql
   {service_name=~"order-service|inventory-service"}
   ```
3. Para filtrar por nivel de severidad (`INFO`, `WARNING`, `ERROR`), usa:
   ```logql
   {service_name=~"order-service|inventory-service"} | detected_level="ERROR"
   ```
   *(También puedes usar `"WARN"` o `"INFO"`, o filtrar por texto libre como `|= "ord-"`).*
4. Expande cualquier registro para ver sus atributos estructurados (`order_id`, `user_id`, `product_id`, `quantity`, `status`, `latency_ms`) y el `trace_id` para saltar a la traza correspondiente en Tempo.

### 3. Métricas en Prometheus / Mimir

1. En **Explore**, selecciona el datasource **Prometheus** (respaldado por Mimir).
2. Ejecuta las siguientes consultas en **Code**:
   - **Total de solicitudes por servicio y estado:**
     ```promql
     order_service_requests_total
     ```
     ```promql
     inventory_service_requests_total
     ```
   - **Errores acumulados:**
     ```promql
     order_service_errors_total
     ```
   - **Latencia promedio de `order-service` (ms):**
     ```promql
     rate(order_service_request_duration_ms_sum[5m]) / rate(order_service_request_duration_ms_count[5m])
     ```

## Capturas de pantalla

Guarda tus capturas en la carpeta `docs/screenshots/` con los siguientes nombres para que se muestren automáticamente aquí:

![Trazas distribuidas en Tempo](docs/screenshots/tempo-traces.png)
*Captura de una traza distribuida en Tempo mostrando los spans padre-hijo entre `order-service` e `inventory-service` (incluyendo un caso lento o con error).*

![Logs estructurados en Loki](docs/screenshots/loki-logs.png)
*Captura de Loki en Grafana mostrando logs filtrados por severidad (`INFO`, `WARNING`, `ERROR`) y sus campos contextuales (`trace_id`, `order_id`, `product_id`).*

![Métricas en Mimir](docs/screenshots/mimir-metrics.png)
*Captura de Prometheus/Mimir en Grafana mostrando las gráficas de solicitudes, errores y latencia.*
