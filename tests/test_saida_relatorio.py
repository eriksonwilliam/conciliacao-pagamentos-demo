import csv
from datetime import date
from pathlib import Path

import pytest

from conciliacao.application.emitir_relatorio import RelatorioEmitido
from conciliacao.domain.casamento import casar
from conciliacao.domain.divergencia import classificar
from conciliacao.domain.importacao import Origem, Pagamento, Procedencia
from conciliacao.domain.relatorio import Relatorio, gerar_relatorio
from conciliacao.infrastructure.cli import executar
from conciliacao.infrastructure.saida_relatorio import exportar_relatorio

INICIOS_DE_FORMULA = ["=", "+", "-", "@", "\t", "\r"]


def exportar(pasta: Path, inicio: str) -> tuple[list[list[str]], list[list[str]]]:
    """Exporta um relatório em que todo texto de origem externa começa com `inicio`."""
    pagamento = Pagamento(f"{inicio}FIC-1", date(2026, 3, 1), 1000, f"{inicio}FIC-REF-1")
    casamentos, pendencias = casar([pagamento], [])
    casos = classificar([pagamento], [], casamentos, pendencias)
    gerado = gerar_relatorio({Origem.INTERNO: [pagamento]}, casamentos, casos, (), [])
    # O período é sempre AAAA-MM; aqui é forçado para provar que resumo.csv também protege.
    relatorio = Relatorio({f"{inicio}2026-03": gerado.total}, gerado.total, gerado.pendencias)
    procedencias = {
        (Origem.INTERNO, pagamento.identificador): Procedencia("i", f"{inicio}arquivo.csv", 2)
    }
    exportar_relatorio(RelatorioEmitido(relatorio, procedencias), pasta)

    def ler(nome: str) -> list[list[str]]:
        with (pasta / nome).open(encoding="utf-8", newline="") as arquivo:
            return list(csv.reader(arquivo))

    return ler("resumo.csv"), ler("pendencias.csv")


@pytest.mark.parametrize("inicio", INICIOS_DE_FORMULA, ids=repr)
def test_exportacao_neutraliza_textos_que_seriam_formula(tmp_path: Path, inicio: str) -> None:
    resumo, pendencias = exportar(tmp_path, inicio)
    assert resumo[1][0] == f"'{inicio}2026-03"
    (caso,) = [dict(zip(pendencias[0], linha, strict=True)) for linha in pendencias[1:]]
    assert caso["identificador"] == f"'{inicio}FIC-1"
    assert caso["referencia"] == f"'{inicio}FIC-REF-1"
    assert caso["arquivo"] == f"'{inicio}arquivo.csv"
    for linha in (*resumo, *pendencias):
        assert not any(celula.startswith(tuple(INICIOS_DE_FORMULA)) for celula in linha)


def test_exportacao_nao_altera_textos_comuns(tmp_path: Path) -> None:
    resumo, pendencias = exportar(tmp_path, "")
    assert resumo[1] == ["2026-03", "1", "0", "0", "1", "0", "0", "0.00", "1", "10.00"]
    assert pendencias[1][8:] == ["FIC-1", "2026-03-01", "10.00", "FIC-REF-1", "arquivo.csv", "2"]
    assert not any("'" in celula for linha in (*resumo, *pendencias) for celula in linha)


def test_formula_importada_sai_neutralizada_pela_linha_de_comando(tmp_path: Path) -> None:
    arquivo = tmp_path / "formula.csv"
    arquivo.write_text(
        "identificador,data,valor,referencia\n"
        '"=HYPERLINK(""FIC"",""FIC"")",2026-03-01,10.00,@FIC-REF-1\n',
        encoding="utf-8",
    )
    banco = ["--banco", str(tmp_path / "demo.db")]
    assert executar(["importar", str(arquivo), "--origem", "interno", *banco]) == 0
    assert executar(["relatorio", "--exportar", str(tmp_path / "saida"), *banco]) == 0
    with (tmp_path / "saida" / "pendencias.csv").open(encoding="utf-8", newline="") as aberto:
        (caso,) = csv.DictReader(aberto)
    assert caso["identificador"] == '\'=HYPERLINK("FIC","FIC")'
    assert caso["referencia"] == "'@FIC-REF-1"
