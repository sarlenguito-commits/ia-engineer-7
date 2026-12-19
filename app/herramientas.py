import ast
import asyncio
import logging
import math
import operator
import re
import unicodedata
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field
from rank_bm25 import BM25Okapi

logger = logging.getLogger("orquestador")

BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"
MAX_TEXTO = 1500
CIFRAS = 10
STOPWORDS = frozenset(
    "a al ante como con cual cuando de del desde donde el ella en entre es esta este esto la las le les lo los mas me mi "
    "no o para pero por porque que se si sin sobre son su sus un una uno y ya".split()
)
OPERACIONES: dict[type, Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}


DESCRIPCION_BUSQUEDA = (
    "Busca en los apuntes del curso de AI Engineering y devuelve los fragmentos más parecidos a la consulta. "
    "Cada resultado trae la fuente (archivo), la sección, el texto y un puntaje. Usala para encontrar definiciones, "
    "conceptos y fórmulas que estén escritos en los apuntes (RAG, métricas de recuperación, LangGraph, embeddings, "
    "Pinecone, asyncio, Pydantic). No sirve para cálculos ni para temas que no estén en los apuntes: en ese caso "
    'devuelve el error "sin_resultados".'
)
DESCRIPCION_METRICAS = (
    "Calcula el F1-Score (media armónica) a partir de una precisión y un recall, ambos entre 0 y 1. Devuelve la "
    "precisión, el recall y el f1 redondeado a 4 decimales. Usala cuando haya que resumir en un solo número el "
    "rendimiento de un sistema de recuperación. Si precisión y recall son 0, el f1 es 0."
)
DESCRIPCION_CALCULO = (
    "Evalúa una expresión aritmética con números y los operadores + - * / ** % // y paréntesis. Usala para cualquier "
    "cuenta que no sea el F1 (porcentajes, promedios, diferencias, sumas). Los decimales van con punto (0.43). No acepta "
    "nombres ni funciones. Devuelve el resultado con 10 cifras significativas o un error en español."
)


