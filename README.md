# API de producción para el orquestador multi-agente

API REST con FastAPI que expone el orquestador multi-agente de la pre-entrega 6. En ese orquestador, un supervisor
reparte cada pregunta entre un investigador, que busca en los apuntes del curso, y un analista, que calcula. Después
pide la síntesis y la valida con una rúbrica. Esta entrega le suma:

- encolado asíncrono con `job_id`;
- estado de los trabajos y checkpoints de LangGraph en Redis;
- trazas en Arize Phoenix;
- pausas con aprobación humana en dos casos críticos: antes de guardar un informe en disco y antes de seguir
  gastando cuando un trabajo pasa un tope de tokens.

## Correspondencia con la consigna

| Consigna | Dónde está |
|---|---|
| Endpoint asíncrono que encola y devuelve un `job_id` | `app/main.py`: `POST /tasks` responde 202 al instante; `app/worker.py` procesa en segundo plano |
| Worker | `app/worker.py`: una `asyncio.Queue` con `WORKERS` tareas (5 por defecto) |
| Estado del trabajo en Redis, con `FAILED` ante una excepción | `app/jobs.py` (`job:<id>`); `app/worker.py` atrapa la excepción y guarda `FAILED` con el error, también si el modelo no responde |
| Checkpoints de LangGraph en Redis | `app/main.py`: `AsyncRedisSaver`, con el `job_id` como `thread_id` y el mismo vencimiento que los trabajos |
| Observabilidad con Phoenix y OpenInference | `app/observability.py`; cada trabajo es una traza con raíz `trabajo` y sesión = `job_id` |
| Human-in-the-loop | `app/hitl.py` (nodo `guardar_informe` con `interrupt`), `app/supervisor.py` (pausa por tope de tokens) y `POST /tasks/{job_id}/approval` |
| 5 peticiones concurrentes con costo y p95 | `probar_carga.py` y las capturas de `screenshots/` |
| Orquestador del módulo 6 con checkpointer | `app/graph.py`, `app/supervisor.py`, `app/agents/`, `app/state.py` |
| `requirements.txt` y Docker Compose | en la raíz: `docker-compose.yml` levanta Redis y Phoenix |

## Arquitectura

```text
cliente ──POST /tasks──▶ FastAPI ──guarda QUEUED──▶ Redis (job:<id>)
                            │
                            └──encola job_id──▶ asyncio.Queue ──▶ 5 workers
                                                                    │
                     estados RUNNING / WAITING_APPROVAL /           ▼
                     COMPLETED / FAILED en Redis ◀──────── grafo de LangGraph
                                                           (checkpoints en Redis)
                                                                    │
                                                    trazas OTLP ──▶ Phoenix
```

- El endpoint solo valida, guarda el trabajo en Redis y lo pone en la cola: no espera al modelo. En la prueba de carga,
  encolar tardó de 24 a 119 ms (la primera petición abre la conexión).
- Los workers corren el grafo con `astream`, sin llamadas que bloqueen el event loop. Lo que no es asíncrono, la
  búsqueda BM25 y la escritura del informe, corre en `asyncio.to_thread`.
- El estado del trabajo vive en Redis con vencimiento (`HORAS_TRABAJO`, 24 por defecto). Los checkpoints del grafo
  también están en Redis, con el mismo vencimiento, así que una pausa sobrevive a un reinicio de la API: está probado
  en `tests/test_redis.py`.

## El grafo

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	supervisor(supervisor)
	investigador(investigador)
	analista(analista)
	sintesis(sintesis)
	validacion(validacion)
	guardar_informe(guardar_informe)
	__end__([<p>__end__</p>]):::last
	__start__ --> supervisor;
	analista --> supervisor;
	investigador --> supervisor;
	sintesis --> validacion;
	supervisor -.-> analista;
	supervisor -.-> investigador;
	supervisor -.-> sintesis;
	validacion -.-> __end__;
	validacion -.-> guardar_informe;
	validacion -.-> supervisor;
	guardar_informe --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

