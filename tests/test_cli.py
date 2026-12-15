import os
import subprocess
import sys
from pathlib import Path

import pytest

from conciliacao.infrastructure.cli import executar

DADOS = Path(__file__).parent.parent / "dados-ficticios"


def test_resumo_mostra_aceitos_rejeitados_e_motivos(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argumentos = ["importar", str(DADOS / "pagamentos-com-erros.csv"), "--origem", "interno"]
    argumentos += ["--banco", str(tmp_path / "demo.db")]

    assert executar(argumentos) == 0
    saida = capsys.readouterr().out
    assert "(nova)" in saida
    assert "Linhas: 8\nAceitos: 2\nRejeitados: 6\n" in saida
    assert "  campo_obrigatorio: 1\n" in saida
    assert "  linha 6: [duplicado_no_arquivo]" in saida

    assert executar(argumentos) == 0
    assert "(repetida, nada foi gravado)" in capsys.readouterr().out


def test_resumo_sem_rejeicoes_omite_motivos(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arquivo = str(DADOS / "pagamentos-internos.csv")
    banco = str(tmp_path / "demo.db")
    assert executar(["importar", arquivo, "--origem", "interno", "--banco", banco]) == 0
    assert "Motivos" not in capsys.readouterr().out


def test_erros_saem_com_codigo_um(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    vazio = tmp_path / "vazio.csv"
    vazio.touch()
    opcoes = ["--origem", "externo", "--banco", str(tmp_path / "demo.db")]
    assert executar(["importar", str(vazio), *opcoes]) == 1
    assert "Arquivo recusado: o arquivo está vazio" in capsys.readouterr().err
    assert executar(["importar", str(tmp_path / "ausente.csv"), *opcoes]) == 1
    assert "Falha na importação" in capsys.readouterr().err


def test_execucao_real_pela_linha_de_comando(tmp_path: Path) -> None:
    arquivo = DADOS / "pagamentos-externos.csv"
    comando = [sys.executable, "-m", "conciliacao", "importar", str(arquivo)]
    comando += ["--origem", "externo", "--banco", str(tmp_path / "demo.db")]
    execucao = subprocess.run(
        comando, capture_output=True, encoding="utf-8", env=os.environ, check=True
    )
    assert "Aceitos: 3\nRejeitados: 0" in execucao.stdout
