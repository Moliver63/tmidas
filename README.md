# TMIDAS

Acompanha uma estratégia semanal na Bitget em **modo seco**: monta as ordens, mostra e registra. **Não envia ordem.**

- `bitget_connector.py`: conexão com a Bitget, conta clássica e unificada.
- `v2/executor.py`: repete na Bitget, em simulação, cada decisão do medidor em papel.
- `v2/bitget_leitura.py`: só leitura. Qualquer chamada que não seja consulta é barrada antes de sair do PC.
- `v2/regras.py`: travas fixas e impressão digital das regras. Se algo mudar, o programa não liga.
- `v2/testes.py`: testes automáticos.

As regras da estratégia não estão neste repositório. O programa importa `momentum_v2.py` e `momentum_medidor.py` da pasta `momentum`, ao lado da pasta do TMIDAS.

## Uso

```
pip install -r requirements.txt
cd v2
python testes.py
python executor.py seco 1000
```

`python executor.py` sozinho mostra os outros comandos. As chaves ficam só no `.env`, que não entra no repositório.
