'use strict';

const WIDTH = 1280;
const HEIGHT = 720;
const MIN = 36;
const MIB = 1024 ** 2;
const IMAGE_LIMIT = 8 * MIB;
const TOTAL_LIMIT = 32 * MIB;
const MIME = new Set(['image/jpeg', 'image/png', 'image/webp']);
const PRESETS = {original: [100, 100], mono: [100, 0], vivo: [105, 150]};
const $ = id => document.getElementById(id);
const board = $('board');
const composition = $('composition');
const frame = $('selection');
const library = $('media-grid');
const properties = $('properties');
const layers = $('layers');
const ghost = $('drag-ghost');
const status = $('status');
const builtins = [
  {id: 'meridiano', name: 'Meridiano Boreal', src: '../assets/meridiano.png'},
  {id: 'linha', name: 'Linha Vermelha', src: '../assets/linha-vermelha.png'}
];
let media = new Map(builtins.map(item => [item.id, item]));
let source = 'all';
let sceneId = 'abertura';
let selection = ['card'];
let undo = [];
let redo = [];
let gesture;
let drag;
let suppressMediaClick = false;
let snap = true;
let dirty = false;
let busy = false;
let previewIndex = 0;
let serial = 0;
let name = 'Oficina Meridiano';

function photo(id, asset, label, x, y, w, h, options = {}) {
  return {id, type: 'photo', asset, label, x, y, w, h, locked: false, hidden: false, ratio: true,
    fit: 'cover', bright: 100, sat: 100, style: 'card', ...options};
}

function textItem(id, label, text, x, y, w, h, font, style = 'title') {
  return {id, type: 'text', label, text, x, y, w, h, font, locked: false, hidden: false, ratio: false, style};
}

let scenes = [
  {id: 'abertura', name: 'Abertura', objects: [
    photo('fundo', 'meridiano', 'Foto de fundo', 0, 0, WIDTH, HEIGHT, {locked: true, style: 'backdrop', bright: 86}),
    textItem('chapeu', 'Identificação', 'OFICINA · EXPLORAÇÃO', 91, 161, 580, 45, 27, 'subtle'),
    textItem('titulo', 'Título da cena', 'Meridiano\nBoreal', 85, 213, 620, 179, 83),
    textItem('descricao', 'Linha de apoio', 'Uma jornada pela fronteira glacial', 91, 431, 690, 59, 25, 'subtle'),
    photo('card', 'linha', 'Foto em destaque', 831, 426, 343, 205)
  ]},
  {id: 'detalhes', name: 'Detalhes', objects: [
    photo('det-fundo', 'linha', 'Foto de fundo', 0, 0, WIDTH, HEIGHT, {locked: true, style: 'backdrop', bright: 80}),
    textItem('det-chapeu', 'Identificação', 'OFICINA · CORRIDA', 90, 188, 575, 45, 27, 'subtle'),
    textItem('det-titulo', 'Título da cena', 'Linha\nVermelha', 84, 247, 626, 180, 81),
    photo('det-card', 'meridiano', 'Imagem de apoio', 811, 377, 375, 235, {sat: 82})
  ]},
  {id: 'bezel', name: 'Bezel Meridiano', objects: [
    photo('bezel-fundo', 'meridiano', 'Base da moldura', 0, 0, WIDTH, HEIGHT, {locked:true, style:'backdrop', bright:60, sat:68}),
    textItem('bezel-titulo', 'Título da moldura', 'MOLDURA MERIDIANO', 43, 31, 830, 51, 31, 'subtle'),
    photo('bezel-lateral', 'linha', 'Arte lateral', 34, 202, 95, 263, {sat:74}),
    textItem('bezel-rodape', 'Rodapé da moldura', 'STEAMZERO · OFICINA DE EXPERIÊNCIAS', 42, 618, 1155, 45, 23, 'subtle')
  ]},
  {id: 'branco', name: 'Em branco', objects: []}
];

const esc = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const scene = () => scenes.find(item => item.id === sceneId);
const selected = () => scene().objects.filter(item => selection.includes(item.id));
const unique = prefix => prefix + '-' + Date.now().toString(36) + '-' + (++serial).toString(36);
const say = message => { status.textContent = message; };
const snapshot = () => structuredClone({scenes, sceneId, selection});
const mark = () => { dirty = true; };

function checkpoint(before = snapshot()) {
  undo.push(before);
  if (undo.length > 60) undo.shift();
  redo = [];
  mark();
}

function history(from, to, message) {
  if (!from.length) return;
  to.push(snapshot());
  const saved = from.pop();
  ({scenes, sceneId, selection} = saved);
  mark();
  refresh();
  say(message);
}

function bounds(items) {
  const x = Math.min(...items.map(item => item.x));
  const y = Math.min(...items.map(item => item.y));
  const r = Math.max(...items.map(item => item.x + item.w));
  const b = Math.max(...items.map(item => item.y + item.h));
  return {x, y, w: r - x, h: b - y};
}

function place(element, item) {
  element.style.left = item.x / WIDTH * 100 + '%';
  element.style.top = item.y / HEIGHT * 100 + '%';
  element.style.width = item.w / WIDTH * 100 + '%';
  element.style.height = item.h / HEIGHT * 100 + '%';
}

