import pytest
from pydantic import ValidationError

from app import herramientas
from app.herramientas import (
    HERRAMIENTAS_ANALISTA,
    HERRAMIENTAS_INVESTIGADOR,
    buscar_en_apuntes,
    calcular,
    calcular_metricas,
    cargar_indice,
    cargar_secciones,
    tokenizar,
)


@pytest.fixture
def apuntes(tmp_path, monkeypatch):
    (tmp_path / "metricas.md").write_text(
        "# Apuntes: métricas\n\n## F1-Score\nEl F1-Score es la media armónica entre precisión y recall.\n\n"
        "## Precisión\nLa precisión mide cuánto de lo recuperado es relevante.\n",
        encoding="utf-8",
    )
    (tmp_path / "pinecone.md").write_text(
        "# Apuntes: Pinecone\n\n## Namespaces\nUn namespace separa los datos de cada cliente dentro de un índice.\n",
        encoding="utf-8",
    )
    cargar_indice.cache_clear()
    monkeypatch.setattr(herramientas, "DATA_DIR", tmp_path)
    yield tmp_path
    cargar_indice.cache_clear()


def test_las_herramientas_de_cada_agente_estan_acotadas():
    assert [h.name for h in HERRAMIENTAS_INVESTIGADOR] == ["buscar_en_apuntes"]
    assert [h.name for h in HERRAMIENTAS_ANALISTA] == ["calcular_metricas", "calcular"]


@pytest.mark.parametrize("herramienta", HERRAMIENTAS_INVESTIGADOR + HERRAMIENTAS_ANALISTA, ids=lambda h: h.name)
def test_cada_herramienta_se_describe_para_el_modelo(herramienta):
    assert len(herramienta.description) > 100 and "Usala" in herramienta.description
    assert herramienta.args_schema.model_config["extra"] == "forbid"


def test_tokenizar_quita_tildes_y_palabras_vacias():
    assert tokenizar("¿Qué es el F1-Score de la precisión?") == ["f1", "score", "precision"]


@pytest.mark.parametrize("consulta", ["F1–Score", "F1‑Score", "F1—Score", "F1 Score"])
async def test_los_guiones_tipograficos_separan_palabras(consulta):
    assert tokenizar(consulta) == ["f1", "score"]
    resultado = await buscar_en_apuntes.ainvoke({"consulta": consulta})
    assert resultado["resultados"][0]["fuente"] == "metricas-de-recuperacion.md"


async def test_busca_y_devuelve_fuente_seccion_y_texto(apuntes):
    resultado = await buscar_en_apuntes.ainvoke({"consulta": "media armónica del F1-Score"})
    primero = resultado["resultados"][0]
    assert (primero["fuente"], primero["seccion"]) == ("metricas.md", "F1-Score")
    assert "media armónica" in primero["texto"]


async def test_busca_en_otro_archivo(apuntes):
    resultado = await buscar_en_apuntes.ainvoke({"consulta": "namespace cliente"})
    assert resultado["resultados"][0]["fuente"] == "pinecone.md"


async def test_sin_coincidencias_devuelve_error_en_espanol(apuntes):
    resultado = await buscar_en_apuntes.ainvoke({"consulta": "zanahoria hervida"})
    assert resultado["error"] == "sin_resultados" and "zanahoria" in resultado["mensaje"]


@pytest.mark.parametrize("cantidad", [1, 5])
async def test_max_resultados_en_los_limites(apuntes, cantidad):
    resultado = await buscar_en_apuntes.ainvoke({"consulta": "precisión recall cliente", "max_resultados": cantidad})
    assert 1 <= len(resultado["resultados"]) <= cantidad


@pytest.mark.parametrize("cantidad", [0, 6])
async def test_max_resultados_fuera_de_rango(apuntes, cantidad):
    with pytest.raises(ValidationError):
        await buscar_en_apuntes.ainvoke({"consulta": "precisión", "max_resultados": cantidad})


async def test_texto_largo_se_recorta(apuntes, tmp_path):
    (tmp_path / "largo.md").write_text("# L\n\n## Tema\n" + "palabra " * 600, encoding="utf-8")
    cargar_indice.cache_clear()
    resultado = await buscar_en_apuntes.ainvoke({"consulta": "palabra"})
    assert len(resultado["resultados"][0]["texto"]) == herramientas.MAX_TEXTO


def test_ninguna_seccion_de_los_apuntes_reales_se_recorta():
    assert max(len(s["texto"]) for s in cargar_secciones(herramientas.DATA_DIR)) <= herramientas.MAX_TEXTO


async def test_los_apuntes_reales_responden_por_el_f1():
    cargar_indice.cache_clear()
    resultado = await buscar_en_apuntes.ainvoke({"consulta": "F1-Score media armónica precisión recall"})
    assert "metricas-de-recuperacion.md" in [r["fuente"] for r in resultado["resultados"]]


async def test_f1_con_los_valores_de_la_demo():
    assert await calcular_metricas.ainvoke({"precision": 0.43, "recall": 1}) == {
        "precision": 0.43,
        "recall": 1.0,
        "f1": 0.6014,
    }


