'use strict';
const $ = id => document.getElementById(id);
const numero = (valor, casas=4) => valor.toLocaleString('pt-BR', {minimumFractionDigits:casas, maximumFractionDigits:casas});
let pedido = 0, buscaAtual = 0, consultaController, buscaController, temporizador;
let modeloCarregado = false, gerando = false, timerEstado;
let sugestoes = [], sugestaoAtiva = -1;
let comparacaoAtual = 0, comparacaoController;

async function lerJSON(url, opcoes = {}) {
  const resposta=await fetch(url, opcoes);
  const dados=await resposta.json();
  if(!resposta.ok) {
    const erro=Error(resposta.status===404&&url.startsWith('/api/comparacao')
      ? 'O servidor está com uma versão antiga. Reinicie o servidor Python para habilitar a comparação.'
      : dados.erro || 'Falha ao consultar o servidor.');
    erro.status=resposta.status;
    throw erro;
  }
  return dados;
}

function limparResultados(mensagem) {
  pedido++;
  consultaController?.abort();
  comparacaoAtual++;
  comparacaoController?.abort();
  $('resultados').replaceChildren();
  $('titulo-resultado').textContent='Resultados';
  $('tabela-resultados').hidden=true;
  $('vazio').hidden=false;
  $('vazio-titulo').textContent='Sua próxima consulta aparece aqui';
  $('vazio-texto').textContent='As músicas serão ordenadas da maior para a menor similaridade.';
  $('calculo').hidden=true;
  $('exportar').hidden=true;
  $('calcular').textContent='Calcular recomendações';
  $('tabela-resultados').setAttribute('aria-busy','false');
  $('resumo').textContent=mensagem;
  $('calcular').disabled=$('campos').disabled || !$('musica').value || $('musica').disabled;
}

async function verCalculo(referencia, recomendacao, botao) {
  const c=recomendacao.calculo;
  $('calculo').hidden=false;
  $('par-calculo').textContent=referencia.titulo+' × '+recomendacao.titulo;
  $('conta').textContent=`${numero(c.produto_escalar,6)} / (${numero(c.norma_entrada,6)} × ${numero(c.norma_candidata,6)}) = ${numero(recomendacao.similaridade,6)}`;
  $('observacao-calculo').textContent=c.norma_entrada*c.norma_candidata===0
    ? 'Um dos vetores é nulo. O cosseno não é definido nesse caso; a biblioteca retorna zero por convenção.'
    : 'O TF-IDF normaliza os vetores pela norma L2. As normas são aproximadamente 1, então o produto escalar coincide com o cosseno.';
  $('termos').replaceChildren();
  c.termos_compartilhados.forEach(item=>{
    const li=document.createElement('li'),termo=document.createElement('span'),valor=document.createElement('span');
    termo.textContent=item.termo;valor.textContent=numero(item.contribuicao,6);valor.className='term-value';
    li.append(termo,valor);$('termos').append(li);
  });
  $('nota-termos').textContent=c.termos_compartilhados.length
    ? 'Até cinco maiores contribuições ao produto escalar, vindas dos quatro campos concatenados. Esta lista pode não somar o score completo.'
    : 'Não há termos compartilhados entre os vetores.';
  document.querySelectorAll('.ver-calculo').forEach(b=>b.setAttribute('aria-pressed',String(b===botao)));
  // O painel pode ficar abaixo do ranking, especialmente no celular.
  $('par-calculo').setAttribute('tabindex','-1');
  $('par-calculo').focus({preventScroll:true});
  $('calculo').scrollIntoView({block:'nearest',behavior:'instant'});
  const versao=++comparacaoAtual;
  comparacaoController?.abort();comparacaoController=new AbortController();
  $('letras-conteudo').hidden=true;
  $('resumo-letras').textContent='Carregando as duas letras…';
  $('comparacao-letras').setAttribute('aria-busy','true');
  try {
    const dados=await lerJSON('/api/comparacao?'+new URLSearchParams({referencia:referencia.id,candidata:recomendacao.id}),{signal:comparacaoController.signal});
    if(versao!==comparacaoAtual)return;
    renderizarLetras(dados);
  } catch(erro) {
    if(erro.name!=='AbortError'&&versao===comparacaoAtual)$('resumo-letras').textContent=erro.message+(erro.status===404?'':' Selecione a recomendação novamente para tentar outra vez.');
  } finally {
    if(versao===comparacaoAtual)$('comparacao-letras').setAttribute('aria-busy','false');
  }
}

function filtrarDestaques() {
  const selecionado=$('termo-destaque').value;
  document.querySelectorAll('#letras mark').forEach(marca=>{
    marca.classList.toggle('term-unselected',Boolean(selecionado)&&marca.dataset.termo!==selecionado);
    marca.classList.toggle('term-selected',marca.dataset.termo===selecionado);
  });
}