function drawObject(item, edit) {
  const el = document.createElement('div');
  el.className = 'object ' + (item.type === 'photo' ? (item.style === 'backdrop' ? 'backdrop' : 'photo-card') : 'text ' + item.style);
  if (edit) {
    el.dataset.object = item.id;
    el.dataset.locked = String(item.locked);
  }
  place(el, item);
  if (item.type === 'text') {
    el.textContent = item.text;
    el.style.fontSize = item.font / 12.8 + 'cqw';
  } else {
    const image = document.createElement('img');
    image.alt = item.label;
    image.draggable = false;
    image.src = media.get(item.asset).src;
    image.style.objectFit = item.fit;
    image.style.filter = filter(item);
    el.append(image);
  }
  return el;
}

function filter(item) {
  return 'brightness(' + item.bright + '%) saturate(' + item.sat + '%)';
}

function draw(container, page, edit = false) {
  container.replaceChildren(...page.objects.filter(item => !item.hidden).map(item => drawObject(item, edit)));
}

function refreshFrame() {
  const items = selected().filter(item => !item.hidden);
  frame.hidden = !items.length;
  if (!items.length) return;
  const box = bounds(items);
  frame.dataset.mode = items.length > 1 ? 'group' : items[0].locked ? 'locked' : 'single';
  frame.dataset.low = String(box.y + box.h > HEIGHT - 44);
  place(frame, box);
  $('bounds-label').textContent = Math.round(box.w) + ' × ' + Math.round(box.h);
}

function refreshMedia() {
  const query = $('media-search').value.toLocaleLowerCase('pt-BR').trim();
  const visible = [...media.values()].filter(item =>
    (source === 'all' || (source === 'local') === Boolean(item.blob)) &&
    item.name.toLocaleLowerCase('pt-BR').includes(query)
  );
  library.innerHTML = visible.map(item =>
    `<button type="button" class="media-card" data-media="${esc(item.id)}" aria-label="Inserir ${esc(item.name)}" title="Arraste ${esc(item.name)} para a cena"><img src="${esc(item.src)}" alt="" draggable="false"><span>${esc(item.name)}</span></button>`
  ).join('') || '<p class="empty">Nenhuma foto para este filtro.</p>';
  $('media-count').textContent = visible.length + ' de ' + media.size;
}

function refreshScenes() {
  $('scene-list').innerHTML = scenes.map((item, i) => {
    const cover = item.objects.find(object => object.type === 'photo' && !object.hidden);
    const thumb = cover ? `<img src="${esc(media.get(cover.asset).src)}" alt="">` : '<span class="scene-placeholder"></span>';
    return `<button type="button" class="scene-button" data-scene="${esc(item.id)}" aria-pressed="${item.id === sceneId}">${thumb}<span><small>${String(i + 1).padStart(2, '0')}</small>${esc(item.name)}</span></button>`;
  }).join('');
}

function alignControls() {
  return `<div class="group"><h3>Alinhar</h3><p class="properties-note">${selected().filter(item => !item.locked && !item.hidden).length > 1 ? 'Pelos limites da seleção' : 'Pelos limites da cena'}</p>
  <div class="alignment"><button type="button" data-align="left">Esquerda</button><button type="button" data-align="center">Centro H</button><button type="button" data-align="right">Direita</button>
  <button type="button" data-align="top">Topo</button><button type="button" data-align="middle">Centro V</button><button type="button" data-align="bottom">Base</button></div></div>`;
}

function refreshInspector() {
  const items = selected();
  const item = items.length === 1 ? items[0] : null;
  const current = document.activeElement;
  const previous = properties.contains(current) ? [current.dataset.prop, current.dataset.align, current.dataset.preset] : [];
  $('selected-count').textContent = items.length + (items.length === 1 ? ' item' : ' itens');
  if (!item) {
    properties.innerHTML = items.length
      ? `<div class="selection-info"><p>${items.length} camadas na seleção. Arraste uma delas para mover o grupo.</p></div>${items.some(entry => !entry.locked) ? alignControls() : ''}`
      : '<div class="selection-info"><p>Selecione um item na cena ou nas camadas. Use Shift para incluir mais itens.</p></div>';
  } else {
    const disabled = item.locked ? ' disabled' : '';
    const geom = Object.entries({x:'X', y:'Y', w:'Largura', h:'Altura'}).map(([key, label]) =>
      `<label>${label} <input data-prop="${key}" type="number" step="1" min="0" value="${Math.round(item[key])}"${disabled}></label>`
    ).join('');
    const image = item.type === 'photo'
      ? `<div class="group"><h3>Tratamento da foto</h3><div class="presets">${
        Object.entries({original:'Original',mono:'Mono',vivo:'Vivo'}).map(([key, label]) =>
          `<button type="button" data-preset="${key}" aria-pressed="${item.bright === PRESETS[key][0] && item.sat === PRESETS[key][1]}"${disabled}>${label}</button>`).join('')
      }</div><label class="range">Brilho <output data-readout="bright">${item.bright}%</output><input type="range" min="40" max="160" value="${item.bright}" data-prop="bright"${disabled}></label>
      <label class="range">Saturação <output data-readout="sat">${item.sat}%</output><input type="range" min="0" max="200" value="${item.sat}" data-prop="sat"${disabled}></label>
      <label>Enquadramento <select data-prop="fit"${disabled}><option value="cover"${item.fit === 'cover' ? ' selected' : ''}>Preencher</option><option value="contain"${item.fit === 'contain' ? ' selected' : ''}>Foto inteira</option></select></label></div>`
      : `<div class="group"><label>Texto da camada <textarea data-prop="text" maxlength="140"${disabled}>${esc(item.text)}</textarea></label><label class="range">Tamanho <output data-readout="font">${item.font} px</output><input type="range" min="14" max="120" value="${item.font}" data-prop="font"${disabled}></label></div>`;
    properties.innerHTML = `<p class="object-name">${esc(item.label)}</p><div class="geometry">${geom}</div>
    <label class="aspect"><input type="checkbox" data-prop="ratio" ${item.ratio ? 'checked' : ''}${disabled}> Manter proporção pelos cantos</label>
    ${item.locked ? '<p class="properties-note">Camada bloqueada. Desbloqueie em Camadas para editar.</p>' : alignControls()}${image}`;
  }
  if (previous.some(Boolean)) {
    const [prop, align, preset] = previous;
    [...properties.querySelectorAll('[data-prop],[data-align],[data-preset]')]
      .find(el => (prop && el.dataset.prop === prop) || (align && el.dataset.align === align) || (preset && el.dataset.preset === preset))?.focus({preventScroll: true});
  }
}

