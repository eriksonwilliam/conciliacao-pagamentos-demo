"""Apresentação do relatório em texto e em CSV."""

import csv
from pathlib import Path

from conciliacao.application.emitir_relatorio import RelatorioEmitido
from conciliacao.domain.divergencia import TipoDivergencia
from conciliacao.domain.relatorio import Relatorio, Resumo, Situacao

ARQUIVO_RESUMO = "resumo.csv"
ARQUIVO_PENDENCIAS = "pendencias.csv"

_INICIOS_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def formatar_centavos(centavos: int) -> str:
    return f"{centavos // 100}.{centavos % 100:02d}"


def formatar_relatorio(relatorio: Relatorio, tipo: TipoDivergencia | None) -> str:
    partes = []
    if tipo is not None:
        partes.append(f"Filtro por tipo: {tipo} (só nos casos e no valor pendente)")
    for nome, resumo in _linhas_do_resumo(relatorio):
        partes += [
            f"Período {nome}" if nome != "total" else "Total",
            f"  importados: {resumo.importados}",
            f"  conciliados automaticamente: {resumo.por_situacao[Situacao.CONCILIADO_AUTOMATICO]}",
            f"  conciliados manualmente: {resumo.por_situacao[Situacao.CONCILIADO_MANUAL]}",
            f"  divergentes: {resumo.por_situacao[Situacao.DIVERGENTE]}",
            f"  em revisão: {resumo.por_situacao[Situacao.EM_REVISAO]}",
            f"  esperados: {resumo.por_situacao[Situacao.ESPERADO]}",
            f"  taxa de conciliação automática: {_formatar_taxa(resumo, 'sem registros', '%')}",
            f"  casos pendentes: {resumo.casos_pendentes}"
            f" ({formatar_centavos(resumo.valor_pendente_centavos)} em aberto)",
        ]
    if relatorio.pendencias:
        partes.append("Pendências:")
    for pendencia in relatorio.pendencias:
        caso = pendencia.divergencia
        registros = ", ".join(item.pagamento.identificador for item in caso.pendentes)
        partes.append(
            f"  {caso.codigo} [{caso.severidade}] {' + '.join(caso.tipos)}, {caso.periodo},"
            f" {pendencia.situacao}, {formatar_centavos(caso.valor_em_aberto_centavos)}"
            f" em aberto: {registros}"
        )
    return "\n".join(partes)


def exportar_relatorio(emitido: RelatorioEmitido, pasta: Path) -> None:
    """Grava os dois arquivos, ou nenhum se algum deles já existir."""
    destinos = (pasta / ARQUIVO_RESUMO, pasta / ARQUIVO_PENDENCIAS)
    for destino in destinos:
        if destino.exists():
            raise FileExistsError(f"o arquivo já existe: {destino}")
    pasta.mkdir(parents=True, exist_ok=True)
    tabelas = (_tabela_do_resumo(emitido.relatorio), _tabela_de_pendencias(emitido))
    for destino, tabela in zip(destinos, tabelas, strict=True):
        with destino.open("x", encoding="utf-8", newline="") as arquivo:
            escritor = csv.writer(arquivo, lineterminator="\n")
            escritor.writerows([_neutralizar(celula) for celula in linha] for linha in tabela)


def _neutralizar(celula: object) -> object:
    """Impede que um programa de planilhas execute um texto importado como fórmula."""
    if isinstance(celula, str) and celula.startswith(_INICIOS_DE_FORMULA):
        return f"'{celula}"
    return celula


def _tabela_do_resumo(relatorio: Relatorio) -> list[list[object]]:
    cabecalho: list[object] = [
        "periodo",
        "importados",
        *Situacao,
        "taxa_conciliacao_automatica_percentual",
        "casos_pendentes",
        "valor_pendente",
    ]
    return [
        cabecalho,
        *(
            [
                nome,
                resumo.importados,
                *(resumo.por_situacao[situacao] for situacao in Situacao),
                _formatar_taxa(resumo, "", ""),
                resumo.casos_pendentes,
                formatar_centavos(resumo.valor_pendente_centavos),
            ]
            for nome, resumo in _linhas_do_resumo(relatorio)
        ),
    ]


def _tabela_de_pendencias(emitido: RelatorioEmitido) -> list[list[object]]:
    """Uma linha por registro pendente; as colunas do caso se repetem em cada uma."""
    tabela: list[list[object]] = [
        [
            "caso",
            "periodo_do_caso",
            "severidade",
            "tipos",
            "causa_provavel",
            "situacao",
            "valor_em_aberto_do_caso",
            "origem",
            "identificador",
            "data",
            "valor",
            "referencia",
            "arquivo",
            "linha",
        ]
    ]
    for pendencia in emitido.relatorio.pendencias:
        caso = pendencia.divergencia
        for participante in caso.pendentes:
            pagamento = participante.pagamento
            procedencia = emitido.procedencias[participante.origem, pagamento.identificador]
            tabela.append(
                [
                    caso.codigo,
                    caso.periodo,
                    caso.severidade,
                    "+".join(caso.tipos),
                    caso.causa,
                    pendencia.situacao,
                    formatar_centavos(caso.valor_em_aberto_centavos),
                    participante.origem,
                    pagamento.identificador,
                    pagamento.data.isoformat(),
                    formatar_centavos(pagamento.valor_centavos),
                    pagamento.referencia,
                    procedencia.nome_arquivo,
                    procedencia.linha,
                ]
            )
    return tabela


def _linhas_do_resumo(relatorio: Relatorio) -> list[tuple[str, Resumo]]:
    return [*relatorio.periodos.items(), ("total", relatorio.total)]


def _formatar_taxa(resumo: Resumo, sem_taxa: str, sufixo: str) -> str:
    taxa = resumo.taxa_automatica_centesimos
    return sem_taxa if taxa is None else f"{formatar_centavos(taxa)}{sufixo}"
