"""Representação TF-IDF e cosseno, preservando a abordagem textual original."""
import hashlib
import io
import json
import math
import os
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
import sklearn
from scipy import sparse
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

BASE = Path(__file__).resolve().parent.parent
ARQUIVO_DATASET = BASE / 'dados' / 'tcc_ceds_music.csv'
ARQUIVO_MODELO = BASE / 'gerados' / 'modelo.zip'
DATASET_URL = 'https://www.kaggle.com/api/v1/datasets/download/saurabhshahane/music-dataset-1950-to-2019?datasetVersionNumber=3'
COLUNAS = ['artist_name', 'track_name', 'lyrics', 'genre']
VERSAO_MODELO = 1


def hash_arquivo(caminho):
    with Path(caminho).open('rb') as arquivo:
        return hashlib.file_digest(arquivo, 'sha256').hexdigest()


def baixar_dataset(destino=ARQUIVO_DATASET):
    """Baixa a versão 3 e extrai somente o CSV esperado, sem extrair caminhos do ZIP."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destino.parent) as temp:
        pacote = Path(temp) / 'dataset.zip'
        req = Request(DATASET_URL, headers={'User-Agent': 'SimilaridadeMusical/1.0'})
        with urlopen(req, timeout=120) as resposta, pacote.open('wb') as arquivo:
            shutil.copyfileobj(resposta, arquivo)
        with zipfile.ZipFile(pacote) as zipado:
            nome = next((n for n in zipado.namelist() if n.rsplit('/', 1)[-1] == 'tcc_ceds_music.csv'), None)
            if nome is None:
                raise ValueError('O download não contém tcc_ceds_music.csv.')
            csv = Path(temp) / 'dados.csv'
            with zipado.open(nome) as origem, csv.open('wb') as arquivo:
                shutil.copyfileobj(origem, arquivo)
        os.replace(csv, destino)


def carregar_dataset(caminho):
    df = pd.read_csv(caminho, dtype=str).fillna('')
    faltantes = set(COLUNAS) - set(df.columns)
    if faltantes:
        raise ValueError('Colunas ausentes no dataset: ' + ', '.join(sorted(faltantes)))
    lidas = len(df)
    for coluna in COLUNAS:
        df[coluna] = df[coluna].str.strip()
    # Não inventa letras ou nomes para completar registros inválidos.
    df = df[(df['artist_name'] != '') & (df['track_name'] != '') & (df['lyrics'] != '')].copy()
    validas = len(df)
    df['_artista'] = df['artist_name'].str.casefold()
    df['_titulo'] = df['track_name'].str.casefold()
    df = df.drop_duplicates(subset=['_artista', '_titulo']).drop(columns=['_artista', '_titulo'])
    df = df.reset_index(drop=True)
    if len(df) < 2:
        raise ValueError('O dataset precisa conter pelo menos duas músicas distintas com letra.')
    auditoria = {'linhas_originais': lidas, 'sem_campos_obrigatorios': lidas-validas,
                 'duplicatas_removidas': validas-len(df), 'musicas_utilizadas': len(df),
                 'generos': df['genre'].replace('', '(não informado)').value_counts().to_dict()}
    return df, auditoria


class Recomendador:
    def __init__(self, catalogo, matriz, termos, info):
        self.catalogo = catalogo
        self.matriz = matriz.tocsr()
        self.termos = np.asarray(termos)
        self.info = info
        self._busca = (catalogo['track_name'] + ' ' + catalogo['artist_name']).str.casefold()

    @classmethod
    def gerar(cls, caminho):
        inicio = perf_counter()
        df, auditoria = carregar_dataset(caminho)
        # Mesmos quatro campos e parâmetros padrão do script original.
        features = df[COLUNAS].agg(' '.join, axis=1)
        vectorizer = TfidfVectorizer()
        try:
            matriz = vectorizer.fit_transform(features)
        except ValueError as erro:
            raise ValueError('O dataset não contém termos suficientes para o TF-IDF.') from erro
        info = {'fonte': 'Music Dataset: 1950 to 2019 · Kaggle, versão 3',
                'catalogo': len(df), 'dimensoes': matriz.shape[1], 'auditoria': auditoria,
                'dataset_sha256': hash_arquivo(caminho), 'versao_modelo': VERSAO_MODELO,
                'sklearn': sklearn.__version__, 'gerado_em': datetime.now(timezone.utc).isoformat(),
                'tempo_preparo_ms': round((perf_counter()-inicio)*1000, 2)}
        # As consultas selecionam músicas da própria base: os vetores já estão na matriz.
        # Não é necessário persistir letras ou deserializar objetos Python (pickle/joblib).
        metadados = df[['artist_name', 'track_name', 'genre']].copy()
        return cls(metadados, matriz, vectorizer.get_feature_names_out(), info)

    def salvar(self, caminho=ARQUIVO_MODELO):
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=caminho.parent) as temp:
            matriz = Path(temp) / 'matriz.npz'
            sparse.save_npz(matriz, self.matriz)
            arquivo = Path(temp) / 'modelo.zip'
            with zipfile.ZipFile(arquivo, 'w', zipfile.ZIP_DEFLATED) as pacote:
                pacote.write(matriz, 'matriz.npz')
                pacote.writestr('metadados.json', json.dumps({
                    'info': self.info, 'termos': self.termos.tolist(),
                    'catalogo': self.catalogo.to_dict('records')}, ensure_ascii=False))
            os.replace(arquivo, caminho)  # Nunca deixa um modelo parcialmente escrito.

    @classmethod
    def carregar(cls, caminho=ARQUIVO_MODELO, dataset=ARQUIVO_DATASET):
        with zipfile.ZipFile(caminho) as pacote:
            dados = json.loads(pacote.read('metadados.json'))
            matriz = sparse.load_npz(io.BytesIO(pacote.read('matriz.npz')))
        info = dados['info']
        if info['versao_modelo'] != VERSAO_MODELO or info['sklearn'] != sklearn.__version__:
            raise ValueError('O modelo precisa ser gerado novamente após a atualização do programa.')
        if Path(dataset).is_file() and info['dataset_sha256'] != hash_arquivo(dataset):
            raise ValueError('O dataset foi alterado. Gere novamente o modelo.')
        if matriz.shape != (len(dados['catalogo']), len(dados['termos'])) or not np.isfinite(matriz.data).all():
            raise ValueError('O arquivo de modelo está inconsistente. Gere-o novamente.')
        return cls(pd.DataFrame(dados['catalogo']), matriz, dados['termos'], info)

    def listar_musicas(self, busca='', limite=50):
        indices = self.catalogo.index[self._busca.str.contains(busca.casefold().strip(), regex=False)][:limite]
        return [{'id': int(i), 'titulo': self.catalogo.at[i, 'track_name'],
                 'artista': self.catalogo.at[i, 'artist_name']} for i in indices]

    def explicar(self, vetor, indice):
        candidata = self.matriz.getrow(indice)
        produtos = vetor.multiply(candidata).tocoo()
        termos = sorted(zip(produtos.col, produtos.data), key=lambda p: (-p[1], self.termos[p[0]]))
        return {'produto_escalar': float(produtos.sum()),
                'norma_entrada': math.sqrt(float(vetor.multiply(vetor).sum())),
                'norma_candidata': math.sqrt(float(candidata.multiply(candidata).sum())),
                'termos_compartilhados': [{'termo': str(self.termos[i]), 'contribuicao': float(v)}
                                        for i, v in termos[:5]]}

    def recomendar(self, indice, limiar=0.2, quantidade=5):
        if type(indice) is not int or not 0 <= indice < len(self.catalogo):
            raise ValueError('Selecione uma música válida.')
        if not math.isfinite(limiar) or not 0 <= limiar <= 1:
            raise ValueError('O limiar deve estar entre 0 e 1.')
        if type(quantidade) is not int or not 1 <= quantidade <= 50:
            raise ValueError('A quantidade deve estar entre 1 e 50.')
        inicio = perf_counter()
        entrada = self.catalogo.iloc[indice]
        vetor = self.matriz.getrow(indice)
        scores = cosine_similarity(vetor, self.matriz)[0]
        # As duplicatas de artista/título já foram removidas no preparo.
        elegiveis = [i for i, score in enumerate(scores) if i != indice and score >= limiar]
        ordenados = sorted(elegiveis, key=lambda i: (-scores[i], i))[:quantidade]
        recomendacoes = []
        for i in ordenados:
            row = self.catalogo.iloc[i]
            recomendacoes.append({'titulo': row['track_name'], 'artista': row['artist_name'],
                                  'genero': row['genre'], 'similaridade': float(scores[i]),
                                  'calculo': self.explicar(vetor, i)})
        return {'referencia': {'id': indice, 'titulo': entrada['track_name'], 'artista': entrada['artist_name']},
                'limiar': limiar, 'quantidade': quantidade, 'total_elegiveis': len(elegiveis),
                'vetor_nulo': vetor.nnz == 0, 'recomendacoes': recomendacoes,
                'tempo_ms': round((perf_counter()-inicio)*1000, 2)}
