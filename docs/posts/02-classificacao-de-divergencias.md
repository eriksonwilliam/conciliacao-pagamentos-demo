# Uma divergência não é um registro

Depois do [casamento automático](01-regras-de-casamento.md), sobra o que não fechou. A saída mais simples seria listar esses registros. Só que um interno de 500.00 e um externo de 380.00 com a mesma referência são um problema, não dois. Contados separadamente, eles inflam a quantidade e escondem o número que interessa: a diferença de 120.00.

Por isso, nesta demo com dados fictícios, a unidade de análise é o **caso**. Ele reúne os registros pendentes que se explicam mutuamente.

## Seis tipos

| Tipo | Quando |
|---|---|
| `ausente_interno`, `ausente_externo` | O registro só existe do outro lado |
| `valor_divergente`, `data_divergente` | Mesma referência, com diferença |
| `duplicado` | Mesma referência, valor e data repetidos no mesmo lado |
| `ambiguo` | Registros distintos disputam o mesmo par |

O último não estava no escopo inicial. Dois registros com referências diferentes podem disputar um par sem que um seja cópia do outro, e chamá-los de duplicados mandaria a investigação para o lado errado.

```bash
python -m conciliacao importar dados-ficticios/divergencias-internos.csv --origem interno
python -m conciliacao importar dados-ficticios/divergencias-externos.csv --origem externo
python -m conciliacao conciliar
python -m conciliacao divergencias
```

```text
Registros: 20
  conciliados: 2
  em divergência: 18
Divergências: 9 (1482.80 em aberto)
  [alta] ausente_externo: 1200.00 em aberto, 2026-03, registro_nao_recebido
  [media] valor_divergente: 120.00 em aberto, 2026-03, valor_alterado
  [media] duplicado: 80.00 em aberto, 2026-04, envio_repetido
  [baixa] valor_divergente + data_divergente: 10.00 em aberto, 2026-04, valor_alterado
```

São 18 registros em 9 casos. O total de 1482.80 foi calculado à parte, direto dos arquivos, e um teste compara esse número com o do programa.

## Valor em aberto

Uma definição só serve para todos os tipos: a diferença entre a soma dos internos e a dos externos pendentes no caso. O ausente conta inteiro. O duplicado conta só o excedente: um interno de 80.00 contra dois externos de 80.00 deixa 80.00 em aberto, não 160.00.

O último caso da saída tem dois tipos. Ele conta nos totais dos dois, mas uma vez no total geral. Por isso, a soma por tipo pode passar do total.

## A regra que precisei corrigir

Na primeira versão, a severidade vinha só do valor em aberto. O problema aparecia nas datas: se o valor é o mesmo e só a data diverge, a diferença é zero. Um pagamento fictício de 5000.00 com vinte dias de diferença ia para o fim da lista, abaixo de centavos de arredondamento.

A correção: acima de três dias de diferença, a prioridade usa o maior valor entre os registros do caso.

```bash
python -m conciliacao importar dados-ficticios/revisao-internos.csv --origem interno --banco prioridade.db
python -m conciliacao importar dados-ficticios/revisao-externos.csv --origem externo --banco prioridade.db
python -m conciliacao conciliar --banco prioridade.db
python -m conciliacao divergencias --banco prioridade.db
```

```text
Casos por prioridade:
  [alta] data_divergente: 0.00 em aberto (priorizado pelo valor envolvido, 5000.00), 2026-05, data_incorreta
  [baixa] valor_divergente: 0.30 em aberto, 2026-05, arredondamento
```

O valor em aberto continua zero, porque é isso que ele mede. Mudou só a ordem de atenção. Valor e prioridade respondem a perguntas diferentes, e eu havia usado um número para as duas.

## Limitações da demo

- As faixas de severidade (100.00 e 1000.00), o limite de três dias e o de 1.00 para arredondamento são escolhas minhas para o exemplo. Não vieram de uma operação real.
- A causa provável é deduzida do tipo e do tamanho da diferença. É uma pista para começar, não um diagnóstico.
- Se há uma cópia entre registros da mesma referência, o caso inteiro vira `duplicado`, mesmo que outro registro difira no valor.
- A classificação é recalculada a cada execução e não guarda como um caso era ontem.

Este texto descreve um projeto de estudo e não é recomendação contábil ou financeira.

## Código e issues

- Issue [#3, divergência](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/issues/3). A mudança na prioridade entrou com a [#4](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/issues/4)
- Formação dos casos: [`classificar`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/src/conciliacao/domain/divergencia.py#L131-L231)
- Tipo, valor e prioridade: [`_criar_divergencia`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/src/conciliacao/domain/divergencia.py#L234-L309)
- Totais conferidos: [`test_classificar_divergencias.py`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/tests/test_classificar_divergencias.py)

Próximo: [Desfazer sem apagar](03-fila-de-revisao-e-auditoria.md)
