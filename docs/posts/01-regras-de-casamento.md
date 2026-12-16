# Não casar é melhor do que casar errado

Conciliar pagamentos é comparar duas listas que deveriam contar a mesma história: a interna e a de uma fonte externa. Montei esta demo, com dados fictícios, para estudar o que fazer quando elas não concordam.

A decisão central do projeto é esta: na dúvida, o programa não casa. Um par pendente aparece em uma lista e alguém olha. Um par errado some da lista e parece resolvido.

## Antes de casar, validar

Uma regra de casamento não conserta dado ruim. Por isso, a importação confere cada linha e rejeita só as inválidas, com todos os motivos de uma vez:

```bash
python -m conciliacao importar dados-ficticios/pagamentos-com-erros.csv --origem interno --banco qualidade.db
```

```text
Aceitos: 2
Rejeitados: 6
  linha 5: [campo_obrigatorio] o campo referencia é obrigatório
  linha 5: [data_invalida] data inexistente ou fora do formato AAAA-MM-DD: '07/01/2026'
  linha 5: [valor_nao_positivo] o valor deve ser maior que zero: '-10.00'
  linha 6: [duplicado_no_arquivo] identificador 'FIC-ERR-0001' já aparece na linha 2
```

Leio cada linha do arquivo isoladamente. Assim, uma aspa esquecida invalida a própria linha, e não o resto do arquivo. O custo é não aceitar quebra de linha dentro de um campo.

## Duas regras, em ordem

| Ordem | Regra | Condição | Confiança |
|---|---|---|---|
| 1 | `referencia_exata` | Mesma referência, valor e data | alta |
| 2 | `valor_data_identificador` | Mesmo valor, data e final do identificador, sem referência em comum | média |

A segunda regra existe para o caso em que a referência não ajuda. Ela compara o trecho depois do último hífen: `FIC-INT-0102` e `FIC-EXT-0102` coincidem em `0102`.

Se a referência existe dos dois lados, mas o valor ou a data não bate, o registro não passa para a segunda regra. Já há um candidato claro, e a diferença é justamente o que alguém precisa ver.

```bash
python -m conciliacao importar dados-ficticios/casamento-internos.csv --origem interno
python -m conciliacao importar dados-ficticios/casamento-externos.csv --origem externo
python -m conciliacao conciliar
```

```text
Casamentos novos: 2
Registros pendentes: 7
  FIC-INT-0101 = FIC-EXT-0101 [referencia_exata, confiança alta]
  FIC-INT-0102 = FIC-EXT-0102 [valor_data_identificador, confiança media]
  interno FIC-INT-0103: [ambiguo] candidatos: FIC-EXT-0103, FIC-EXT-0104
  interno FIC-INT-0105: [referencia_com_diferenca] candidatos: FIC-EXT-0105
```

Cada casamento guarda a regra que o produziu. Sem isso, não daria para explicar depois por que dois registros foram unidos.

## O que conta como ambíguo

O registro `FIC-INT-0103` tem dois candidatos iguais. Escolher o primeiro da lista seria um palpite, e o resultado dependeria da ordem das linhas. O programa deixa os três pendentes e mostra os candidatos.

A regra vale também para pares prontos. Se chega um registro novo que disputa com um par existente, o par não muda e o novo fica ambíguo. Um casamento feito hoje não se desfaz sozinho amanhã.

Para conferir isso, além dos casos escritos à mão, uso cenários aleatórios com semente fixa. Eles verificam propriedades: todo registro termina casado ou pendente, embaralhar a entrada não muda nada e repetir o comando não cria pares.

## Limitações da demo

- Não há tolerância de valor nem de data. Um dia de diferença já impede o casamento automático.
- O "final do identificador" é uma convenção dos dados fictícios, não um padrão de mercado.
- Só existe casamento de um para um. Um pagamento dividido em parcelas não é reconhecido.
- Como um par existente não muda, o resultado pode depender da ordem em que os arquivos são importados.
- "Alta" e "média" são rótulos fixos por regra, não probabilidades medidas.

Este texto descreve um projeto de estudo e não é recomendação contábil ou financeira.

## Código e issues

- Issue [#2, casamento](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/issues/2), e issue [#1, importação](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/issues/1)
- Regras e ambiguidade: [`casar`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/src/conciliacao/domain/casamento.py#L89-L197)
- Validação das linhas: [`validar_linhas`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/src/conciliacao/domain/importacao.py#L125-L194)
- Cenários aleatórios: [`test_casamento.py`](https://github.com/eriksonwilliam/conciliacao-pagamentos-demo/blob/9271f234f845ea3601a5f9a1bae1fc82a0f25cd6/tests/test_casamento.py)

Próximo: [Uma divergência não é um registro](02-classificacao-de-divergencias.md)