function renderizarLetras(dados) {
  const termos=dados.calculo.termos_compartilhados;
  const pesos=new Map(termos.map(t=>[t.termo,t]));
  const maior=Math.max(...termos.map(t=>t.contribuicao),0);
  $('termo-destaque').replaceChildren(new Option('Todos os termos em comum',''));
  termos.forEach(t=>$('termo-destaque').add(new Option(`${t.termo} · ${numero(t.contribuicao,6)}`,t.termo)));
  $('termo-destaque').disabled=!termos.length;
  function preencher(corpo, trechos) {
    const fragmento=document.createDocumentFragment();
    trechos.forEach(trecho=>{
      if(!trecho.termo)fragmento.append(document.createTextNode(trecho.texto));
      else {
        const termo=pesos.get(trecho.termo),marca=document.createElement('mark');
        marca.textContent=trecho.texto;marca.dataset.termo=trecho.termo;
        marca.dataset.forca=termo.contribuicao>=maior*.5?'forte':termo.contribuicao>=maior*.15?'media':'leve';
        const origem=campos=>campos.map(c=>({titulo:'título',artista:'artista',genero:'gênero',letra:'letra'})[c]).join(', ');
        marca.title=`${termo.termo}: ${numero(termo.peso_referencia,6)} × ${numero(termo.peso_candidata,6)} = ${numero(termo.contribuicao,6)}. Referência: ${origem(termo.campos_referencia)}. Recomendada: ${origem(termo.campos_candidata)}. Contribuição total do termo.`;
        fragmento.append(marca);
      }
    });
    corpo.replaceChildren(fragmento);
  }
  ['referencia','candidata'].forEach(lado=>{
    const musica=dados[lado];
    preencher($('letra-'+lado+'-titulo'),musica.titulo_trechos);
    preencher($('letra-'+lado+'-artista'),musica.artista_trechos);
    preencher($('letra-'+lado+'-genero'),musica.genero_trechos);
    preencher($('letra-'+lado),musica.trechos);
  });
  $('resumo-letras').textContent=termos.length
    ? `${termos.length} termos distintos em comum nos quatro campos · similaridade ${numero(dados.similaridade)}.`
    : 'Estas músicas não compartilham termos reconhecidos pelo modelo.';
  $('escopo-destaques').textContent=`Os destaques correspondem aos termos compartilhados no texto formado por título, artista, gênero e letra. Uma palavra no título pode coincidir com a letra da outra faixa. A contribuição é por termo, não por ocorrência destacada. O modelo compara palavras; não identifica equivalências de significado.`;
  $('letras-conteudo').hidden=false;
  filtrarDestaques();
}

