"""Servidor local: python -m src.web.server. Não exige modelo ou saída pré-existentes."""
import argparse
import csv
import io
import logging
import os
import tempfile
from pathlib import Path
from threading import Lock

from flask import Flask, Response, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
if __package__ == 'src.web':
    from ..modelo import BASE, ARQUIVO_DATASET, ARQUIVO_MODELO, Recomendador, baixar_dataset
else:
    # Permite executar o arquivo diretamente ou pelo ponto de entrada antigo.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from src.modelo import BASE, ARQUIVO_DATASET, ARQUIVO_MODELO, Recomendador, baixar_dataset

WEB = Path(__file__).resolve().parent
ARQUIVOS_WEB = {
    'index.html': WEB / 'index.html',
    'app.js': WEB / 'app.js',
    'style.css': WEB / 'style.css',
    'motion.css': WEB / 'assets' / 'motion' / 'motion.css',
    'motion.js': WEB / 'assets' / 'motion' / 'motion.js',
}


class GestorModelo:
    def __init__(self, dataset=ARQUIVO_DATASET, arquivo_modelo=ARQUIVO_MODELO, saida=BASE/'output.csv'):
        self.dataset = Path(dataset)
        self.arquivo_modelo = Path(arquivo_modelo)
        self.saida = Path(saida)
        self.modelo = None
        self.preparando = False
        self.mensagem = 'O modelo ainda não foi gerado. Clique em Gerar modelo.'
        self.trava = Lock()
        if self.arquivo_modelo.is_file():
            try:
                self.modelo = Recomendador.carregar(self.arquivo_modelo, self.dataset)
                self.mensagem = 'Modelo carregado. Selecione uma música para gerar os resultados.'
            except Exception:
                # Um cache inválido não impede abrir o site e gerar um arquivo novo.
                self.mensagem = 'Não foi possível aproveitar o modelo salvo. Clique em Gerar modelo para reconstruí-lo.'
                logging.exception('Falha ao carregar modelo salvo')

    def estado(self):
        return {'pronto': self.modelo is not None, 'preparando': self.preparando,
                'dataset_disponivel': self.dataset.is_file(), 'saida_disponivel': self.saida.is_file(),
                'mensagem': self.mensagem, 'info': self.modelo.info if self.modelo else None}

    def preparar(self):
        if not self.trava.acquire(blocking=False):
            return False
        self.preparando = True
        try:
            if not self.dataset.is_file():
                self.mensagem = 'Baixando o dataset do Kaggle (versão 3)…'
                baixar_dataset(self.dataset)
            self.mensagem = 'Lendo o CSV e gerando os vetores TF-IDF…'
            modelo = Recomendador.gerar(self.dataset)
            self.mensagem = 'Salvando o modelo para as próximas execuções…'
            modelo.salvar(self.arquivo_modelo)
            self.modelo = modelo
            self.mensagem = 'Modelo pronto. Selecione uma música e calcule as recomendações.'
            return True
        except Exception:
            self.mensagem = ('Não foi possível gerar o modelo. Verifique a conexão e o arquivo '
                             'tcc_ceds_music.csv; corrija o problema e tente novamente.')
            raise
        finally:
            self.preparando = False
            self.trava.release()


def texto_csv(resultado):
    texto = io.StringIO(newline='')
    writer = csv.writer(texto)
    writer.writerow(['Referencia', 'Artista de referencia', 'Recomendacao', 'Artista', 'Genero', 'Similaridade'])
    for m in resultado['recomendacoes']:
        writer.writerow([resultado['referencia']['titulo'], resultado['referencia']['artista'],
                         m['titulo'], m['artista'], m['genero'], m['similaridade']])
    return '\ufeff' + texto.getvalue()


def salvar_saida(caminho, resultado):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    # A saída anterior só é substituída depois que a nova foi escrita por inteiro.
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='',
                                         dir=caminho.parent, delete=False) as arquivo:
            temporario = Path(arquivo.name)
            arquivo.write(texto_csv(resultado))
        os.replace(temporario, caminho)
    finally:
        if temporario and temporario.exists():
            temporario.unlink()