function refreshLayers() {
  const items = scene().objects;
  const canAct = selected().some(item => !item.locked);
  $('layer-count').textContent = items.length;
  layers.innerHTML = [...items].reverse().map(item => `<div class="layer">
    <button type="button" data-select="${esc(item.id)}" aria-pressed="${selection.includes(item.id)}"><span aria-hidden="true">${item.type === 'text' ? 'T' : '▧'}</span>${esc(item.label)}</button>
    <button type="button" data-vis="${esc(item.id)}" aria-label="${item.hidden ? 'Mostrar' : 'Ocultar'} ${esc(item.label)}" title="${item.hidden ? 'Mostrar' : 'Ocultar'}" aria-pressed="${item.hidden}">${item.hidden ? '○' : '◉'}</button>
    <button type="button" data-lock="${esc(item.id)}" aria-label="${item.locked ? 'Desbloquear' : 'Bloquear'} ${esc(item.label)}" title="${item.locked ? 'Desbloquear' : 'Bloquear'}" aria-pressed="${item.locked}">${item.locked ? '▣' : '□'}</button>
  </div>`).join('') + `<div class="layer-actions"><button type="button" data-order="up" ${canAct && selection.length === 1 ? '' : 'disabled'}>↑ Subir</button>
  <button type="button" data-order="down" ${canAct && selection.length === 1 ? '' : 'disabled'}>↓ Descer</button><button type="button" data-order="remove" ${canAct ? '' : 'disabled'}>Remover</button></div>`;
}

function refreshButtons() {
  $('undo').disabled = !undo.length;
  $('redo').disabled = !redo.length;
}

function refresh() {
  $('project-name').textContent = name;
  $('scene-name').textContent = scene().name;
  $('blank-note').hidden = scene().objects.some(item => !item.hidden);
  draw(composition, scene(), true);
  refreshFrame();
  refreshScenes();
  refreshInspector();
  refreshLayers();
  refreshButtons();
}

function select(id, multiple = false) {
  selection = multiple ? selection.includes(id) ? selection.filter(key => key !== id) : [...selection, id] : id ? [id] : [];
  refreshFrame();
  refreshInspector();
  refreshLayers();
}

function point(clientX, clientY) {
  const rect = composition.getBoundingClientRect();
  return {x: (clientX - rect.left) * WIDTH / rect.width, y: (clientY - rect.top) * HEIGHT / rect.height};
}

