import sys

import pytest

import probar_carga


async def test_si_la_api_esta_apagada_lo_dice_sin_traza(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["probar_carga.py", "--url", "http://127.0.0.1:1"])
    assert await probar_carga.main() == 1
    assert "La API no respondió bien en http://127.0.0.1:1" in capsys.readouterr().out


async def test_la_cantidad_tiene_que_ser_positiva(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["probar_carga.py", "--cantidad", "0"])
    with pytest.raises(SystemExit):
        await probar_carga.main()
    assert "--cantidad tiene que ser 1 o más" in capsys.readouterr().err
