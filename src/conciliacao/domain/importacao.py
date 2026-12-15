"""Regras de validação e rastreabilidade da importação de arquivos fictícios."""

import csv
import io
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

CABECALHO = ("identificador", "data", "valor", "referencia")

_FORMATO_DATA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# O limite de dígitos mantém os centavos dentro do inteiro de 64 bits do banco.
_FORMATO_VALOR = re.compile(r"(-?)([0-9]{1,12})\.([0-9]{2})")


class Origem(StrEnum):
    INTERNO = "interno"
    EXTERNO = "externo"


class CodigoMotivo(StrEnum):
    CSV_MALFORMADO = "csv_malformado"
    COLUNAS_INVALIDAS = "colunas_invalidas"
    CAMPO_OBRIGATORIO = "campo_obrigatorio"
    DATA_INVALIDA = "data_invalida"
    VALOR_INVALIDO = "valor_invalido"
    VALOR_NAO_POSITIVO = "valor_nao_positivo"
    DUPLICADO_NO_ARQUIVO = "duplicado_no_arquivo"
    JA_IMPORTADO = "ja_importado"
    CONFLITO_COM_IMPORTADO = "conflito_com_importado"


class ArquivoInvalido(Exception):
    """O arquivo inteiro foi recusado; nenhuma linha é importada."""


@dataclass(frozen=True)
class Motivo:
    codigo: CodigoMotivo
    mensagem: str


@dataclass(frozen=True)
class Pagamento:
    identificador: str
    data: date
    valor_centavos: int
    referencia: str


@dataclass(frozen=True)
class Registro:
    linha: int
    pagamento: Pagamento


@dataclass(frozen=True)
class Procedencia:
    """De onde veio um registro aceito."""

    importacao_id: str
    nome_arquivo: str
    linha: int


@dataclass(frozen=True)
class LinhaRejeitada:
    linha: int
    conteudo: str
    motivos: tuple[Motivo, ...]


@dataclass(frozen=True)
class Importacao:
    id: str
    nome_arquivo: str
    sha256: str
    origem: Origem
    importado_em: datetime
    registros: tuple[Registro, ...]
    rejeitadas: tuple[LinhaRejeitada, ...]

    @property
    def total_aceitos(self) -> int:
        return len(self.registros)

    @property
    def total_rejeitados(self) -> int:
        return len(self.rejeitadas)

    @property
    def total_linhas(self) -> int:
        return self.total_aceitos + self.total_rejeitados

    @property
    def contagem_por_motivo(self) -> dict[CodigoMotivo, int]:
        return dict(Counter(motivo.codigo for linha in self.rejeitadas for motivo in linha.motivos))


type BuscaImportado = Callable[[str], Pagamento | None]


def ler_linhas(conteudo: bytes) -> list[tuple[int, str]]:
    """Valida o arquivo como um todo e devolve as linhas de dados numeradas."""
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError as erro:
        raise ArquivoInvalido("o arquivo não está em UTF-8") from erro
    if not texto.strip():
        raise ArquivoInvalido("o arquivo está vazio")

    cabecalho, *linhas = io.StringIO(texto, newline=None).read().split("\n")
    if cabecalho != ",".join(CABECALHO):
        raise ArquivoInvalido(f"cabeçalho inválido; esperado: {','.join(CABECALHO)}")

    dados = [(numero, linha) for numero, linha in enumerate(linhas, start=2) if linha.strip()]
    if not dados:
        raise ArquivoInvalido("o arquivo não tem linhas de dados")
    return dados


