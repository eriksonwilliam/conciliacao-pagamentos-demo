import os
import re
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
    assert "Falha na execução" in capsys.readouterr().err


def test_execucao_real_pela_linha_de_comando(tmp_path: Path) -> None:
    arquivo = DADOS / "pagamentos-externos.csv"
    comando = [sys.executable, "-m", "conciliacao", "importar", str(arquivo)]
    comando += ["--origem", "externo", "--banco", str(tmp_path / "demo.db")]
    execucao = subprocess.run(
        comando, capture_output=True, encoding="utf-8", env=os.environ, check=True
    )
    assert "Aceitos: 3\nRejeitados: 0" in execucao.stdout


def test_conciliar_cobre_exato_aproximado_e_ambiguo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    banco = ["--banco", str(tmp_path / "demo.db")]
    for origem in ("interno", "externo"):
        arquivo = str(DADOS / f"casamento-{origem}s.csv")
        assert executar(["importar", arquivo, "--origem", origem, *banco]) == 0
    capsys.readouterr()

    assert executar(["conciliar", *banco]) == 0
    _, _, resumo = capsys.readouterr().out.split("\n", 2)
    assert resumo == (
        "Casamentos novos: 2\n"
        "  referencia_exata: 1\n"
        "  valor_data_identificador: 1\n"
        "Registros pendentes: 7\n"
        "  ambiguo: 3\n"
        "  referencia_com_diferenca: 2\n"
        "  sem_par: 2\n"
        "Registros esperados: 0\n"
        "Casamentos:\n"
        "  FIC-INT-0101 = FIC-EXT-0101 [referencia_exata, confiança alta]\n"
        "  FIC-INT-0102 = FIC-EXT-0102 [valor_data_identificador, confiança media]\n"
        "Pendências:\n"
        "  interno FIC-INT-0103: [ambiguo] candidatos: FIC-EXT-0103, FIC-EXT-0104\n"
        "  interno FIC-INT-0105: [referencia_com_diferenca] candidatos: FIC-EXT-0105\n"
        "  interno FIC-INT-0106: [sem_par]\n"
        "  externo FIC-EXT-0103: [ambiguo] candidatos: FIC-INT-0103\n"
        "  externo FIC-EXT-0104: [ambiguo] candidatos: FIC-INT-0103\n"
        "  externo FIC-EXT-0105: [referencia_com_diferenca] candidatos: FIC-INT-0105\n"
        "  externo FIC-EXT-0107: [sem_par]\n"
    )

    concorrente = tmp_path / "concorrente.csv"
    concorrente.write_text(
        "identificador,data,valor,referencia\nFIC-EXT-0999,2026-02-02,100.00,FIC-REF-3001\n",
        encoding="utf-8",
    )
    assert executar(["importar", str(concorrente), "--origem", "externo", *banco]) == 0
    assert executar(["conciliar", *banco]) == 0
    saida = capsys.readouterr().out
    assert "Casamentos novos: 0" in saida
    assert "FIC-EXT-0999: [ambiguo] candidatos: FIC-INT-0101 (já casado com FIC-EXT-0101)" in saida