function onBoard(x, y) {
  const rect = composition.getBoundingClientRect();
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

function insert(asset, x = WIDTH / 2, y = HEIGHT / 2) {
  const entry = media.get(asset);
  if (!entry) return;
  if (scene().objects.length >= 60) { say('A cena comporta até 60 camadas.'); return; }
  checkpoint();
  const width = 355;
  const height = 216;
  const item = photo(unique('foto'), asset, entry.name, clamp(x - width / 2, 0, WIDTH - width), clamp(y - height / 2, 0, HEIGHT - height), width, height);
  scene().objects.push(item);
  selection = [item.id];
  refresh();
  say(entry.name + ' inserida em ' + scene().name + '.');
}

function guide(axis, value) {
  const line = $('guide-' + axis);
  line.hidden = value === null;
  if (value !== null) line.style[axis === 'x' ? 'left' : 'top'] = value / (axis === 'x' ? WIDTH : HEIGHT) * 100 + '%';
}

function findSnap(edges, targets, threshold) {
  let best = null;
  for (const edge of edges) for (const target of targets) {
    const delta = target - edge;
    if (Math.abs(delta) <= threshold && (!best || Math.abs(delta) < Math.abs(best.delta))) best = {delta, target};
  }
  return best;
}

function snapTargets(exclude) {
  const targets = {x: [0, WIDTH / 2, WIDTH], y: [0, HEIGHT / 2, HEIGHT]};
  for (const item of scene().objects) if (!item.hidden && !exclude.includes(item.id)) {
    targets.x.push(item.x, item.x + item.w / 2, item.x + item.w);
    targets.y.push(item.y, item.y + item.h / 2, item.y + item.h);
  }
  return targets;
}

function liveGeometry(items) {
  for (const item of items) place(composition.querySelector('[data-object="' + item.id + '"]'), item);
  refreshFrame();
  if (items.length === 1) for (const key of ['x','y','w','h']) {
    const input = properties.querySelector('[data-prop="' + key + '"]');
    if (input) input.value = Math.round(items[0][key]);
  }
}

function moving(g, dx, dy) {
  const box = g.bounds;
  let x = clamp(box.x + dx, 0, WIDTH - box.w);
  let y = clamp(box.y + dy, 0, HEIGHT - box.h);
  const sx = snap ? findSnap([x,x+box.w/2,x+box.w], g.targets.x, g.threshold) : null;
  const sy = snap ? findSnap([y,y+box.h/2,y+box.h], g.targets.y, g.threshold) : null;
  if (sx) x = clamp(x + sx.delta, 0, WIDTH - box.w);
  if (sy) y = clamp(y + sy.delta, 0, HEIGHT - box.h);
  guide('x', sx?.target ?? null);
  guide('y', sy?.target ?? null);
  g.items.forEach((item, i) => {
    item.x = Math.round(g.start[i].x + x - box.x);
    item.y = Math.round(g.start[i].y + y - box.y);
  });
}

function resize(item, start, handle, dx, dy, targets, threshold) {
  const horizontal = handle.includes('e') ? 1 : handle.includes('w') ? -1 : 0;
  const vertical = handle.includes('s') ? 1 : handle.includes('n') ? -1 : 0;
  const maxW = horizontal < 0 ? start.x + start.w : WIDTH - start.x;
  const maxH = vertical < 0 ? start.y + start.h : HEIGHT - start.y;
  const xEdge = horizontal > 0 ? start.x + start.w : start.x;
  const yEdge = vertical > 0 ? start.y + start.h : start.y;
  const sx = horizontal && snap ? findSnap([xEdge + dx], targets.x, threshold) : null;
  const sy = vertical && snap ? findSnap([yEdge + dy], targets.y, threshold) : null;
  let w = clamp(start.w + horizontal * (dx + (sx?.delta ?? 0)), MIN, maxW);
  let h = clamp(start.h + vertical * (dy + (sy?.delta ?? 0)), MIN, maxH);
  if (horizontal && vertical && item.ratio) {
    const useX = sx && !sy || !(sy && !sx) && Math.abs(w / start.w - 1) >= Math.abs(h / start.h - 1);
    const scale = clamp(useX ? w / start.w : h / start.h, Math.max(MIN / start.w, MIN / start.h), Math.min(maxW / start.w, maxH / start.h));
    w = start.w * scale;
    h = start.h * scale;
  }
  item.w = Math.round(w);
  item.h = Math.round(h);
  item.x = horizontal < 0 ? start.x + start.w - item.w : start.x;
  item.y = vertical < 0 ? start.y + start.h - item.h : start.y;
  const matchesX = sx && Math.abs(sx.target - (horizontal < 0 ? item.x : item.x + item.w)) <= 1;
  const matchesY = sy && Math.abs(sy.target - (vertical < 0 ? item.y : item.y + item.h)) <= 1;
  guide('x', matchesX ? sx.target : null);
  guide('y', matchesY ? sy.target : null);
}

board.addEventListener('pointerdown', event => {
  if (event.button !== 0 || gesture || drag || !event.isPrimary) return;
  const handle = event.target.closest('[data-handle]')?.dataset.handle;
  const id = event.target.closest('[data-object]')?.dataset.object;
  if (!handle) {
    if (!id) { select(null); return; }
    if (event.shiftKey) { select(id, true); return; }
    if (!selection.includes(id)) select(id);
    if (scene().objects.find(item => item.id === id).locked) return;
  }
  const items = selected().filter(item => !item.locked && !item.hidden);
  if (!items.length) return;
  const before = snapshot();
  gesture = {id: event.pointerId, origin: point(event.clientX,event.clientY), items, start: structuredClone(items), bounds: bounds(items), before, handle,
    targets: snapTargets(items.map(item => item.id)), threshold: WIDTH / composition.clientWidth * 7, changed: false};
  board.setPointerCapture(event.pointerId);
  event.preventDefault();
});

document.addEventListener('pointermove', event => {
  const g = gesture;
  if (!g || g.id !== event.pointerId) return;
  const pos = point(event.clientX,event.clientY);
  const dx = pos.x - g.origin.x;
  const dy = pos.y - g.origin.y;
  if (!g.changed && Math.hypot(dx,dy) < g.threshold / 3) return;
  g.changed = true;
  if (g.handle) resize(g.items[0], g.start[0], g.handle, dx, dy, g.targets, g.threshold);
  else moving(g, dx, dy);
  liveGeometry(g.items);
});

function finishGesture(event, cancel) {
  const g = gesture;
  if (!g || g.id !== event.pointerId) return;
  gesture = null;
  guide('x', null);
  guide('y', null);
  if (!g.changed) return;
  if (cancel) g.items.forEach((item, i) => Object.assign(item, g.start[i]));
  else if (g.items.some((item, i) => ['x','y','w','h'].some(key => item[key] !== g.start[i][key]))) {
    checkpoint(g.before);
    say(g.handle ? 'Tamanho atualizado.' : 'Posição atualizada.');
  }
  refresh();
}

document.addEventListener('pointerup', event => finishGesture(event, false));
document.addEventListener('pointercancel', event => finishGesture(event, true));
document.addEventListener('lostpointercapture', event => finishGesture(event, true));

frame.addEventListener('keydown', event => {
  const handle = event.target.dataset.handle;
  const move = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
  const item = selected()[0];
  if (!handle || !move || !item || item.locked) return;
  event.preventDefault();
  checkpoint();
  const step = event.shiftKey ? 16 : 2;
  resize(item, {...item}, handle, move[0]*step, move[1]*step, {x:[],y:[]}, 0);
  liveGeometry([item]);
  refreshButtons();
  say('Tamanho atualizado.');
});

library.addEventListener('pointerdown', event => {
  const card = event.target.closest('[data-media]');
  if (!card || event.button !== 0 || !event.isPrimary || drag || gesture) return;
  drag = {asset: card.dataset.media, id: event.pointerId, x: event.clientX, y: event.clientY, active: false};
  card.setPointerCapture(event.pointerId);
  card.focus({preventScroll:true});
  event.preventDefault();
});

document.addEventListener('pointermove', event => {
  if (!drag || drag.id !== event.pointerId) return;
  if (!drag.active && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 7) {
    drag.active = true;
    const image = document.createElement('img');
    image.alt = '';
    image.src = media.get(drag.asset).src;
    ghost.replaceChildren(image);
    ghost.hidden = false;
  }
  if (!drag.active) return;
  ghost.style.left = event.clientX + 9 + 'px';
  ghost.style.top = event.clientY + 9 + 'px';
  board.classList.toggle('drop-ready', onBoard(event.clientX,event.clientY));
});

function finishDrag(event, cancel) {
  if (!drag || drag.id !== event.pointerId) return;
  const action = drag;
  drag = null;
  ghost.hidden = true;
  board.classList.remove('drop-ready');
  if (!action.active) return;
  suppressMediaClick = true;
  setTimeout(() => { suppressMediaClick = false; }, 0);
  if (!cancel && onBoard(event.clientX,event.clientY)) {
    const pos = point(event.clientX,event.clientY);
    insert(action.asset,pos.x,pos.y);
  }
}

document.addEventListener('pointerup', event => finishDrag(event,false));
document.addEventListener('pointercancel', event => finishDrag(event,true));
document.addEventListener('lostpointercapture', event => finishDrag(event,true));
library.addEventListener('click', event => {
  const card = event.target.closest('[data-media]');
  if (card && !suppressMediaClick) insert(card.dataset.media);
});

function showPreview() {
  const current = scenes[previewIndex];
  $('preview-title').textContent = current.name;
  $('preview-index').textContent = (previewIndex + 1) + ' de ' + scenes.length + ' cenas · simulação visual';
  $('previous-scene').disabled = previewIndex === 0;
  $('next-scene').disabled = previewIndex === scenes.length - 1;
  draw($('preview-composition'), current);
}

$('preview-open').addEventListener('click', () => {
  previewIndex = scenes.indexOf(scene());
  showPreview();
  $('preview').showModal();
});
$('preview-close').addEventListener('click', () => $('preview').close());
$('previous-scene').addEventListener('click', () => { previewIndex--; showPreview(); });
$('next-scene').addEventListener('click', () => { previewIndex++; showPreview(); });
$('preview').addEventListener('close', () => $('preview-open').focus());

$('media-search').addEventListener('input', refreshMedia);
document.querySelector('.chips').addEventListener('click', event => {
  const button = event.target.closest('[data-source]');
  if (!button) return;
  source = button.dataset.source;
  for (const entry of document.querySelectorAll('[data-source]')) entry.setAttribute('aria-pressed', String(entry === button));
  refreshMedia();
});
$('scene-list').addEventListener('click', event => {
  const button = event.target.closest('[data-scene]');
  if (!button || button.dataset.scene === sceneId) return;
  sceneId = button.dataset.scene;
  selection = [];
  refresh();
  [...$('scene-list').children].find(entry => entry.dataset.scene === sceneId)?.focus();
  say(scene().name + ' em edição.');
});
$('add-scene').addEventListener('click', () => {
  if (scenes.length >= 20) { say('O projeto de revisão comporta até 20 cenas.'); return; }
  checkpoint();
  sceneId = unique('cena');
  scenes.push({id: sceneId, name: 'Cena ' + (scenes.length + 1), objects: []});
  selection = [];
  refresh();
  say(scene().name + ' criada.');
});
$('add-text').addEventListener('click', () => {
  if (scene().objects.length >= 60) { say('A cena comporta até 60 camadas.'); return; }
  checkpoint();
  const item = textItem(unique('texto'), 'Novo texto', 'Seu texto aqui', 380, 285, 520, 135, 54);
  scene().objects.push(item);
  selection = [item.id];
  refresh();
  properties.querySelector('textarea').focus();
  say('Texto inserido na cena.');
});

$('undo').addEventListener('click', () => history(undo,redo,'Alteração desfeita.'));
$('redo').addEventListener('click', () => history(redo,undo,'Alteração refeita.'));
$('toggle-grid').addEventListener('click', event => {
  const enabled = board.dataset.grid !== 'true';
  board.dataset.grid = String(enabled);
  event.currentTarget.setAttribute('aria-pressed', String(enabled));
});
$('toggle-snap').addEventListener('click', event => {
  snap = !snap;
  event.currentTarget.setAttribute('aria-pressed', String(snap));
  say(snap ? 'Encaixe em bordas e centros ativado.' : 'Encaixe desativado.');
});
$('zoom').addEventListener('change', event => board.style.setProperty('--zoom',event.target.value));
new ResizeObserver(() => {
  $('zoom-label').textContent = Math.round(composition.clientWidth / WIDTH * 100) + '% · escala da janela';
}).observe(composition);

function align(key) {
  const items = selected().filter(item => !item.locked && !item.hidden);
  if (!items.length) return;
  const target = items.length === 1 ? {x:0,y:0,w:WIDTH,h:HEIGHT} : bounds(items);
  const before = snapshot();
  for (const item of items) {
    if (key === 'left') item.x = target.x;
    if (key === 'center') item.x = Math.round(target.x + (target.w - item.w) / 2);
    if (key === 'right') item.x = target.x + target.w - item.w;
    if (key === 'top') item.y = target.y;
    if (key === 'middle') item.y = Math.round(target.y + (target.h - item.h) / 2);
    if (key === 'bottom') item.y = target.y + target.h - item.h;
  }
  checkpoint(before);
  refresh();
  say('Alinhamento aplicado.');
}

properties.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button?.dataset.align) { align(button.dataset.align); return; }
  if (!button?.dataset.preset) return;
  const item = selected()[0];
  checkpoint();
  [item.bright,item.sat] = PRESETS[button.dataset.preset];
  refresh();
  say('Tratamento aplicado a ' + item.label + '.');
});

