import pytest

from app.config import ConfigError, Settings, load_llm_settings, load_servicio_settings, load_settings
from app.models import BUILDERS, MODEL_PREFIXES, create_model, register_provider

ENV = {"ANTHROPIC_API_KEY": "clave-falsa", "ANTHROPIC_MODEL": "claude-haiku-5-5"}


def test_valores_por_defecto():
    settings = load_settings({})
    assert (settings.max_pasos, settings.max_revisiones, settings.recursion_limit, settings.recursion_especialista) == (6, 1, 40, 12)


@pytest.mark.parametrize(
    "env",
    [
        {"MAX_PASOS": "2"},
        {"MAX_PASOS": "20", "RECURSION_LIMIT": "49"},
        {"MAX_REVISIONES": "0"},
        {"MAX_REVISIONES": "3"},
        {"RECURSION_LIMIT": "10", "MAX_PASOS": "2", "MAX_REVISIONES": "0"},
        {"RECURSION_LIMIT": "100"},
        {"RECURSION_ESPECIALISTA": "4"},
        {"RECURSION_ESPECIALISTA": "30"},
    ],
)
def test_en_el_limite_se_acepta(env):
    load_settings(env)


@pytest.mark.parametrize(
    "env,necesario",
    [({"MAX_PASOS": "20"}, 49), ({"MAX_PASOS": "20", "MAX_REVISIONES": "3", "RECURSION_LIMIT": "58"}, 59), ({"RECURSION_LIMIT": "20"}, 21)],
)
def test_el_limite_de_recursion_tiene_que_alcanzar_para_el_tope_de_pasos(env, necesario):
    with pytest.raises(ConfigError, match=f"RECURSION_LIMIT tiene que ser al menos {necesario}"):
        load_settings(env)
    load_settings({**env, "RECURSION_LIMIT": str(necesario)})


@pytest.mark.parametrize(
    "variable,valor,mensaje",
    [
        ("MAX_PASOS", "1", "mayor o igual a 2"),
        ("MAX_PASOS", "21", "menor o igual a 20"),
        ("MAX_REVISIONES", "-1", "mayor o igual a 0"),
        ("MAX_REVISIONES", "4", "menor o igual a 3"),
        ("RECURSION_LIMIT", "9", "mayor o igual a 10"),
        ("RECURSION_LIMIT", "101", "menor o igual a 100"),
        ("RECURSION_ESPECIALISTA", "3", "mayor o igual a 4"),
        ("MAX_PASOS", "seis", "tiene que ser un número"),
    ],
)
def test_fuera_de_rango_avisa_en_espanol(variable, valor, mensaje):
    with pytest.raises(ConfigError, match=mensaje):
        load_settings({variable: valor})


def test_settings_rechaza_campos_de_mas():
    with pytest.raises(ValueError):
        Settings(max_pasos=3, otro=1)


def test_el_tope_de_tokens_por_defecto_alcanza_para_el_razonamiento_del_modelo():
    settings = load_llm_settings(ENV)
    assert (settings.max_tokens, settings.timeout, settings.max_retries) == (4096, 30.0, 2)
    assert load_llm_settings({**ENV, "LLM_MAX_TOKENS": "8192"}).max_tokens == 8192
    with pytest.raises(ConfigError, match="menor o igual a 8192"):
        load_llm_settings({**ENV, "LLM_MAX_TOKENS": "8193"})


def test_el_ejemplo_de_variables_nombra_todas_las_que_lee_la_configuracion():
    from pathlib import Path

    ejemplo = (Path(__file__).parent.parent / ".env.example").read_text(encoding="utf-8")
    nombres = {linea.split("=")[0] for linea in ejemplo.splitlines() if "=" in linea}
    leidas = {
        "LLM_PROVIDER", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MAX_TOKENS",
        "LLM_TIMEOUT", "LLM_MAX_RETRIES", "MAX_PASOS", "MAX_REVISIONES", "RECURSION_LIMIT", "RECURSION_ESPECIALISTA",
        "REDIS_URL", "WORKERS", "HORAS_TRABAJO", "PHOENIX_ENDPOINT", "PHOENIX_PROYECTO",
    }
    assert leidas <= nombres


def test_la_clave_no_se_muestra():
    settings = load_llm_settings(ENV)
    assert "clave-falsa" not in repr(settings)


@pytest.mark.parametrize(
    "env,mensaje",
    [
        ({}, "Falta ANTHROPIC_API_KEY"),
        ({"ANTHROPIC_API_KEY": "x"}, "Falta ANTHROPIC_MODEL"),
        ({**ENV, "ANTHROPIC_MODEL": "gpt-5"}, "no parece de anthropic"),
        ({**ENV, "LLM_PROVIDER": "otro"}, "Proveedor desconocido: otro"),
        ({**ENV, "LLM_MAX_TOKENS": "10"}, "mayor o igual a 64"),
    ],
)
def test_configuracion_del_modelo_incompleta(env, mensaje):
    with pytest.raises(ConfigError, match=mensaje):
        load_llm_settings(env)


def test_el_modelo_se_construye_sin_temperature():
    modelo = create_model(load_llm_settings(ENV))
    assert modelo.temperature is None and modelo.model == "claude-haiku-5-5"


def test_sumar_un_proveedor_no_toca_el_nucleo(monkeypatch):
    monkeypatch.setitem(BUILDERS, "falso", None)
    monkeypatch.setitem(MODEL_PREFIXES, "falso", ())

    @register_provider("falso", ("falso",))
    def construir(**kwargs):
        return kwargs["model"]

    settings = load_llm_settings({"LLM_PROVIDER": "falso", "FALSO_API_KEY": "x", "FALSO_MODEL": "falso-1"})
    assert create_model(settings) == "falso-1"


def test_el_proveedor_del_test_anterior_no_queda_registrado():
    assert "falso" not in BUILDERS and "falso" not in MODEL_PREFIXES


def test_el_servicio_tiene_valores_por_defecto_que_andan_en_local():
    servicio = load_servicio_settings({})
    assert (servicio.redis_url, servicio.workers, servicio.phoenix_endpoint) == (
        "redis://127.0.0.1:6379",
        5,
        "http://127.0.0.1:6006/v1/traces",
    )


@pytest.mark.parametrize(
    "env,mensaje",
    [
        ({"REDIS_URL": "http://localhost:6379"}, "String should match pattern"),
        ({"WORKERS": "0"}, "workers tiene que ser mayor o igual a 1"),
        ({"WORKERS": "21"}, "workers tiene que ser menor o igual a 20"),
        ({"WORKERS": "cinco"}, "workers tiene que ser un número"),
        ({"PHOENIX_ENDPOINT": "localhost:6006"}, "String should match pattern"),
    ],
)
def test_el_servicio_rechaza_valores_invalidos(env, mensaje):
    with pytest.raises(ConfigError, match=mensaje):
        load_servicio_settings(env)
