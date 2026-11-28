"""Representação TF-IDF e cosseno, preservando a abordagem textual original."""
import hashlib
import io
import json
import math
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from threading import Lock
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
    def __init__(self, catalogo, matriz, termos, info, dataset=ARQUIVO_DATASET, letras=None):
        self.catalogo = catalogo
        self.matriz = matriz.tocsr()
        self.termos = np.asarray(termos)
        self.info = info
        self.dataset = Path(dataset)
        self._letras = letras
        self._trava_letras = Lock()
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
        return cls(metadados, matriz, vectorizer.get_feature_names_out(), info, caminho, df['lyrics'].tolist())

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
        return cls(pd.DataFrame(dados['catalogo']), matriz, dados['termos'], info, dataset)

    def listar_musicas(self, busca='', limite=50):
        indices = self.catalogo.index[self._busca.str.contains(busca.casefold().strip(), regex=False)][:limite]
        return [{'id': int(i), 'titulo': self.catalogo.at[i, 'track_name'],
                 'artista': self.catalogo.at[i, 'artist_name']} for i in indices]

    def explicar(self, vetor, indice, limite=5):
        candidata = self.matriz.getrow(indice)
        produtos = vetor.multiply(candidata).tocoo()
        termos = sorted(zip(produtos.col, produtos.data), key=lambda p: (-p[1], self.termos[p[0]]))
        return {'produto_escalar': float(produtos.sum()),
                'norma_entrada': math.sqrt(float(vetor.multiply(vetor).sum())),
                'norma_candidata': math.sqrt(float(candidata.multiply(candidata).sum())),
                'termos_compartilhados': [{'termo': str(self.termos[i]), 'contribuicao': float(v)}
                                        for i, v in (termos if limite is None else termos[:limite])]}

    def _validar_indice(self, indice):
        if type(indice) is not int or not 0 <= indice < len(self.catalogo):
            raise ValueError('Selecione uma música válida.')

    def comparar(self, referencia, candidata):
        """Explica o mesmo cosseno do ranking e destaca termos nos quatro campos."""
        self._validar_indice(referencia)
        self._validar_indice(candidata)
        if referencia == candidata:
            raise ValueError('Selecione duas músicas diferentes para comparar.')
        # Compatível com os modelos existentes: as letras não duplicam o ZIP do modelo.
        with self._trava_letras:
            if self._letras is None:
                if not self.dataset.is_file():
                    raise ValueError('O CSV do dataset precisa estar disponível para exibir as letras. Gere o modelo novamente.')
                if hash_arquivo(self.dataset) != self.info['dataset_sha256']:
                    raise ValueError('O dataset foi alterado. Gere o modelo novamente antes de comparar as letras.')
                df, _ = carregar_dataset(self.dataset)
                self._letras = df['lyrics'].tolist()
        letras = [self._letras[i] for i in (referencia, candidata)]
        analisador = TfidfVectorizer().build_analyzer()
        campos = []
        for indice, letra in zip((referencia, candidata), letras):
            row = self.catalogo.iloc[indice]
            campos.append({nome: set(analisador(texto)) for nome, texto in {
                'titulo': row['track_name'], 'artista': row['artist_name'],
                'genero': row['genre'], 'letra': letra}.items()})
        comuns = campos[0]['letra'] & campos[1]['letra']
        calculo = self.explicar(self.matriz.getrow(referencia), candidata, limite=None)
        por_termo = {t: i for i, t in enumerate(self.termos)}
        vetor_a, vetor_b = self.matriz.getrow(referencia), self.matriz.getrow(candidata)
        for termo in calculo['termos_compartilhados']:
            termo['nas_duas_letras'] = termo['termo'] in comuns
            termo['campos_referencia'] = [c for c, palavras in campos[0].items() if termo['termo'] in palavras]
            termo['campos_candidata'] = [c for c, palavras in campos[1].items() if termo['termo'] in palavras]
            coluna = por_termo[termo['termo']]
            termo['peso_referencia'] = float(vetor_a[0, coluna])
            termo['peso_candidata'] = float(vetor_b[0, coluna])
        destacados = {t['termo'] for t in calculo['termos_compartilhados']}

        def destacar(texto):
            # Mantém espaços, pontuação e quebras; nenhum texto é reconstruído/inventado.
            trechos, posicao = [], 0
            for palavra in re.finditer(TfidfVectorizer().token_pattern, texto):
                if palavra.start() > posicao:
                    trechos.append({'texto': texto[posicao:palavra.start()]})
                termo = palavra.group().lower()
                trecho = {'texto': palavra.group()}
                if termo in destacados:
                    trecho['termo'] = termo
                trechos.append(trecho)
                posicao = palavra.end()
            if posicao < len(texto):
                trechos.append({'texto': texto[posicao:]})
            return trechos

        def musica(indice, letra):
            row = self.catalogo.iloc[indice]
            return {'id': indice, 'titulo': row['track_name'], 'artista': row['artist_name'],
                    'genero': row['genre'], 'trechos': destacar(letra),
                    'titulo_trechos': destacar(row['track_name']),
                    'artista_trechos': destacar(row['artist_name']),
                    'genero_trechos': destacar(row['genre'])}

        norma = calculo['norma_entrada'] * calculo['norma_candidata']
        return {'referencia': musica(referencia, letras[0]), 'candidata': musica(candidata, letras[1]),
                'similaridade': calculo['produto_escalar'] / norma if norma else 0.0,
                'calculo': calculo, 'termos_nas_letras': len(comuns & destacados), 'termos_em_comum': len(destacados),
                'contribuicao_letras': sum(t['contribuicao'] for t in calculo['termos_compartilhados'] if t['nas_duas_letras'])}

    def recomendar(self, indice, limiar=0.2, quantidade=5, genero='', excluir_mesmo_artista=False):
        self._validar_indice(indice)
        if not math.isfinite(limiar) or not 0 <= limiar <= 1:
            raise ValueError('O limiar deve estar entre 0 e 1.')
        if type(quantidade) is not int or not 1 <= quantidade <= 50:
            raise ValueError('A quantidade deve estar entre 1 e 50.')
        if not isinstance(genero, str) or (genero and genero not in self.catalogo['genre'].values):
            raise ValueError('Selecione um gênero disponível na base.')
        if type(excluir_mesmo_artista) is not bool:
            raise ValueError('Informe se deseja excluir músicas do mesmo artista.')
        inicio = perf_counter()
        entrada = self.catalogo.iloc[indice]
        vetor = self.matriz.getrow(indice)
        scores = cosine_similarity(vetor, self.matriz)[0]
        # As duplicatas de artista/título já foram removidas no preparo.
        permitidas = np.ones(len(self.catalogo), dtype=bool)
        if genero:
            permitidas &= self.catalogo['genre'].eq(genero).to_numpy()
        if excluir_mesmo_artista:
            permitidas &= self.catalogo['artist_name'].str.casefold().ne(entrada['artist_name'].casefold()).to_numpy()
        elegiveis = [i for i, score in enumerate(scores) if i != indice and permitidas[i] and score >= limiar]
        ordenados = sorted(elegiveis, key=lambda i: (-scores[i], i))[:quantidade]
        recomendacoes = []
        for i in ordenados:
            row = self.catalogo.iloc[i]
            recomendacoes.append({'id': int(i), 'titulo': row['track_name'], 'artista': row['artist_name'],
                                  'genero': row['genre'], 'similaridade': float(scores[i]),
                                  'calculo': self.explicar(vetor, i)})
        return {'referencia': {'id': indice, 'titulo': entrada['track_name'], 'artista': entrada['artist_name']},
                'limiar': limiar, 'quantidade': quantidade, 'genero': genero,
                'excluir_mesmo_artista': excluir_mesmo_artista, 'total_elegiveis': len(elegiveis),
                'vetor_nulo': vetor.nnz == 0, 'recomendacoes': recomendacoes,
                'tempo_ms': round((perf_counter()-inicio)*1000, 2)}
