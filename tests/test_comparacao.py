"""Verifica filtros e a explicação textual com uma base pequena e controlada."""
import csv
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.modelo import Recomendador
from src.web.server import criar_app


class ComparacaoTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.pasta = Path(self.temp.name)
        self.dataset = self.pasta/'musicas.csv'
        self.linhas = [
            ['Ada', 'Red Moon', 'Love, SUN! love rain. I <script> & café', 'pop'],
            ['Bea', 'Blue', 'love sun cold café.', 'pop'],
            ['ADA', 'Other Song', 'stone alone mountain', 'rock'],
            ['Cara', 'Only Metadata', 'unrelated ocean', 'pop'],
        ]
        with self.dataset.open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['artist_name', 'track_name', 'lyrics', 'genre'])
            writer.writerows(self.linhas)
        self.modelo = Recomendador.gerar(self.dataset)
        gestor = SimpleNamespace(modelo=self.modelo, preparando=False, saida=self.pasta/'output.csv')
        self.client = criar_app(gestor).test_client()

    def test_letras_preservadas_e_destaques_exatos(self):
        dados = self.modelo.comparar(0, 1)
        for lado, indice in [('referencia', 0), ('candidata', 1)]:
            self.assertEqual(''.join(t['texto'] for t in dados[lado]['trechos']), self.linhas[indice][2])
            self.assertEqual({t['termo'] for t in dados[lado]['trechos'] if 'termo' in t}, {'love', 'sun', 'café'})
        termos = {t['termo']: t for t in dados['calculo']['termos_compartilhados']}
        self.assertFalse(termos['pop']['nas_duas_letras'])
        for termo in termos.values():
            self.assertAlmostEqual(termo['contribuicao'], termo['peso_referencia']*termo['peso_candidata'])
        self.assertAlmostEqual(sum(t['contribuicao'] for t in termos.values()), dados['calculo']['produto_escalar'])
        recomendacao = next(r for r in self.modelo.recomendar(0, 0, 10)['recomendacoes'] if r['id'] == 1)
        self.assertAlmostEqual(dados['similaridade'], recomendacao['similaridade'])
        self.assertEqual(dados['termos_nas_letras'], 3)

    def test_metadados_nao_inventam_palavras_em_comum(self):
        dados = self.modelo.comparar(0, 3)
        self.assertGreater(dados['similaridade'], 0)
        self.assertEqual(dados['termos_nas_letras'], 0)
        self.assertEqual(dados['contribuicao_letras'], 0)
        self.assertFalse(any('termo' in t for lado in ['referencia', 'candidata'] for t in dados[lado]['trechos']))

    def test_destaques_em_metadados_e_entre_campos_diferentes(self):
        with self.dataset.open('w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['artist_name', 'track_name', 'lyrics', 'genre'])
            writer.writerows([
                ['Moon', 'Red Moon', 'Quiet, solo.', 'pop'],
                ['Moon', 'Moonlight', 'RED & tide.', 'pop'],
            ])
        modelo = Recomendador.gerar(self.dataset)
        dados = modelo.comparar(0, 1)
        termos = {t['termo']: t for t in dados['calculo']['termos_compartilhados']}
        self.assertEqual(termos['red']['campos_referencia'], ['titulo'])
        self.assertEqual(termos['red']['campos_candidata'], ['letra'])
        self.assertFalse(termos['red']['nas_duas_letras'])
        self.assertEqual({t.get('termo') for t in dados['referencia']['titulo_trechos']}, {'red', 'moon', None})
        self.assertEqual(dados['candidata']['titulo_trechos'], [{'texto': 'Moonlight'}])
        self.assertIn({'texto': 'RED', 'termo': 'red'}, dados['candidata']['trechos'])
        for lado in ['referencia', 'candidata']:
            self.assertEqual(dados[lado]['artista_trechos'], [{'texto': 'Moon', 'termo': 'moon'}])
            self.assertEqual(dados[lado]['genero_trechos'], [{'texto': 'pop', 'termo': 'pop'}])
        self.assertAlmostEqual(dados['similaridade'], modelo.recomendar(0, 0)['recomendacoes'][0]['similaridade'])

    def test_filtros_e_exclusao_sem_diferenciar_maiusculas(self):
        self.assertEqual([r['id'] for r in self.modelo.recomendar(0, 0, 10, 'rock')['recomendacoes']], [2])
        self.assertEqual(self.modelo.recomendar(0, 0, 10, 'rock', True)['recomendacoes'], [])
        pop = self.modelo.recomendar(0, 0, 10, 'pop', True)
        self.assertEqual({r['id'] for r in pop['recomendacoes']}, {1, 3})
        self.assertEqual(pop['total_elegiveis'], 2)
        alto = self.modelo.recomendar(0, 1, 10)
        self.assertEqual(alto['recomendacoes'], [])

    def test_modelo_salvo_carrega_letras_sem_mudar_formato_do_cache(self):
        arquivo = self.pasta/'modelo.zip'
        self.modelo.salvar(arquivo)
        carregado = Recomendador.carregar(arquivo, self.dataset)
        self.assertIsNone(carregado._letras)
        self.assertEqual(carregado.comparar(0, 1), self.modelo.comparar(0, 1))
        self.dataset.unlink()
        # Uma segunda comparação usa o texto já carregado, sem reler o CSV.
        self.assertEqual(carregado.comparar(0, 1)['termos_nas_letras'], 3)
        indisponivel = Recomendador.carregar(arquivo, self.dataset)
        with self.assertRaisesRegex(ValueError, 'CSV'):
            indisponivel.comparar(0, 1)

    def test_api_e_csv_respeitam_os_mesmos_filtros(self):
        params = {'musica': '0', 'limiar': '0', 'quantidade': '5', 'genero': 'rock', 'excluir_mesmo_artista': 'false'}
        resposta = self.client.post('/api/recomendacoes', json=params)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual([r['id'] for r in resposta.json['recomendacoes']], [2])
        csv_resposta = self.client.get('/api/resultados.csv', query_string=params)
        self.assertEqual(csv_resposta.status_code, 200)
        self.assertIn('Other Song', csv_resposta.get_data(as_text=True))
        self.assertNotIn('Blue', csv_resposta.get_data(as_text=True))
        detalhe = self.client.get('/api/comparacao?referencia=0&candidata=1')
        self.assertEqual(detalhe.status_code, 200)
        self.assertIn('<script>', ''.join(t['texto'] for t in detalhe.json['referencia']['trechos']))
        self.assertTrue(detalhe.is_json)

    def test_entradas_invalidas_nao_acessam_indices_python(self):
        for consulta in ['referencia=-1&candidata=1', 'referencia=0&candidata=0', 'referencia=0&candidata=99', 'referencia=1.5&candidata=1']:
            self.assertEqual(self.client.get('/api/comparacao?'+consulta).status_code, 400)
        for params in [{'genero': 'inexistente'}, {'excluir_mesmo_artista': 'talvez'}, {'limiar': 'nan'}]:
            self.assertEqual(self.client.post('/api/recomendacoes', json={'musica': 0, **params}).status_code, 400)
        self.client.application.config['GESTOR'].modelo = None
        self.assertEqual(self.client.get('/api/comparacao?referencia=0&candidata=1').status_code, 409)


if __name__ == '__main__':
    unittest.main()
