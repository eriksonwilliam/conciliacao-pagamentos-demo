"""O exemplo publicado é regenerado pela linha de comando e conferido."""

import csv
import re
from pathlib import Path

import pytest

from conciliacao.infrastructure.cli import executar

RAIZ = Path(__file__).parent.parent
DADOS = RAIZ / "dados-ficticios"
EXEMPLO = RAIZ / "exemplos" / "relatorio"
ASSINATURA = ("--autor", "FIC-ana", "--comentario", "conferido")


@pytest.fixture
def rodar(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    def rodar(*argumentos: str, codigo: int = 0) -> str:
        assert executar([*argumentos, "--banco", str(tmp_path / "demo.db")]) == codigo
        saida = capsys.readouterr()
        return saida.err if codigo else saida.out

    for massa in ("divergencias", "revisao"):
        for origem in ("interno", "externo"):
            rodar("importar", str(DADOS / f"{massa}-{origem}s.csv"), "--origem", origem)
    assert "execute o comando conciliar antes" in rodar("relatorio", codigo=1)
    rodar("conciliar")
    rodar("casar", "--interno", "FIC-INT-0302", "--externo", "FIC-EXT-0392", *ASSINATURA)
    codigos = {}
    for bloco in rodar("fila").split("\nCaso ")[1:]:
        for identificador in re.findall(r"(?:interno|externo) (\S+)", bloco):
            codigos[identificador] = bloco.split(",")[0]
    rodar("manter", codigos["FIC-INT-0301"], *ASSINATURA)
    rodar("esperado", codigos["FIC-INT-0303"], *ASSINATURA)
    return rodar


def ler(arquivo: Path) -> list[dict[str, str]]:
    with arquivo.open(encoding="utf-8", newline="") as aberto:
        return list(csv.DictReader(aberto))


def test_exemplo_publicado_e_o_que_o_comando_gera(rodar, tmp_path: Path) -> None:
    rodar("relatorio", "--exportar", str(tmp_path / "saida" / "relatorio"))
    for nome in ("resumo.csv", "pendencias.csv"):
        gerado = (tmp_path / "saida" / "relatorio" / nome).read_bytes()
        assert gerado == (EXEMPLO / nome).read_bytes()


def test_totais_do_exemplo_conferem_com_a_massa() -> None:
    # Calculados à mão a partir de divergencias-*.csv e revisao-*.csv. Ordem: importados,
    # automáticos, manuais, divergentes, em revisão, esperados, taxa, casos e valor.
    esperado = {
        "2026-03": ["8", "2", "0", "6", "0", "0", "25.00", "4", "1320.50"],
        "2026-04": ["12", "0", "0", "12", "0", "0", "0.00", "5", "162.30"],
        "2026-05": ["6", "0", "2", "0", "2", "2", "0.00", "1", "0.00"],
        "total": ["26", "2", "2", "18", "2", "2", "7.69", "10", "1482.80"],
    }
    resumo = {linha.pop("periodo"): list(linha.values()) for linha in ler(EXEMPLO / "resumo.csv")}
    assert resumo == esperado


def test_exemplo_usa_apenas_dados_ficticios() -> None:
    pendencias = ler(EXEMPLO / "pendencias.csv")
    assert len(pendencias) == 20
    for linha in pendencias:
        assert linha["identificador"].startswith("FIC-")
        assert linha["referencia"].startswith("FIC-REF-")
        assert (DADOS / linha["arquivo"]).is_file()


def test_texto_mostra_taxa_situacoes_e_pendencias(rodar) -> None:
    saida = rodar("relatorio")
    assert saida.startswith(
        "Período 2026-03\n"
        "  importados: 8\n"
        "  conciliados automaticamente: 2\n"
        "  conciliados manualmente: 0\n"
        "  divergentes: 6\n"
        "  em revisão: 0\n"
        "  esperados: 0\n"
        "  taxa de conciliação automática: 25.00%\n"
        "  casos pendentes: 4 (1320.50 em aberto)\n"
        "Período 2026-04\n"
    )
    assert "data_divergente, 2026-05, em_revisao, 0.00 em aberto: FIC-INT-0301" in saida


def test_filtros_pela_linha_de_comando(rodar, tmp_path: Path) -> None:
    pasta = tmp_path / "filtrado"
    saida = rodar(
        *("relatorio", "--periodo", "2026-04", "--tipo", "valor_divergente"),
        *("--exportar", str(pasta)),
    )
    assert saida.startswith("Filtro por tipo: valor_divergente")
    assert "2026-03" not in saida
    assert [linha["periodo"] for linha in ler(pasta / "resumo.csv")] == ["2026-04", "total"]
    assert {linha["identificador"] for linha in ler(pasta / "pendencias.csv")} == {
        "FIC-INT-0207",
        "FIC-EXT-0207",
    }


def test_periodo_sem_registros_gera_relatorio_zerado(rodar, tmp_path: Path) -> None:
    saida = rodar("relatorio", "--periodo", "2020-01", "--exportar", str(tmp_path / "vazio"))
    assert "importados: 0\n" in saida
    assert "taxa de conciliação automática: sem registros\n" in saida
    assert "Pendências" not in saida
    assert ler(tmp_path / "vazio" / "pendencias.csv") == []
    assert ler(tmp_path / "vazio" / "resumo.csv")[0]["valor_pendente"] == "0.00"


@pytest.mark.parametrize("existente", ["resumo.csv", "pendencias.csv"])
def test_exportacao_nao_sobrescreve_nem_grava_pela_metade(
    rodar, tmp_path: Path, existente: str
) -> None:
    pasta = tmp_path / "ocupada"
    pasta.mkdir()
    (pasta / existente).write_text("original", encoding="utf-8")
    assert "o arquivo já existe" in rodar("relatorio", "--exportar", str(pasta), codigo=1)
    assert [arquivo.name for arquivo in pasta.iterdir()] == [existente]
    assert (pasta / existente).read_text(encoding="utf-8") == "original"


@pytest.mark.parametrize(
    "filtro",
    [
        ("--periodo", "2026-13"),
        ("--periodo", "2026-3"),
        ("--periodo", "03/2026"),
        ("--tipo", "inexistente"),
    ],
)
def test_filtro_invalido_e_recusado(
    filtro: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as saida:
        executar(["relatorio", *filtro])
    assert saida.value.code == 2
    assert filtro[1] in capsys.readouterr().err