let sliderEdit;
properties.addEventListener('input', event => {
  const control = event.target;
  if (control.type !== 'range') return;
  const item = selected()[0];
  if (!item || item.locked) return;
  if (!sliderEdit) sliderEdit = snapshot();
  item[control.dataset.prop] = Number(control.value);
  const node = composition.querySelector('[data-object="' + item.id + '"]');
  const output = properties.querySelector('[data-readout="' + control.dataset.prop + '"]');
  if (item.type === 'photo') node?.querySelector('img').style.setProperty('filter', filter(item));
  else node?.style.setProperty('font-size', item.font / 12.8 + 'cqw');
  output.textContent = control.value + (item.type === 'photo' ? '%' : ' px');
});
properties.addEventListener('change', event => {
  const control = event.target;
  const key = control.dataset.prop;
  const item = selected()[0];
  if (!key || !item || item.locked) return;
  if (control.type === 'range') {
    if (sliderEdit) checkpoint(sliderEdit);
    sliderEdit = null;
  } else if (control.type === 'number') {
    if (!Number.isFinite(control.valueAsNumber)) { refreshInspector(); return; }
    const limit = {x:[0,WIDTH-item.w],y:[0,HEIGHT-item.h],w:[MIN,WIDTH-item.x],h:[MIN,HEIGHT-item.y]}[key];
    checkpoint();
    item[key] = clamp(Math.round(control.valueAsNumber), ...limit);
  } else {
    checkpoint();
    item[key] = control.type === 'checkbox' ? control.checked : control.value;
  }
  refresh();
  say('Propriedade atualizada.');
});