async def test_f1_con_precision_y_recall_en_cero():
    assert (await calcular_metricas.ainvoke({"precision": 0, "recall": 0}))["f1"] == 0.0


@pytest.mark.parametrize("valores", [{"precision": 1.01, "recall": 0.5}, {"precision": 0.5, "recall": -0.1}])
async def test_f1_fuera_de_rango(valores):
    with pytest.raises(ValidationError):
        await calcular_metricas.ainvoke(valores)


async def test_f1_rechaza_campos_de_mas():
    with pytest.raises(ValidationError):
        await calcular_metricas.ainvoke({"precision": 0.5, "recall": 0.5, "beta": 2})


@pytest.mark.parametrize(
    "expresion,esperado",
    [("2 + 3 * 4", 14.0), ("(3 + 4) * 2 / 7", 2.0), ("2 ** 10", 1024.0), ("-5 + 8", 3.0), ("10 % 4", 2.0), ("9 // 2", 4.0)],
)
async def test_calcular(expresion, esperado):
    assert (await calcular.ainvoke({"expresion": expresion}))["resultado"] == esperado


async def test_calcular_devuelve_diez_cifras_significativas():
    assert (await calcular.ainvoke({"expresion": "1 / 3"}))["resultado"] == 0.3333333333
    assert (await calcular.ainvoke({"expresion": "1 / 3 ** 15"}))["resultado"] == 6.969171938e-08
    assert (await calcular.ainvoke({"expresion": "0.0000004 * 3"}))["resultado"] == 1.2e-06


async def test_los_exponentes_negativos_dan_el_numero_correcto():
    assert (await calcular.ainvoke({"expresion": "2 ** -10"}))["resultado"] == 0.0009765625
    assert (await calcular.ainvoke({"expresion": "2 ** -1000"}))["resultado"] == 9.332636185e-302


async def test_calcular_con_coma_decimal_explica_como_escribirla():
    resultado = await calcular.ainvoke({"expresion": "0,43 * 2"})
    assert resultado["error"] == "expresion_invalida" and "Usá punto decimal" in resultado["mensaje"]


@pytest.mark.parametrize("expresion", ["__import__('os')", "abs(-3)", "a + 1", "2 +", "'x' * 3", "True + 1"])
async def test_calcular_no_ejecuta_codigo(expresion):
    resultado = await calcular.ainvoke({"expresion": expresion})
    assert resultado["error"] == "expresion_invalida"


@pytest.mark.parametrize("expresion", ["(-8) ** 0.5", "(-8) ** (1 / 3)"])
async def test_calcular_raiz_de_un_negativo_devuelve_error_en_espanol(expresion):
    resultado = await calcular.ainvoke({"expresion": expresion})
    assert resultado["error"] == "expresion_invalida" and "no es un número real" in resultado["mensaje"]


async def test_calcular_potencia_negativa_con_exponente_entero():
    assert (await calcular.ainvoke({"expresion": "(-2) ** 3"}))["resultado"] == -8.0


async def test_calcular_division_por_cero():
    assert (await calcular.ainvoke({"expresion": "1 / 0"}))["error"] == "division_por_cero"


@pytest.mark.parametrize(
    ("expresion", "esperado"),
    [("1.01 ** 365", 37.78343433), ("1.05 ** 120", 348.9119857), ("0.5 ** 2000", 0.0), ("2 ** 1000", 1.071508607e301)],
)
async def test_calcular_exponentes_grandes_sin_partir_la_cuenta(expresion, esperado):
    assert (await calcular.ainvoke({"expresion": expresion}))["resultado"] == esperado


@pytest.mark.parametrize("expresion", ["2 ** 1024", "(10 ** 100) ** 100", "1e200 ** 2", "2.0 ** 1e308"])
async def test_calcular_un_resultado_demasiado_grande_avisa_en_castellano(expresion):
    resultado = await calcular.ainvoke({"expresion": expresion})
    assert resultado == {"error": "expresion_invalida", "mensaje": "El resultado es demasiado grande para calcularlo."}


async def test_calcular_desbordamiento():
    assert (await calcular.ainvoke({"expresion": "10.0 ** 100 * 10.0 ** 100 * 10.0 ** 100 * 10.0 ** 100"}))["error"] == "expresion_invalida"


@pytest.mark.parametrize("expresion", ["", "1" * 201])
async def test_calcular_largo_de_la_expresion(expresion):
    with pytest.raises(ValidationError):
        await calcular.ainvoke({"expresion": expresion})


@pytest.mark.parametrize("consulta", ["top-k recomendado", "top_k recomendado", "valor de top-k recomendado para recuperación"])
async def test_top_k_se_encuentra_con_guion_o_con_guion_bajo(consulta):
    resultado = await buscar_en_apuntes.ainvoke({"consulta": consulta})
    assert "entre 3 y 5" in " ".join(r["texto"] for r in resultado["resultados"])
