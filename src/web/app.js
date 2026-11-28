'use strict';
const $ = id => document.getElementById(id);
const numero = (valor, casas=4) => valor.toLocaleString('pt-BR', {minimumFractionDigits:casas, maximumFractionDigits:casas});
let pedido = 0, buscaAtual = 0, consultaController, buscaController, temporizador;
let modeloCarregado = false, gerando = false, timerEstado;
let sugestoes = [], sugestaoAtiva = -1;

async function lerJSON(url, opcoes = {}) {
  const resposta=await fetch(url, opcoes);
  const dados=await resposta.json();
  if(!resposta.ok) throw Error(dados.erro || 'Falha ao consultar o servidor.');
  return dados;
}

function limparResultados(mensagem) {
  pedido++;
  consultaController?.abort();
  $('resultados').replaceChildren();
  $('calculo').hidden=true;
  $('exportar').hidden=true;
  $('resumo').textContent=mensagem;
  $('calcular').disabled=$('campos').disabled || !$('musica').value || $('musica').disabled;
}

function verCalculo(referencia, recomendacao, botao) {
  const c=recomendacao.calculo;
  $('calculo').hidden=false;
  $('par-calculo').textContent=referencia.titulo+' × '+recomendacao.titulo;
  $('conta').textContent=`${numero(c.produto_escalar,6)} / (${numero(c.norma_entrada,6)} × ${numero(c.norma_candidata,6)}) = ${numero(recomendacao.similaridade,6)}`;
  $('observacao-calculo').textContent=c.norma_entrada*c.norma_candidata===0
    ? 'Um dos vetores é nulo. O cosseno não é definido nesse caso; a biblioteca retorna zero por convenção.'
    : 'O TF-IDF normaliza os vetores pela norma L2. As normas são aproximadamente 1, então o produto escalar coincide com o cosseno.';
  $('termos').replaceChildren();
  c.termos_compartilhados.forEach(item=>{
    const li=document.createElement('li');li.textContent=item.termo+': '+numero(item.contribuicao,6);$('termos').append(li);
  });
  $('nota-termos').textContent=c.termos_compartilhados.length
    ? 'Até cinco maiores contribuições ao produto escalar, vindas dos quatro campos concatenados. Esta lista pode não somar o score completo.'
    : 'Não há termos compartilhados entre os vetores.';
  document.querySelectorAll('.ver-calculo').forEach(b=>b.setAttribute('aria-pressed',String(b===botao)));
}

function renderizar(resultado) {
  $('titulo-resultado').textContent='Recomendações para '+resultado.referencia.titulo;
  $('resumo').textContent=resultado.recomendacoes.length
    ? `${resultado.recomendacoes.length} de ${resultado.total_elegiveis} resultados com limiar ${numero(resultado.limiar,2)}. Referência: ${resultado.referencia.artista}. Cálculo no servidor: ${numero(resultado.tempo_ms,2)} ms.`
    : resultado.vetor_nulo ? 'A música não possui termos reconhecidos no catálogo. Seu vetor é nulo; os scores são zero.'
    : 'Nenhuma recomendação atende ao limiar escolhido. Tente um valor menor.';
  resultado.recomendacoes.forEach((m,i)=>{
    const linha=document.createElement('tr');
    [i+1,m.titulo,m.artista,m.genero,numero(m.similaridade)].forEach(valor=>{
      const celula=document.createElement('td');celula.textContent=valor;linha.append(celula);
    });
    const acao=document.createElement('td'),botao=document.createElement('button');
    botao.type='button';botao.className='ver-calculo';botao.textContent='Ver cálculo';
    botao.setAttribute('aria-label','Ver cálculo de '+m.titulo);
    botao.setAttribute('aria-controls','calculo');botao.setAttribute('aria-pressed','false');
    botao.onclick=()=>verCalculo(resultado.referencia,m,botao);acao.append(botao);linha.append(acao);
    $('resultados').append(linha);
  });
}