layers.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (!button) return;
  const {select: id, vis, lock, order} = button.dataset;
  if (id) { select(id,event.shiftKey); }
  if (vis || lock) {
    checkpoint();
    const item = scene().objects.find(entry => entry.id === (vis || lock));
    if (vis) item.hidden = !item.hidden;
    else item.locked = !item.locked;
    refresh();
    say(item.label + (vis ? item.hidden ? ' oculta.' : ' visível.' : item.locked ? ' bloqueada.' : ' desbloqueada.'));
  }
  if (order) changeOrder(order);
  const selector = Object.keys(button.dataset)[0];
  [...layers.querySelectorAll('button')].find(entry => entry.dataset[selector] === button.dataset[selector])?.focus({preventScroll:true});
});

function changeOrder(action) {
  const page = scene();
  const items = selected().filter(item => !item.locked);
  if (!items.length) return;
  if (action === 'remove') {
    checkpoint();
    page.objects = page.objects.filter(item => !items.includes(item));
    selection = selection.filter(id => page.objects.some(item => item.id === id));
    say(items.length + (items.length === 1 ? ' camada removida.' : ' camadas removidas.'));
  } else {
    const index = page.objects.indexOf(items[0]);
    const next = clamp(index + (action === 'up' ? 1 : -1), 0, page.objects.length - 1);
    if (next === index) return;
    checkpoint();
    [page.objects[index],page.objects[next]] = [page.objects[next],page.objects[index]];
    say('Ordem da camada atualizada.');
  }
  refresh();
}

document.addEventListener('keydown', event => {
  if (!$('journey').hidden || gesture || drag || document.querySelector('dialog[open]') || event.target.matches('input,textarea,select')) return;
  const key = event.key.toLowerCase();
  if ((event.ctrlKey || event.metaKey) && key === 'z') {
    event.preventDefault();
    if (event.shiftKey) history(redo,undo,'Alteração refeita.');
    else history(undo,redo,'Alteração desfeita.');
  }
  if (key === 'delete') changeOrder('remove');
});


