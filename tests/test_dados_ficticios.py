import csv
from pathlib import Path

import pytest

ARQUIVOS = sorted((Path(__file__).parent.parent / "dados-ficticios").glob("*.csv"))


def test_ha_massa_ficticia() -> None:
    assert ARQUIVOS


@pytest.mark.parametrize("arquivo", ARQUIVOS, ids=lambda arquivo: arquivo.name)
def test_massa_usa_apenas_identificadores_e_referencias_ficticios(arquivo: Path) -> None:
    _, *linhas = arquivo.read_text(encoding="utf-8").splitlines()
    for linha in linhas:
        # Sem interpretar aspas, para alcançar também as linhas malformadas de propósito.
        campos = next(csv.reader([linha], quoting=csv.QUOTE_NONE))
        assert campos[0].startswith("FIC-"), linha
        assert campos[-1] == "" or campos[-1].startswith("FIC-REF-") or len(campos) == 3, linha