class EntradaBusqueda(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consulta: str = Field(min_length=2, max_length=200, description="Qué buscar en los apuntes del curso")
    max_resultados: int = Field(default=3, ge=1, le=5, description="Cuántos fragmentos devolver")


class EntradaMetricas(BaseModel):
    model_config = ConfigDict(extra="forbid")

    precision: float = Field(ge=0, le=1, description="Precisión, entre 0 y 1")
    recall: float = Field(ge=0, le=1, description="Recall, entre 0 y 1")


class EntradaCalculo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expresion: str = Field(min_length=1, max_length=200, description="Expresión aritmética, por ejemplo (3 + 4) * 2")


def tokenizar(texto: str) -> list[str]:
    separado = unicodedata.normalize("NFKD", texto.lower())
    sin_tildes = "".join(c for c in separado if not unicodedata.combining(c))
    return [p for p in re.findall(r"[a-z0-9]+", sin_tildes) if p not in STOPWORDS]


def cargar_secciones(data_dir: Path) -> list[dict[str, str]]:
    secciones = []
    for archivo in sorted(data_dir.glob("*.md")):
        titulo = archivo.stem
        actual: list[str] = []
        encabezado = titulo
        for linea in archivo.read_text(encoding="utf-8").splitlines():
            if linea.startswith("## "):
                if actual:
                    secciones.append({"fuente": archivo.name, "seccion": encabezado, "texto": " ".join(actual)})
                encabezado, actual = linea[3:].strip(), []
            elif not linea.startswith("# ") and linea.strip():
                actual.append(linea.strip())
        if actual:
            secciones.append({"fuente": archivo.name, "seccion": encabezado, "texto": " ".join(actual)})
    return secciones


@lru_cache(maxsize=4)
def cargar_indice(data_dir: Path) -> tuple[list[dict[str, str]], BM25Okapi]:
    secciones = cargar_secciones(data_dir)
    if not secciones:
        raise FileNotFoundError(f"No hay apuntes .md en {data_dir}")
    return secciones, BM25Okapi([tokenizar(f"{s['seccion']} {s['texto']}") for s in secciones])


@tool(args_schema=EntradaBusqueda, description=DESCRIPCION_BUSQUEDA)
async def buscar_en_apuntes(consulta: str, max_resultados: int = 3) -> dict[str, Any]:
    logger.info("Herramienta buscar_en_apuntes(%r)", consulta)
    return await asyncio.to_thread(buscar, consulta, max_resultados)


def buscar(consulta: str, max_resultados: int) -> dict[str, Any]:
    secciones, indice = cargar_indice(DATA_DIR)
    palabras = tokenizar(consulta)
    puntajes = indice.get_scores(palabras)
    comunes = set(palabras)
    orden = sorted(range(len(secciones)), key=lambda i: puntajes[i], reverse=True)
    elegidos = [
        i for i in orden if comunes & set(tokenizar(f"{secciones[i]['seccion']} {secciones[i]['texto']}"))
    ][:max_resultados]
    if not elegidos:
        return {"error": "sin_resultados", "mensaje": f"Los apuntes no tienen nada sobre {consulta!r}."}
    return {
        "resultados": [
            {
                "fuente": secciones[i]["fuente"],
                "seccion": secciones[i]["seccion"],
                "texto": secciones[i]["texto"][:MAX_TEXTO],
                "puntaje": round(float(puntajes[i]), 3),
            }
            for i in elegidos
        ]
    }


@tool(args_schema=EntradaMetricas, description=DESCRIPCION_METRICAS)
async def calcular_metricas(precision: float, recall: float) -> dict[str, float]:
    logger.info("Herramienta calcular_metricas(%s, %s)", precision, recall)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
    return {"precision": precision, "recall": recall, "f1": round(f1, 4)}


def evaluar(nodo: ast.AST) -> float:
    if isinstance(nodo, ast.Expression):
        return evaluar(nodo.body)
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, (int, float)) and not isinstance(nodo.value, bool):
        return float(nodo.value)
    if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, (ast.USub, ast.UAdd)):
        valor = evaluar(nodo.operand)
        return -valor if isinstance(nodo.op, ast.USub) else valor
    if isinstance(nodo, ast.BinOp) and type(nodo.op) in OPERACIONES:
        izquierda, derecha = evaluar(nodo.left), evaluar(nodo.right)
        resultado = OPERACIONES[type(nodo.op)](izquierda, derecha)
        if isinstance(resultado, complex):
            raise ValueError("el resultado no es un número real")
        return resultado
    raise ValueError("solo se permiten números y las operaciones + - * / ** % //")


@tool(args_schema=EntradaCalculo, description=DESCRIPCION_CALCULO)
async def calcular(expresion: str) -> dict[str, Any]:
    logger.info("Herramienta calcular(%r)", expresion)
    try:
        resultado = evaluar(ast.parse(expresion.strip(), mode="eval"))
    except ZeroDivisionError:
        return {"error": "division_por_cero", "mensaje": "La expresión divide por cero."}
    except OverflowError:
        return {"error": "expresion_invalida", "mensaje": "El resultado es demasiado grande para calcularlo."}
    except (SyntaxError, ValueError) as error:
        pista = " Usá punto decimal: 0.43, no 0,43." if "," in expresion else ""
        return {"error": "expresion_invalida", "mensaje": f"No pude evaluar {expresion!r}: {error}.{pista}"}
    if not math.isfinite(resultado):
        return {"error": "expresion_invalida", "mensaje": "El resultado no es un número finito."}
    return {"expresion": expresion.strip(), "resultado": float(f"{resultado:.{CIFRAS}g}")}


HERRAMIENTAS_INVESTIGADOR: list[BaseTool] = [buscar_en_apuntes]
HERRAMIENTAS_ANALISTA: list[BaseTool] = [calcular_metricas, calcular]