def test_conciliar_banco_sem_registros(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    banco = tmp_path / "vazio.db"
    banco.touch()
    assert executar(["conciliar", "--banco", str(banco)]) == 0
    assert capsys.readouterr().out.endswith("sem_par: 0\nRegistros esperados: 0\n")


def test_conciliar_nao_cria_banco_inexistente(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    banco = tmp_path / "ausente.db"
    assert executar(["conciliar", "--banco", str(banco)]) == 1
    assert "banco não encontrado" in capsys.readouterr().err
    assert not banco.exists()


def test_divergencias_mostra_totais_grupos_e_procedencia(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arquivo_do_banco = tmp_path / "demo.db"
    banco = ["--banco", str(arquivo_do_banco)]
    for origem in ("interno", "externo"):
        arquivo = str(DADOS / f"divergencias-{origem}s.csv")
        assert executar(["importar", arquivo, "--origem", origem, *banco]) == 0

    assert executar(["divergencias", *banco]) == 1
    assert "execute o comando conciliar antes" in capsys.readouterr().err

    assert executar(["conciliar", *banco]) == 0
    capsys.readouterr()
    antes = arquivo_do_banco.read_bytes()
    assert executar(["divergencias", *banco]) == 0
    saida = capsys.readouterr().out
    assert arquivo_do_banco.read_bytes() == antes

    assert saida.startswith(
        "Registros: 20\n  conciliados: 2\n  em divergência: 18\n  esperados: 0\n"
        "Divergências: 9 (1482.80 em aberto)\nCasos esperados: 0 (0.00 em aberto)\nPor tipo:\n"
    )
    assert "  duplicado: 1 (80.00 em aberto)\n" in saida
    assert "  2026-03 valor_alterado: 1 (120.00 em aberto)\n" in saida
    assert (
        "  [baixa] valor_divergente + data_divergente: 10.00 em aberto, 2026-04, valor_alterado\n"
        "    interno FIC-INT-0207 2026-04-03 200.00 FIC-REF-4007"
        " (pendente; divergencias-internos.csv, linha 8, importação "
    ) in saida


def test_divergencias_em_banco_sem_registros(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    banco = tmp_path / "vazio.db"
    banco.touch()
    assert executar(["divergencias", "--banco", str(banco)]) == 0
    assert capsys.readouterr().out.endswith("  ambiguo: 0 (0.00 em aberto)\n")


def test_revisao_completa_pela_linha_de_comando(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    banco = ["--banco", str(tmp_path / "demo.db")]
    assinatura = ["--autor", "FIC-ana", "--comentario", "conferido"]

    def rodar(*argumentos: str, codigo: int = 0) -> str:
        assert executar([*argumentos, *banco]) == codigo
        saida = capsys.readouterr()
        return saida.err if codigo else saida.out

    for origem in ("interno", "externo"):
        rodar("importar", str(DADOS / f"revisao-{origem}s.csv"), "--origem", origem)
    rodar("conciliar")

    inicial = rodar("fila")
    assert inicial.startswith("Na fila: 4 (840.30 em aberto)\n")
    assert (
        "[alta] data_divergente: 0.00 em aberto"
        " (priorizado pelo valor envolvido, 5000.00), 2026-05, data_incorreta\n"
    ) in inicial
    codigos = re.findall(r"^Caso (\w+), idade \d+ dia", inicial, re.MULTILINE)
    assert len(codigos) == 4

    rodar("casar", "--interno", "FIC-INT-0302", "--externo", "FIC-EXT-0392", *assinatura)
    rodar("manter", codigos[0], *assinatura)
    saida = rodar("esperado", codigos[3], *assinatura)
    assert saida.startswith("Decisão registrada\n  3. esperado, FIC-ana, ")

    revisada = rodar("fila")
    assert revisada.startswith(
        "Na fila: 1 (0.00 em aberto)\n"
        "Casos esperados: 1 (0.30 em aberto)\n"
        "Registros conciliados: 2 de 6\n"
    )
    assert "    última análise: FIC-ana: conferido\n" in revisada
    assert "  esperados: 2\n" in rodar("divergencias")

    for numero in ("1", "2", "3"):
        rodar("desfazer", numero, *assinatura)
    assert rodar("fila") == inicial

    historico = rodar("historico")
    assert historico.startswith("Decisões: 6\n  1. casar, FIC-ana, ")
    assert "    registros: interno FIC-INT-0302, externo FIC-EXT-0392\n" in historico
    assert "    desfeita pela decisão 4\n" in historico
    assert "  4. desfazer a decisão 1, FIC-ana, " in historico

    assert "Decisão recusada: a decisão 1 já foi desfeita" in rodar(
        "desfazer", "1", *assinatura, codigo=1
    )
    assert "autor deve ser fictício" in rodar(
        "manter", codigos[0], "--autor", "ana", "--comentario", "x", codigo=1
    )


def test_conciliar_separa_esperados_dos_pendentes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    banco = ["--banco", str(tmp_path / "demo.db")]
    assinatura = ["--autor", "FIC-ana", "--comentario", "conferido"]

    def rodar(*argumentos: str) -> str:
        assert executar([*argumentos, *banco]) == 0
        return capsys.readouterr().out

    for origem in ("interno", "externo"):
        rodar("importar", str(DADOS / f"revisao-{origem}s.csv"), "--origem", origem)
    assert "Registros pendentes: 6\n" in rodar("conciliar")
    *_, codigo = re.findall(r"^Caso (\w+)", rodar("fila"), re.MULTILINE)

    rodar("esperado", codigo, *assinatura)
    saida = rodar("conciliar")
    assert "Registros pendentes: 4\n" in saida
    assert "  referencia_com_diferenca: 2\n" in saida
    assert "Registros esperados: 2\n" in saida
    assert "0303" not in saida

    rodar("desfazer", "1", *assinatura)
    saida = rodar("conciliar")
    assert "Registros pendentes: 6\n" in saida
    assert "Registros esperados: 0\n" in saida

    rodar("esperado", codigo, *assinatura)
    novo = tmp_path / "novo.csv"
    novo.write_text(
        "identificador,data,valor,referencia\nFIC-EXT-0399,2026-05-06,35.60,FIC-REF-5003\n",
        encoding="utf-8",
    )
    rodar("importar", str(novo), "--origem", "externo")
    saida = rodar("conciliar")
    assert "Registros pendentes: 7\n" in saida
    assert "Registros esperados: 0\n" in saida