async function imageSource(blob) {
  if (!MIME.has(blob.type) || blob.size > IMAGE_LIMIT || !blob.size) throw new Error('Imagem fora do formato ou tamanho aceito.');
  const src = URL.createObjectURL(blob);
  try {
    const image = new Image();
    image.src = src;
    await new Promise((resolve, reject) => {
      image.onload = resolve;
      image.onerror = reject;
    });
    if (!image.naturalWidth || image.naturalWidth * image.naturalHeight > 24_000_000) throw new Error('Resolução fora do limite.');
    return src;
  } catch (error) {
    URL.revokeObjectURL(src);
    throw error;
  }
}

async function digest(buffer) {
  if (!globalThis.crypto?.subtle) return null;
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', buffer));
  return [...bytes].map(value => value.toString(16).padStart(2, '0')).join('');
}

function working(value) {
  busy = value;
  for (const id of ['files-open','folder-open','open-project','export-project']) $(id).disabled = value;
}

async function importPhotos(files, pointInScene) {
  if (busy || !files.length) return;
  working(true);
  say('Conferindo as fotos selecionadas…');
  let imported = 0;
  let skipped = 0;
  let reused = 0;
  const added = [];
  const sceneBefore = sceneId;
  try {
    let existing = [...media.values()].filter(item => item.blob);
    let total = existing.reduce((sum,item) => sum + item.blob.size,0);
    for (const file of files) {
      if (!MIME.has(file.type) || !file.size || file.size > IMAGE_LIMIT) { skipped++; continue; }
      const hash = await digest(await file.arrayBuffer());
      const match = hash ? existing.find(item => item.hash === hash) : null;
      if (match) { reused++; added.push(match.id); continue; }
      if (existing.length >= 30 || total + file.size > TOTAL_LIMIT) { skipped++; continue; }
      try {
        const src = await imageSource(file);
        const id = unique('midia');
        const item = {id, name: file.name.slice(0,120), src, blob: file, hash};
        media.set(id,item);
        existing.push(item);
        added.push(id);
        imported++;
        total += file.size;
      } catch {
        skipped++;
      }
    }
    if (imported) mark();
    if (pointInScene && sceneId === sceneBefore) for (const [i,id] of added.entries()) insert(id, pointInScene.x + i * 20, pointInScene.y + i * 20);
    refreshMedia();
    say(imported + ' fotos adicionadas · ' + reused + ' reaproveitadas · ' + skipped + ' ignoradas por formato, tamanho ou limite do projeto.');
  } catch {
    refreshMedia();
    if (imported) mark();
    say('A leitura de uma foto foi interrompida. As fotos já abertas continuam na biblioteca.');
  } finally {
    working(false);
  }
}

for (const id of ['files','folder']) {
  $(id + '-open').addEventListener('click', () => $(id).click());
  $(id).addEventListener('change', event => {
    const files = [...event.target.files];
    event.target.value = '';
    importPhotos(files);
  });
}
$('viewport').addEventListener('dragover', event => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'copy';
  board.classList.toggle('drop-ready', onBoard(event.clientX,event.clientY));
});
$('viewport').addEventListener('dragleave', event => {
  if (!$('viewport').contains(event.relatedTarget)) board.classList.remove('drop-ready');
});
$('viewport').addEventListener('drop', event => {
  if (!event.dataTransfer.files.length) return;
  event.preventDefault();
  board.classList.remove('drop-ready');
  const pos = onBoard(event.clientX,event.clientY) ? point(event.clientX,event.clientY) : null;
  importPhotos([...event.dataTransfer.files],pos);
});
window.addEventListener('dragover', event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault(); });
window.addEventListener('drop', event => { if (event.dataTransfer.files.length) event.preventDefault(); });