def criar_app(gestor=None):
    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    gestor = gestor if gestor is not None else GestorModelo()
    app.config['GESTOR'] = gestor

    @app.get('/')
    def inicio():
        return send_from_directory(WEB, 'index.html')

    @app.get('/<arquivo>')
    def arquivos(arquivo):
        caminho = ARQUIVOS_WEB.get(arquivo)
        if caminho is None:
            return jsonify(erro='Arquivo não encontrado.'), 404
        return send_from_directory(caminho.parent, caminho.name)

    @app.get('/api/estado')
    def estado():
        return jsonify(gestor.estado())

    @app.post('/api/preparar')
    def preparar():
        try:
            if not gestor.preparar():
                return jsonify(erro='Já existe uma preparação em andamento.'), 409
        except Exception:
            app.logger.exception('Falha no preparo')
            return jsonify(erro=gestor.mensagem), 500
        return jsonify(gestor.estado())

    def modelo_pronto():
        if gestor.preparando or gestor.modelo is None:
            return None
        return gestor.modelo

    @app.get('/api/musicas')
    def musicas():
        modelo = modelo_pronto()
        if modelo is None:
            return jsonify(erro='Gere o modelo antes de consultar as músicas.'), 409
        busca = request.args.get('q', '')
        if len(busca) > 200:
            raise ValueError('A busca deve ter no máximo 200 caracteres.')
        return jsonify(musicas=modelo.listar_musicas(busca))

    def consultar(parametros, modelo):
        try:
            # Aceita apenas inteiros; não trunca 1.5 enviado por JSON.
            indice = int(str(parametros.get('musica', '')))
            limiar = float(parametros.get('limiar', 0.2))
            quantidade = int(str(parametros.get('quantidade', 5)))
        except (ValueError, TypeError) as erro:
            raise ValueError('Informe música e quantidade inteiras e um limiar numérico.') from erro
        excluir = parametros.get('excluir_mesmo_artista', False)
        if type(excluir) is not bool:
            if excluir not in ('true', 'false'):
                raise ValueError('Informe se deseja excluir músicas do mesmo artista.')
            excluir = excluir == 'true'
        return modelo.recomendar(indice, limiar, quantidade, parametros.get('genero', ''), excluir)

    @app.get('/api/comparacao')
    def comparar():
        modelo = modelo_pronto()
        if modelo is None:
            return jsonify(erro='Gere o modelo antes de comparar as letras.'), 409
        try:
            referencia = int(request.args.get('referencia', ''))
            candidata = int(request.args.get('candidata', ''))
        except (ValueError, TypeError) as erro:
            raise ValueError('Informe duas músicas válidas para comparar.') from erro
        return jsonify(modelo.comparar(referencia, candidata))

    @app.post('/api/recomendacoes')
    def recomendar():
        modelo = modelo_pronto()
        if modelo is None:
            return jsonify(erro='Gere o modelo antes de calcular as recomendações.'), 409
        parametros = request.get_json(silent=True)
        if not isinstance(parametros, dict):
            raise ValueError('Envie os parâmetros da consulta em JSON.')
        resultado = consultar(parametros, modelo)
        try:
            salvar_saida(gestor.saida, resultado)
        except OSError:
            app.logger.exception('Falha ao salvar saída')
            return jsonify(erro='Não foi possível salvar output.csv. Verifique a permissão da pasta.'), 500
        resultado['saida_gerada'] = 'output.csv'
        return jsonify(resultado)

    @app.get('/api/resultados.csv')
    def exportar():
        modelo = modelo_pronto()
        if modelo is None:
            return jsonify(erro='Gere o modelo antes de exportar resultados.'), 409
        return Response(texto_csv(consultar(request.args, modelo)), content_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': 'attachment; filename="output.csv"'})

    @app.errorhandler(ValueError)
    def erro_validacao(erro):
        return jsonify(erro=str(erro)), 400

    @app.errorhandler(HTTPException)
    def erro_http(erro):
        return jsonify(erro=erro.description), erro.code

    @app.after_request
    def sem_cache(resposta):
        # HTML/JS e API sempre correspondem à versão local em execução.
        resposta.headers['Cache-Control'] = 'no-store'
        resposta.headers['X-Content-Type-Options'] = 'nosniff'
        return resposta

    return app


def main():
    parser = argparse.ArgumentParser(description='Similaridade musical — Music Dataset 1950 a 2019')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--dataset', type=Path, default=ARQUIVO_DATASET, help='Caminho para tcc_ceds_music.csv')
    args = parser.parse_args()
    gestor = GestorModelo(dataset=args.dataset)
    print(gestor.mensagem)
    print(f'Abra http://127.0.0.1:{args.port}')
    criar_app(gestor).run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()
