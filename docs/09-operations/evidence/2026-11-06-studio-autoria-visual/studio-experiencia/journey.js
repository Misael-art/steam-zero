'use strict';

(() => {
  const M = JourneyDraft;
  const graph = $('journey');
  const viewport = $('j-viewport');
  const plane = $('j-plane');
  const cards = $('j-cards');
  const svg = $('j-lines');
  const inspector = $('j-inspector');
  const width = 185;
  const height = 124;
  const svgNS = 'http://www.w3.org/2000/svg';
  const lines = {select:'Escolher',shortcut:'Atalho',done:'Fim do fade',success:'Confirmado',missing:'Sem jogo',error:'Falha',timeout:'Tempo',retry:'Tentar',empty:'Vazio',primary:'Opção 1',secondary:'Opção 2',back:'Voltar',exit:'Encerrar'};
  let data = M.defaults();
  let current = 'menu-a';
  let undoStack = [];
  let redoStack = [];
  let wire = null;
  let dragNode = null;
  let pendingDeletion = '';
  let creation = 'instance';
  let zoom = 1;
  let run;

  const project = () => data.projects.find(item => item.id === data.active);
  const chosen = () => M.get(project(),current);
  const getScenes = () => new Set(scenes.map(item => item.id));
  const issues = () => M.diagnostics(project(),getScenes());
  const option = (id,label,selected = '') => `<option value="${esc(id)}"${id === selected ? ' selected' : ''}>${esc(label)}</option>`;
  const typeOptions = selected => Object.entries(M.types).map(([id,kind]) => option(id,kind.title,selected)).join('');
  const glyph = item => `<span class="j-glyph" aria-hidden="true">${M.types[item.kind].icon}</span>`;
  const snapshot = () => structuredClone({data,current});
  const message = text => { $('j-map-status').textContent = text; say(text); };

  function checkpoint(saved = snapshot()) {
    undoStack.push(saved);
    if (undoStack.length > 60) undoStack.shift();
    redoStack = [];
    mark();
  }

  function history(from,to) {
    if (!from.length) return;
    to.push(snapshot());
    ({data,current} = from.pop());
    wire = null;
    mark();
    render();
    message('Revisão da Jornada restaurada.');
  }

  function show(view) {
    const active = view === 'journey';
    graph.hidden = !active;
    $('scene-editor').hidden = active;
    $('preview-open').hidden = active;
    $('show-scene').setAttribute('aria-pressed',String(!active));
    $('show-journey').setAttribute('aria-pressed',String(active));
    if (active) {
      render();
      message('Escolha uma instância para editar a natureza e as conexões.');
    } else refresh();
  }
  $('show-journey').addEventListener('click',() => show('journey'));
  $('show-scene').addEventListener('click',() => show('scene'));

  function renderList() {
    const query = $('j-search').value.trim().toLocaleLowerCase('pt-BR');
    const visible = project().nodes.filter(item => (item.label + ' ' + M.types[item.kind].title).toLocaleLowerCase('pt-BR').includes(query));
    $('j-list').innerHTML = visible.map(item => `<button type="button" class="j-list-item" data-j-select="${item.id}" data-tone="${M.types[item.kind].tone}" aria-pressed="${item.id === current}">${glyph(item)}<span><strong>${esc(item.label)}</strong><small>${M.types[item.kind].title}${item.id === project().entry ? ' · Entrada' : ''}</small></span></button>`).join('') || '<p class="j-empty empty">Nenhuma instância nesta busca.</p>';
    $('j-count').textContent = project().nodes.length;
  }

  function fit() {
    if (graph.hidden) return;
    const areaW = Math.max(1040,...project().nodes.map(item => item.x + width + 22));
    const areaH = Math.max(475,...project().nodes.map(item => item.y + height + 30));
    zoom = Math.max(.72,Math.min(1,viewport.clientWidth / areaW));
    plane.style.width = areaW + 'px';
    plane.style.height = areaH + 'px';
    plane.style.transform = 'scale(' + zoom + ')';
    $('j-sizer').style.width = Math.ceil(areaW * zoom) + 'px';
    $('j-sizer').style.height = Math.ceil(areaH * zoom) + 'px';
    svg.setAttribute('viewBox',`0 0 ${areaW} ${areaH}`);
  }

  function svgEl(tag,attributes = {}) {
    const item = document.createElementNS(svgNS,tag);
    for (const [key,value] of Object.entries(attributes)) item.setAttribute(key,value);
    return item;
  }

  function routeCurve(a,b,lane) {
    if (a.id === b.id) {
      const x = a.x + width;
      const y = a.y + 50;
      return {path:`M ${x} ${y} c 65 -55 65 55 0 34`,x:x+32,y:y-9};
    }
    if (Math.abs(a.x - b.x) < 55) {
      const down = a.y < b.y;
      const x = a.x + width/2 + lane * 17;
      const sy = a.y + (down ? height : 0);
      const ty = b.y + (down ? 0 : height);
      return {path:`M ${x} ${sy} L ${b.x + width/2 + lane*17} ${ty}`,x:x+(lane < 0 ? -8 : 8),y:(sy+ty)/2-2,anchor:lane < 0 ? 'end' : 'start'};
    }
    if (b.x > a.x) {
      const x1 = a.x + width;
      const x2 = b.x;
      const y1 = a.y + 58 + lane*9;
      const y2 = b.y + 58 + lane*9;
      const mid = (x1+x2)/2;
      return {path:`M ${x1} ${y1} C ${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`,x:mid+(a.y === b.y ? 0 : 9),y:(y1+y2)/2+(a.y === b.y ? -8 : 17)};
    }
    const x1 = a.x + width/2;
    const x2 = b.x + width/2;
    const y1 = a.y + (a.y < b.y ? height : 0);
    const y2 = b.y + (a.y < b.y ? 0 : height);
    const midY = y1 === y2 ? y1 + 42 : (y1+y2)/2 + (lane+1)*12;
    return {path:`M ${x1} ${y1} C ${x1} ${midY} ${x2} ${midY} ${x2} ${y2}`,x:(x1+x2)/2-18,y:midY-12};
  }

  function renderLines() {
    const defs = svgEl('defs');
    for (const [id,fill] of Object.entries({main:'#90cdbf',alt:'#e5b88e',error:'#f29b8d'})) {
      const marker = svgEl('marker',{id:'j-arrow-'+id,markerWidth:8,markerHeight:8,refX:7,refY:4,orient:'auto',viewBox:'0 0 8 8'});
      marker.append(svgEl('polygon',{points:'0,0 8,4 0,8',fill}));
      defs.append(marker);
    }
    svg.replaceChildren(defs);
    const groups = new Map();
    for (const edge of project().edges) {
      const a = M.get(project(),edge.from);
      const b = M.get(project(),edge.to);
      if (!a || !b) continue;
      const key = a.id + ':' + b.id;
      if (!groups.has(key)) groups.set(key,{a,b,edges:[]});
      groups.get(key).edges.push(edge);
    }
    for (const {a,b,edges} of groups.values()) {
      const lane = edges.some(edge => edge.event === 'retry') ? 1 : edges.some(edge => ['error','timeout',...M.shortcuts].includes(edge.event)) ? -1 : 0;
      const tone = edges.some(edge => ['error','timeout'].includes(edge.event) || !M.types[a.kind].ports.includes(edge.event)) ? 'error' : lane ? 'alt' : 'main';
      const route = routeCurve(a,b,lane);
      const path = svgEl('path',{d:route.path,'marker-end':'url(#j-arrow-'+tone+')','data-route':tone});
      const title = svgEl('title');
      title.textContent = a.label + ' → ' + b.label + ' · ' + edges.map(edge => M.events[edge.event]).join(' / ');
      path.append(title);
      const label = svgEl('text',{x:route.x,y:route.y,'text-anchor':route.anchor || 'middle'});
      label.textContent = edges.map(edge => lines[edge.event] || M.events[edge.event]).join(' / ');
      svg.append(path,label);
    }
  }

  function renderCards(problems) {
    const bad = new Set(problems.filter(item => item.level === 'error').map(item => item.id));
    cards.innerHTML = project().nodes.map(item => {
      const kind = M.types[item.kind];
      const outgoing = M.outgoing(project(),item.id);
      const start = item.id === project().entry;
      const returns = outgoing.some(link => link.to.startsWith('@'));
      return `<article class="j-card" data-j-card="${item.id}" data-tone="${kind.tone}" data-selected="${item.id === current}" data-target="${Boolean(wire)}" data-bad="${bad.has(item.id)}" style="left:${item.x}px;top:${item.y}px">
        <div class="j-card-head" data-j-handle="${item.id}" title="Arrastar para organizar o mapa"><span aria-hidden="true">⠿</span><span>${start ? '<b>ENTRADA</b>' : 'INSTÂNCIA'}</span><span>${returns ? '↶ Retorno' : ''}</span></div>
        <button class="j-card-body" type="button" data-j-select="${item.id}" aria-label="${wire ? 'Ligar a ' : 'Selecionar no mapa ' }${esc(item.label)}" aria-pressed="${item.id === current}">${glyph(item)}<span><strong title="${esc(item.label)}">${esc(item.label)}</strong><small>${kind.title}</small></span></button>
        <div class="j-card-foot"><span>${outgoing.length} ${outgoing.length === 1 ? 'saída' : 'saídas'}</span><button type="button" data-j-wire="${item.id}" aria-label="Conectar saída de ${esc(item.label)}">Saída →</button></div>
      </article>`;
    }).join('');
  }

  function targets(selected, fallback = true) {
    const direct = project().nodes.map(item => option(item.id,item.label,selected)).join('');
    const special = Object.entries(M.returnTargets).map(([id,label]) => option(id,label,selected)).join('');
    const missing = selected && !M.isTarget(project(),selected) ? option(selected,'Destino ausente',selected) : '';
    return (fallback ? option('','Escolha um destino',selected) : '') + missing + direct + special;
  }

  function renderInspector() {
    const item = chosen();
    $('j-id').textContent = item?.id || '';
    if (!item) {
      inspector.innerHTML = '<p>Crie uma instância ou selecione um cartão para começar.</p>';
      return;
    }
    const p = project();
    const kind = M.types[item.kind];
    const links = M.outgoing(p,item.id);
    const incoming = p.edges.filter(link => link.to === item.id);
    const allowed = kind.ports.map(key => option(key,M.events[key])).join('');
    const firstFree = kind.ports.find(key => !links.some(link => link.event === key)) || kind.ports[0];
    const rows = links.map(link => {
      const i = p.edges.indexOf(link);
      const valid = kind.ports.includes(link.event);
      const free = kind.ports.filter(key => !links.some(edge => edge.event === key));
      const remap = valid ? '' : `<select data-j-remap="${i}" aria-label="Remapear ${esc(M.events[link.event])}">${option('','Remapear evento incompatível')}${free.map(key => option(key,M.events[key])).join('')}</select>`;
      return `<div class="j-edge${valid ? '' : ' bad'}"><strong>${esc(M.events[link.event])}</strong><button type="button" data-j-remove-edge="${i}" aria-label="Remover ligação ${esc(M.events[link.event])}">×</button>
        ${remap}<select data-j-target="${i}" aria-label="Destino de ${esc(M.events[link.event])}">${targets(link.to,false)}</select></div>`;
    }).join('');
    const sceneOptions = scenes.map(page => option(page.id,page.name,item.scene)).join('');
    const absent = item.scene && !getScenes().has(item.scene) ? option(item.scene,'Cena ausente',item.scene) : '';
    inspector.innerHTML = `<label class="j-field">Nome <input data-j-field="label" maxlength="64" value="${esc(item.label)}"></label>
      <label class="j-field">Natureza <select data-j-field="kind">${typeOptions(item.kind)}</select></label><p class="j-desc">${kind.description}</p>
      ${item.kind === 'categories' ? `<label class="j-field j-divider">Agrupar por <select data-j-field="facet">${Object.entries(M.facets).map(([id,label]) => option(id,label,item.facet)).join('')}</select></label>` : ''}
      ${item.kind === 'launch' ? `<label class="j-field j-divider">Jogo a lançar <select data-j-field="gameBinding">${option('','Usar jogo do contexto',item.gameBinding)}${M.sampleGames.map(game => option(game.id,game.name,item.gameBinding)).join('')}</select></label>` : ''}
      <div class="j-row"><button type="button" data-j-act="entry" ${p.entry === item.id ? 'disabled' : ''}>${p.entry === item.id ? 'Entrada da jornada' : 'Definir como entrada'}</button>
      <button type="button" class="j-danger" data-j-act="delete">Excluir instância</button></div>
      <label class="j-field">Composição visual <select data-j-field="scene">${option('','Padrão da prévia',item.scene)}${absent}${sceneOptions}</select></label>
      ${item.scene && getScenes().has(item.scene) ? '<button type="button" data-j-act="scene">Editar aparência na Cena</button>' : ''}
      ${item.kind === 'fade' ? `<label class="j-field">Duração do fade (ms) <input type="number" min="150" max="2500" step="50" value="${item.duration}" data-j-field="duration"></label>` : ''}
      <section class="j-divider"><h3>Conexões de saída</h3><p>${incoming.length} ${incoming.length === 1 ? 'ligação chega' : 'ligações chegam'} nesta instância.</p>${rows}
      <form class="j-link-form" id="j-link-form">
        <label>Evento <select id="j-link-event">${allowed}</select></label>
        <label>Destino <select id="j-link-target" required>${targets('')}</select></label>
        <label>Rótulo da opção <input id="j-link-label" maxlength="64" placeholder="Opcional"></label>
        <button type="submit">Salvar ligação</button>
      </form></section>`;
    $('j-link-event').value = wire?.from === item.id ? wire.event : firstFree;
    updateLinkForm();
  }

  function updateLinkForm() {
    const event = $('j-link-event');
    if (!event) return;
    const existing = M.next(project(),current,event.value);
    $('j-link-target').value = existing?.to || '';
    $('j-link-label').value = existing?.label || '';
  }

  function renderChecks(problems) {
    const errors = problems.filter(item => item.level === 'error').length;
    const warnings = problems.length - errors;
    $('j-checks-summary').textContent = problems.length ? `Revisão da jornada · ${errors} bloqueios · ${warnings} avisos` : 'Revisão da jornada · pronta para simular';
    $('j-checks').innerHTML = problems.map(item => `<li>${item.level === 'error' ? 'Bloqueio' : 'Aviso'} · ${esc(item.message)}</li>`).join('') || '<li>Entrada, destinos e saídas essenciais configurados.</li>';
    $('j-play').disabled = errors > 0;
    $('j-open-checks').hidden = !problems.length;
    $('j-open-checks').textContent = errors ? 'Ver ' + errors + (errors === 1 ? ' bloqueio' : ' bloqueios') : 'Ver avisos';
  }

  function render() {
    $('j-project').innerHTML = data.projects.map(item => option(item.id,item.label,data.active)).join('');
    $('j-undo').disabled = !undoStack.length;
    $('j-redo').disabled = !redoStack.length;
    $('j-add').disabled = project().nodes.length >= 24;
    $('j-new-project').disabled = data.projects.length >= 5;
    $('j-wire-tools').hidden = !wire;
    if (wire) {
      const kind = M.types[M.get(project(),wire.from).kind];
      $('j-wire-event').innerHTML = kind.ports.map(key => option(key,M.events[key],wire.event)).join('');
    }
    const problems = issues();
    renderList();
    renderCards(problems);
    fit();
    renderLines();
    renderInspector();
    renderChecks(problems);
  }

  function choose(id,selector) {
    if (wire) { saveLink(wire.from,wire.event,id); return; }
    current = id;
    render();
    if (selector) document.querySelector(selector)?.focus({preventScroll:true});
    message(chosen().label + ' selecionada.');
  }

  function beginWire(id) {
    current = id;
    const kind = M.types[chosen().kind];
    const event = kind.ports.find(key => !M.next(project(),id,key)) || kind.ports[0];
    wire = {from:id,event};
    render();
    $('j-wire-event').focus({preventScroll:true});
    wireMessage();
  }

  function wireMessage() {
    const existing = M.next(project(),wire.from,wire.event);
    message((existing ? 'Substituir destino de ' : 'Conectar ') + '“' + M.events[wire.event] + '”. Clique no cartão de destino ou escolha na lista.');
  }

  function saveLink(from,event,to,label) {
    const p = project();
    const origin = M.get(p,from);
    if (!origin || !M.types[origin.kind].ports.includes(event) || !M.isTarget(p,to)) return;
    const existing = M.next(p,from,event);
    if (!existing && p.edges.length >= 100) { message('A jornada comporta até 100 conexões nesta revisão.'); return; }
    checkpoint();
    const text = label === undefined ? existing?.label || '' : label;
    if (existing) Object.assign(existing,{to,label:text});
    else p.edges.push(M.edge(from,event,to,text));
    current = from;
    wire = null;
    render();
    message('Ligação salva para ' + M.routeName(p,to) + '.');
  }

  $('j-list').addEventListener('click',event => {
    const id = event.target.closest('[data-j-select]')?.dataset.jSelect;
    if (id) choose(id,'#j-list [data-j-select="'+id+'"]');
  });
  cards.addEventListener('click',event => {
    const selection = event.target.closest('[data-j-select]')?.dataset.jSelect;
    const port = event.target.closest('[data-j-wire]')?.dataset.jWire;
    if (selection) choose(selection,'#j-cards [data-j-select="'+selection+'"]');
    if (port) beginWire(port);
  });
  $('j-wire-event').addEventListener('change',event => {
    if (!wire) return;
    wire.event = event.target.value;
    $('j-link-event').value = wire.event;
    updateLinkForm();
    wireMessage();
  });
  $('j-open-checks').addEventListener('click',() => {
    $('j-checks-details').open = true;
    $('j-checks-summary').focus();
  });
  $('j-cancel-wire').addEventListener('click',() => { wire = null; render(); message('Ligação cancelada.'); });
  $('j-search').addEventListener('input',renderList);
  $('j-project').addEventListener('change',event => {
    data.active = event.target.value;
    current = project().entry || project().nodes[0]?.id || '';
    wire = null;
    viewport.scrollTo(0,0);
    render();
    message(project().label + ' em edição.');
  });
  $('j-fit').addEventListener('click',() => { fit(); viewport.scrollTo(0,0); });
  $('j-undo').addEventListener('click',() => history(undoStack,redoStack));
  $('j-redo').addEventListener('click',() => history(redoStack,undoStack));
  new ResizeObserver(fit).observe(viewport);
  document.addEventListener('keydown',event => {
    if (graph.hidden || document.querySelector('dialog[open]') || event.target.matches('input,select,textarea')) return;
    if (event.key === 'Escape' && wire) $('j-cancel-wire').click();
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      if (event.shiftKey) history(redoStack,undoStack);
      else history(undoStack,redoStack);
    }
  });

  cards.addEventListener('pointerdown',event => {
    const id = event.target.closest('[data-j-handle]')?.dataset.jHandle;
    if (!id || event.button !== 0 || !event.isPrimary || wire || dragNode) return;
    const item = M.get(project(),id);
    dragNode = {id:event.pointerId,item,x:event.clientX,y:event.clientY,left:item.x,top:item.y,
      width:plane.clientWidth,height:plane.clientHeight,zoom,saved:snapshot()};
    viewport.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  document.addEventListener('pointermove',event => {
    const drag = dragNode;
    if (!drag || drag.id !== event.pointerId) return;
    drag.item.x = clamp(Math.round(drag.left + (event.clientX - drag.x) / drag.zoom),0,Math.min(1480,drag.width-width));
    drag.item.y = clamp(Math.round(drag.top + (event.clientY - drag.y) / drag.zoom),0,Math.min(1000,drag.height-height));
    const card = cards.querySelector('[data-j-card="'+drag.item.id+'"]');
    card.style.left = drag.item.x + 'px';
    card.style.top = drag.item.y + 'px';
    renderLines();
  });
  function finishDrag(event,cancel) {
    const drag = dragNode;
    if (!drag || drag.id !== event.pointerId) return;
    dragNode = null;
    if (cancel) Object.assign(drag.item,{x:drag.left,y:drag.top});
    else if (drag.item.x !== drag.left || drag.item.y !== drag.top) checkpoint(drag.saved);
    current = drag.item.id;
    render();
    message(drag.item.label + (cancel ? ' selecionada.' : ' organizada no mapa.'));
  }
  document.addEventListener('pointerup',event => finishDrag(event,false));
  document.addEventListener('pointercancel',event => finishDrag(event,true));
  document.addEventListener('lostpointercapture',event => finishDrag(event,true));

  inspector.addEventListener('change',event => {
    const element = event.target;
    const item = chosen();
    const p = project();
    if (element.id === 'j-link-event') {
      if (wire) { wire.event = element.value; $('j-wire-event').value = wire.event; wireMessage(); }
      updateLinkForm();
      return;
    }
    if (element.dataset.jRemap !== undefined && element.value) {
      const link = p.edges[Number(element.dataset.jRemap)];
      checkpoint();
      link.event = element.value;
      render();
      message('Evento remapeado. Destino preservado.');
    }
    if (element.dataset.jTarget !== undefined) {
      const link = p.edges[Number(element.dataset.jTarget)];
      if (!M.isTarget(p,element.value)) return;
      checkpoint();
      link.to = element.value;
      render();
      message('Destino atualizado.');
    }
    const field = element.dataset.jField;
    if (!field || !item) return;
    const value = field === 'duration' ? clamp(Math.round(element.valueAsNumber || 450),150,2500) : element.value.trim();
    if (field === 'label' && !value) { element.value = item.label; return; }
    if (item[field] === value) return;
    checkpoint();
    item[field] = value;
    if (field === 'kind') wire = null;
    render();
    inspector.querySelector('[data-j-field="'+field+'"]')?.focus({preventScroll:true});
    message(field === 'kind' ? 'Natureza atualizada. As ligações anteriores estão no inspetor para revisão.' : 'Instância atualizada.');
  });

  inspector.addEventListener('submit',event => {
    if (event.target.id !== 'j-link-form') return;
    event.preventDefault();
    saveLink(current,$('j-link-event').value,$('j-link-target').value,$('j-link-label').value.trim());
  });
  inspector.addEventListener('click',event => {
    const button = event.target.closest('button');
    if (!button) return;
    const item = chosen();
    if (button.dataset.jRemoveEdge !== undefined) {
      checkpoint();
      project().edges.splice(Number(button.dataset.jRemoveEdge),1);
      render();
      message('Ligação removida. Use Desfazer para restaurar.');
    }
    if (button.dataset.jAct === 'entry') {
      checkpoint();
      project().entry = current;
      render();
      message(item.label + ' definida como entrada.');
    }
    if (button.dataset.jAct === 'scene' && item.scene && getScenes().has(item.scene)) {
      sceneId = item.scene;
      selection = [];
      show('scene');
      say('Aparência de ' + item.label + ' em edição.');
    }
    if (button.dataset.jAct === 'delete') {
      pendingDeletion = current;
      const p = project();
      const incoming = p.edges.filter(link => link.to === current && link.from !== current).length;
      const outgoing = M.outgoing(p,current).length;
      $('j-delete-text').textContent = item.label + ' e suas conexões serão removidas (' + incoming + ' de entrada e ' + outgoing + ' de saída).' +
        (p.entry === current ? ' A jornada ficará sem entrada até você escolher outra.' : '') + ' Desfazer restaura a instância e as ligações.';
      $('j-delete-dialog').returnValue = 'cancel';
      $('j-delete-dialog').showModal();
    }
  });
  $('j-delete-dialog').addEventListener('close',() => {
    if ($('j-delete-dialog').returnValue !== 'remove' || !pendingDeletion) return;
    const p = project();
    checkpoint();
    p.nodes = p.nodes.filter(item => item.id !== pendingDeletion);
    p.edges = p.edges.filter(link => link.from !== pendingDeletion && link.to !== pendingDeletion);
    if (p.entry === pendingDeletion) p.entry = '';
    wire = null;
    current = p.nodes[0]?.id || '';
    pendingDeletion = '';
    render();
    message('Instância excluída. Use Desfazer para recuperar suas conexões.');
  });

  function openCreator(mode) {
    creation = mode;
    const addingJourney = mode === 'project';
    $('j-add-form').reset();
    $('j-add-title').textContent = addingJourney ? 'Nova jornada' : 'Nova instância';
    $('j-add-submit').textContent = addingJourney ? 'Criar jornada' : 'Criar instância';
    $('j-add-type').hidden = addingJourney;
    $('j-add-kind').innerHTML = typeOptions('menu');
    $('j-add-description').textContent = addingJourney ? 'Comece por uma instância e defina o ponto de entrada.' : M.types.menu.description;
    $('j-add-dialog').showModal();
    $('j-add-name').focus();
  }
  $('j-add').addEventListener('click',() => openCreator('instance'));
  $('j-new-project').addEventListener('click',() => openCreator('project'));
  $('j-add-kind').addEventListener('change',event => {
    $('j-add-description').textContent = M.types[event.target.value].description;
  });
  $('j-add-cancel').addEventListener('click',() => $('j-add-dialog').close());
  $('j-add-form').addEventListener('submit',event => {
    event.preventDefault();
    const name = $('j-add-name').value.trim();
    if (!name) return;
    if (creation === 'project') {
      if (data.projects.length >= 5) return;
      checkpoint();
      let index = 1;
      while (data.projects.some(item => item.id === 'jornada-'+index)) index++;
      data.active = 'jornada-'+index;
      data.projects.push({id:data.active,label:name,entry:'',nodes:[],edges:[]});
      current = '';
      wire = null;
      viewport.scrollTo(0,0);
      $('j-add-dialog').close();
      render();
      message('Jornada criada. Adicione a primeira instância.');
      return;
    }
    const p = project();
    if (p.nodes.length >= 24) return;
    const kind = $('j-add-kind').value;
    checkpoint();
    let index = 1;
    while (M.get(p,'instancia-'+index)) index++;
    current = 'instancia-'+index;
    const spots = Array.from({length:24},(_,i) => ({x:22 + (i%6)*235,y:95 + Math.floor(i/6)*154}));
    const spot = spots.find(pos => !p.nodes.some(item => Math.abs(item.x-pos.x)<width+10 && Math.abs(item.y-pos.y)<height+10));
    p.nodes.push(M.node(current,name,kind,spot?.x ?? 1450,spot?.y ?? 950));
    wire = null;
    $('j-add-dialog').close();
    render();
    const card = cards.querySelector('[data-j-card="'+current+'"]');
    card?.scrollIntoView({block:'nearest',inline:'nearest'});
    message('Instância criada. Conecte suas saídas ou defina como entrada.');
  });


  const runView = $('j-run-view');
  let fadeTimer = 0;
  const clearFade = () => { clearTimeout(fadeTimer); fadeTimer = 0; };
  const trace = text => {
    run.log.unshift(text);
    if (run.log.length > 30) run.log.pop();
  };
  const runPick = (key,text,value = '',active = false) =>
    `<button type="button" data-run="${esc(key)}" data-value="${esc(value)}" data-active="${active}">${esc(text)}</button>`;

  function resetRun() {
    clearFade();
    run = {
      project:structuredClone(project()), id:'', context:{platform:'',genre:'',year:'',game:$('j-run-context').value,confirmed:false},
      history:[], anchor:null, phase:'', log:[], notice:''
    };
    enterRun(run.project.entry);
  }

  function enterRun(id) {
    clearFade();
    run.id = id;
    run.phase = '';
    run.notice = '';
    const item = M.get(run.project,id);
    if (!item) { renderRun(); return; }
    trace('Entrada em ' + item.label + '.');
    if (item.kind === 'launch' && item.gameBinding && run.context.game !== item.gameBinding) {
      run.context.game = item.gameBinding;
      run.context.confirmed = false;
      trace('Jogo vinculado à instância: ' + gameName(item.gameBinding) + '.');
    }
    if (['launch','session'].includes(item.kind) && !run.context.confirmed) {
      if (!run.context.game) {
        trace('Contexto sem jogo. Pedido não enviado.');
        if (M.next(run.project,id,'missing')) { transition('missing'); return; }
        run.phase = 'missing';
      } else {
        trace('Pedido de lançamento para ' + gameName(run.context.game) + '. Aguardando resultado simulado.');
        run.phase = 'pending';
      }
    }
    if (item.kind === 'fade') {
      trace('Transição visual iniciada.');
      const duration = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : item.duration;
      fadeTimer = setTimeout(() => transition('done'),duration);
    }
    if (item.kind === 'games' && !M.filterGames(run.context).length && M.next(run.project,id,'empty')) {
      trace('Nenhum jogo no contexto atual.');
      transition('empty');
      return;
    }
    renderRun();
  }

  function backRun(session = false) {
    clearFade();
    const saved = session ? run.anchor : run.history.pop();
    if (!saved) {
      run.id = '';
      run.phase = 'finished';
      run.notice = session ? 'Experiência concluída. A entrada não passou por um seletor de jogo.' : 'A entrada é o primeiro ponto da jornada.';
      renderRun();
      return;
    }
    run.context = structuredClone(saved.context);
    run.id = saved.id;
    run.phase = '';
    run.notice = session ? 'Seleção e filtros da lista de jogos restaurados.' : 'Contexto anterior restaurado.';
    if (session) run.history = structuredClone(saved.history);
    trace(run.notice);
    renderRun();
  }

  function transition(event, recordHistory = false) {
    const item = M.get(run.project,run.id);
    const link = item && M.next(run.project,item.id,event);
    if (!link) {
      run.notice = 'Sem destino para “' + M.events[event] + '”. Volte ou reinicie a prévia.';
      trace(run.notice);
      renderRun();
      return;
    }
    trace(M.events[event] + ' → ' + M.routeName(run.project,link.to) + '.');
    if (link.to === '@back') { backRun(); return; }
    if (link.to === '@session') { backRun(true); return; }
    if (recordHistory) {
      if (run.history.length >= 50) { run.notice = 'Limite da prévia atingido. Volte ou reinicie.'; renderRun(); return; }
      run.history.push({id:run.id,context:structuredClone(run.context)});
    }
    enterRun(link.to);
  }

  function chooseGame(value) {
    run.context.game = value;
    run.context.confirmed = false;
    run.anchor = {id:run.id,context:structuredClone(run.context),history:structuredClone(run.history)};
    trace('Jogo selecionado: ' + gameName(value) + '.');
    transition('select',true);
  }

  function gameName(id) { return M.sampleGames.find(item => item.id === id)?.name || ''; }

  function runButtons(item,events) {
    return events.flatMap(event => {
      const edge = M.next(run.project,item.id,event);
      return edge ? [runPick(event,edge.label || M.routeName(run.project,edge.to))] : [];
    });
  }

  function stageView(item) {
    const ctx = run.context;
    const kind = item.kind;
    const buttons = [];
    let description = M.types[kind].description;
    let art = '';
    if (kind === 'platforms') {
      for (const [id,label] of Object.entries(M.platforms)) buttons.push(runPick('platform',label,id,ctx.platform === id));
      buttons.push(...runButtons(item,M.shortcuts));
    } else if (kind === 'games') {
      for (const game of M.filterGames(ctx)) buttons.push(runPick('game',game.name,game.id,ctx.game === game.id));
      if (!M.filterGames(ctx).length) {
        description = 'Nenhum jogo com esta combinação de plataforma e gênero.';
        buttons.push(runPick('clear','Limpar filtros'));
      }
      buttons.push(...runButtons(item,M.shortcuts));
    } else if (kind === 'categories') {
      for (const facet of new Set(M.sampleGames.map(game => game[item.facet]))) buttons.push(runPick('facet',item.facet === 'platform' ? M.platforms[facet] : facet,facet,ctx[item.facet] === facet));
      buttons.push(...runButtons(item,M.shortcuts));
    } else if (kind === 'menu') buttons.push(...runButtons(item,['primary','secondary',...M.shortcuts]));
    else if (kind === 'recovery') {
      description = 'A operação não foi confirmada. Escolha uma nova tentativa ou volte ao contexto de jogo.';
      buttons.push(...runButtons(item,['retry','back',...M.shortcuts]));
    } else if (kind === 'fade') {
      description = 'Fade em curso. O destino será chamado ao terminar a transição.';
      art = '<div class="j-run-scene artboard j-fade" style="--fade-time:' + item.duration + 'ms"><div class="composition" id="j-run-composition"></div></div>';
      buttons.push(runPick('done','Pular fade na prévia'));
    } else if (run.phase === 'pending') {
      description = 'Pedido simulado enviado para ' + gameName(ctx.game) + '. Observe a resposta do serviço antes de avançar.';
      buttons.push(runPick('observe','Observar resultado'));
    } else if (run.phase === 'missing') {
      description = 'O contexto não tem jogo. Configure uma saída para “Jogo ausente” ou reinicie com um jogo de exemplo.';
    } else if (run.phase === 'failed') {
      description = 'O serviço simulado não confirmou a sessão. A saída de recuperação está sem destino.';
      buttons.push(runPick('retry-local','Tentar novamente aqui'));
    } else if (kind === 'session' && ctx.confirmed) {
      const bezel = $('j-run-bezel').checked;
      description = bezel ? 'Sessão confirmada no cenário · bezel disponível.' : 'Sessão confirmada no cenário · bezel indisponível. A sessão aparece sem a moldura.';
      const game = M.sampleGames.find(item => item.id === ctx.game);
      const src = game ? media.get(game.asset)?.src : '';
      const screen = `<div class="j-session-screen" style="background-image:url('${esc(src || '')}')"><span>${esc(gameName(ctx.game))} · emulador simulado</span></div>`;
      art = bezel
        ? `<div class="j-run-scene artboard j-bezel-preview"><div class="composition" id="j-run-composition"></div><div class="j-game-window">${screen}</div><span class="j-bezel-caption">Bezel · composição de prévia</span></div>`
        : `<div class="j-run-scene">${screen}</div>`;
      buttons.push(runPick('exit','Encerrar sessão simulada'));
    }
    if (run.history.length) buttons.push(runPick('history','Voltar à origem'));
    if (!art && item.scene) {
      art = '<div class="j-run-scene artboard j-menu-scene"><div class="composition" id="j-run-composition"></div></div>';
    }
    const actions = `<div class="j-run-picks">${buttons.join('')}</div>`;
    const content = kind === 'session' && ctx.confirmed ? art + actions : actions + art;
    const context = [M.platforms[ctx.platform],ctx.genre,ctx.year,gameName(ctx.game)].filter(Boolean).join(' · ');
    return `<span class="eyebrow">${M.types[kind].title}</span><h3>${esc(item.label)}</h3>
      <p>${esc(description)}</p>${context ? '<p class="j-run-context">Contexto · ' + esc(context) + '</p>' : ''}
      ${run.notice ? '<p class="j-run-notice" role="status">' + esc(run.notice) + '</p>' : ''}
      ${content}`;
  }

  function renderRun() {
    const item = M.get(run.project,run.id);
    runView.innerHTML = item ? stageView(item) : `<h3>Fim da prévia</h3><p>${esc(run.notice || 'A entrada da jornada está ausente.')}</p>`;
    const composition = $('j-run-composition');
    if (composition && item?.scene) {
      const page = scenes.find(entry => entry.id === item.scene);
      if (page) draw(composition,page);
    }
    $('j-trace').innerHTML = run.log.map(line => `<li>${esc(line)}</li>`).join('');
    const buttons = runView.querySelectorAll('button');
    ([...buttons].find(button => button.dataset.active === 'true') || buttons[0])?.focus({preventScroll:true});
  }

  function observe() {
    const item = M.get(run.project,run.id);
    if (run.phase !== 'pending') return;
    const outcome = $('j-run-outcome').value;
    if (outcome === 'success') {
      run.context.confirmed = true;
      run.phase = '';
      trace('O serviço simulado confirmou o jogo.');
      if (item.kind === 'launch') transition('success');
      else renderRun();
      return;
    }
    run.phase = 'failed';
    trace(outcome === 'error' ? 'O serviço simulado informou falha.' : 'O serviço simulado atingiu o tempo limite.');
    transition(outcome);
  }

  $('j-play').addEventListener('click',() => {
    if (issues().some(item => item.level === 'error')) return;
    $('j-run-dialog').showModal();
    resetRun();
  });
  $('j-run-reset').addEventListener('click',resetRun);
  $('j-run-close').addEventListener('click',() => $('j-run-dialog').close());
  $('j-run-dialog').addEventListener('close',() => { clearFade(); $('j-play').focus(); });
  $('j-run-bezel').addEventListener('change',renderRun);
  runView.addEventListener('click',event => {
    const button = event.target.closest('[data-run]');
    if (!button || !run) return;
    const value = button.dataset.value;
    switch (button.dataset.run) {
      case 'platform': {
        const previous = structuredClone(run.context);
        run.context.platform = value;
        if (M.sampleGames.find(item => item.id === run.context.game)?.platform !== value) run.context.game = '';
        transitionChoice('select',previous);
        break;
      }
      case 'facet': {
        const previous = structuredClone(run.context);
        const field = M.get(run.project,run.id).facet;
        run.context[field] = value;
        if (M.sampleGames.find(item => item.id === run.context.game)?.[field] !== value) run.context.game = '';
        transitionChoice('select',previous);
        break;
      }
      case 'game': chooseGame(value); break;
      case 'clear': for (const key of Object.keys(M.facets)) run.context[key] = ''; renderRun(); break;
      case 'observe': observe(); break;
      case 'history': backRun(); break;
      case 'retry-local': enterRun(run.id); break;
      case 'done': clearFade(); transition('done'); break;
      case 'exit': run.context.confirmed = false; transition('exit'); break;
      default: transition(button.dataset.run,true);
    }
  });

  function transitionChoice(event,previous) {
    const old = run.id;
    const length = run.history.length;
    transition(event,true);
    if (run.history.length > length) run.history[length] = {id:old,context:previous};
  }

  window.journeyStudio = {
    snapshot:() => structuredClone(data),
    read:M.read,
    restore(value) {
      data = value;
      current = project().entry || project().nodes[0]?.id || '';
      wire = null;
      undoStack = [];
      redoStack = [];
      if (!graph.hidden) render();
    }
  };
})();
