# Similaridade de músicas

## Como executar Localmente

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m src.web.server --port 8001
```

## Link para testar sem precisar rodar o server localmente

https://similaridade-musicas-alg-linear.onrender.com/

## Fontes

- Arquivo: `tcc_ceds_music.csv`.
- Fonte: [Music Dataset: 1950 to 2019, Kaggle](https://www.kaggle.com/datasets/saurabhshahane/music-dataset-1950-to-2019), versão 3.
- Campos do algoritmo: `artist_name`, `track_name`, `lyrics`, `genre`.

Foi conferido o arquivo real: **28.372 registros**, sete gêneros, nenhum campo obrigatório vazio e nenhuma duplicata de artista/título após a normalização adotada. A base inteira produziu **58.025 termos** com `TfidfVectorizer()` padrão.