Es el grafo de la pre-entrega 6 con un nodo más. Si la respuesta se validó y el pedido trae `"guardar_informe": true`,
la validación pasa a `guardar_informe` en vez de terminar. La otra pausa no es un nodo aparte: la hace el supervisor
antes de decidir, cuando el trabajo ya gastó más de `TOPE_TOKENS`.

## Cómo levantarlo

Hace falta Docker (para Redis y Phoenix), [uv](https://docs.astral.sh/uv/) y una clave de Anthropic.

```powershell
docker compose up -d
uv venv --python 3.12
uv pip install -r requirements.txt
Copy-Item .env.example .env
```

1. `docker compose up -d` levanta Redis 8 (necesita el módulo de búsqueda que trae la imagen oficial; lo usa
   `AsyncRedisSaver`) y Phoenix. Los dos quedan escuchando solo en `127.0.0.1`.
2. En `.env`, completar `ANTHROPIC_API_KEY`. El modelo por defecto es `claude-haiku-5-5`.
3. Levantar la API:

```powershell
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

El primer arranque tarda unos 40 segundos en cargar las librerías. Está lista cuando aparece
`Application startup complete`. Para comprobarlo:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
```

Tiene que responder `estado: ok`. Si Redis no está levantado, la API no arranca y lo avisa al final del error (`Redis no
responde en 127.0.0.1:6379`); si Redis se corta después, las rutas que lo usan responden 503 hasta que vuelve. Phoenix
queda en `http://127.0.0.1:6006`, y la documentación interactiva de la API, en `http://127.0.0.1:8000/docs`.

## Uso de la API

| Método y ruta | Qué hace | Respuestas |
|---|---|---|
| `POST /tasks` | Encola una pregunta. Cuerpo: `pregunta` (1 a 1000 caracteres) y `guardar_informe` (opcional, `false` por defecto) | 202 con `job_id`; 422 si la pregunta está vacía |
| `GET /tasks/{job_id}` | Estado del trabajo, resultado, error o lo que espera aprobación | 200; 404 si no existe |
| `POST /tasks/{job_id}/approval` | Aprueba o rechaza la pausa en la que está el trabajo. Cuerpo: `aprobado` y `comentario` (opcional) | 202; 409 si el trabajo no espera aprobación u otra aprobación de esa pausa está en curso |
| `GET /health` | Comprueba Redis | 200 |

Si Redis no está disponible, cualquiera de las rutas que lo usan responde 503.

Estados de un trabajo: `QUEUED` → `RUNNING` → `COMPLETED`, `FAILED` o `WAITING_APPROVAL`. Después de una aprobación
vuelve a `QUEUED` y sigue. El resultado trae, además de la respuesta y los pasos, los `tokens` que gastó el trabajo.

```powershell
$api = "http://127.0.0.1:8000"
$job = Invoke-RestMethod -Method Post -Uri "$api/tasks" -ContentType "application/json; charset=utf-8" -Body '{"pregunta": "¿Qué top-k recomiendan los apuntes?"}'
do { Start-Sleep 1; $trabajo = Invoke-RestMethod "$api/tasks/$($job.job_id)" } while ($trabajo.estado -in "QUEUED", "RUNNING")
$trabajo.estado
$trabajo.resultado.respuesta
```

El `POST` vuelve al instante; la segunda línea consulta el estado cada un segundo hasta que el trabajo termina (unos 15
segundos).

### Human-in-the-loop

El sistema trata como críticas dos situaciones, las dos que da de ejemplo la consigna:

1. **Un efecto secundario: escribir un informe en disco.** Cuando el pedido trae `"guardar_informe": true`, el grafo
   corre entero y, con la respuesta ya validada, el nodo `guardar_informe` llama a `interrupt()`. En `pendiente` se ve
   qué archivo se va a escribir, con la pregunta y la respuesta. Sin una aprobación externa no se escribe nada. Si la
   respuesta no se valida, no se pide aprobación ni se escribe el informe: el trabajo termina con `validada: false` e
   `informe` vacío.
2. **Un costo alto.** Cada nodo suma en el estado los tokens que gastó. Antes de cada decisión, si el trabajo ya pasó
   `TOPE_TOKENS` (50.000 por defecto; una consulta normal gasta de 12.000 a 26.000), el supervisor llama a `interrupt()`
   sin necesidad de que el cliente lo pida. En `pendiente` se ve `"accion": "seguir_con_costo_alto"`, los tokens
   gastados y el tope. Con la aprobación sigue normalmente y no vuelve a preguntar; con el rechazo redacta la respuesta
   una sola vez con lo que ya tiene, la valida y termina, sin más vueltas. También se cuentan los tokens de un
   especialista que agotó su límite de pasos, que es el caso más caro.

En los dos casos el trabajo queda en `WAITING_APPROVAL` y se responde con el mismo endpoint. Un trabajo puede pasar por
las dos pausas.

```powershell
$job = Invoke-RestMethod -Method Post -Uri "$api/tasks" -ContentType "application/json; charset=utf-8" -Body '{"pregunta": "Calculá el F1 con precisión 0,8 y recall 0,6", "guardar_informe": true}'
do { Start-Sleep 1; $trabajo = Invoke-RestMethod "$api/tasks/$($job.job_id)" } while ($trabajo.estado -in "QUEUED", "RUNNING")
$trabajo.pendiente
Invoke-RestMethod -Method Post -Uri "$api/tasks/$($job.job_id)/approval" -ContentType "application/json" -Body '{"aprobado": true, "comentario": "ok"}'
```

- Con `"aprobado": true`, el grafo se reanuda desde el checkpoint de Redis (`Command(resume=...)`), escribe
  `informes/informe-<job_id>.md` y termina en `COMPLETED` con `resultado.informe` = el nombre del archivo.
- Con `"aprobado": false`, termina en `COMPLETED` sin escribir nada (`resultado.informe` vacío).
- Cada pausa se responde una sola vez: la respuesta se reserva en Redis con `SET NX` y el `id` de la pausa que da
  LangGraph, así que dos aprobaciones simultáneas no pueden reanudarlo dos veces. La segunda da 409. La reserva vence a
  los 30 segundos: si Redis se corta justo al aprobar, el trabajo sigue en pausa y se puede aprobar de nuevo.
- Cada respuesta queda guardada en `aprobaciones` del trabajo, con la acción, la decisión, el comentario y la fecha.

Prueba real del 17/12/2026: el trabajo quedó en `WAITING_APPROVAL` a los 16 segundos; con la aprobación escribió el
informe, y la segunda aprobación dio 409. Otro trabajo rechazado terminó sin informe.

Prueba real del 18/12/2026 con `TOPE_TOKENS=5000` y `"guardar_informe": true`: el trabajo frenó primero por costo, a los
5.227 tokens; aprobado, siguió con el analista y frenó otra vez antes de escribir el informe. Con la segunda aprobación
terminó en `COMPLETED` con el informe escrito y 17.749 tokens. Cada aprobación repetida dio 409.

### Errores en segundo plano

Si el grafo lanza una excepción, el worker la atrapa y guarda `FAILED` en Redis con el tipo y el mensaje (hasta 300
caracteres) en `error`. La traza se marca con estado `ERROR`, y las que terminan bien, con `OK`. El cliente que
consulta el estado no queda esperando para siempre. También cae en `FAILED` si falla el guardado del estado al
terminar, así que un trabajo no queda trabado en `RUNNING`.

La cola vive en memoria, así que un reinicio de la API corta los trabajos que estaban en `QUEUED` o `RUNNING`. Al
arrancar, la API los busca en Redis y los pasa a `FAILED` con el motivo, para que el cliente no los espere para siempre.
Las pausas en `WAITING_APPROVAL` no se tocan: se pueden aprobar después del reinicio. Un trabajo guardado que no se puede
leer (dañado o de otra versión) se ignora con un aviso en el log, y consultarlo da 404.

Los especialistas y el supervisor toleran una falla suelta del modelo (el especialista informa que no pudo y el
supervisor pasa a la síntesis), pero la síntesis no: si el modelo no responde ni siquiera ahí, después de los
reintentos del cliente (`LLM_MAX_RETRIES`), la excepción llega al worker y el trabajo queda en `FAILED`. Así, un modelo
caído o una clave inválida no terminan en un `COMPLETED` con una respuesta vacía.

Está probado en `tests/test_api.py` con un grafo que falla, con un modelo que siempre responde 401, con un registro
que falla al guardar y con un reinicio a mitad de camino. Pruebas reales del 18/12/2026: con una clave inválida, `FAILED`
con `AnthropicAuthenticationError: 401 invalid x-api-key`; y con el proceso de la API cortado a los 3 segundos de empezar
un trabajo, `FAILED` al volver a levantarla.

## Observabilidad con Phoenix

`app/observability.py` registra Phoenix con `phoenix.otel.register` e instrumenta LangChain y LangGraph con
`LangChainInstrumentor` de OpenInference. El worker abre un span `trabajo` por cada ejecución, con la pregunta como
entrada y el `job_id` como sesión. Por eso cada trabajo es **una sola traza** con todo anidado: supervisor, especialistas,
herramientas y llamadas al modelo con sus tokens. Si el trabajo pasó por una pausa, cada reanudación es otra traza de la
misma sesión. En la pestaña *Sessions* cada trabajo aparece con su `job_id`. Phoenix calcula el costo solo, a partir de
los tokens y de su tabla de precios, que incluye `claude-haiku-5-5`.

Dos ajustes salieron de mirar las trazas:

- **FastAPI 0.168 genera sus propias trazas** por cada pedido HTTP. Con el sondeo del estado, Phoenix se llenaba de
  trazas `GET /tasks/{job_id}` (210 en una prueba) que tapaban las de los trabajos. Se apagan con
  `FastAPI(telemetry={"tracing": False})`.
- **El SDK de Anthropic también manda trazas propias** con los tokens de cada llamada, además de las de LangChain.
  Phoenix sumaba las dos y el costo salía **el doble**. `iniciar_observabilidad` fija `ANTHROPIC_OPEN_TELEMETRY=false`,
  salvo que ya venga definida; está probado en `tests/test_observabilidad.py`.

## Prueba de carga: 5 peticiones concurrentes

```powershell
uv run python probar_carga.py
```

El script manda 5 preguntas distintas a la vez, consulta el estado de cada una hasta que termina y mide el tiempo desde
el `POST`. Después le pide a Phoenix el costo y los tokens de cada trabajo, buscando su sesión por `job_id`. Opciones:
`--cantidad`, `--url`, `--phoenix` y `--limite` (segundos que espera cada trabajo, 300 por defecto; si no termina,
figura como `SIN_TERMINAR` en vez de quedarse esperando para siempre). Si la API no está levantada, lo dice y termina.

Corrida real del 19/12/2026 a las 05:09, con el código de este repo. Todas las capturas son de esta corrida, y los costos
son los de Phoenix para cada sesión:

```text
dffbd03e931c4badb2d09a198e6ff549  COMPLETED  encolado en  119 ms  terminado en  16.6 s  costo 0.00302 USD  19020 tokens
89183815a61c45ed91dcd4989b15a4df  COMPLETED  encolado en   24 ms  terminado en  19.0 s  costo 0.00362 USD  22544 tokens
35e9aec53f694b53aa43cfad4c7825d7  COMPLETED  encolado en   25 ms  terminado en  16.0 s  costo 0.00316 USD  18511 tokens
87f85b990fa44167b836c9839b3de210  COMPLETED  encolado en   40 ms  terminado en  11.4 s  costo 0.00229 USD  16771 tokens
0f39f419f3a94a28888a9029dd2244db  COMPLETED  encolado en   40 ms  terminado en  12.9 s  costo 0.00236 USD  14416 tokens
5 consultas en 19.1 s; p50 16.0 s; p95 18.5 s
Costo total 0.01444 USD; promedio por ejecución 0.00289 USD
```

- **Las 5 corrieron en paralelo:** juntas tardaron 19,1 s, casi lo mismo que la más lenta sola (19,0 s).
- **Latencia p95:** 18,13 s en Phoenix y 18,5 s medida desde el cliente. La diferencia es que el script mide desde el
  `POST` e incluye el sondeo, y Phoenix mide solo el trabajo.
- **Costo por ejecución:** de 0,0023 a 0,0036 USD, unos 0,0029 USD en promedio.
- **Los tokens coinciden:** el gráfico *Token usage* de Phoenix suma 77.966 de entrada y 13.296 de salida, 91.262 en total,
  igual que la suma de las 5 líneas.

### Lectura del dashboard

Tokens, costo y tiempo de esas 5 trazas, sumados por nodo del grafo a partir de los spans de Phoenix:

| Nodo | Llamadas al modelo | Tokens | Costo (USD) | Tiempo en el nodo |
|---|---|---|---|---|
| supervisor | 13 | 30.726 (34 %) | 0,0041 | 19,1 s (26 %) |
| investigador | 10 | 23.858 (26 %) | 0,0043 | 22,4 s (30 %) |
| validacion | 5 | 14.684 (16 %) | 0,0020 | 8,2 s (11 %) |
| analista | 6 | 12.168 (13 %) | 0,0019 | 9,0 s (12 %) |
| sintesis | 5 | 9.826 (11 %) | 0,0023 | 15,0 s (20 %) |

- **El supervisor es el que más tokens consume:** decide 2 o 3 veces por pregunta, y en cada decisión vuelve a leer la
  pregunta y todos los aportes.
- **La latencia se concentra en el investigador:** hace dos llamadas al modelo, una para elegir la búsqueda y otra para
  redactar, y la segunda escribe mucho texto.
- **La síntesis usa pocos tokens pero tarda:** casi todo lo que hace es escribir la respuesta, y generar texto es lo lento.
- **Las herramientas no pesan:** cada búsqueda BM25 tarda de 9 a 28 ms.

## Capturas (`screenshots/`)

- `01-phoenix-traza-de-un-trabajo.png`: la traza del trabajo más lento (raíz `trabajo`, en `OK`, 18,6 s), con el árbol de
  nodos y las llamadas a `ChatAnthropic` con tokens y costo.
- `02-phoenix-sesiones-por-job-id.png`: la pestaña *Sessions*, con una sesión por `job_id`.
- `03-carga-5-concurrentes-costo-y-p95.png`: la salida de `probar_carga.py` en la consola, con las 5 peticiones
  concurrentes, el **costo por ejecución** (leído de Phoenix por `job_id`) y la **latencia p95**.
- `04-phoenix-metricas-de-la-corrida.png`: la pestaña *Metrics* filtrada a esa corrida: 5 trazas sin error, latencia,
  costo y tokens.
- `05-phoenix-latencia-p95.png`: el gráfico *Trace latency* con el detalle del minuto de la corrida: **p95 = 18,13 s**.
- `06-phoenix-costo.png`: el gráfico *Cost*, con la barra de la corrida en unos 0,0144 USD.
- `07-phoenix-costo-exacto-por-ejecucion.png`: la pantalla *GraphQL* de Phoenix con el **costo exacto y los tokens de cada
  uno de los 5 trabajos**. Hace falta porque el resto de las pantallas redondea a `<$0.01`.

## Tests

No usan red ni claves: el modelo se simula con un guion (`tests/modelo_simulado.py`), y Redis, con un falso en memoria.

```powershell
uv run python -m pytest -q
```

205 tests. Además de los de la pre-entrega 6 (herramientas, supervisor, validación, grafo, límites), cubren:

- la API: el `POST` responde en menos de 0,3 s aunque el grafo tarde, y 5 pedidos concurrentes juntos en menos de
  1,5 s;
- los flujos de aprobación y rechazo, `FAILED` (grafo que falla, modelo caído, guardado que falla, reinicio), 404, 409 y
  422, y el 503 sin Redis;
- el nodo HITL, la pausa por tope de tokens, un especialista en bucle y un trabajo con las dos pausas;
- un trabajo ilegible en Redis, que no impide arrancar, y los errores de `probar_carga.py`;
- la configuración del servicio y la observabilidad.

Los 5 de `tests/test_redis.py` usan el Redis real: la pausa sobrevive a un reinicio, el trabajo y sus checkpoints se
guardan con vencimiento, el aviso al arrancar sin Redis es claro y la API funciona de punta a punta. Borran lo que crean y
no tocan los trabajos de la API. Si Redis no está levantado, se saltean.

## Límites conocidos

- **Los trabajos en `QUEUED` o `RUNNING` no se retoman solos si la API se reinicia:** pasan a `FAILED` y hay que enviarlos
  de nuevo. Para retomarlos haría falta un worker aparte (Arq o Celery), que la consigna deja como opcional.
- **Una sola API por Redis:** al arrancar da por cortados todos los trabajos a medias, así que una segunda API con el mismo
  Redis marcaría como `FAILED` los de la primera.
- **Phoenix muestra P50 y P99 en el encabezado de cada pestaña;** P95 aparece en el gráfico *Trace latency* de la
  pestaña *Metrics*.
- **Phoenix escribe el costo de cada traza como `<$0.01`**, porque redondea a centavos. El valor exacto está en su pantalla
  *GraphQL* y en la salida de `probar_carga.py`.
- **Las corridas con un modelo real no son deterministas:** el recorrido, la cantidad de pasos y el costo varían entre
  corridas.
- **La API no tiene autenticación:** cualquiera que llegue al puerto puede aprobar una pausa. Por eso escucha solo en
  `127.0.0.1`; para exponerla haría falta un token o un usuario por cada aprobación.
- **El resto de los límites del orquestador** (búsqueda léxica, validación hecha por el mismo modelo, recorte de
  aportes) son los de la pre-entrega 6.

## Variables de entorno

| Variable | Por defecto | Qué hace |
|---|---|---|
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | (obligatorias con Anthropic) | Clave y modelo |
| `LLM_PROVIDER` | `anthropic` | `anthropic` u `openai` |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | vacías | Clave y modelo; obligatorias solo con `LLM_PROVIDER=openai` (sin probar con una clave real) |
| `LLM_MAX_TOKENS`, `LLM_TIMEOUT`, `LLM_MAX_RETRIES` | 4096, 30, 2 | Límites de la llamada |
| `MAX_PASOS`, `MAX_REVISIONES` | 6, 1 | Decisiones del supervisor y revisiones permitidas |
| `RECURSION_LIMIT`, `RECURSION_ESPECIALISTA` | 40, 12 | Techos de pasos del grafo y de cada especialista |
| `TOPE_TOKENS` | 50000 | Tokens de un trabajo a partir de los cuales el supervisor pide aprobación para seguir |
| `REDIS_URL` | `redis://127.0.0.1:6379` | Redis para trabajos y checkpoints |
| `WORKERS` | 5 | Trabajos que se procesan a la vez |
| `HORAS_TRABAJO` | 24 | Vencimiento de cada trabajo y de sus checkpoints en Redis |
| `PHOENIX_ENDPOINT` | `http://127.0.0.1:6006/v1/traces` | A dónde se mandan las trazas |
| `PHOENIX_PROYECTO` | `orquestador` | Proyecto de Phoenix |