function renderizar(resultado) {
  const temResultados=resultado.recomendacoes.length>0;
  $('tabela-resultados').hidden=!temResultados;
  $('vazio').hidden=temResultados;
  if(!temResultados) {
    $('vazio-titulo').textContent='Nenhuma música neste filtro';
    $('vazio-texto').textContent='Diminua a similaridade mínima ou escolha outra música de referência.';
  }
  $('titulo-resultado').textContent='Recomendações para '+resultado.referencia.titulo;
  $('resumo').textContent=resultado.recomendacoes.length
    ? `${resultado.recomendacoes.length} de ${numero(resultado.total_elegiveis,0)} resultados com limiar ${numero(resultado.limiar,2)}. Referência: ${resultado.referencia.artista}. Cálculo no servidor: ${numero(resultado.tempo_ms,2)} ms.`
    : resultado.vetor_nulo ? 'A música não possui termos reconhecidos no catálogo. Seu vetor é nulo; os scores são zero.'
    : 'Nenhuma recomendação atende ao limiar escolhido. Tente um valor menor.';
  resultado.recomendacoes.forEach((m,i)=>{
    const linha=document.createElement('tr');
    const rotulos=['Posição','Música','Artista','Gênero','Similaridade'];
    [i+1,m.titulo,m.artista,m.genero,numero(m.similaridade)].forEach((valor,j)=>{
      const celula=document.createElement('td');celula.dataset.label=rotulos[j];
      if(j===4) {
        const score=document.createElement('span'),numeroScore=document.createElement('span'),trilho=document.createElement('span'),barra=document.createElement('span');
        score.className='score';numeroScore.textContent=valor;trilho.className='score-track';barra.className='score-fill';
        trilho.setAttribute('aria-hidden','true');barra.style.width=(Math.max(0,Math.min(1,m.similaridade))*100)+'%';
        trilho.append(barra);score.append(numeroScore,trilho);celula.append(score);
      } else celula.textContent=valor;
      linha.append(celula);
    });
    const acao=document.createElement('td'),botao=document.createElement('button');
    botao.type='button';botao.className='btn btn--secondary ver-calculo';botao.textContent='Comparar letras';
    botao.setAttribute('aria-label','Comparar letras de '+m.titulo+' — '+m.artista);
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
  const params=new URLSearchParams({musica:$('musica').value,limiar:$('limiar').value,quantidade:$('quantidade').value,genero:$('genero').value,excluir_mesmo_artista:String($('excluir-artista').checked)});
  $('calcular').disabled=true;
  $('calcular').textContent='Calculando…';
  $('tabela-resultados').setAttribute('aria-busy','true');
  try {
    const resultado=await lerJSON('/api/recomendacoes', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(Object.fromEntries(params)), signal:consultaController.signal
    });
    if(versao!==pedido)return;
    renderizar(resultado);
    $('aviso-saida').textContent=resultado.recomendacoes.length
      ? 'Resultados atualizados. Você pode baixar o CSV desta consulta no ranking abaixo.'
      : 'Consulta concluída sem recomendações. Ajuste os filtros ou escolha outra música.';
    $('exportar').href='/api/resultados.csv?'+params;
    $('exportar').hidden=!resultado.recomendacoes.length;
  }catch(erro){if(erro.name!=='AbortError'&&versao===pedido)$('resumo').textContent=erro.message;}
  finally{if(versao===pedido){$('calcular').disabled=$('campos').disabled;$('calcular').textContent='Calcular recomendações';$('tabela-resultados').setAttribute('aria-busy','false');}}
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
      const titulo=document.createElement('span'),artista=document.createElement('span');
      titulo.textContent=m.titulo;artista.textContent=m.artista;artista.className='suggestion-artist';
      opcao.append(titulo,artista);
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
  $('painel-modelo').dataset.estado=ocupado?'preparando':estado.pronto?'pronto':'pendente';
  $('status-rotulo').textContent=ocupado?'Em preparação':estado.pronto?'Pronto para consultar':'Modelo pendente';
  $('catalogo').hidden=!estado.pronto || ocupado;
  $('preparar').disabled=ocupado || estado.pronto;
  $('preparar').hidden=estado.pronto && !ocupado;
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
    $('catalogo').textContent=`${numero(info.catalogo,0)} músicas · ${numero(info.dimensoes,0)} termos no vocabulário`;
    $('genero').replaceChildren(new Option('Todos os gêneros',''));
    Object.keys(info.auditoria.generos).filter(g=>g!=='(não informado)').sort().forEach(g=>$('genero').add(new Option(g,g)));
    $('base').textContent='Letras com tamanhos diferentes podem influenciar os resultados. Os termos compartilhados ajudam a interpretar cada comparação.';
    $('aviso-saida').textContent='Selecione uma música nas sugestões. Cada consulta gera os resultados e permite baixar o CSV.';
    await buscarMusicas(false);
  }
  if(ocupado)timerEstado=setTimeout(()=>verificarEstado().catch(erroEstado),1000);
}

function erroEstado() {
  $('painel-modelo').dataset.estado='erro';
  $('status-rotulo').textContent='Servidor indisponível';
  $('catalogo').hidden=true;
  $('estado-modelo').textContent='Não foi possível conectar ao servidor. Tente verificar novamente em alguns instantes.';
  $('preparar').disabled=false;
  $('preparar').hidden=false;
  $('preparar').textContent='Verificar novamente';
  $('preparar').onclick=()=>verificarEstado().catch(erroEstado);
}

async function gerarModelo() {
  gerando=true;
  $('preparar').disabled=true;
  $('preparar').textContent='Gerando modelo…';
  $('estado-modelo').textContent='Preparando a base e os vetores. Aguarde…';
  $('painel-modelo').dataset.estado='preparando';
  $('status-rotulo').textContent='Em preparação';
  $('catalogo').hidden=true;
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
  ['limiar','quantidade','genero','excluir-artista'].forEach(id=>$(id).addEventListener('change',()=>limparResultados('Filtros alterados. Clique em Calcular recomendações.')));
  $('limiar').addEventListener('input',()=>{
    $('limiar-valor').textContent=numero(Number($('limiar').value),2);
    limparResultados('Filtros alterados. Clique em Calcular recomendações.');
  });
  $('restaurar-filtros').addEventListener('click',()=>{
    $('limiar').value='0.2';$('limiar-valor').textContent='0,20';
    $('genero').value='';$('quantidade').value='5';$('excluir-artista').checked=false;
    limparResultados('Filtros restaurados. Clique em Calcular recomendações.');
  });
  $('termo-destaque').addEventListener('change',filtrarDestaques);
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
