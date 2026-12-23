'use strict';

const JourneyDraft = (() => {
  const events = {
    select: 'Ao escolher', shortcut: 'Abrir atalho', empty: 'Lista vazia', primary: 'Primeira opção',
    secondary: 'Segunda opção', done: 'Fim do fade', success: 'Jogo confirmado', error: 'Falha',
    timeout: 'Tempo esgotado', missing: 'Jogo ausente', exit: 'Sessão encerrada', retry: 'Tentar novamente',
    back: 'Voltar'
  };
  const shortcuts = ['shortcut', ...Array.from({length:5},(_,i) => 'shortcut' + (i+2))];
  shortcuts.forEach((key,i) => { events[key] = 'Atalho ' + (i+1); });
  const facets = {genre:'Gênero',platform:'Plataforma',year:'Ano'};
  const types = {
    platforms: {title:'Plataformas', icon:'▦', tone:'menu', ports:['select',...shortcuts,'empty'], required:['select'], description:'Escolhe uma plataforma e leva a seleção ao destino.'},
    games: {title:'Jogos', icon:'◈', tone:'menu', ports:['select',...shortcuts,'empty'], required:['select'], description:'Lista jogos usando a plataforma e as categorias da visita.'},
    categories: {title:'Categorias', icon:'≡', tone:'menu', ports:['select',...shortcuts,'empty'], required:['select'], description:'Agrupa os jogos por um campo e acrescenta a seleção ao contexto.'},
    menu: {title:'Menu livre', icon:'☰', tone:'menu', ports:['primary','secondary',...shortcuts], required:[], description:'Apresenta atalhos para chamar qualquer outra instância.'},
    launch: {title:'Lançamento direto', icon:'▷', tone:'event', ports:['success','error','timeout','missing'], required:['success'], description:'Pede o lançamento com o jogo do contexto da entrada.'},
    fade: {title:'Fade', icon:'◒', tone:'event', ports:['done'], required:['done'], description:'Reproduz uma transição visual e então chama o destino.'},
    session: {title:'Sessão com bezel', icon:'▣', tone:'session', ports:['exit','error','timeout','missing'], required:['exit'], description:'Pede a sessão se necessário. A moldura usa a composição e a disponibilidade do cenário.'},
    recovery: {title:'Recuperação', icon:'↶', tone:'error', ports:['retry','back',...shortcuts], required:[], description:'Explica o ocorrido e oferece um caminho de volta ou nova tentativa.'}
  };
  const automatic = new Set(['done','success','error','timeout','missing','empty']);
  const returnTargets = {'@back':'Voltar à origem','@session':'Restaurar seleção de jogo'};
  const sampleGames = [
    {id:'meridiano', name:'Meridiano Boreal', platform:'steam', genre:'Exploração', year:'2026', asset:'meridiano'},
    {id:'linha', name:'Linha Vermelha', platform:'snes', genre:'Corrida', year:'1996', asset:'linha'},
    {id:'caminho', name:'Caminho de Cinzas', platform:'snes', genre:'Exploração', year:'1998', asset:'meridiano'}
  ];
  const platforms = {steam:'Steam',snes:'Super Nintendo'};
  const edge = (from,event,to,label = '') => ({from,event,to,label});
  const node = (id,label,kind,x,y,scene = '',duration = 450,facet = 'genre',gameBinding = '') => ({id,label,kind,x,y,scene,duration,facet,gameBinding});
  const defaults = () => ({
    active:'plataforma',
    projects:[
      {id:'plataforma', label:'Plataforma → jogo', entry:'menu-a', nodes:[
        node('menu-a','A · Escolher plataforma','platforms',22,95,'abertura'),
        node('menu-b','B · Escolher jogo','games',292,95,'detalhes'),
        node('menu-c','C · Fade de entrada','fade',562,95,'abertura'),
        node('menu-d','D · Emulador e bezel','session',832,95,'bezel'),
        node('menu-e','E · Categorias','categories',22,322),
        node('menu-f','F · Recuperação','recovery',832,322)
      ], edges:[
        edge('menu-a','select','menu-b'),edge('menu-a','shortcut','menu-e','Ver categorias'),
        edge('menu-e','select','menu-b'),edge('menu-b','shortcut','menu-e','Filtrar por gênero'),
        edge('menu-b','select','menu-c'),edge('menu-c','done','menu-d'),
        edge('menu-d','exit','@session'),edge('menu-d','error','menu-f'),edge('menu-d','timeout','menu-f'),
        edge('menu-f','retry','menu-d'),edge('menu-f','back','@session')
      ]},
      {id:'direto', label:'Jogar direto', entry:'menu-a', nodes:[
        node('menu-a','A · Jogar direto','launch',22,95,'abertura'),
        node('menu-d','D · Emulador e bezel','session',562,95,'bezel'),
        node('menu-b','B · Escolher jogo','games',22,322,'detalhes'),
        node('menu-f','F · Recuperação','recovery',832,322)
      ], edges:[
        edge('menu-a','success','menu-d'),edge('menu-a','missing','menu-b'),
        edge('menu-b','select','menu-d'),edge('menu-a','error','menu-f'),
        edge('menu-a','timeout','menu-f'),edge('menu-d','error','menu-f'),
        edge('menu-d','timeout','menu-f'),edge('menu-d','exit','@session'),
        edge('menu-f','back','@session'),edge('menu-f','retry','menu-a')
      ]}
    ]
  });
  const owns = (obj,key) => Object.hasOwn(obj,key);
  const get = (project,id) => project.nodes.find(item => item.id === id);
  const outgoing = (project,id) => project.edges.filter(item => item.from === id);
  const next = (project,id,event) => project.edges.find(item => item.from === id && item.event === event);
  const isTarget = (project,id) => owns(returnTargets,id) || Boolean(get(project,id));
  const routeName = (project,id) => returnTargets[id] || get(project,id)?.label || 'Destino ausente';

  function diagnostics(project, sceneIds) {
    const issues = [];
    const add = (level,id,message) => issues.push({level,id,message});
    const validOut = new Map(project.nodes.map(item => [item.id,[]]));
    const keys = new Set();
    if (!get(project,project.entry)) add('error','','Defina uma instância de entrada.');
    for (const link of project.edges) {
      const source = get(project,link.from);
      if (!source || !isTarget(project,link.to)) {
        add('error',link.from,'Uma conexão aponta para uma instância ausente.');
        continue;
      }
      if (!types[source.kind].ports.includes(link.event)) {
        add('error',source.id,source.label + ' precisa remapear a saída “' + events[link.event] + '”.');
        continue;
      }
      const key = link.from + ':' + link.event;
      if (keys.has(key)) add('error',source.id,source.label + ' tem dois destinos para o mesmo evento.');
      keys.add(key);
      validOut.get(source.id).push(link);
    }
    const seen = new Set();
    function reach(id) {
      if (seen.has(id) || !validOut.has(id)) return;
      seen.add(id);
      for (const link of validOut.get(id)) reach(link.to);
    }
    reach(project.entry);
    for (const item of project.nodes) {
      const edges = validOut.get(item.id);
      if (item.scene && !sceneIds.has(item.scene)) add('error',item.id,item.label + ' aponta para uma cena ausente.');
      if (!seen.has(item.id)) add('warn',item.id,item.label + ' ainda não é acessível pela entrada.');
      for (const port of types[item.kind].required) {
        if (!edges.some(link => link.event === port)) add(seen.has(item.id) ? 'error' : 'warn',item.id,item.label + ' precisa de um destino para “' + events[port] + '”.');
      }
      if (item.kind === 'menu' && edges.length === 0) add('warn',item.id,item.label + ' ainda não tem atalhos.');
    }
    const active = new Set();
    const completed = new Set();
    function autoCycle(id) {
      if (active.has(id)) return id;
      if (completed.has(id) || !validOut.has(id)) return '';
      active.add(id);
      for (const link of validOut.get(id)) if (automatic.has(link.event)) {
        const cycle = autoCycle(link.to);
        if (cycle) return cycle;
      }
      active.delete(id);
      completed.add(id);
      return '';
    }
    for (const item of project.nodes) {
      const cycle = autoCycle(item.id);
      if (cycle) {
        add('error',cycle,'Ciclo automático a partir de ' + get(project,cycle).label + '. Inclua uma escolha ou mude o destino.');
        break;
      }
    }
    return issues;
  }

  function read(raw) {
    if (raw === undefined) return defaults();
    const check = condition => { if (!condition) throw new Error('Formato da Jornada inválido.'); };
    const id = value => typeof value === 'string' && /^[a-z][a-z0-9-]{0,63}$/.test(value);
    const label = (value,max = 64) => typeof value === 'string' && value.trim().length > 0 && value.length <= max;
    const numeric = (value,min,max) => Number.isInteger(value) && value >= min && value <= max;
    check(raw && Array.isArray(raw.projects) && raw.projects.length > 0 && raw.projects.length <= 5);
    const projectIds = new Set();
    const projects = raw.projects.map(p => {
      check(p && id(p.id) && !projectIds.has(p.id) && label(p.label) && (p.entry === '' || id(p.entry)));
      projectIds.add(p.id);
      check(Array.isArray(p.nodes) && p.nodes.length <= 24 && Array.isArray(p.edges) && p.edges.length <= 100);
      const nodeIds = new Set();
      const nodes = p.nodes.map(n => {
        check(n && id(n.id) && !nodeIds.has(n.id) && label(n.label) && owns(types,n.kind) &&
          numeric(n.x,0,1480) && numeric(n.y,0,1000) && (n.scene === '' || id(n.scene)) && numeric(n.duration,150,2500));
        nodeIds.add(n.id);
        const facet = n.facet ?? 'genre';
        const gameBinding = n.gameBinding ?? '';
        check(owns(facets,facet) && (gameBinding === '' || sampleGames.some(game => game.id === gameBinding)));
        return node(n.id,n.label,n.kind,n.x,n.y,n.scene,n.duration,facet,gameBinding);
      });
      const edges = p.edges.map(e => {
        check(e && id(e.from) && owns(events,e.event) && (id(e.to) || owns(returnTargets,e.to)) &&
          (e.label === '' || label(e.label)));
        return edge(e.from,e.event,e.to,e.label);
      });
      return {id:p.id,label:p.label,entry:p.entry,nodes,edges};
    });
    check(projectIds.has(raw.active));
    return {active:raw.active,projects};
  }

  function filterGames(context) {
    return sampleGames.filter(item => Object.keys(facets).every(key => !context[key] || item[key] === context[key]));
  }

  return {events,types,shortcuts,facets,automatic,returnTargets,sampleGames,platforms,edge,node,defaults,get,outgoing,next,isTarget,routeName,diagnostics,read,filterGames};
})();
