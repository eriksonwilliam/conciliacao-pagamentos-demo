#!/usr/bin/env bash
# Executa o caminho principal com a aplicação instalada no Python informado.
# Uso: bash tests/caminho-principal/verificar.sh [caminho/do/python]
set -euo pipefail

python="${1:-python}"
raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
trabalho="$(mktemp -d)"
trap 'rm -rf "$trabalho"' EXIT

conciliacao() {
    "$python" -m conciliacao "$@" --banco "$trabalho/conciliacao.db"
}

exigir_linha() {
    if ! grep -Fxq -- "$2" "$1"; then
        echo "Linha esperada não encontrada: $2" >&2
        cat "$1" >&2
        exit 1
    fi
}

for massa in divergencias revisao; do
    conciliacao importar "$raiz/dados-ficticios/$massa-internos.csv" --origem interno
    conciliacao importar "$raiz/dados-ficticios/$massa-externos.csv" --origem externo
done

conciliacao conciliar > "$trabalho/conciliar.txt"
exigir_linha "$trabalho/conciliar.txt" "Registros pendentes: 24"

conciliacao divergencias > "$trabalho/divergencias.txt"
exigir_linha "$trabalho/divergencias.txt" "Divergências: 13 (2323.10 em aberto)"

conciliacao relatorio --exportar "$trabalho/relatorio"
diff -u "$raiz/tests/caminho-principal/resumo.csv" "$trabalho/relatorio/resumo.csv"
test -s "$trabalho/relatorio/pendencias.csv"

echo "Caminho principal verificado."
