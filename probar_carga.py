import argparse
import asyncio
import statistics
import sys
import time

import httpx

PREGUNTAS = [
    "Buscá en los apuntes cómo se define el F1-Score y calculalo para precisión 0,43 y recall 1,00.",
    "Comparame Precision@k y Recall@k según los apuntes y calculá el F1 con precisión 0,5 y recall 0,25.",
    "What do the notes say about hybrid search with BM25 and RRF? Summarize in two sentences.",
    "¿Qué top-k recomiendan los apuntes y cuántos chunks recupero en total con 3 consultas?",
    "¿Qué es el chunking según los apuntes y para qué sirve el solapamiento?",
]
FINALES = {"WAITING_APPROVAL", "COMPLETED", "FAILED"}
CONSULTA_COSTO = "query ($id: String!) { getProjectSessionById(sessionId: $id) { costSummary { total { cost tokens } } } }"


async def una(api: httpx.AsyncClient, pregunta: str, espera: float, limite: float) -> dict:
    inicio = time.perf_counter()
    respuesta = await api.post("/tasks", json={"pregunta": pregunta})
    respuesta.raise_for_status()
    encolado = (time.perf_counter() - inicio) * 1000
    job_id = respuesta.json()["job_id"]
    estado = "SIN_TERMINAR"
    while time.perf_counter() - inicio < limite:
        respuesta = await api.get(f"/tasks/{job_id}")
        if respuesta.status_code == 404:
            estado = "NO_EXISTE"
            break
        respuesta.raise_for_status()
        if respuesta.json()["estado"] in FINALES:
            estado = respuesta.json()["estado"]
            break
        await asyncio.sleep(espera)
    return {"job_id": job_id, "estado": estado, "ms_encolar": encolado, "s_total": time.perf_counter() - inicio}


async def costo(phoenix: httpx.AsyncClient, url: str, job_id: str, intentos: int) -> dict | None:
    for _ in range(intentos):
        try:
            datos = (await phoenix.post(url, json={"query": CONSULTA_COSTO, "variables": {"id": job_id}})).json()
        except (httpx.HTTPError, ValueError):
            return None
        sesion = (datos.get("data") or {}).get("getProjectSessionById")
        if sesion and sesion["costSummary"]["total"]["cost"]:
            return sesion["costSummary"]["total"]
        await asyncio.sleep(1)
    return None


def percentil(valores: list[float], p: int) -> float:
    return statistics.quantiles(valores, n=100, method="inclusive")[p - 1] if len(valores) > 1 else valores[0]


async def main() -> int:
    parser = argparse.ArgumentParser(description="Lanza consultas concurrentes contra la API y mide los tiempos.")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--cantidad", type=int, default=5)
    parser.add_argument("--espera", type=float, default=0.5)
    parser.add_argument("--limite", type=float, default=300)
    parser.add_argument("--phoenix", default="http://127.0.0.1:6006/graphql")
    args = parser.parse_args()
    if args.cantidad < 1:
        parser.error("--cantidad tiene que ser 1 o más")
    preguntas = [PREGUNTAS[n % len(PREGUNTAS)] for n in range(args.cantidad)]
    async with httpx.AsyncClient(base_url=args.url, timeout=30) as api:
        inicio = time.perf_counter()
        try:
            resultados = await asyncio.gather(*(una(api, p, args.espera, args.limite) for p in preguntas))
        except httpx.HTTPError as error:
            print(f"La API no respondió bien en {args.url} ({type(error).__name__}). Revisá que esté levantada.")
            return 1
        total = time.perf_counter() - inicio
    print("Esperando que Phoenix reciba las trazas...")
    await asyncio.sleep(6)
    async with httpx.AsyncClient(timeout=10) as phoenix:
        costos = await asyncio.gather(*(costo(phoenix, args.phoenix, r["job_id"], 15) for r in resultados))
    for r, c in zip(resultados, costos):
        gasto = f"costo {c['cost']:.5f} USD  {c['tokens']:7.0f} tokens" if c else "sin costo en Phoenix"
        print(f"{r['job_id']}  {r['estado']:<16} encolado en {r['ms_encolar']:4.0f} ms  terminado en {r['s_total']:5.1f} s  {gasto}")
    tiempos = [r["s_total"] for r in resultados]
    print(f"{args.cantidad} consultas en {total:.1f} s; p50 {percentil(tiempos, 50):.1f} s; p95 {percentil(tiempos, 95):.1f} s")
    gastos = [c["cost"] for c in costos if c]
    if gastos:
        print(f"Costo total {sum(gastos):.5f} USD; promedio por ejecución {statistics.mean(gastos):.5f} USD")
    return 0 if all(r["estado"] == "COMPLETED" for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