def validar_linhas(
    linhas: list[tuple[int, str]], buscar_importado: BuscaImportado
) -> tuple[tuple[Registro, ...], tuple[LinhaRejeitada, ...]]:
    """Separa as linhas em aceitas e rejeitadas, acumulando os motivos de cada rejeição.

    Só uma linha com campos válidos reserva o identificador: uma ocorrência com
    erro de preenchimento não impede que a seguinte, correta, seja aceita.
    """
    registros: list[Registro] = []
    rejeitadas: list[LinhaRejeitada] = []
    linha_por_identificador: dict[str, int] = {}

    for numero, conteudo in linhas:
        identificador, resultado = _interpretar(conteudo)
        motivos = [] if isinstance(resultado, Pagamento) else list(resultado)

        if identificador in linha_por_identificador:
            motivos.append(
                Motivo(
                    CodigoMotivo.DUPLICADO_NO_ARQUIVO,
                    f"identificador {identificador!r} já aparece na linha "
                    f"{linha_por_identificador[identificador]}",
                )
            )
        if isinstance(resultado, Pagamento):
            linha_por_identificador.setdefault(identificador, numero)
            motivos.extend(_comparar_com_importado(resultado, buscar_importado(identificador)))
            if not motivos:
                registros.append(Registro(numero, resultado))
        if motivos:
            rejeitadas.append(LinhaRejeitada(numero, conteudo, tuple(motivos)))

    return tuple(registros), tuple(rejeitadas)


def _interpretar(conteudo: str) -> tuple[str, Pagamento | list[Motivo]]:
    # Cada linha física é lida isoladamente: assim, aspas não fechadas
    # invalidam só a própria linha, sem engolir as seguintes.
    try:
        campos = [campo.strip() for campo in next(csv.reader([conteudo], strict=True))]
    except csv.Error:
        return "", [Motivo(CodigoMotivo.CSV_MALFORMADO, "a linha não é um CSV válido")]
    if len(campos) != len(CABECALHO):
        mensagem = f"esperadas {len(CABECALHO)} colunas, encontradas {len(campos)}"
        return "", [Motivo(CodigoMotivo.COLUNAS_INVALIDAS, mensagem)]

    identificador, texto_data, texto_valor, referencia = campos
    motivos = [
        Motivo(CodigoMotivo.CAMPO_OBRIGATORIO, f"o campo {nome} é obrigatório")
        for nome, campo in zip(CABECALHO, campos, strict=True)
        if not campo
    ]
    data = _interpretar_data(texto_data)
    valor = _interpretar_valor(texto_valor)
    if texto_data and data is None:
        mensagem = f"data inexistente ou fora do formato AAAA-MM-DD: {texto_data!r}"
        motivos.append(Motivo(CodigoMotivo.DATA_INVALIDA, mensagem))
    if texto_valor and valor is None:
        mensagem = (
            "valor fora do formato 0.00 (ponto, duas casas e até 12 dígitos inteiros): "
            f"{texto_valor!r}"
        )
        motivos.append(Motivo(CodigoMotivo.VALOR_INVALIDO, mensagem))
    if valor is not None and valor <= 0:
        mensagem = f"o valor deve ser maior que zero: {texto_valor!r}"
        motivos.append(Motivo(CodigoMotivo.VALOR_NAO_POSITIVO, mensagem))

    if motivos or data is None or valor is None:
        return identificador, motivos
    return identificador, Pagamento(identificador, data, valor, referencia)


def _interpretar_data(texto: str) -> date | None:
    # fromisoformat também aceita formas como 20260105, daí a checagem do formato.
    if not _FORMATO_DATA.fullmatch(texto):
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        return None


def _interpretar_valor(texto: str) -> int | None:
    partes = _FORMATO_VALOR.fullmatch(texto)
    if partes is None:
        return None
    sinal, inteiros, centavos = partes.groups()
    return int(f"{sinal}{inteiros}{centavos}")


def _comparar_com_importado(novo: Pagamento, existente: Pagamento | None) -> list[Motivo]:
    if existente is None:
        return []
    if existente == novo:
        mensagem = f"identificador {novo.identificador!r} já importado com os mesmos dados"
        return [Motivo(CodigoMotivo.JA_IMPORTADO, mensagem)]
    mensagem = f"identificador {novo.identificador!r} já importado com dados diferentes"
    return [Motivo(CodigoMotivo.CONFLITO_COM_IMPORTADO, mensagem)]