async function calcular(evento) {
  evento?.preventDefault();
  if(!$('musica').value) return;
  limparResultados('Calculando recomendações no servidor…');
  const versao=pedido;
  consultaController=new AbortController();
  const params=new URLSearchParams({musica:$('musica').value,limiar:$('limiar').value,quantidade:$('quantidade').value});
  $('calcular').disabled=true;
  try {
    const resultado=await lerJSON('/api/recomendacoes', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(Object.fromEntries(params)), signal:consultaController.signal
    });
    if(versao!==pedido)return;
    renderizar(resultado);
    $('aviso-saida').textContent='output.csv foi gerado com os resultados desta consulta. O arquivo é atualizado a cada cálculo.';
    $('exportar').href='/api/resultados.csv?'+params;
    $('exportar').hidden=!resultado.recomendacoes.length;
  }catch(erro){if(erro.name!=='AbortError'&&versao===pedido)$('resumo').textContent=erro.message;}
  finally{if(versao===pedido)$('calcular').disabled=$('campos').disabled;}
}

function fecharSugestoes() {
  $('sugestoes').hidden=true;
  $('busca').setAttribute('aria-expanded','false');
  $('busca').removeAttribute('aria-activedescendant');
  sugestaoAtiva=-1;
}

function abrirSugestoes() {
  if($('campos').disabled || !sugestoes.length)return;
  $('sugestoes').hidden=false;
  $('busca').setAttribute('aria-expanded','true');
}

function destacarSugestao(indice) {
  sugestaoAtiva=indice;
  Array.from($('sugestoes').children).forEach((opcao,i)=>opcao.setAttribute('aria-selected',String(i===indice)));
  const opcao=$('sugestoes').children[indice];
  if(opcao) {
    $('busca').setAttribute('aria-activedescendant',opcao.id);
    opcao.scrollIntoView({block:'nearest'});
  }
}

function selecionarMusica(indice) {
  const musica=sugestoes[indice];
  if(!musica)return;
  $('musica').value=String(musica.id);
  $('musica').disabled=false;
  $('busca').value=musica.titulo+' — '+musica.artista;
  $('busca-status').textContent='Música selecionada: '+$('busca').value;
  fecharSugestoes();
  limparResultados('Música selecionada. Clique em Calcular recomendações.');
}

async function buscarMusicas(abrir=true) {
  const versao=++buscaAtual;
  buscaController?.abort();buscaController=new AbortController();
  $('musica').disabled=true;
  $('busca').setAttribute('aria-busy','true');
  $('busca-status').textContent='Buscando músicas…';
  fecharSugestoes();
  limparResultados('Buscando músicas…');
  try {
    const resposta=await lerJSON('/api/musicas?'+new URLSearchParams({q:$('busca').value}),{signal:buscaController.signal});
    if(versao!==buscaAtual)return;
    sugestoes=resposta.musicas;
    $('sugestoes').replaceChildren();
    sugestoes.forEach((m,i)=>{
      const opcao=document.createElement('li');
      opcao.id='sugestao-'+i;
      opcao.setAttribute('role','option');opcao.setAttribute('aria-selected','false');
      opcao.textContent=m.titulo+' — '+m.artista;
      opcao.onmousedown=evento=>evento.preventDefault();
      opcao.onclick=()=>selecionarMusica(i);
      $('sugestoes').append(opcao);
    });
    $('musica').disabled=false;
    $('calcular').disabled=!$('musica').value || $('campos').disabled;
    $('busca-status').textContent=sugestoes.length
      ? `${sugestoes.length} sugestões. Digite para refinar; use as setas e Enter ou clique em uma música.`
      : 'Nenhuma música encontrada. Tente outro título ou artista.';
    $('resumo').textContent='Escolha uma música nas sugestões para calcular as recomendações.';
    if(abrir)abrirSugestoes();
  }catch(erro){
    if(erro.name!=='AbortError'&&versao===buscaAtual){
      sugestoes=[];$('calcular').disabled=true;
      $('busca-status').textContent='Falha ao buscar músicas. Digite novamente para tentar outra vez.';
    }
  }finally{if(versao===buscaAtual)$('busca').setAttribute('aria-busy','false');}
}