function dataURL(blob) {
  const reader = new FileReader();
  return new Promise((resolve,reject) => {
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

async function serializeProject(page = snapshot()) {
  const journey = window.journeyStudio?.snapshot();
  const photos = [];
  for (const item of media.values()) if (item.blob) {
    photos.push({id:item.id,name:item.name,data:await dataURL(item.blob)});
  }
  return JSON.stringify({format:'steamzero-studio-review',version:1,name,scenes:page.scenes,active:page.sceneId,photos,journey});
}

$('export-project').addEventListener('click', async () => {
  if (busy) return;
  working(true);
  const page = snapshot();
  try {
    const project = await serializeProject(page);
    const url = URL.createObjectURL(new Blob([project],{type:'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'studio-experiencia.szstudio';
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url),30_000);
    say('Arquivo de revisão preparado. Confira o download antes de fechar a aba.');
  } catch {
    say('O download não pôde ser preparado. O projeto continua em edição.');
  } finally {
    working(false);
  }
});

function required(ok) {
  if (!ok) throw new Error('Projeto inválido ou incompatível.');
}

function validId(value) { return typeof value === 'string' && /^[a-z0-9-]{1,70}$/.test(value); }
function validName(value) { return typeof value === 'string' && value.trim().length && value.length <= 120; }
function numberBetween(value, low, high) { return typeof value === 'number' && Number.isFinite(value) && value >= low && value <= high; }

function validatedScenes(project, available) {
  required(project.format === 'steamzero-studio-review' && project.version === 1 && validName(project.name));
  required(Array.isArray(project.scenes) && project.scenes.length > 0 && project.scenes.length <= 20);
  const ids = new Set();
  const pages = project.scenes.map(page => {
    required(page && validId(page.id) && !ids.has(page.id) && validName(page.name));
    required(Array.isArray(page.objects) && page.objects.length <= 60);
    ids.add(page.id);
    const objectIds = new Set();
    const objects = page.objects.map(item => {
      required(item && validId(item.id) && !objectIds.has(item.id) && validName(item.label));
      objectIds.add(item.id);
      required(numberBetween(item.w,MIN,WIDTH) && numberBetween(item.h,MIN,HEIGHT) &&
        numberBetween(item.x,0,WIDTH-item.w) && numberBetween(item.y,0,HEIGHT-item.h));
      required(['locked','hidden','ratio'].every(key => typeof item[key] === 'boolean'));
      const {id,label,x,y,w,h,locked,hidden,ratio,style} = item;
      if (item.type === 'photo') {
        required(available.has(item.asset) && ['card','backdrop'].includes(style) && ['cover','contain'].includes(item.fit));
        required(numberBetween(item.bright,40,160) && numberBetween(item.sat,0,200));
        return photo(id,item.asset,label,x,y,w,h,{locked,hidden,ratio,style,fit:item.fit,bright:item.bright,sat:item.sat});
      }
      required(item.type === 'text' && ['title','subtle'].includes(style) &&
        typeof item.text === 'string' && item.text.length <= 140 && numberBetween(item.font,14,120));
      return {...textItem(id,label,item.text,x,y,w,h,item.font,style),locked,hidden,ratio};
    });
    return {id:page.id,name:page.name,objects};
  });
  required(ids.has(project.active));
  return pages;
}

async function loadProject(file) {
  if (busy || !file) return;
  working(true);
  say('Conferindo o arquivo de revisão…');
  for (const id of ['scene-editor','journey']) $(id).inert = true;
  for (const id of ['show-scene','show-journey']) $(id).disabled = true;
  $('preview-open').disabled = true;
  const next = new Map(builtins.map(item => [item.id,item]));
  try {
    required(file.size > 0 && file.size <= 45 * MIB);
    const project = JSON.parse(await file.text());
    required(project && Array.isArray(project.photos) && project.photos.length <= 30);
    let total = 0;
    for (const image of project.photos) {
      required(image && validId(image.id) && !next.has(image.id) && validName(image.name) &&
        typeof image.data === 'string' && image.data.length <= Math.ceil(IMAGE_LIMIT / 3) * 4 + 50);
      const parts = /^data:(image\/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]+=*)$/.exec(image.data);
      required(parts);
      const decoded = atob(parts[2]);
      const bytes = new Uint8Array(decoded.length);
      for (let i = 0; i < decoded.length; i++) bytes[i] = decoded.charCodeAt(i);
      total += bytes.length;
      required(total <= TOTAL_LIMIT);
      const blob = new Blob([bytes],{type:parts[1]});
      const hash = await digest(bytes);
      const src = await imageSource(blob);
      next.set(image.id,{id:image.id,name:image.name,src,blob,hash});
    }
    const restored = validatedScenes(project,next);
    const restoredJourney = window.journeyStudio?.read(project.journey);
    if (restoredJourney && project.journey === undefined) {
      const sceneIds = new Set(restored.map(item => item.id));
      for (const item of restoredJourney.projects.flatMap(entry => entry.nodes)) {
        if (item.scene && !sceneIds.has(item.scene)) item.scene = '';
      }
    }
    for (const item of media.values()) if (item.blob) URL.revokeObjectURL(item.src);
    media = next;
    scenes = restored;
    sceneId = project.active;
    name = project.name;
    selection = [];
    undo = [];
    redo = [];
    dirty = false;
    refreshMedia();
    refresh();
    if (restoredJourney) window.journeyStudio.restore(restoredJourney);
    const count = project.photos.length;
    say('Projeto reaberto · ' + scenes.length + (scenes.length === 1 ? ' cena · ' : ' cenas · ') +
      count + (count === 1 ? ' foto importada.' : ' fotos importadas.'));
  } catch {
    for (const item of next.values()) if (item.blob) URL.revokeObjectURL(item.src);
    say('Arquivo inválido ou incompatível. A edição atual foi preservada.');
  } finally {
    for (const id of ['scene-editor','journey']) $(id).inert = false;
    for (const id of ['show-scene','show-journey']) $(id).disabled = false;
    $('preview-open').disabled = false;
    working(false);
  }
}

$('open-project').addEventListener('click', () => {
  if (dirty) {
    $('replace-dialog').returnValue = 'cancel';
    $('replace-dialog').showModal();
  } else $('project-file').click();
});
$('replace-dialog').addEventListener('close', () => {
  if ($('replace-dialog').returnValue === 'open') $('project-file').click();
});
$('project-file').addEventListener('change', event => {
  const file = event.target.files[0];
  event.target.value = '';
  loadProject(file);
});
window.addEventListener('beforeunload', event => {
  if (!dirty) return;
  event.preventDefault();
  event.returnValue = '';
});

refreshMedia();
refresh();
