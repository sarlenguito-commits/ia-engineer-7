from app import observability
from app.config import ServicioSettings


class InstrumentadorFalso:
    def instrument(self, tracer_provider):
        self.proveedor = tracer_provider


def test_apaga_las_trazas_propias_del_sdk_para_no_contar_dos_veces(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_OPEN_TELEMETRY", raising=False)
    monkeypatch.setattr(observability, "register", lambda **opciones: "proveedor")
    monkeypatch.setattr(observability, "LangChainInstrumentor", InstrumentadorFalso)

    proveedor = observability.iniciar_observabilidad(ServicioSettings())

    assert proveedor == "proveedor"
    assert observability.os.environ["ANTHROPIC_OPEN_TELEMETRY"] == "false"


def test_respeta_si_ya_se_eligio_otra_cosa(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_OPEN_TELEMETRY", "true")
    monkeypatch.setattr(observability, "register", lambda **opciones: "proveedor")
    monkeypatch.setattr(observability, "LangChainInstrumentor", InstrumentadorFalso)

    observability.iniciar_observabilidad(ServicioSettings())

    assert observability.os.environ["ANTHROPIC_OPEN_TELEMETRY"] == "true"