async function verificarEstado() {
  clearTimeout(timerEstado);
  const estado=await lerJSON('/api/estado');
  $('estado-modelo').textContent=estado.mensagem;
  $('preparar').onclick=gerarModelo;
  const ocupado=estado.preparando || gerando;
  $('preparar').disabled=ocupado || estado.pronto;
  $('preparar').textContent=ocupado?'Gerando modelo…':estado.pronto?'Modelo pronto':'Gerar modelo';
  $('campos').disabled=!estado.pronto || ocupado;
  if(!estado.pronto || ocupado) {
    modeloCarregado=false;
    limparResultados('Gere o modelo para consultar as recomendações.');
    $('aviso-saida').textContent=estado.dataset_disponivel
      ? 'O CSV está disponível. Gere o modelo antes de calcular os resultados.'
      : 'Ao gerar o modelo, o servidor também baixará tcc_ceds_music.csv do Kaggle.';
  } else if(!modeloCarregado) {
    modeloCarregado=true;
    const info=estado.info;
    $('base').textContent=`${info.fonte}: ${numero(info.catalogo,0)} músicas e ${numero(info.dimensoes,0)} termos. `+
      'A própria música é excluída do ranking. Letras com tamanhos diferentes podem influenciar os resultados.';
    $('aviso-saida').textContent=estado.saida_disponivel
      ? 'Existe um output.csv de uma consulta anterior. Faça uma nova consulta para atualizá-lo.'
      : 'output.csv ainda não foi gerado. Selecione uma música e clique em Calcular recomendações.';
    await buscarMusicas(false);
  }
  if(ocupado)timerEstado=setTimeout(()=>verificarEstado().catch(erroEstado),1000);
}

function erroEstado() {
  $('estado-modelo').textContent='Não foi possível consultar o servidor. Verifique se python -m src.web.server está ativo e tente novamente.';
  $('preparar').disabled=false;
  $('preparar').textContent='Verificar novamente';
  $('preparar').onclick=()=>verificarEstado().catch(erroEstado);
}

async function gerarModelo() {
  gerando=true;
  $('preparar').disabled=true;
  $('preparar').textContent='Gerando modelo…';
  $('estado-modelo').textContent='Preparando a base e os vetores. Aguarde…';
  $('campos').disabled=true;
  limparResultados('Aguardando a preparação do modelo…');
  timerEstado=setTimeout(()=>verificarEstado().catch(erroEstado),700);
  try {
    await lerJSON('/api/preparar',{method:'POST'});
  } catch(erro) {
    $('estado-modelo').textContent=erro.message;
  } finally {
    gerando=false;
    clearTimeout(timerEstado);
    await verificarEstado().catch(erroEstado);
  }
}

async function iniciar() {
  $('consulta').addEventListener('submit',calcular);
  $('preparar').onclick=gerarModelo;
  ['limiar','quantidade'].forEach(id=>$(id).addEventListener('change',()=>limparResultados('Filtros alterados. Clique em Calcular recomendações.')));
  $('busca').addEventListener('input',()=>{
    clearTimeout(temporizador);buscaAtual++;buscaController?.abort();
    $('musica').value='';$('musica').disabled=true;
    sugestoes=[];fecharSugestoes();
    $('busca-status').textContent='Buscando músicas…';
    limparResultados('Buscando músicas…');
    temporizador=setTimeout(()=>buscarMusicas(true),250);
  });
  $('busca').addEventListener('focus',()=>{
    if(sugestoes.length)abrirSugestoes();
    else if(!$('musica').disabled)buscarMusicas(true);
  });
  $('busca').addEventListener('keydown',evento=>{
    if(evento.key==='ArrowDown'||evento.key==='ArrowUp') {
      evento.preventDefault();abrirSugestoes();
      if(sugestoes.length) {
        const proximo=sugestaoAtiva<0?(evento.key==='ArrowDown'?0:sugestoes.length-1)
          :(sugestaoAtiva+(evento.key==='ArrowDown'?1:-1)+sugestoes.length)%sugestoes.length;
        destacarSugestao(proximo);
      }
    } else if(evento.key==='Enter'&&!$('sugestoes').hidden&&sugestoes.length) {
      evento.preventDefault();selecionarMusica(sugestaoAtiva<0?0:sugestaoAtiva);
    } else if(evento.key==='Escape'||evento.key==='Tab')fecharSugestoes();
  });
  document.addEventListener('click',evento=>{
    if(!$('referencia').contains(evento.target))fecharSugestoes();
  });
  await verificarEstado().catch(erroEstado);
}
iniciar();
