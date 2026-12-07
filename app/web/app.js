/* Ristretto: the page. Plain JavaScript, no build step, nothing loaded from outside this app. */
'use strict';

const S = {
  status: null, w: null, view: 'home', arg: null, unit: localStorage.getItem('unit') || 'btc',
  job: null, plan: null, create: {}, timers: [], recv: null, fees: null, form: {},
};

// ------------------------------------------------------------------ helpers
const app = document.getElementById('app');
const fr = d => ({ accepted: 'accepté' }[d] || d);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nbsp = ' ';
const grp = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, nbsp);
const btc = s => (s / 1e8).toFixed(8).replace('.', ',');
const amt = (s, unit = S.unit) => unit === 'sats' ? `${grp(s)}<span class="unit">sats</span>` : `${btc(s)}<span class="unit">BTC</span>`;
const amtTxt = (s, unit = S.unit) => unit === 'sats' ? `${grp(s)} sats` : `${btc(s)} BTC`;
const eur = s => S.w && S.w.price ? (s / 1e8 * S.w.price).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' }) : null;
const short = (x, n = 8) => x ? `${x.slice(0, n)}…${x.slice(-n)}` : '';
const when = t => t ? new Date(t * 1000).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '';
function dur(s) {
  if (s == null || !isFinite(s)) return '—';
  if (s < 1) return 'moins d’une seconde';
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) { const m = Math.floor(s / 60), r = Math.round(s % 60); return r ? `${m} min ${r} s` : `${m} min`; }
  return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;
}
const approx = s => s != null && s < 1 ? 'moins d’une seconde' : `environ ${dur(s)}`;
const pow2 = x => `2${String(x).replace(/[-0-9.]/g, c => '⁻⁰¹²³⁴⁵⁶⁷⁸⁹·'['-0123456789.'.indexOf(c)])}`;

async function api(path, body) {
  const opt = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-PQSB': '1' }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  let d = {};
  try { d = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) throw new Error(d.error || `erreur ${r.status}`);
  return d;
}

let toastT;
function toast(msg, bad) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.className = 'toast' + (bad ? ' bad' : ''); t.hidden = false;
  clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, 3200);
}

function copy(text) {
  const done = () => toast('Copié');
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text).then(done);
  const ta = document.createElement('textarea');
  ta.value = text; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); done(); } catch (e) { toast('Copie impossible : sélectionne le texte', true); }
  ta.remove();
}

const I = {
  key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M14 9l2 2"/></svg>',
  file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/></svg>',
  in: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v14M6 12l6 6 6-6"/></svg>',
  out: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20V6M6 12l6-6 6 6"/></svg>',
  home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/></svg>',
  vault: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 8h2v2H8zM14 8h2v2h-2zM8 14h2v2H8zM14 14h2v2h-2z"/></svg>',
  gear: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>',
  back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 6l-6 6 6 6"/></svg>',
  safe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="12" cy="12" r="3.5"/><path d="M12 8.5V7M12 17v-1.5M15.5 12H17M7 12h1.5M7 20v1.5M17 20v1.5"/></svg>',
  qr: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M8 12h8"/></svg>',
  lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
};

function lattice(n, { on = false, open = [], cls = '', cols } = {}) {
  const set = new Set(open);
  let h = `<div class="lattice ${on ? 'on' : ''} ${cls}"${cols ? ` style="--cols:${cols}"` : ''} aria-hidden="true">`;
  for (let i = 0; i < n; i++) h += `<i class="${set.has(i) ? 'open' : ''}" style="--d:${(i * 37) % 1600}"></i>`;
  return h + '</div>';
}

// ------------------------------------------------------------------ routing
function go(view, arg) {
  S.view = view; S.arg = arg;
  history.pushState({ view, arg }, '', '#' + view);
  render(); window.scrollTo(0, 0);
}
window.addEventListener('popstate', e => {
  const st = e.state || { view: 'home' };
  if (S.view === 'signing' && S.job && S.job.state === 'running') { history.pushState({ view: 'signing' }, '', '#signing'); return; }
  S.view = st.view; S.arg = st.arg; render();
});

function frame(inner, { nav = true, back = null, title = null } = {}) {
  const w = S.w;
  const offline = S.status && S.status.offline;
  const net = w ? w.network : (S.status && S.status.node && S.status.node.chain);
  const top = `<header class="top">
    ${back ? `<button class="iconbtn" data-go="${back}" aria-label="Retour">${I.back}</button>` : ''}
    <span class="brand">${title ? esc(title) : 'Ristretto'}</span>
    ${net ? `<span class="net ${net === 'main' ? 'main' : ''}">${net === 'main' ? 'mainnet' : esc(net)}</span>` : ''}
    ${offline ? '<span class="net off">hors ligne</span>' : w && w.mode === 'watch' ? '<span class="net">lecture seule</span>' : ''}
    <span class="spacer"></span>
    ${nav && !offline ? `<button class="iconbtn" data-go="settings" aria-label="Réglages">${I.gear}</button>` : ''}
  </header>`;
  const tabs = offline ? [['home', 'Accueil', I.home], ['sign', 'Signer', I.key], ['settings', 'Réglages', I.gear]]
    : [['home', 'Accueil', I.home], ['receive', 'Recevoir', I.in], ['send', 'Envoyer', I.out], ['vaults', 'Coffres', I.vault]];
  const navh = nav ? `<nav class="nav"><div class="in">${tabs.map(([v, l, ic]) =>
    `<button data-go="${v}" ${S.view === v ? 'aria-current="page"' : ''}>${ic}<span>${l}</span></button>`).join('')}</div></nav>` : '';
  app.className = 'app' + (nav ? '' : ' bare');
  const html = top + inner + navh;
  if (html !== S.lastHtml) { app.innerHTML = html; S.lastHtml = html; }   // unchanged: keep the page as it is
}

// ------------------------------------------------------------------ views: setup
function vWelcome() {
  const n = S.status.node;
  if (S.status.offline) return vSignerWelcome();
  frame(`
    <h1>Un bitcoin qu’un ordinateur quantique ne peut pas voler.</h1>
    <p class="lead">Chaque paiement arrive dans un coffre verrouillé par des signatures à base de hachage, la méthode PQSB publiée par Espresso Systems. Ça fonctionne sur Bitcoin tel qu’il est aujourd’hui.</p>
    ${lattice(79, { on: true, cols: 20, cls: 'scan' })}
    <div class="panel note" style="margin-top:22px">
      <h3>Logiciel expérimental</h3>
      <p class="small">PQSB n’a pas encore été audité. Commence par de petits montants : quelques dizaines de milliers de sats.</p>
    </div>
    ${n.ok ? `<p class="small">Nœud Bitcoin connecté : bloc ${grp(n.blocks)}${n.ibd ? `, synchronisation ${Math.floor(n.progress * 100)} %` : ''}.</p>`
           : `<div class="panel warn"><h3>Nœud Bitcoin injoignable</h3><p class="small">${esc(n.error)}</p></div>`}
    <div class="row" style="margin-top:18px">
      <button class="btn primary" data-go="create" ${n.ok ? '' : 'disabled'}>Créer un wallet</button>
      <button class="btn" data-go="restore" ${n.ok ? '' : 'disabled'}>Restaurer avec mes mots</button>
    </div>
    <div class="panel note" style="margin-top:18px"><h3>Coffre-fort hors ligne</h3>
      <p class="small">La phrase secrète reste sur un ordinateur jamais connecté, qui signe. Cet Umbrel ne garde que les adresses : il surveille, prépare et diffuse.</p>
      <button class="btn wide" data-go="watchsetup" ${n.ok ? '' : 'disabled'}>Créer un wallet en lecture seule</button></div>`, { nav: false });
}

function vSignerWelcome() {
  frame(`
    <h1>Signataire hors ligne</h1>
    <p class="lead">Cet ordinateur garde ta phrase secrète et signe. Il ne parle à aucun nœud : laisse-le déconnecté du réseau, Wi-Fi coupé.</p>
    ${lattice(79, { on: true, cols: 20 })}
    <div class="panel note" style="margin-top:22px"><h3>Comment ça marche</h3>
      <p class="small">Tu exportes ici un paquet d’adresses vers ton Umbrel, en lecture seule. Pour envoyer, l’Umbrel te donne une demande, tu l’apportes ici sur une clé USB, tu signes, et tu rapportes le fichier signé.</p></div>
    <div class="row" style="margin-top:18px">
      <button class="btn primary" data-go="create">Créer la phrase secrète</button>
      <button class="btn" data-go="restore">Restaurer avec mes mots</button>
    </div>`, { nav: false, title: 'Ristretto' });
}

function vWatchSetup() {
  frame(`
    <h2>Wallet en lecture seule</h2>
    <p class="lead">Sur ton signataire hors ligne, exporte le paquet d’adresses, puis choisis-le ici. Cet Umbrel ne recevra jamais ta phrase secrète.</p>
    <button class="btn primary wide" id="pick">${I.file} Choisir le paquet d’adresses</button>
    <p class="err" id="err"></p>`, { nav: false, back: 'welcome', title: 'Lecture seule' });
  document.getElementById('pick').onclick = () => pickJSON(async pack => {
    await api('/api/watch/create', { pack });
    await refresh(true); toast('Wallet en lecture seule créé'); go('home');
  });
}

function vCreate() {
  const c = S.create;
  if (!c.step) c.step = 'password';
  if (c.step === 'password') {
    frame(`
      <h2>Choisis un mot de passe</h2>
      <p class="lead">Il chiffre ta phrase secrète sur ton Umbrel. Il est demandé à chaque envoi.</p>
      <form id="f">
        <label class="field"><span>Mot de passe (8 caractères minimum)</span><input class="input" type="password" name="p1" autocomplete="new-password" minlength="8" required></label>
        <label class="field"><span>Encore une fois</span><input class="input" type="password" name="p2" autocomplete="new-password" required></label>
        ${S.status.offline ? netSelect() : ''}
        <p class="err" id="err"></p>
        <button class="btn primary wide">Continuer</button>
      </form>`, { nav: false, back: 'welcome', title: 'Nouveau wallet' });
    form('f', async d => {
      if (d.p1.length < 8) throw new Error('8 caractères minimum');
      if (d.p1 !== d.p2) throw new Error('les deux mots de passe sont différents');
      c.password = d.p1;
      c.network = d.network;
      const r = await api('/api/words/new', {});
      c.token = r.token; c.words = r.words; c.step = 'words'; render();
    });
  } else if (c.step === 'words') {
    frame(`
      <h2>Écris ces 24 mots sur papier</h2>
      <p class="lead">Ils sont la seule sauvegarde de tous tes coffres, présents et futurs. Garde-les hors ligne, dans l’ordre.</p>
      <ol class="words">${c.words.map(w => `<li>${esc(w)}</li>`).join('')}</ol>
      <label class="check"><input type="checkbox" id="ok"><span>J’ai écrit les 24 mots, dans l’ordre.</span></label>
      <button class="btn primary wide" id="next" style="margin-top:18px" disabled>Vérifier ma copie</button>`, { nav: false, title: 'Phrase secrète' });
    const ok = document.getElementById('ok'), next = document.getElementById('next');
    ok.onchange = () => { next.disabled = !ok.checked; };
    next.onclick = () => {
      const pick = new Set(); while (pick.size < 3) pick.add(Math.floor(Math.random() * 24));
      c.ask = [...pick].sort((a, b) => a - b); c.step = 'check'; render();
    };
  } else if (c.step === 'check') {
    frame(`
      <h2>Vérifie ta copie</h2>
      <p class="lead">Recopie les mots demandés depuis ta feuille.</p>
      <form id="f">
        ${c.ask.map(i => `<label class="field"><span>Mot n° ${i + 1}</span><input class="input mono" name="w${i}" autocomplete="off" autocapitalize="none" spellcheck="false" required></label>`).join('')}
        <p class="err" id="err"></p>
        <button class="btn primary wide">Créer le wallet</button>
        <button type="button" class="btn ghost wide" id="again" style="margin-top:8px">Revoir les mots</button>
      </form>`, { nav: false, title: 'Vérification' });
    document.getElementById('again').onclick = () => { c.step = 'words'; render(); };
    form('f', async d => {
      for (const i of c.ask) if ((d['w' + i] || '').trim().toLowerCase() !== c.words[i]) throw new Error(`le mot n° ${i + 1} ne correspond pas`);
      if (S.status.offline) await api('/api/signer/create', { token: c.token, password: c.password, network: c.network });
      else await api('/api/create', { token: c.token, password: c.password });
      S.create = {}; await refresh(true); toast('Wallet créé'); go('home');
    }, 'Création des coffres…');
  }
}

function vRestore() {
  frame(`
    <h2>Restaurer un wallet</h2>
    <p class="lead">${S.status.offline ? 'Le signataire recalcule tes coffres à partir des mots. Exporte ensuite le paquet d’adresses vers ton Umbrel : il retrouvera les paiements.' : 'Ton nœud relit la blockchain depuis l’arrivée de PQSB et retrouve tes coffres, y compris ceux déjà dépensés.'}</p>
    <form id="f">
      <label class="field"><span>Les 24 mots, séparés par des espaces</span><textarea class="input mono" name="words" autocomplete="off" autocapitalize="none" spellcheck="false" required></textarea></label>
      <label class="field"><span>Nouveau mot de passe</span><input class="input" type="password" name="p1" autocomplete="new-password" required></label>
      <label class="field"><span>Encore une fois</span><input class="input" type="password" name="p2" autocomplete="new-password" required></label>
      ${S.status.offline ? netSelect() : ''}
      <details class="small" style="margin-bottom:16px"><summary>Niveau de sécurité du wallet d’origine</summary>
        <label class="field" style="margin-top:10px"><span>Choisis le niveau utilisé à la création (80 sauf si tu l’as changé)</span>
        <select class="input" name="level">${S.status.levels.map(l => `<option ${l === S.status.level_default ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
      </details>
      <p class="err" id="err"></p>
      <button class="btn primary wide">Restaurer</button>
    </form>`, { nav: false, back: 'welcome', title: 'Restauration' });
  form('f', async d => {
    if (d.p1.length < 8) throw new Error('mot de passe : 8 caractères minimum');
    if (d.p1 !== d.p2) throw new Error('les deux mots de passe sont différents');
    if (S.status.offline) await api('/api/signer/create', { words: d.words, password: d.p1, level: +d.level, restore: true, network: d.network });
    else await api('/api/restore', { words: d.words, password: d.p1, level: +d.level });
    await refresh(true); go('home');
  }, 'Vérification…');
}

// ------------------------------------------------------------------ views: wallet
function vHome() {
  const w = S.w, b = w.balance;
  const r = w.restore && w.restore.state !== 'done' ? w.restore : null;
  const protectedN = w.vaults.filter(v => v.status === 'protected').length;
  const rate = w.bench && w.bench.rate;
  const f = eur(b.total);
  frame(`
    <section class="hero">
      <button class="amount" id="unit" aria-label="Changer d’unité">${amt(b.total)}</button>
      ${f ? `<div class="fiat">${f}</div>` : ''}
      ${b.incoming ? `<div class="pending">dont ${amtTxt(b.incoming)} en attente de confirmation</div>` : ''}
      ${b.locked ? `<div class="pending" style="color:var(--signal)">${amtTxt(b.locked)} bloqués : adresse payée deux fois</div>` : ''}
      ${b.small ? `<div class="pending" style="color:var(--signal)">${amtTxt(b.small)} dans des coffres trop petits pour payer leurs propres frais</div>` : ''}
    </section>
    ${r ? `<div class="panel"><h3><span class="spin"></span> Restauration en cours</h3>
      <p class="small">${r.state === 'error' ? esc(r.error) : `Relecture de la blockchain : ${Math.floor((r.progress || 0) * 100)} %. Coffres retrouvés : ${r.found}.`}</p></div>` : ''}
    <div class="shield">
      ${lattice(79, { on: protectedN > 0, cls: 'mini' })}
      <div><div class="t">${protectedN ? `${protectedN} coffre${protectedN > 1 ? 's' : ''} protégé${protectedN > 1 ? 's' : ''}` : 'Aucun coffre approvisionné'}</div>
      <div class="s">Niveau ${w.level} bits : un faussaire a au plus ${pow2(-w.level)} de chance par essai.${rate ? ` Un envoi demande ${approx(Math.pow(2, signerLog2()) / rate)} de calcul.` : ''}</div></div>
    </div>
    ${safeCard(w)}
    ${w.sync_error ? `<div class="panel warn"><h3>Nœud injoignable</h3><p class="small">${esc(w.sync_error)}</p></div>` : ''}
    ${w.node && w.node.ibd ? `<div class="panel note"><p class="small">Ton nœud se synchronise (${Math.floor(w.node.progress * 100)} %). Les soldes seront à jour à la fin.</p></div>` : ''}
    ${w.mode === 'watch' && w.requests && w.requests.length ? `<div class="panel"><h3>${w.requests.length} demande${w.requests.length > 1 ? 's' : ''} en attente de signature</h3>
      <p class="small">Signe-la sur ton signataire hors ligne, puis importe le fichier signé.</p>
      <button class="btn wide" data-go="requests">${I.file} Voir les demandes</button></div>` : ''}
    <div class="actions">
      <button class="btn primary" data-go="receive">${I.in} Recevoir</button>
      <button class="btn" data-go="send" ${b.available ? '' : 'disabled'}>${I.out} Envoyer</button>
    </div>
    ${S.job && S.job.state === 'running' ? `<button class="btn wide" data-go="signing" style="margin-top:4px"><span class="spin"></span> Signature en cours</button>` : ''}
    <h2>Activité</h2>
    ${historyList(w.history)}
    <button class="panel note audit-cta" data-go="audit">
      <h3>Tes autres wallets sont-ils exposés ?</h3>
      <p class="small" style="margin:0">L’audit quantique lit tes xpub sur ton nœud, repère les bitcoins dont la clé publique est déjà sur la blockchain et prépare leur migration dans un coffre.</p>
    </button>`);
  document.getElementById('unit').onclick = () => { S.unit = S.unit === 'btc' ? 'sats' : 'btc'; localStorage.setItem('unit', S.unit); render(); };
}

function safeCard(w) {
  const b = w.balance, has = b.vault124 || b.vault124_incoming;
  if (w.mode !== 'hot' && !has) return '';
  return `<button class="safecard" data-go="safe">
    <span class="dial">${I.safe}</span>
    <span class="main"><span class="t">Coffre 124 bits</span>
      <span class="s">${has ? `${amtTxt(b.vault124)}${b.vault124_incoming ? `, plus ${amtTxt(b.vault124_incoming)} en route` : ''}` : 'Pour l’épargne longue : un faussaire a au plus 2⁻¹²⁴ de chance par essai.'}</span></span>
    <span class="go">${I.back}</span>
  </button>`;
}

function signerLog2() {
  const v = S.w.vaults.find(x => x.figures);
  return v ? v.figures.signer_log2 : 31.79;
}

function confTxt(c) { return c > 0 ? (c >= 6 ? 'confirmé' : `${c} confirmation${c > 1 ? 's' : ''}`) : 'en attente'; }

function historyList(h) {
  if (!h.length) return `<div class="empty">Rien pour l’instant. Reçois un premier paiement pour remplir un coffre.</div>`;
  return `<ul class="list">${h.map(x => {
    if (x.kind === 'deposit124' || x.kind === 'withdraw124') {
      const dep = x.kind === 'deposit124';
      const title = dep ? 'Déposé au coffre 124 bits' : x.back ? 'Retiré du coffre 124 bits vers ce wallet' : `Retiré du coffre 124 bits vers ${short(x.to && x.to[0], 6)}`;
      return `<li><button class="item" data-go="safe">
        <span class="ic safe">${I.safe}</span>
        <span class="main"><span class="t">${esc(title)}</span> <span class="s">${when(x.time)}, ${x.onchain ? confTxt(x.confs) : 'remis au mineur, en attente d’un de ses blocs'}</span></span>
        <span class="v">${dep || !x.back ? '−' : '+'}${amtTxt(x.amount)}${x.fee ? `<span class="s">frais ${grp(x.fee)} sats</span>` : ''}</span>
      </button></li>`;
    }
    const out = x.kind === 'send' || x.kind === 'bump';
    const cls = x.locked ? 'lock' : out ? 'out' : 'in';
    const title = x.locked ? 'Reçu sur une adresse déjà payée' : x.kind === 'bump' ? 'Accélération d’un envoi'
      : out ? `Envoyé à ${short(x.to && x.to[0], 6)}` : `Reçu dans le coffre ${x.vault}`;
    return `<li><button class="item" data-go="vault" data-arg="${x.vault}">
      <span class="ic ${cls}">${x.locked ? I.lock : out ? I.out : I.in}</span>
      <span class="main"><span class="t">${esc(title)}</span> <span class="s">${when(x.time)}, ${confTxt(x.confs)}</span></span>
      <span class="v ${out ? '' : 'in'}">${x.kind === 'bump' ? `−${grp(x.fee)} sats` : (out ? '−' : '+') + amtTxt(x.amount)}${x.kind === 'send' && x.fee ? `<span class="s">frais ${grp(x.fee)} sats</span>` : ''}</span>
    </button></li>`;
  }).join('')}</ul>`;
}

function addrHtml(a) {
  const g = a.match(/.{1,4}/g);
  return g.map((x, i) => (i < 2 || i >= g.length - 2) ? `<b>${x}</b>` : x).join(' ');
}

async function vReceive(fresh) {
  if (!S.recv || fresh) {
    try { S.recv = (await api(fresh ? '/api/receive/new' : '/api/receive', fresh ? {} : undefined)).receive; }
    catch (e) { toast(e.message, true); }
  }
  const r = S.recv;
  if (!r && S.w.mode === 'watch') {
    frame(`<h2>Recevoir</h2>
      <p class="lead">Toutes les adresses du paquet ont servi. Sur ton signataire, exporte un nouveau paquet, puis choisis-le ici. Chaque fichier signé en rapporte aussi.</p>
      <button class="btn primary wide" id="pick">${I.file} Importer un paquet d’adresses</button><p class="err" id="err"></p>`);
    document.getElementById('pick').onclick = () => pickJSON(async pack => { const r = await api('/api/watch/pack', { pack }); toast(`${r.added} adresse(s) ajoutée(s)`); S.recv = null; await refresh(); vReceive(); });
    return;
  }
  if (!r) {
    frame(`<h2>Recevoir</h2>
      <p class="lead">Toutes les adresses préparées ont servi. Les suivantes se calculent à partir de ta phrase secrète : saisis ton mot de passe.</p>
      <form id="f"><label class="field"><span>Mot de passe du wallet</span><input class="input" type="password" name="password" autocomplete="current-password" required></label>
      <p class="err" id="err"></p><button class="btn primary wide">Préparer 20 nouvelles adresses</button></form>`);
    form('f', async d => { await api('/api/receive/more', d); S.recv = null; await vReceive(); }, 'Calcul…');
    return;
  }
  const v = S.w.vaults.find(x => x.i === r.i) || { status: 'waiting' };
  const st = v.status;
  const qr = qrcode(0, 'M'); qr.addData('bitcoin:' + r.address.toUpperCase()); qr.make();
  const live = st === 'waiting' ? `<span class="spin"></span> En attente du paiement`
    : st === 'incoming' ? `Paiement détecté : ${amtTxt(v.funding.amount)}, en attente de confirmation`
    : `Reçu et protégé : ${amtTxt(v.funding.amount)}`;
  frame(`
    <h2>Recevoir dans le coffre ${r.i}</h2>
    <div class="qr">${qr.createSvgTag({ cellSize: 4, margin: 0, scalable: true })}</div>
    <p class="addr" id="addr">${addrHtml(r.address)}</p>
    <div class="row" style="margin:16px 0"><button class="btn primary" id="copy">Copier l’adresse</button>
      <button class="btn" id="new">${st === 'waiting' ? 'Nouvelle adresse' : 'Recevoir un autre paiement'}</button></div>
    <div class="panel"><p style="margin:0" class="${st === 'waiting' ? '' : 'ok'}">${live}</p></div>
    <div class="panel note">
      <h3>Une adresse, un paiement</h3>
      <p class="small">Un coffre PQSB ne se dépense qu’une fois. Un deuxième paiement sur la même adresse resterait bloqué. Dès qu’un paiement arrive, l’adresse disparaît et une nouvelle la remplace.</p>
      <p class="small" style="margin:0">Montant conseillé : au moins 20 000 sats. Dépenser un coffre coûte environ ${grp(1100)} vB de frais.</p>
    </div>
    <h2>Ce qui protège ce coffre</h2>
    ${lattice(79, { on: true, cols: 10 })}
    <p class="small" style="margin-top:10px">${r.figures.commitments} engagements HASH160 sur des ouvertures secrètes. Une dépense en révèle ${r.figures.positions}, choisies par un calcul d’environ ${pow2(r.figures.signer_log2)} essais : ${grp(r.figures.script_bytes)} octets de script, ${r.figures.ops} opérations, falsification ≤ ${pow2(r.figures.forgery_log2)} par essai.</p>`);
  document.getElementById('copy').onclick = () => copy(r.address);
  document.getElementById('new').onclick = () => { if (st === 'waiting') vReceive(true); else { S.recv = null; vReceive(); } };
}

function vSend() {
  const w = S.w, F = S.form;
  if (!S.fees && !S.feesLoading) {
    S.feesLoading = true;
    // when the estimates arrive, only the labels of the fee buttons change: what was typed stays, focus too
    api('/api/fees').then(f => {
      S.fees = f;
      if (S.view !== 'send') return;
      document.querySelectorAll('[data-fee]').forEach(b => {
        const k = b.dataset.fee, sm = b.querySelector('small');
        if (sm && f[k]) sm.textContent = sm.textContent.replace(/^…/, `${f[k].toFixed(1).replace('.', ',')} sat/vB`);
      });
    }).catch(() => {}).finally(() => { S.feesLoading = false; });
  }
  const fees = S.fees || {};
  F.fee = F.fee || w.settings.fee || 'normal';
  const maxV = Math.max(0, ...w.vaults.filter(v => v.status === 'protected').map(v => v.funding.amount));
  const sel = k => fees[k] ? `${fees[k].toFixed(1).replace('.', ',')} sat/vB` : '…';
  frame(`
    <h2>Envoyer</h2>
    <p class="small">Disponible : ${amtTxt(w.balance.available)}${w.balance.incoming ? `, plus ${amtTxt(w.balance.incoming)} en attente de confirmation` : ''}.</p>
    <form id="f" autocomplete="off">
      <label class="field"><span>Adresse Bitcoin du destinataire</span>
        <div class="inwrap two"><input class="input mono" name="to" value="${esc(F.to || '')}" spellcheck="false" autocapitalize="none" required>
        <button type="button" class="inbtn scan${navigator.clipboard && window.isSecureContext ? "" : " solo"}" id="scan" aria-label="Scanner un QR code">${I.qr}</button>
        ${navigator.clipboard && window.isSecureContext ? '<button type="button" class="inbtn" id="paste">Coller</button>' : ''}</div></label>
      <label class="field"><span>Montant en ${S.unit === 'sats' ? 'sats' : 'BTC'}</span>
        <div class="inwrap"><input class="input" name="amount" inputmode="decimal" value="${esc(F.amountTxt || '')}" ${F.all ? 'disabled' : ''} placeholder="${S.unit === 'sats' ? '50000' : '0,0005'}">
        <button type="button" class="inbtn" id="all" aria-pressed="${!!F.all}">${F.all ? 'Annuler' : 'Tout'}</button></div>
        ${F.all ? '<p class="small" style="margin-top:6px">Tout le solde disponible, moins les frais.</p>' : ''}</label>
      <div class="field"><span>Frais</span>
        <div class="seg" role="group">
          ${[['eco', 'Économique', '~1 jour'], ['normal', 'Normal', '~1 heure'], ['rapide', 'Rapide', '~20 min']].map(([k, l, t]) =>
            `<button type="button" data-fee="${k}" aria-pressed="${F.fee === k}"><b>${l}</b><small>${sel(k)}, ${t}</small></button>`).join('')}
        </div></div>
      <label class="field"><span>Ou un taux précis, en sat/vB (facultatif)</span>
        <input class="input" name="custom" inputmode="decimal" value="${esc(F.custom || '')}" placeholder="ex. 4,5"></label>
      <p class="small">Une transaction PQSB ne peut pas être accélérée après coup : choisis des frais suffisants.${maxV ? ` Au-delà de ${amtTxt(maxV)} (le plus gros coffre), l’envoi se fait en plusieurs transactions.` : ''}</p>
      <p class="err" id="err"></p>
      <button class="btn primary wide">Vérifier l’envoi</button>
    </form>`);
  const f = document.getElementById('f');
  const keep = () => { F.to = f.to.value; F.amountTxt = f.amount.value; F.custom = f.custom.value; };
  document.querySelectorAll('[data-fee]').forEach(b => b.onclick = () => { keep(); F.fee = b.dataset.fee; render(); });
  document.getElementById('all').onclick = () => { keep(); F.all = !F.all; render(); };
  const p = document.getElementById('paste');
  if (p) p.onclick = async () => { try { f.to.value = (await navigator.clipboard.readText()).trim(); } catch (e) { toast('Collage refusé par le navigateur', true); } };
  document.getElementById('scan').onclick = () => scanSheet(text => {
    const r = bip21(text);
    keep(); F.to = r.to;
    if (r.amount) { F.all = false; F.amountTxt = S.unit === 'sats' ? String(r.amount) : btc(r.amount); }
    render(); toast(r.amount ? 'Adresse et montant lus' : 'Adresse lue');
  });
  form('f', async d => {
    keep();
    let amount = null;
    if (!F.all) {
      const t = (d.amount || '').replace(/\s/g, '').replace(',', '.');
      if (!t) throw new Error('indique un montant');
      amount = S.unit === 'sats' ? Math.round(+t) : Math.round(+t * 1e8);
      if (!isFinite(amount) || amount <= 0) throw new Error('montant invalide');
    }
    let feerate = null;
    const c = (d.custom || '').trim().replace(',', '.');
    if (c) { feerate = +c; if (!isFinite(feerate) || feerate < 1) throw new Error('taux de frais : 1 sat/vB minimum'); }
    else { if (!S.fees) S.fees = await api('/api/fees'); feerate = S.fees[F.fee] || null; }
    S.plan = await api('/api/plan', { to: d.to, amount, all: !!F.all, feerate });
    go('recap');
  }, 'Calcul…');
}

function vRecap() {
  const p = S.plan;
  if (!p) return go('send');
  if (p.kind === 'cpfp') return vRecapBump(p);
  if (p.kind === 'legacy-fund' || p.kind === 'legacy-spend') return vRecap124(p);
  const n = p.legs.length;
  const rate = S.w.bench && S.w.bench.rate;
  const absorbed = p.legs.reduce((a, l) => a + l.absorbed, 0);
  frame(`
    <h2>Vérifie avant de signer</h2>
    <div class="panel">
      <dl class="kv">
        <dt>Destinataire</dt><dd class="mono">${esc(p.to)}</dd>
        <dt>Montant</dt><dd><b>${amtTxt(p.amount)}</b>${eur(p.amount) ? `<br><span class="small">${eur(p.amount)}</span>` : ''}</dd>
        <dt>Frais</dt><dd>${grp(p.fee)} sats<br><span class="small">${p.feerate.toFixed(1).replace('.', ',')} sat/vB</span></dd>
        <dt>Transactions</dt><dd>${n}</dd>
        <dt>Calcul de signature</dt><dd>${rate ? approx(p.expected_tries / rate) : 'à mesurer'}</dd>
      </dl>
    </div>
    ${p.legs.map((l, k) => `<div class="panel note"><h3>${n > 1 ? `Transaction ${k + 1}, coffre ${l.vault}` : `Coffre ${l.vault}`}</h3>
      <p class="small" style="margin:0">${amtTxt(l.amount)} au destinataire, ${grp(l.fee)} sats de frais (${grp(l.vsize)} vB max)${l.change ? `, monnaie de ${amtTxt(l.change)} vers un nouveau coffre protégé` : ''}${l.absorbed ? `, reste de ${grp(l.absorbed)} sats ajouté aux frais (trop petit pour être dépensé un jour)` : ''}.</p></div>`).join('')}
    ${p.fee * 10 > p.amount ? `<div class="panel warn"><h3>Frais élevés</h3><p class="small" style="margin:0">Les frais font ${Math.round(p.fee / p.amount * 100)} % du montant envoyé. Un envoi PQSB pèse environ 1 100 vB : envoie plutôt des montants plus grands.</p></div>` : ''}
    ${signForm(p)}`, { back: 'send', title: 'Récapitulatif' });
  bindSign(p);
}

function signForm(p) {
  if (S.w.mode === 'watch') return `
    <div class="panel note"><h3>Signature hors ligne</h3><p class="small" style="margin:0">Exporte la demande, signe-la sur ton signataire avec une clé USB, puis importe le fichier signé dans « Demandes ».</p></div>
    <p class="err" id="err"></p>
    <button class="btn primary wide" id="export">${I.file} Exporter la demande de signature</button>
    <button type="button" class="btn ghost wide" data-go="${p.kind === 'cpfp' ? 'home' : 'send'}" style="margin-top:8px">Modifier</button>`;
  return `<form id="f">
      <label class="field"><span>Mot de passe du wallet</span><input class="input" type="password" name="password" autocomplete="current-password" required></label>
      <p class="err" id="err"></p>
      <button class="btn primary wide">${{ cpfp: 'Signer et accélérer', 'legacy-fund': 'Signer et déposer', 'legacy-spend': 'Signer et retirer' }[p.kind] || 'Signer et envoyer'}</button>
      <button type="button" class="btn ghost wide" data-go="${backOf(p)}" style="margin-top:8px">Modifier</button>
    </form>`;
}

function backOf(p) { return p.kind === 'cpfp' ? 'home' : (p.kind || '').startsWith('legacy') ? 'safe' : 'send'; }

function bindSign(p) {
  const ex = document.getElementById('export');
  if (ex) ex.onclick = async () => {
    try {
      const req = await api('/api/watch/request', { plan: p.id });
      download(`ristretto-demande-${req.id}.json`, req);
      S.form = {}; S.plan = null; await refresh(); toast('Demande exportée'); go('requests');
    } catch (e) { document.getElementById('err').textContent = e.message; }
  };
  form('f', async d => {
    const r = await api('/api/send', { plan: p.id, password: d.password });
    S.job = r.job; S.form = {}; go('signing');
  }, 'Déverrouillage…');
}

function vRecapBump(p) {
  frame(`
    <h2>Accélérer l’envoi</h2>
    <p class="lead">La monnaie de cet envoi, encore non confirmée, part vers un nouveau coffre avec assez de frais pour que les mineurs prennent les deux transactions ensemble.</p>
    <div class="panel"><dl class="kv">
      <dt>Taux visé</dt><dd>${p.feerate.toFixed(1).replace('.', ',')} sat/vB</dd>
      <dt>Taux des deux transactions</dt><dd>${p.package_rate.toFixed(1).replace('.', ',')} sat/vB</dd>
      <dt>Frais de l’accélération</dt><dd>${grp(p.fee)} sats</dd>
      <dt>Reste dans un nouveau coffre</dt><dd>${amtTxt(p.amount)}<br><span class="small">coffre ${p.dest_vault}</span></dd>
      <dt>Calcul de signature</dt><dd>${p.eta ? approx(p.eta) : 'à mesurer'}</dd>
    </dl></div>
    ${signForm(p)}`, { back: 'home', title: 'Accélération' });
  bindSign(p);
}

const STEP = ['prepare', 'search', 'verify', 'node', 'broadcast', 'sent'];
function vSigning() {
  const j = S.job;
  if (!j) return go('home');
  const plan = j.plan || (S.plan || {});
  const legs = j.legs;
  const l124 = (plan.kind || '').startsWith('legacy');
  const head = j.state === 'running' ? 'Signature en cours' : j.state === 'done' ? (l124 ? 'Remis au mineur' : 'Envoyé') : j.state === 'cancelled' ? 'Annulé' : 'Échec';
  frame(`
    <h2>${head}</h2>
    ${j.state === 'running' ? '<p class="lead">Ton Umbrel cherche une signature. Tu peux fermer cette page : le calcul continue.</p>' : ''}
    ${j.state === 'error' || j.state === 'cancelled' ? `<div class="panel warn"><h3>${j.state === 'cancelled' ? 'Calcul arrêté' : 'Arrêt sur une erreur'}</h3><p class="small">${esc(j.error)}</p>
      <p class="small" style="margin:0">${legs.some(L => L.step === 'sent') ? `${legs.filter(L => L.step === 'sent').length} transaction(s) sur ${legs.length} ont déjà été envoyées. Les autres n’ont rien révélé.` : 'Aucune transaction n’a été envoyée et aucun secret n’a été révélé.'}</p></div>` : ''}
    ${j.state === 'done' && l124 ? `<div class="panel note"><h3>En attente d’un bloc du mineur</h3><p class="small" style="margin:0">La transaction est hors des règles de relais standard : seuls les blocs du mineur qui l’a reçue (${esc(service(plan.service))}) peuvent la prendre. Compte souvent plusieurs heures. Le coffre 124 bits suit son arrivée.</p></div>` : ''}
    ${legs.map((L, k) => legHtml(L, k, legs.length, plan)).join('')}
    ${j.state === 'done' && j.offline ? `<div class="panel"><h3>Fichier signé prêt</h3><p class="small">Mets-le sur la clé USB et importe-le sur ton Umbrel, dans « Demandes ». Il contient aussi ${S.signedPack || 'de nouvelles'} adresses.</p>
      <button class="btn primary wide" id="dl">${I.file} Télécharger le fichier signé</button></div>` : ''}
    ${j.state === 'running' ? (plan.kind === 'legacy-spend' ? '<p class="small">Ce calcul ne peut pas être interrompu ; rien n’est publié avant les vérifications.</p>' : '<button class="btn danger wide" id="cancel">Arrêter le calcul</button>')
      : `<button class="btn wide" data-go="${l124 ? 'safe' : 'home'}">Terminé</button>`}`, { nav: j.state !== 'running', title: j.offline ? 'Signature' : plan.kind === 'legacy-fund' ? 'Dépôt' : plan.kind === 'legacy-spend' ? 'Retrait' : 'Envoi' });
  const dl = document.getElementById('dl');
  if (dl) dl.onclick = async () => { const f = await api('/api/signer/result'); download(`ristretto-signe-${f.request}.json`, f); toast('Fichier signé téléchargé'); };
  const c = document.getElementById('cancel');
  if (c) c.onclick = async () => { await api('/api/cancel', {}); toast('Arrêt demandé'); };
}

function legHtml(L, k, n, plan) {
  if (plan.kind === 'legacy-spend') return legHtml124(L, plan);
  const at = STEP.indexOf(L.step);
  const failed = S.job.state !== 'running' && L.step !== 'sent' && L.step !== 'queued';
  const cls = i => at > i || L.step === 'sent' ? 'done' : at === i ? (failed ? 'fail' : 'now') : '';
  const p = L.expected && L.tries ? 1 - Math.exp(-L.tries / L.expected) : 0;
  const left = L.rate && L.expected ? Math.max(0, (L.expected - L.tries) / L.rate) : null;
  const ck = L.checks || {};
  const mark = c => !c ? ['na', '·'] : c.ok === true ? ['ok', '✓'] : c.ok === null ? ['na', '–'] : ['no', '✗'];
  const proof = (key, t) => { const [cl, m] = mark(ck[key]); return `<li class="${cl}"><span class="m">${m}</span><span>${t}${ck[key] ? `<small>${esc(fr(ck[key].detail))}</small>` : ''}</span></li>`; };
  return `<div class="panel">
    ${n > 1 ? `<h3>Transaction ${k + 1} sur ${n}</h3>` : ''}
    <ol class="steps">
      <li class="${cls(0)}"><div class="t">Préparation</div><div class="d">Le coffre est redérivé de ta phrase et comparé à son adresse.</div></li>
      <li class="${cls(1)}"><div class="t">Recherche de la signature</div>
        <div class="d">Le calcul essaie des transactions jusqu’à ce que les 9 positions trouvent chacune une ouverture.${L.solver ? ` Moteur : ${esc(L.solver)}.` : ''}${L.gpu_error ? ' Le GPU a échoué, le calcul continue sur le processeur.' : ''}</div>
        ${at >= 1 && L.expected ? `<div class="chance" role="progressbar" aria-valuenow="${Math.round(p * 100)}" aria-valuemin="0" aria-valuemax="100"><div style="width:${(L.step === 'search' ? p : 1) * 100}%"></div></div>
        <div class="small">${L.step === 'search' ? `Chance cumulée d’avoir déjà trouvé : ${Math.round(p * 100)} %. C’est un tirage : ça peut finir plus tôt ou plus tard.` : 'Signature trouvée.'}</div>
        <div class="figs"><div><b>${grp(Math.round(L.tries / 1e6))} M</b><small>essais</small></div>
          <div><b>${L.rate ? (L.rate / 1e6).toFixed(1).replace('.', ',') + ' M/s' : '…'}</b><small>vitesse</small></div>
          <div><b>${L.step === 'search' ? (left != null ? dur(left) : '…') : dur(L.seconds)}</b><small>${L.step === 'search' ? 'reste en moyenne' : 'durée'}</small></div></div>` : ''}</li>
      <li class="${cls(2)}"><div class="t">Vérifications</div>
        ${at >= 2 ? `<ul class="proof">${proof('model', 'Script PQSB rejoué par le modèle d’Espresso')}${proof('relay', 'Règles de relais P2WSH standard')}${proof('consensus', 'Bibliothèque de consensus de Bitcoin Core')}${proof('tamper', 'Même signature sur une transaction modifiée')}</ul>` : '<div class="d">Avant que quoi que ce soit ne quitte ton Umbrel.</div>'}</li>
      ${S.job.offline ? `<li class="${L.step === 'sent' ? 'done' : ''}"><div class="t">Fichier signé</div><div class="d">${L.txid ? `<span class="mono">${esc(short(L.txid, 10))}</span>` : 'Écrit ici avant d’être téléchargé : ce coffre ne signera jamais une autre transaction.'}</div></li>` : `
      <li class="${cls(3)}"><div class="t">Test par ton nœud</div>${ck.node ? `<ul class="proof">${proof('node', 'testmempoolaccept')}</ul>` : '<div class="d">Ton nœud valide la transaction sans la diffuser.</div>'}</li>
      <li class="${cls(4)}"><div class="t">${plan.kind === 'legacy-fund' ? 'Remise au mineur' : 'Diffusion'}</div><div class="d">${L.txid ? `<span class="mono">${esc(short(L.txid, 10))}</span> <button class="link" data-copy="${esc(L.txid)}">copier</button>` : plan.kind === 'legacy-fund' ? `Le dépôt dépasse les règles de relais : il part directement chez ${esc(service(plan.service))}.` : 'Envoi au réseau Bitcoin.'}</div></li>`}
    </ol></div>`;
}

function vVaults() {
  const vs = S.w.vaults.slice().sort((a, b) => b.i - a.i);
  const lbl = { requested: ['warn', 'à signer'], waiting: ['steel', 'adresse affichée'], incoming: ['warn', 'en attente'], protected: ['ok', 'protégé'], signed: ['warn', 'signé, non diffusé'], spending: ['warn', 'dépense en cours'], spent: ['', 'dépensé'], fresh: ['', 'vide'] };
  frame(`
    <h2>Coffres</h2>
    <p class="small">Chaque paiement reçu vit dans son propre coffre. Un coffre dépensé est fermé pour toujours.</p>
    ${vs.length ? `<ul class="list">${vs.map(v => {
      const [c, t] = lbl[v.status] || ['', v.status];
      const amount = v.funding ? v.funding.amount : 0;
      return `<li><button class="item" data-go="vault" data-arg="${v.i}">
        <span class="ic">${lattice(79, { on: v.status === 'protected', cls: 'mini' + (v.status === 'spent' ? ' dim' : ''), open: v.spend && v.spend.proofs ? v.spend.proofs.figures.revealed : [] })}</span>
        <span class="main"><span class="t">Coffre ${v.i}</span><span class="s mono">${short(v.address, 8)}</span></span>
        <span class="v">${amount ? amtTxt(amount) : ''}<span class="s"><span class="tag ${c}">${t}</span>${v.extra && v.extra.length ? ' <span class="tag bad">réutilisée</span>' : ''}</span></span>
      </button></li>`;
    }).join('')}</ul>` : '<div class="empty">Aucun coffre utilisé.</div>'}`);
}

async function vVault() {
  let v;
  try { v = await api('/api/vault/' + S.arg); } catch (e) { toast(e.message, true); return go('vaults'); }
  const sp = v.spend, pr = sp && sp.proofs, f = v.figures;
  const ck = pr ? pr.checks : {};
  const mark = c => !c ? ['na', '·'] : c.ok === true ? ['ok', '✓'] : c.ok === null ? ['na', '–'] : ['no', '✗'];
  const proof = (key, t) => { const [cl, m] = mark(ck[key]); return `<li class="${cl}"><span class="m">${m}</span><span>${t}${ck[key] ? `<small>${esc(fr(ck[key].detail))}</small>` : ''}</span></li>`; };
  frame(`
    <h2>Coffre ${v.i}</h2>
    ${lattice(f.commitments, { on: v.status === 'protected', open: pr ? pr.figures.revealed : [], cols: 10, cls: v.status === 'spent' ? 'dim' : '' })}
    <p class="small" style="margin-top:10px">${pr ? `Les ${pr.figures.revealed.length} cases claires sont les engagements ouverts par la dépense. Les ${f.commitments - pr.figures.revealed.length} autres restent secrets.` : `${f.commitments} engagements de hachage, aucun révélé.`}</p>
    <div class="panel"><dl class="kv">
      <dt>État</dt><dd>${esc(statusTxt(v.status))}</dd>
      <dt>Niveau</dt><dd>${v.level} bits</dd>
      <dt>Adresse</dt><dd class="mono">${esc(v.address)}</dd>
      ${v.funding ? `<dt>Reçu</dt><dd>${amtTxt(v.funding.amount)}<br><span class="small">${confTxt(v.funding.confs)}</span></dd>
      <dt>Transaction reçue</dt><dd class="mono"><button class="link" data-copy="${esc(v.funding.txid)}">${esc(short(v.funding.txid, 10))}</button></dd>` : ''}
      ${sp ? `<dt>Dépense</dt><dd class="mono"><button class="link" data-copy="${esc(sp.txid)}">${esc(short(sp.txid, 10))}</button><br><span class="small">${sp.onchain ? confTxt(sp.confs) : 'pas encore vue par le nœud'}</span></dd>
      ${(sp.to || []).map(d => `<dt>Payé</dt><dd>${amtTxt(d.amount)}<br><span class="small mono">${esc(short(d.address, 8))}</span></dd>`).join('')}
      ${sp.change ? `<dt>Monnaie</dt><dd>${amtTxt(sp.change.amount)}<br><span class="small">vers le coffre ${sp.change.i}</span></dd>` : ''}
      <dt>Frais</dt><dd>${grp(sp.fee)} sats</dd>` : ''}
    </dl></div>
    ${v.extra && v.extra.length ? `<div class="panel warn"><h3>Adresse payée ${v.extra.length + 1} fois</h3><p class="small" style="margin:0">${v.extra.map(e => amtTxt(e.amount)).join(', ')} : bloqué${v.extra.length > 1 ? 's' : ''}. Le dépenser exigerait une seconde signature qui révèlerait d’autres secrets du coffre, ce que le wallet refuse.</p></div>` : ''}
    <h2>Preuves</h2>
    <div class="panel"><dl class="kv">
      <dt>Engagements</dt><dd>${f.commitments} HASH160 (160 bits)</dd>
      <dt>Positions, épinglées</dt><dd>${f.positions}, ${f.pins}</dd>
      <dt>Script</dt><dd>${grp(f.script_bytes)} octets, ${f.ops} opérations</dd>
      <dt>Signataire</dt><dd>${pow2(f.signer_log2)} essais en moyenne</dd>
      <dt>Faussaire</dt><dd>≤ ${pow2(pr ? pr.figures.forgery_log2 : f.forgery_log2)} par essai</dd>
      ${pr ? `<dt>Essais réels</dt><dd>${grp(pr.figures.tries)} en ${dur(pr.figures.seconds)}</dd>
      <dt>Arrangements laissés</dt><dd>${pr.figures.arrangements_left} sur ${pr.figures.cutoff} permis</dd>
      <dt>Taille</dt><dd>${grp(pr.figures.vsize)} vB</dd>` : ''}
    </dl>
    ${pr ? `<ul class="proof">${proof('model', 'Script rejoué par le modèle d’Espresso')}${proof('relay', 'Règles de relais P2WSH')}${proof('consensus', 'Consensus Bitcoin Core')}${proof('tamper', 'Signature refusée sur une transaction modifiée')}${proof('node', 'Accepté par ton nœud')}</ul>` : ''}
    </div>
    ${sp && sp.onchain && !sp.confs && sp.change && v.status === 'spending' ? `<button class="btn primary wide" id="bump" style="margin-bottom:12px">Accélérer cet envoi</button>` : ''}
    ${v.status === 'signed' && sp && !sp.revealed ? `<div class="row"><button class="btn" id="rebc">Diffuser cette dépense</button><button class="btn danger" id="discard">Oublier (jamais diffusée)</button></div>` : ''}
    ${v.status === 'signed' && sp && sp.revealed ? `<button class="btn wide" id="rebc">Diffuser à nouveau la même transaction</button>` : ''}
    ${S.w.network === 'main' ? `<p class="small" style="margin-top:16px">Voir sur mempool.space (ouvre un site externe) : ${v.funding ? `<a href="https://mempool.space/tx/${esc(v.funding.txid)}" target="_blank" rel="noopener noreferrer">réception</a>` : ''}${sp ? `, <a href="https://mempool.space/tx/${esc(sp.txid)}" target="_blank" rel="noopener noreferrer">dépense</a>` : ''}</p>` : ''}
    ${v.too_small ? '<div class="panel warn"><p class="small" style="margin:0">Ce coffre contient moins que les frais de sa propre dépense : il ne peut pas être dépensé.</p></div>' : ''}
    <details class="small" style="margin-top:16px"><summary>Script complet</summary><p class="mono" style="margin-top:8px">${esc(v.script)}</p></details>`,
    { back: 'vaults', title: `Coffre ${v.i}` });
  const bp = document.getElementById('bump');
  if (bp) bp.onclick = () => bumpSheet(v.i);
  const rb = document.getElementById('rebc');
  if (rb) rb.onclick = async () => { try { await api('/api/rebroadcast', { vault: v.i }); toast('Diffusée'); refresh(); } catch (e) { toast(e.message, true); } };
  const dc = document.getElementById('discard');
  if (dc) dc.onclick = async () => { try { await api('/api/discard', { vault: v.i }); toast('Dépense oubliée'); vVault(); } catch (e) { toast(e.message, true); } };
}

function statusTxt(s) {
  return { waiting: 'adresse affichée, en attente de paiement', incoming: 'paiement reçu, en attente de confirmation', protected: 'protégé, prêt à dépenser',
    signed: 'dépense signée, pas encore vue par le réseau', spending: 'dépense en attente de confirmation', spent: 'dépensé', fresh: 'vide',
    requested: 'en attente de signature hors ligne' }[s] || s;
}

function vSettings() {
  const w = S.w;
  const fee = w.settings.fee;
  frame(`
    <h2>Réglages</h2>
    <div class="field"><span>Frais par défaut</span><div class="seg">
      ${[['eco', 'Économique'], ['normal', 'Normal'], ['rapide', 'Rapide']].map(([k, l]) => `<button data-setfee="${k}" aria-pressed="${fee === k}"><b>${l}</b></button>`).join('')}
    </div></div>
    <div class="panel"><dl class="kv">
      <dt>Réseau</dt><dd>${esc(w.network)}</dd>
      <dt>Niveau des coffres</dt><dd>${w.level} bits</dd>
      <dt>Nœud</dt><dd>${w.node ? `bloc ${grp(w.node.blocks)}` : '—'}</dd>
      <dt>Calcul</dt><dd>${esc(w.solver || 'aucun')}${w.bench ? `<br><span class="small">${(w.bench.rate / 1e6).toFixed(1).replace('.', ',')} M essais/s</span>` : ''}</dd>
      <dt>Vérificateur de consensus</dt><dd>${w.verifier ? 'installé' : '<span style="color:var(--signal)">absent</span>'}</dd>
      <dt>Coffres prêts</dt><dd>${w.fresh_left}</dd>
    </dl></div>
    <div class="row">${w.mode === 'watch' ? `<button class="btn" id="pack">${I.file} Importer un paquet d’adresses</button>`
      : `<button class="btn" id="bench">Mesurer la vitesse</button><button class="btn" id="reveal">Afficher mes 24 mots</button>`}</div>
    <button class="btn wide" data-go="audit" style="margin-top:10px">Audit quantique de mes autres wallets</button>
    ${notifyForm(w.notify)}
    <div class="panel note" style="margin-top:22px"><h3>À propos</h3>
      <p class="small">Ristretto ${esc(S.status.version)} s’appuie sur PQSB d’Espresso Systems (logiciel expérimental, non audité). Ta phrase secrète est chiffrée avec scrypt et AES-256-GCM. Ton nœud ne connaît que tes adresses, jamais tes secrets.</p>
      <p class="small" style="margin:0">Une dépense PQSB ne peut pas être accélérée. En cas de perte de cet Umbrel, tes 24 mots et le niveau ${w.level} suffisent pour tout retrouver.</p></div>`,
    { back: 'home', title: 'Réglages' });
  document.querySelectorAll('[data-setfee]').forEach(b => b.onclick = async () => { await api('/api/settings', { fee: b.dataset.setfee }); await refresh(); });
  bindNotify();
  const pk = document.getElementById('pack');
  if (pk) pk.onclick = () => pickJSON(async pack => { const r = await api('/api/watch/pack', { pack }); toast(`${r.added} adresse(s) ajoutée(s)`); refresh(); });
  if (w.mode === 'watch') return;
  document.getElementById('bench').onclick = async e => { e.target.disabled = true; e.target.innerHTML = '<span class="spin"></span> Mesure…'; try { await api('/api/benchmark', {}); await refresh(); toast('Vitesse mesurée'); } catch (x) { toast(x.message, true); } render(); };
  document.getElementById('reveal').onclick = () => sheet(`
    <h2>Afficher la phrase secrète</h2><p class="small">Vérifie que personne ne regarde ton écran.</p>
    <form id="sf"><label class="field"><span>Mot de passe</span><input class="input" type="password" name="password" autocomplete="current-password" required></label>
    <p class="err" id="err"></p><button class="btn primary wide">Afficher</button></form>`, box => form('sf', async d => {
      const r = await api('/api/reveal', d);
      box.innerHTML = `<h2>Tes 24 mots</h2><ol class="words">${r.words.map(x => `<li>${esc(x)}</li>`).join('')}</ol><button class="btn wide" data-close>Fermer</button>`;
    }, 'Déchiffrement…'));
}

// ------------------------------------------------------------------ files
function download(name, data, type = 'application/json') {
  const body = typeof data === 'string' || data instanceof Uint8Array ? data : JSON.stringify(data, null, 1);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([body], { type }));
  a.download = name;
  document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}

function pickFile(accept, fn) {
  const i = document.createElement('input');
  i.type = 'file'; i.accept = accept; i.style.display = 'none';
  i.onchange = async () => {
    const f = i.files[0]; i.remove();
    if (!f) return;
    const err = document.getElementById('err');
    if (err) err.textContent = '';
    try { await fn(f); } catch (e) { if (err) err.textContent = e.message; else toast(e.message, true); }
  };
  document.body.appendChild(i); i.click();
}

function pickJSON(fn) {
  pickFile('.json,application/json', async f => {
    let d;
    try { d = JSON.parse(await f.text()); } catch (e) { throw new Error('ce fichier n’est pas un fichier Ristretto (JSON illisible)'); }
    await fn(d);
  });
}

async function psbtOf(f) {
  const b = new Uint8Array(await f.arrayBuffer());
  if (b[0] === 0x70 && b[1] === 0x73 && b[2] === 0x62 && b[3] === 0x74 && b[4] === 0xff) {     // "psbt\xff": binary
    let s = ''; for (let k = 0; k < b.length; k++) s += String.fromCharCode(b[k]);
    return btoa(s);
  }
  return new TextDecoder().decode(b).trim();
}

function b64bytes(b64) { const s = atob(b64); const u = new Uint8Array(s.length); for (let k = 0; k < s.length; k++) u[k] = s.charCodeAt(k); return u; }

const NETS = [['main', 'mainnet'], ['test', 'testnet'], ['signet', 'signet'], ['regtest', 'regtest']];
function netSelect() {
  return `<label class="field"><span>Réseau Bitcoin (le même que ton Umbrel)</span>
    <select class="input" name="network">${NETS.map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></label>`;
}

function feeChoice(name = 'fee') {
  const f = S.fees || {};
  return `<div class="seg" role="radiogroup">${[['eco', 'Économique'], ['normal', 'Normal'], ['rapide', 'Rapide']].map(([k, l]) =>
    `<button type="button" data-pick="${k}" aria-pressed="${(S.feePick || 'rapide') === k}"><b>${l}</b><small>${f[k] ? f[k].toFixed(1).replace('.', ',') + ' sat/vB' : '…'}</small></button>`).join('')}</div>
    <label class="field" style="margin-top:12px"><span>Ou un taux précis, en sat/vB</span><input class="input" name="${name}" inputmode="decimal" placeholder="ex. 12"></label>`;
}
function feeFrom(d) {
  const c = (d.fee || '').trim().replace(',', '.');
  if (c) { const x = +c; if (!isFinite(x) || x < 1) throw new Error('taux de frais : 1 sat/vB minimum'); return x; }
  const f = S.fees || {}; return f[S.feePick || 'rapide'] || null;
}
function fillFees(box) {
  const paint = f => (box || document).querySelectorAll('[data-pick]').forEach(b => {
    const sm = b.querySelector('small'), k = b.dataset.pick;
    if (sm && f[k]) sm.textContent = f[k].toFixed(1).replace('.', ',') + ' sat/vB';
  });
  if (S.fees) return paint(S.fees);
  api('/api/fees').then(f => { S.fees = f; paint(f); }).catch(() => {});
}
function bindFeeChoice(box) {
  fillFees(box);
  (box || document).querySelectorAll('[data-pick]').forEach(b => b.onclick = () => {
    S.feePick = b.dataset.pick;
    (box || document).querySelectorAll('[data-pick]').forEach(x => x.setAttribute('aria-pressed', x === b));
  });
}

// ------------------------------------------------------------------ QR codes: the camera live (HTTPS), or a photo (anywhere)
function bip21(text) {
  let t = String(text || '').trim();
  const m = /^bitcoin:([^?]*)(\?.*)?$/i.exec(t);
  let amount = null;
  if (m) {
    t = m[1];
    const q = new URLSearchParams((m[2] || '').slice(1));
    const a = q.get('amount');
    if (a && /^\d+(\.\d{1,8})?$/.test(a)) amount = Math.round(parseFloat(a) * 1e8);
  }
  if (/^(BC1|TB1|BCRT1)[A-Z0-9]+$/.test(t)) t = t.toLowerCase();       // bech32 is written in capitals in QR codes
  return { to: t, amount };
}

let jsqrLoading;
function loadJsQR() {
  if (window.jsQR) return Promise.resolve();
  return jsqrLoading = jsqrLoading || new Promise((ok, bad) => {
    const s = document.createElement('script'); s.src = 'vendor/jsQR.js'; s.onload = ok; s.onerror = () => bad(new Error('lecteur QR indisponible'));
    document.head.appendChild(s);
  });
}

async function decodeQR(src, w, h) {
  if ('BarcodeDetector' in window) {
    try {
      const r = await new BarcodeDetector({ formats: ['qr_code'] }).detect(src);
      return r.length ? r[0].rawValue : null;
    } catch (e) { /* the formats this browser lacks: jsQR reads it */ }
  }
  await loadJsQR();
  const c = decodeQR.canvas = decodeQR.canvas || document.createElement('canvas');
  const k = Math.min(1, 1000 / Math.max(w, h));
  c.width = Math.round(w * k); c.height = Math.round(h * k);
  const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(src, 0, 0, c.width, c.height);
  const r = window.jsQR(g.getImageData(0, 0, c.width, c.height).data, c.width, c.height, { inversionAttempts: 'attemptBoth' });
  return r ? r.data : null;
}

function scanSheet(onText) {
  const live = window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia;
  sheet(`<h2>Scanner un QR code</h2>
    ${live ? '<div class="scanner"><video id="cam" playsinline muted></video><i class="frame" aria-hidden="true"></i></div><p class="small" id="scanmsg">Place le QR code dans le cadre.</p>'
      : '<p class="small">Prends le QR code en photo : il est lu ici, sur ton Umbrel, sans quitter la page. Pour scanner en direct, ouvre Ristretto en HTTPS (voir le guide, section Tailscale).</p>'}
    <label class="btn wide${live ? '' : ' primary'}" style="margin-top:8px">${I.qr} ${live ? 'Ou choisir une photo' : 'Prendre une photo du QR code'}
      <input type="file" accept="image/*" capture="environment" id="snap" hidden></label>
    <p class="err" id="err"></p>
    <button class="btn ghost wide" data-close style="margin-top:8px">Fermer</button>`, box => {
    let stream = null, stop = false;
    const done = t => { stop = true; if (stream) stream.getTracks().forEach(x => x.stop()); const s = box.closest('.sheet'); if (s) s.remove(); onText(t); };
    const sh = box.closest('.sheet');
    new MutationObserver((_, o) => { if (!document.body.contains(sh)) { stop = true; if (stream) stream.getTracks().forEach(x => x.stop()); o.disconnect(); } })
      .observe(document.body, { childList: true });
    box.querySelector('#snap').onchange = async e => {
      const f = e.target.files[0]; if (!f) return;
      try {
        const img = await createImageBitmap(f);
        const t = await decodeQR(img, img.width, img.height);
        if (t) done(t); else box.querySelector('#err').textContent = 'Aucun QR code lisible sur cette photo : rapproche-toi et évite les reflets.';
      } catch (x) { box.querySelector('#err').textContent = x.message; }
    };
    if (!live) return;
    const v = box.querySelector('#cam');
    navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false }).then(s => {
      stream = s; v.srcObject = s; v.play();
      const loop = async () => {
        if (stop) return;
        if (v.readyState >= 2) {
          try { const t = await decodeQR(v, v.videoWidth, v.videoHeight); if (t) return done(t); } catch (x) { /* next frame */ }
        }
        setTimeout(loop, 180);
      };
      loop();
    }).catch(() => { box.querySelector('#scanmsg').textContent = 'Caméra refusée ou absente : prends plutôt une photo.'; });
  });
}

// ------------------------------------------------------------------ the 124-bit vault
const SAFE = { depositing: ['warn', 'dépôt remis au mineur'], incoming: ['warn', 'dépôt en attente'], protected: ['ok', 'protégé'],
  signed: ['warn', 'retrait signé, remis au mineur'], spending: ['warn', 'retrait en attente'], spent: ['', 'retiré'], empty: ['', 'vide'] };

function service(u) {
  if (!u || !u.startsWith('http')) return u || 'Slipstream';
  const host = u.replace(/^https?:\/\//, '').replace(/\/.*$/, '');
  return host === 'slipstream.mara.com' ? 'MARA Slipstream' : host;
}

function vSafe() {
  const w = S.w, h = S.safe;
  if (w.mode !== 'hot') {
    frame(`<h2>Coffre 124 bits</h2><div class="panel note"><p class="small" style="margin:0">Le coffre 124 bits se signe sur un wallet qui garde sa phrase (pas en lecture seule ni sur le signataire hors ligne).</p></div>`, { back: 'home', title: 'Coffre 124 bits' });
    return;
  }
  if (!h) {
    frame('<p class="small" style="padding:40px 0"><span class="spin"></span> Lecture du coffre…</p>', { back: 'home', title: 'Coffre 124 bits' });
    api('/api/vault124').then(x => { S.safe = x; if (S.view === 'safe') render(); }).catch(e => toast(e.message, true));
    return;
  }
  const f = h.figures || {};
  const protectedV = w.vaults.filter(v => v.status === 'protected');
  const maxV = Math.max(0, ...protectedV.map(v => v.funding.amount));
  const busy = S.job && S.job.state === 'running';
  frame(`
    <section class="safe-hero">
      <div class="dial big">${I.safe}</div>
      <div class="amount small-amount">${amtTxt(h.balance.safe)}</div>
      ${h.balance.incoming ? `<div class="pending">plus ${amtTxt(h.balance.incoming)} en route vers le coffre</div>` : ''}
    </section>
    <div class="panel">
      <h3>Pourquoi ce coffre</h3>
      <p class="small">Tes coffres habituels donnent à un faussaire au plus ${pow2(-w.level)} de chance par essai. Celui-ci descend à ${pow2(-124)} : de quoi garder une épargne des années, même face à de très gros calculateurs.</p>
      <p class="small" style="margin:0">En échange, son script (${f.script_bytes ? grp(f.script_bytes) : '≈ 10 000'} octets) est trop gros pour les règles de relais habituelles. Dépôt et retrait passent directement par un mineur, ${esc(service(h.service))}, et attendent un de ses blocs (souvent quelques heures). Les frais sont plus élevés${h.deposit_vbytes ? ` : un dépôt pèse environ ${grp(h.deposit_vbytes)} vB` : ''}.</p>
    </div>
    ${!h.enabled ? `<div class="panel"><h3>Activer</h3><p class="small">Le coffre se calcule depuis ta phrase de 24 mots : elle le sauvegarde aussi. Ton mot de passe sert à le préparer.</p>
      <form id="en"><label class="field"><span>Mot de passe du wallet</span><input class="input" type="password" name="password" autocomplete="current-password" required></label>
      <p class="err"></p><button class="btn primary wide">Préparer le coffre 124 bits</button></form></div>` : ''}
    ${h.items.length ? `<ul class="list">${h.items.map(x => {
      const [c, t] = SAFE[x.status] || ['', x.status];
      const a = x.funding ? x.funding.amount : x.pending ? x.pending.amount : 0;
      return `<li><button class="item" data-safe="${x.i}">
        <span class="ic safe">${I.safe}</span>
        <span class="main"><span class="t">Coffre 124 bits n°${x.i + 1}</span><span class="s">${x.funding ? when(x.funding.time) : x.pending ? when(x.pending.at) : ''}</span></span>
        <span class="v">${a ? amtTxt(a) : ''}<span class="s"><span class="tag ${c}">${t}</span>${x.extra && x.extra.length ? ' <span class="tag bad">payé deux fois</span>' : ''}</span></span>
      </button></li>`;
    }).join('')}</ul>` : ''}
    ${h.enabled ? `<div class="actions">
      <button class="btn primary" id="dep" ${!protectedV.length || busy ? 'disabled' : ''}>${I.in} Déposer</button>
      <button class="btn" id="wd" ${!h.items.some(x => x.status === 'protected') || busy ? 'disabled' : ''}>${I.out} Retirer</button>
    </div>
    ${!protectedV.length ? '<p class="small">Il faut d’abord un coffre habituel confirmé : le dépôt vient de lui.</p>' : `<p class="small">Un dépôt vient d’un seul de tes coffres (le plus gros contient ${amtTxt(maxV)}). Un retrait vide toujours un coffre 124 bits en entier.</p>`}` : ''}
    <details class="small" style="margin-top:16px"><summary>Preuves du coffre</summary>
      <div class="panel" style="margin-top:8px"><dl class="kv">
        <dt>Verrou</dt><dd>PQSB Legacy, 4 composantes</dd>
        <dt>Faussaire</dt><dd>≤ ${pow2(-(f.forgery_log2 || 124))} par essai</dd>
        <dt>Signataire</dt><dd>${pow2(f.signer_log2 || 28.71)} essais en moyenne${h.rate ? `, ${approx(Math.pow(2, f.signer_log2 || 28.71) / h.rate)} ici` : ''}</dd>
        <dt>Longueurs</dt><dd>${(f.lengths || []).join(', ')} octets</dd>
        <dt>Liste secrète</dt><dd>${f.list || ''} entrées, ${(f.opens || []).join(' + ')} ouvertes</dd>
        <dt>Script</dt><dd>${f.script_bytes ? grp(f.script_bytes) : ''} octets, ${f.ops || ''} opérations</dd>
      </dl></div></details>`, { back: 'home', title: 'Coffre 124 bits' });
  form('en', async d => { S.safe = await api('/api/vault124/enable', { password: d.password }); toast('Coffre 124 bits prêt'); render(); }, 'Préparation…');
  const dep = document.getElementById('dep');
  if (dep) dep.onclick = () => depositSheet(maxV);
  const wd = document.getElementById('wd');
  if (wd) wd.onclick = () => withdrawSheet(h.items.find(x => x.status === 'protected'));
  document.querySelectorAll('[data-safe]').forEach(b => b.onclick = () => safeSheet(h.items.find(x => x.i === +b.dataset.safe)));
}

async function depositSheet(maxV) {
  if (!S.fees) { try { S.fees = await api('/api/fees'); } catch (e) { /* the precise rate stays possible */ } }
  S.feePick = 'normal';
  sheet(`<h2>Déposer au coffre 124 bits</h2>
    <form id="df">
      <label class="field"><span>Montant en ${S.unit === 'sats' ? 'sats' : 'BTC'}</span>
        <input class="input" name="amount" inputmode="decimal" placeholder="${S.unit === 'sats' ? '500000' : '0,005'}"></label>
      <label class="check"><input type="checkbox" name="whole"> Tout le plus gros coffre (${amtTxt(maxV)}, frais déduits)</label>
      ${feeChoice()}
      <p class="small">Le mineur demande au moins le taux du moment. Un dépôt ne peut pas être accéléré.</p>
      <p class="err" id="err"></p><button class="btn primary wide">Calculer le dépôt</button></form>`, box => {
    bindFeeChoice(box);
    form('df', async d => {
      let amount = null;
      if (!d.whole) {
        const t = (d.amount || '').replace(/\s/g, '').replace(',', '.');
        if (!t) throw new Error('indique un montant');
        amount = S.unit === 'sats' ? Math.round(+t) : Math.round(+t * 1e8);
        if (!isFinite(amount) || amount <= 0) throw new Error('montant invalide');
      }
      S.plan = await api('/api/vault124/deposit', { amount, whole: !!d.whole, feerate: feeFrom(d) });
      box.closest('.sheet').remove(); go('recap');
    }, 'Calcul…');
  });
}

async function withdrawSheet(x) {
  if (!x) return;
  if (!S.fees) { try { S.fees = await api('/api/fees'); } catch (e) { /* the precise rate stays possible */ } }
  S.feePick = 'normal';
  sheet(`<h2>Retirer le coffre n°${x.i + 1}</h2>
    <p class="small">${amtTxt(x.funding.amount)}, en entier, moins les frais (environ ${grp(x.spend_base)} octets).</p>
    <form id="wf">
      <label class="field"><span>Adresse du destinataire</span>
        <div class="inwrap"><input class="input mono" name="to" spellcheck="false" autocapitalize="none" placeholder="vide : retour dans ce wallet">
        <button type="button" class="inbtn scan solo" id="wscan" aria-label="Scanner un QR code">${I.qr}</button></div></label>
      ${feeChoice()}
      <p class="err" id="err"></p><button class="btn primary wide">Calculer le retrait</button></form>`, box => {
    bindFeeChoice(box);
    box.querySelector('#wscan').onclick = () => scanSheet(t => { box.querySelector('input[name=to]').value = bip21(t).to; });
    form('wf', async d => {
      S.plan = await api('/api/vault124/withdraw', { i: x.i, to: (d.to || '').trim(), feerate: feeFrom(d) });
      box.closest('.sheet').remove(); go('recap');
    }, 'Calcul…');
  });
}

function safeSheet(x) {
  if (!x) return;
  const sp = x.spend, pr = sp && sp.proofs, ck = pr ? pr.checks : {};
  const mark = c => !c ? ['na', '·'] : c.ok === true ? ['ok', '✓'] : c.ok === null ? ['na', '–'] : ['no', '✗'];
  const proof = (key, t) => { const [cl, m] = mark(ck[key]); return `<li class="${cl}"><span class="m">${m}</span><span>${t}${ck[key] ? `<small>${esc(fr(ck[key].detail))}</small>` : ''}</span></li>`; };
  const retry = x.status === 'depositing' ? 'deposit' : x.status === 'signed' ? 'spend' : null;
  sheet(`<h2>Coffre 124 bits n°${x.i + 1}</h2>
    <dl class="kv">
      <dt>État</dt><dd>${esc((SAFE[x.status] || ['', x.status])[1])}</dd>
      ${x.funding ? `<dt>Déposé</dt><dd>${amtTxt(x.funding.amount)}<br><span class="small">${confTxt(x.funding.confs)}</span></dd>
      <dt>Dépôt</dt><dd class="mono"><button class="link" data-copy="${esc(x.funding.txid)}">${esc(short(x.funding.txid, 10))}</button></dd>` : ''}
      ${x.pending ? `<dt>Dépôt remis</dt><dd>${amtTxt(x.pending.amount)}<br><span class="small mono">${esc(short(x.pending.txid, 10))}</span></dd>` : ''}
      ${sp ? `<dt>Retrait</dt><dd class="mono"><button class="link" data-copy="${esc(sp.txid)}">${esc(short(sp.txid, 10))}</button><br><span class="small">${sp.onchain ? confTxt(sp.confs) : 'remis au mineur, pas encore dans un bloc'}</span></dd>
      ${(sp.to || []).map(d => `<dt>Payé</dt><dd>${amtTxt(d.amount)}<br><span class="small mono">${d.i != null ? `coffre ${d.i} de ce wallet` : esc(short(d.address, 8))}</span></dd>`).join('')}
      <dt>Frais</dt><dd>${grp(sp.fee)} sats</dd>` : ''}
      <dt>Empreinte du script</dt><dd class="mono small">${esc(short(x.script_sha256, 10))}</dd>
    </dl>
    ${pr ? `<ul class="proof">${proof('model', 'Script rejoué par le modèle d’Espresso')}${proof('consensus', 'Consensus Bitcoin Core')}${proof('tamper', 'Signature refusée sur une transaction modifiée')}${proof('relay', 'Hors règles de relais')}${proof('node', 'Test de ton nœud')}</ul>
      <p class="small">${grp(pr.figures.tries)} essais en ${dur(pr.figures.seconds)} (${esc(pr.figures.solver)}), ${grp(pr.figures.vsize)} octets.</p>` : ''}
    ${sp && sp.submit_error ? `<p class="err">${esc(sp.submit_error)}</p>` : ''}
    ${retry ? `<div class="row"><button class="btn" id="resub">Renvoyer au mineur</button><button class="btn" id="raw">Copier la transaction</button></div>
      <p class="small">La même transaction, jamais une autre : renvoyer ne révèle rien de plus. « Copier » te permet de la soumettre toi-même.</p>` : ''}
    <button class="btn ghost wide" data-close style="margin-top:8px">Fermer</button>`, box => {
    const rs = box.querySelector('#resub');
    if (rs) rs.onclick = async () => { try { await api('/api/vault124/resubmit', { i: x.i, which: retry }); toast('Renvoyée au mineur'); } catch (e) { toast(e.message, true); } };
    const rw = box.querySelector('#raw');
    if (rw) rw.onclick = async () => { try { copy((await api(`/api/vault124/tx/${retry}/${x.i}`)).hex); } catch (e) { toast(e.message, true); } };
  });
}

function vRecap124(p) {
  const dep = p.kind === 'legacy-fund';
  const rate = S.w.bench && S.w.bench.rate;
  const leg = p.legs[0];
  frame(`
    <h2>${dep ? 'Vérifie le dépôt' : 'Vérifie le retrait'}</h2>
    <div class="panel"><dl class="kv">
      <dt>${dep ? 'Vers' : 'Destinataire'}</dt><dd${dep ? '' : ' class="mono"'}>${dep ? `Coffre 124 bits n°${p.legacy + 1}` : p.dest_vault != null ? `un coffre de ce wallet (n°${p.dest_vault})` : esc(p.to)}</dd>
      <dt>Montant</dt><dd><b>${amtTxt(p.amount)}</b>${eur(p.amount) ? `<br><span class="small">${eur(p.amount)}</span>` : ''}</dd>
      <dt>Frais</dt><dd>${grp(p.fee)} sats<br><span class="small">${p.feerate.toFixed(1).replace('.', ',')} sat/vB, ${grp(leg.vsize)} ${dep ? 'vB' : 'octets'}</span></dd>
      ${dep && leg.change ? `<dt>Monnaie</dt><dd>${amtTxt(leg.change)}<br><span class="small">vers un nouveau coffre protégé</span></dd>` : ''}
      ${dep ? `<dt>Depuis</dt><dd>Coffre ${leg.vault}</dd>` : ''}
      <dt>Calcul de signature</dt><dd>${dep ? (rate ? approx(p.expected_tries / rate) : 'à mesurer') : p.eta ? approx(p.eta) : `${pow2(Math.log2(p.expected_tries).toFixed(1))} essais`}</dd>
      <dt>Remis à</dt><dd>${esc(service(p.service))}</dd>
    </dl></div>
    <div class="panel note"><p class="small" style="margin:0">${dep
      ? `Le retrait plus tard coûtera environ ${grp(p.withdraw_bytes)} octets de frais. La transaction sort des règles de relais : ton nœud ne la diffusera pas, le mineur la mettra dans un de ses blocs.`
      : 'Le coffre est vidé en entier. Une fois remise au mineur, cette signature est définitive : le coffre ne signera jamais une autre transaction.'}</p></div>
    ${signForm(p)}`, { back: 'safe', title: dep ? 'Dépôt' : 'Retrait' });
  bindSign(p);
}

function legHtml124(L, plan) {
  const at = STEP.indexOf(L.step);
  const failed = S.job.state !== 'running' && L.step !== 'sent' && L.step !== 'queued';
  const cls = i => at > i || L.step === 'sent' ? 'done' : at === i ? (failed ? 'fail' : 'now') : '';
  const ck = L.checks || {};
  const mark = c => !c ? ['na', '·'] : c.ok === true ? ['ok', '✓'] : c.ok === null ? ['na', '–'] : ['no', '✗'];
  const proof = (key, t) => { const [cl, m] = mark(ck[key]); return `<li class="${cl}"><span class="m">${m}</span><span>${t}${ck[key] ? `<small>${esc(fr(ck[key].detail))}</small>` : ''}</span></li>`; };
  const el = S.job.started ? Date.now() / 1000 - S.job.started : 0;
  return `<div class="panel"><ol class="steps">
      <li class="${cls(0)}"><div class="t">Préparation</div><div class="d">Le coffre 124 bits est redérivé de ta phrase et comparé à son script.</div></li>
      <li class="${cls(1)}"><div class="t">Recherche de la signature</div>
        <div class="d">Une valeur pour chacune des 4 composantes, puis des sous-ensembles de la liste secrète.${L.solver ? ` Moteur : ${esc(L.solver)}.` : ''}${L.gpu_error ? ' Le moteur natif a échoué, le calcul continue en Python.' : ''}</div>
        ${L.step === 'search' ? `<div class="chance indet"><div></div></div><div class="small">${dur(el)} écoulé${plan.eta ? `, environ ${dur(plan.eta)} en moyenne` : ''}. C’est un tirage : ça peut finir plus tôt ou plus tard.</div>`
        : at > 1 ? `<div class="figs"><div><b>${grp(Math.round(L.tries / 1e6))} M</b><small>essais</small></div><div><b>${L.rate ? (L.rate / 1e6).toFixed(1).replace('.', ',') + ' M/s' : '…'}</b><small>vitesse</small></div><div><b>${dur(L.seconds)}</b><small>durée</small></div></div>` : ''}</li>
      <li class="${cls(2)}"><div class="t">Vérifications</div>
        ${at >= 2 ? `<ul class="proof">${proof('model', 'Script Legacy rejoué par le modèle d’Espresso')}${proof('consensus', 'Bibliothèque de consensus de Bitcoin Core')}${proof('tamper', 'Même signature sur une transaction modifiée')}${proof('relay', 'Règles de relais')}</ul>` : '<div class="d">Avant que quoi que ce soit ne quitte ton Umbrel.</div>'}</li>
      <li class="${cls(3)}"><div class="t">Test par ton nœud</div>${ck.node ? `<ul class="proof">${proof('node', 'testmempoolaccept')}</ul>` : '<div class="d">Seule une règle de relais doit refuser : rien d’autre.</div>'}</li>
      <li class="${cls(4)}"><div class="t">Remise au mineur</div><div class="d">${L.txid ? `<span class="mono">${esc(short(L.txid, 10))}</span> <button class="link" data-copy="${esc(L.txid)}">copier</button>` : `Directement chez ${esc(service(plan.service))}.`}</div></li>
    </ol></div>`;
}

// ------------------------------------------------------------------ speed-up
async function bumpSheet(i) {
  if (!S.fees) { try { S.fees = await api('/api/fees'); } catch (e) { /* the precise rate stays possible */ } }
  S.feePick = 'rapide';
  sheet(`<h2>Accélérer l’envoi</h2>
    <p class="small">La monnaie de cet envoi part vers un nouveau coffre avec des frais qui tirent les deux transactions. Choisis le taux visé pour l’ensemble.</p>
    <form id="bf">${feeChoice()}<p class="err" id="err"></p><button class="btn primary wide">Calculer</button></form>`, box => {
    bindFeeChoice(box);
    form('bf', async d => {
      S.plan = await api('/api/bump', { vault: i, feerate: feeFrom(d) });
      box.closest('.sheet').remove(); go('recap');
    }, 'Calcul…');
  });
}

// ------------------------------------------------------------------ read-only wallet: requests
function vRequests() {
  const rs = S.w.requests || [];
  frame(`
    <h2>Demandes de signature</h2>
    <p class="small">Chaque demande attend son fichier signé. Ses coffres sont réservés en attendant.</p>
    ${rs.length ? rs.map(r => `<div class="panel">
      <h3>${r.purpose === 'cpfp' ? 'Accélération' : `${amtTxt(r.legs.reduce((a, l) => a + l.amount, 0))} vers ${esc(short(r.to, 8))}`}</h3>
      <p class="small">${r.legs.length} transaction${r.legs.length > 1 ? 's' : ''}, coffre${r.legs.length > 1 ? 's' : ''} ${r.legs.map(l => l.vault).join(', ')}, préparée le ${when(r.created)}.</p>
      <button class="btn primary wide" data-import="${esc(r.id)}">${I.file} Importer le fichier signé</button>
      <div class="row" style="margin-top:8px"><button class="btn" data-redo="${esc(r.id)}">Exporter à nouveau</button>
      <button class="btn danger" data-drop="${esc(r.id)}">Annuler</button></div></div>`).join('')
      : '<div class="empty">Aucune demande en attente.</div>'}
    <p class="err" id="err"></p>
    ${S.imported ? importedHtml(S.imported) : ''}`, { back: 'home', title: 'Demandes' });
  app.querySelectorAll('[data-import]').forEach(b => b.onclick = () => pickJSON(async signed => {
    S.imported = await api('/api/watch/import', { signed });
    await refresh(); S.lastHtml = null; vRequests(); toast('Transaction diffusée');
  }));
  app.querySelectorAll('[data-redo]').forEach(b => b.onclick = async () => {
    const req = await api('/api/request/' + b.dataset.redo); download(`ristretto-demande-${req.id}.json`, req);
  });
  app.querySelectorAll('[data-drop]').forEach(b => b.onclick = () => sheet(`<h2>Annuler la demande ?</h2>
    <p class="small">Fais-le seulement si tu ne l’as jamais signée. Si elle l’a été, le signataire refusera toute autre transaction pour ces coffres : il faudra retrouver le fichier signé.</p>
    <div class="row"><button class="btn danger" id="yes">Annuler la demande</button><button class="btn" data-close>Garder</button></div>`, box => {
    box.querySelector('#yes').onclick = async () => { await api('/api/watch/cancel', { id: b.dataset.drop }); box.closest('.sheet').remove(); await refresh(); S.lastHtml = null; vRequests(); };
  }));
}

function importedHtml(r) {
  return `<h2>Dernier fichier importé</h2>${r.legs.map(l => `<div class="panel">
    <h3>Coffre ${l.vault} : ${l.broadcast ? 'diffusée' : 'refusée par le nœud'}</h3>
    <p class="small mono">${esc(short(l.txid, 12))} <button class="link" data-copy="${esc(l.txid)}">copier</button></p>
    <ul class="proof">${[['model', 'Script rejoué par le modèle d’Espresso, sur cet Umbrel'], ['relay', 'Règles de relais P2WSH'], ['consensus', 'Consensus Bitcoin Core'], ['tamper', 'Signature refusée sur une transaction modifiée'], ['node', 'Accepté par ton nœud']]
      .map(([k, t]) => { const c = l.checks[k]; const [cl, m] = !c ? ['na', '·'] : c.ok === true ? ['ok', '✓'] : c.ok === null ? ['na', '–'] : ['no', '✗'];
        return `<li class="${cl}"><span class="m">${m}</span><span>${t}${c ? `<small>${esc(fr(c.detail))}</small>` : ''}</span></li>`; }).join('')}</ul>
    ${l.reason ? `<p class="err">${esc(l.reason)}</p>` : ''}</div>`).join('')}`;
}

// ------------------------------------------------------------------ offline signer
function vSignerHome() {
  const w = S.w;
  frame(`
    <section class="hero"><div class="small">Empreinte du wallet</div><div class="amount mono-amount">${esc(w.fingerprint)}</div>
      <div class="fiat">${esc(w.network === 'main' ? 'mainnet' : w.network)}, niveau ${w.level} bits, ${w.vaults} coffres préparés</div></section>
    <div class="panel warn"><h3>Garde cet ordinateur hors ligne</h3><p class="small" style="margin:0">Il détient ta phrase secrète. Wi-Fi coupé, câble débranché : seuls des fichiers passent, sur une clé USB.</p></div>
    <div class="actions">
      <button class="btn primary" data-go="sign">${I.key} Signer une demande</button>
      <button class="btn" id="pack">${I.file} Exporter les adresses</button>
    </div>
    <p class="small">L’Umbrel affiche la même empreinte : c’est ainsi que tu vérifies que les deux parlent du même wallet.</p>
    <h2>Signatures</h2>
    ${w.signed.length ? `<ul class="list">${w.signed.map(x => `<li><div class="item" style="cursor:default">
      <span class="ic out">${I.out}</span>
      <span class="main"><span class="t">Coffre ${x.vault} vers ${esc(short(x.to, 6))}</span><span class="s">${when(x.at)}</span></span>
      <span class="v">${amtTxt(x.amount)}</span></div></li>`).join('')}</ul>` : '<div class="empty">Aucune signature pour l’instant.</div>'}`);
  document.getElementById('pack').onclick = async () => {
    const p = await api('/api/signer/pack'); download(`ristretto-adresses-${p.fingerprint}.json`, p); toast('Paquet d’adresses exporté');
  };
}

function vSign() {
  const r = S.inspect;
  if (!r) {
    frame(`<h2>Signer une demande</h2>
      <p class="lead">Choisis le fichier de demande exporté par ton Umbrel. Tout y est vérifié avant que tu donnes ton mot de passe.</p>
      <button class="btn primary wide" id="pick">${I.file} Choisir la demande</button><p class="err" id="err"></p>`, { title: 'Signer' });
    document.getElementById('pick').onclick = () => pickJSON(async req => {
      const sum = await api('/api/signer/inspect', { request: req });
      S.inspect = { req, sum }; S.lastHtml = null; vSign();
    });
    return;
  }
  const { req, sum } = r;
  frame(`<h2>Vérifie avant de signer</h2>
    <div class="panel"><dl class="kv">
      <dt>Destinataire</dt><dd class="mono">${esc(sum.to)}</dd>
      <dt>Montant</dt><dd><b>${amtTxt(sum.amount)}</b></dd>
      <dt>Frais</dt><dd>${grp(sum.fee)} sats</dd>
      <dt>Transactions</dt><dd>${sum.legs.length}</dd></dl></div>
    ${sum.warning ? `<div class="panel warn"><h3>Attention : ${esc(sum.warning)}</h3></div>` : ''}
    ${sum.legs.map(l => `<div class="panel note"><h3>${l.kind === 'cpfp' ? 'Accélération, coffre' : 'Coffre'} ${l.vault}${l.already ? ' (déjà signé : même transaction)' : ''}</h3>
      <p class="small" style="margin:0">Le coffre contient ${amtTxt(l.funding)}. ${l.kind === 'cpfp' ? `Tout part vers ton coffre ${esc(short(sum.to, 6))}` : `${amtTxt(l.amount)} au destinataire`}, ${grp(l.fee)} sats de frais (${String(l.feerate).replace('.', ',')} sat/vB)${l.change ? `, monnaie de ${amtTxt(l.change)} vers ton coffre ${l.change_vault}` : ''}.</p></div>`).join('')}
    <ul class="proof">
      <li class="ok"><span class="m">✓</span><span>Transaction de financement relue ici : identifiant, montant et adresse du coffre</span></li>
      <li class="ok"><span class="m">✓</span><span>Adresse affichée identique au script payé</span></li>
      <li class="ok"><span class="m">✓</span><span>Monnaie vers un coffre calculé ici, depuis ta phrase</span></li>
    </ul>
    <form id="f" style="margin-top:14px"><label class="field"><span>Mot de passe</span><input class="input" type="password" name="password" autocomplete="current-password" required></label>
      <p class="err" id="err"></p><button class="btn primary wide">Signer</button>
      <button type="button" class="btn ghost wide" id="other" style="margin-top:8px">Autre demande</button></form>`, { title: 'Signer' });
  document.getElementById('other').onclick = () => { S.inspect = null; S.lastHtml = null; vSign(); };
  form('f', async d => {
    const j = await api('/api/signer/sign', { request: req, password: d.password });
    S.job = j.job; S.inspect = null; go('signing');
  }, 'Déverrouillage…');
}

function vSignerSettings() {
  const w = S.w;
  frame(`<h2>Réglages</h2>
    <div class="panel"><dl class="kv">
      <dt>Réseau</dt><dd>${esc(w.network)}</dd><dt>Niveau</dt><dd>${w.level} bits</dd><dt>Empreinte</dt><dd class="mono">${esc(w.fingerprint)}</dd>
      <dt>Calcul</dt><dd>${esc(w.solver || 'aucun')}${w.bench ? `<br><span class="small">${(w.bench.rate / 1e6).toFixed(1).replace('.', ',')} M essais/s</span>` : ''}</dd>
      <dt>Vérificateur de consensus</dt><dd>${w.verifier ? 'installé' : '<span style="color:var(--signal)">absent</span>'}</dd></dl></div>
    <div class="row"><button class="btn" id="bench">Mesurer la vitesse</button><button class="btn" id="reveal">Afficher mes 24 mots</button></div>`, { title: 'Réglages' });
  document.getElementById('bench').onclick = async e => { e.target.disabled = true; try { await api('/api/benchmark', {}); await refresh(); toast('Vitesse mesurée'); } catch (x) { toast(x.message, true); } S.lastHtml = null; render(); };
  document.getElementById('reveal').onclick = revealSheet;
}

function revealSheet() {
  sheet(`<h2>Afficher la phrase secrète</h2><p class="small">Vérifie que personne ne regarde ton écran.</p>
    <form id="sf"><label class="field"><span>Mot de passe</span><input class="input" type="password" name="password" autocomplete="current-password" required></label>
    <p class="err" id="err"></p><button class="btn primary wide">Afficher</button></form>`, box => form('sf', async d => {
      const r = await api('/api/reveal', d);
      box.innerHTML = `<h2>Tes 24 mots</h2><ol class="words">${r.words.map(x => `<li>${esc(x)}</li>`).join('')}</ol><button class="btn wide" data-close>Fermer</button>`;
    }, 'Déchiffrement…'));
}

// ------------------------------------------------------------------ notifications
const EVENTS = [['receive', 'Paiement reçu'], ['confirm', 'Paiement confirmé'], ['signing', 'Signature terminée'], ['sent', 'Envoi confirmé'], ['stuck', 'Envoi bloqué'], ['audit', 'Audit terminé']];
function notifyForm(n) {
  n = n || {};
  const topic = S.topic || (S.topic = 'ristretto-' + Array.from(crypto.getRandomValues(new Uint8Array(6))).map(x => x.toString(16).padStart(2, '0')).join(''));
  return `<h2>Notifications</h2>
    <form id="nf" class="panel">
      <label class="field"><span>ntfy : adresse du sujet (app ntfy sur ton téléphone)</span>
        <input class="input mono" name="ntfy_url" value="${esc(n.ntfy_url || '')}" placeholder="https://ntfy.sh/${topic}" spellcheck="false" autocapitalize="none"></label>
      <label class="field"><span>Jeton ntfy (facultatif)</span><input class="input" name="ntfy_token" value="${esc(n.ntfy_token || '')}" autocomplete="off"></label>
      <label class="field"><span>Telegram : jeton du bot (facultatif)</span><input class="input" name="telegram_token" value="${esc(n.telegram_token || '')}" autocomplete="off"></label>
      <label class="field"><span>Telegram : identifiant de la conversation</span><input class="input" name="telegram_chat" value="${esc(n.telegram_chat || '')}" inputmode="numeric"></label>
      <label class="check" style="margin-bottom:12px"><input type="checkbox" name="hide_amounts" ${n.hide_amounts ? 'checked' : ''}><span>Masquer les montants (un sujet ntfy.sh est lisible par qui connaît son nom)</span></label>
      <div class="small" style="margin-bottom:6px">Prévenir quand :</div>
      ${EVENTS.map(([k, l]) => `<label class="check" style="margin-bottom:6px"><input type="checkbox" name="ev_${k}" ${!n.events || n.events[k] !== false ? 'checked' : ''}><span>${l}</span></label>`).join('')}
      <p class="err" id="nerr"></p>
      <div class="row" style="margin-top:10px"><button class="btn primary">Enregistrer</button><button type="button" class="btn" id="ntest">Envoyer un test</button></div>
      ${(n.last || []).length ? `<p class="small" style="margin:10px 0 0">Dernier envoi : ${n.last.slice(0, 2).map(x => `${esc(x.channel)} ${x.ok ? '✓' : '✗ ' + esc(x.detail)}`).join(', ')}</p>` : ''}
    </form>`;
}
function bindNotify() {
  const f = document.getElementById('nf');
  if (!f) return;
  const err = document.getElementById('nerr');
  const read = () => {
    const d = Object.fromEntries(new FormData(f));
    return { ntfy_url: d.ntfy_url || '', ntfy_token: d.ntfy_token || '', telegram_token: d.telegram_token || '', telegram_chat: d.telegram_chat || '',
      hide_amounts: !!d.hide_amounts, events: Object.fromEntries(EVENTS.map(([k]) => [k, !!d['ev_' + k]])) };
  };
  f.onsubmit = async e => { e.preventDefault(); err.textContent = ''; try { await api('/api/notify', { config: read() }); await refresh(); toast('Notifications enregistrées'); } catch (x) { err.textContent = x.message; } };
  document.getElementById('ntest').onclick = async () => {
    err.textContent = '';
    try { await api('/api/notify', { config: read() }); const r = await api('/api/notify/test', {}); const bad = r.results.filter(x => !x.ok);
      if (bad.length) err.textContent = bad.map(x => `${x.channel} : ${x.detail}`).join(' ; '); else toast('Notification envoyée'); }
    catch (x) { err.textContent = x.message; }
  };
}

// ------------------------------------------------------------------ quantum exposure audit
const KIND = { pk: 'P2PK', pkh: 'P2PKH', 'sh-wpkh': 'P2SH-P2WPKH', wpkh: 'P2WPKH', tr: 'Taproot', wsh: 'P2WSH', sh: 'P2SH', other: 'autre' };
async function vAudit() {
  let a = null;
  try { a = (await api('/api/audit')).audit; } catch (e) { /* none yet */ }
  S.audit = a;
  if (!a || S.auditNew) return auditForm();
  if (a.state === 'scanning' || a.state === 'rescanning') {
    frame(`<h2>Audit en cours</h2>
      <p class="lead">${a.state === 'scanning' ? 'Ton nœud parcourt toutes les pièces non dépensées de la blockchain.' : 'Ton nœud relit l’historique pour trouver les adresses déjà dépensées.'}</p>
      <div class="chance"><div style="width:${Math.round((a.progress || 0) * 100)}%"></div></div>
      <p class="small">${Math.round((a.progress || 0) * 100)} %${a.state === 'rescanning' ? ', ça peut prendre longtemps sur mainnet' : ''}</p>
      <button class="btn danger wide" id="stop">Arrêter</button>`, { back: 'home', title: 'Audit' });
    document.getElementById('stop').onclick = async () => { await api('/api/audit/cancel', {}); toast('Arrêt demandé'); };
    return;
  }
  if (a.state === 'error') {
    frame(`<h2>Audit interrompu</h2><div class="panel warn"><p class="small" style="margin:0">${esc(a.error)}</p></div>
      <button class="btn primary wide" id="again">Recommencer</button>`, { back: 'home', title: 'Audit' });
    document.getElementById('again').onclick = () => { S.auditNew = true; S.lastHtml = null; vAudit(); };
    return;
  }
  const sm = a.summary, t = sm.total.amount || 1;
  const pct = x => Math.max(x ? 1.5 : 0, x / t * 100);
  if (!S.auditPick) S.auditPick = new Set(a.coins.filter(c => c.exposed === true && c.kind !== 'pk' && !(c.coinbase)).map(c => `${c.txid}:${c.vout}`));
  const mig = a.migration;
  frame(`
    <section class="hero">
      <div class="amount">${amt(sm.exposed.amount)}</div>
      <div class="fiat">exposés sur ${amtTxt(sm.total.amount)}, dans ${sm.total.count} pièce${sm.total.count > 1 ? 's' : ''}</div>
    </section>
    <div class="expo" aria-hidden="true"><i class="bad" style="width:${pct(sm.exposed.amount)}%"></i><i class="unk" style="width:${pct(sm.unknown.amount)}%"></i><i class="ok" style="width:${pct(sm.safe.amount)}%"></i></div>
    <dl class="kv" style="margin-top:12px">
      <dt><span class="dot bad"></span>Exposés</dt><dd>${amtTxt(sm.exposed.amount)}</dd>
      ${sm.unknown.count ? `<dt><span class="dot unk"></span>À vérifier</dt><dd>${amtTxt(sm.unknown.amount)}</dd>` : ''}
      <dt><span class="dot ok"></span>Clé cachée</dt><dd>${amtTxt(sm.safe.amount)}</dd></dl>
    ${!sm.full && sm.unknown.count ? `<div class="panel note"><p class="small" style="margin:0">L’analyse rapide ne voit pas l’historique : une adresse qui a déjà dépensé expose sa clé. Relance en analyse complète pour le savoir.</p></div>` : ''}
    <h2>Pièces</h2>
    ${a.coins.length ? `<ul class="list">${a.coins.map(c => { const id = `${c.txid}:${c.vout}`; const can = !['wsh', 'sh', 'other'].includes(c.kind);
      return `<li><label class="item coin">
        <input type="checkbox" data-coin="${esc(id)}" ${S.auditPick.has(id) ? 'checked' : ''} ${can && !mig ? '' : 'disabled'}>
        <span class="main"><span class="t">${esc(KIND[c.kind] || c.kind)} <span class="tag ${c.exposed === true ? 'bad' : c.exposed === false ? 'ok' : 'steel'}">${c.exposed === true ? 'exposée' : c.exposed === false ? 'clé cachée' : 'à vérifier'}</span></span>
        <span class="s">${esc(c.reason)}</span><span class="s mono">${esc(short(c.address || c.spk, 10))}</span></span>
        <span class="v">${amtTxt(c.amount)}</span></label></li>`; }).join('')}</ul>` : '<div class="empty">Aucune pièce trouvée pour ces clés.</div>'}
    ${mig ? migrationHtml(mig) : a.coins.length ? `<h2>Mettre à l’abri</h2>
      <p class="small">Les pièces cochées partent dans un seul coffre Ristretto, frais déduits. Ton autre wallet (Sparrow, Electrum, un portefeuille matériel…) signe la transaction.</p>
      <form id="mf">${feeChoice()}<p class="err" id="err"></p><button class="btn primary wide">Préparer la transaction de migration</button></form>` : ''}
    <button class="btn ghost wide" id="new" style="margin-top:12px">Nouvel audit</button>`, { back: 'home', title: 'Audit' });
  app.querySelectorAll('[data-coin]').forEach(b => b.onchange = () => { b.checked ? S.auditPick.add(b.dataset.coin) : S.auditPick.delete(b.dataset.coin); });
  document.getElementById('new').onclick = () => { S.auditNew = true; S.auditPick = null; S.lastHtml = null; vAudit(); };
  if (!mig && document.getElementById('mf')) {
    bindFeeChoice();
    form('mf', async d => {
      await api('/api/audit/psbt', { outpoints: [...S.auditPick], feerate: feeFrom(d) });
      S.lastHtml = null; await vAudit();
    }, 'Préparation…');
  }
  bindMigration(mig);
}

function migrationHtml(m) {
  if (m.txid) return `<div class="panel"><h3>Migration diffusée</h3><p class="small">${amtTxt(m.amount)} arrivent dans ton coffre ${m.vault}.</p>
    <p class="small mono">${esc(short(m.txid, 12))} <button class="link" data-copy="${esc(m.txid)}">copier</button></p></div>`;
  return `<h2>Transaction de migration</h2>
    <div class="panel"><dl class="kv"><dt>Pièces</dt><dd>${m.inputs.length}</dd><dt>Vers</dt><dd>ton coffre ${m.vault}<br><span class="small mono">${esc(short(m.address, 10))}</span></dd>
      <dt>Reçu dans le coffre</dt><dd><b>${amtTxt(m.amount)}</b></dd><dt>Frais</dt><dd>${grp(m.fee)} sats (${String(m.feerate).replace('.', ',')} sat/vB)</dd></dl></div>
    <ol class="steps">
      <li><div class="t">Ouvre la PSBT dans ton autre wallet</div><div class="d">Télécharge-la ou copie-la, puis importe-la dans Sparrow, Electrum ou l’app de ton portefeuille matériel.</div>
        <div class="row" style="margin-top:8px"><button class="btn" id="psbtdl">${I.file} Télécharger .psbt</button><button class="btn" id="psbtcp">Copier</button></div></li>
      <li><div class="t">Vérifie et signe</div><div class="d">Ton wallet doit montrer une seule sortie : ${esc(short(m.address, 8))}, ${amtTxt(m.amount)}.</div></li>
      <li><div class="t">Rapporte la PSBT signée</div><div class="d">Ristretto vérifie qu’elle paie exactement ce coffre, la fait tester par ton nœud et la diffuse.</div>
        <form id="ff"><label class="field" style="margin-top:8px"><span>Colle la PSBT signée (base64)</span><textarea class="input mono" name="psbt" spellcheck="false"></textarea></label>
          <p class="err" id="err"></p><div class="row"><button class="btn primary">Diffuser</button><button type="button" class="btn" id="psbtup">${I.file} Choisir un fichier</button></div></form></li>
    </ol>`;
}

function bindMigration(m) {
  if (!m || m.txid) return;
  document.getElementById('psbtdl').onclick = () => download(`ristretto-migration-coffre-${m.vault}.psbt`, b64bytes(m.psbt), 'application/octet-stream');
  document.getElementById('psbtcp').onclick = () => copy(m.psbt);
  const send = async psbt => { await api('/api/audit/finalize', { psbt }); toast('Migration diffusée'); S.lastHtml = null; await refresh(); vAudit(); };
  document.getElementById('psbtup').onclick = () => pickFile('.psbt,.txt,application/octet-stream', async f => send(await psbtOf(f)));
  form('ff', async d => { if (!d.psbt.trim()) throw new Error('colle la PSBT signée'); await send(d.psbt.trim()); }, 'Vérification…');
}

function auditForm() {
  frame(`
    <h2>Audit quantique</h2>
    <p class="lead">Colle les clés publiques étendues (xpub, ypub, zpub), les descripteurs ou les adresses de tes autres wallets. Tout reste sur ton nœud : rien ne part sur Internet.</p>
    <form id="af">
      <label class="field"><span>Une par ligne</span><textarea class="input mono" name="text" spellcheck="false" autocapitalize="none" placeholder="zpub6r…&#10;tr([73c5da0a/86'/0'/0']xpub…/<0;1>/*)&#10;bc1q…"></textarea></label>
      <label class="check" style="margin-bottom:10px"><input type="checkbox" name="full"><span>Analyse complète : relit l’historique pour trouver les adresses déjà dépensées (bien plus long)</span></label>
      <label class="field"><span>Depuis l’année (analyse complète)</span><select class="input" name="since_year">${Array.from({ length: 18 }, (_, k) => 2009 + k).reverse().map(y => `<option ${y === 2020 ? 'selected' : ''}>${y}</option>`).join('')}</select></label>
      <p class="small">Où trouver ta xpub : Sparrow, Réglages du wallet, « Export » ; Electrum, Wallet, Information ; BlueWallet, « Exporter / sauvegarder ».</p>
      <p class="err" id="err"></p>
      <button class="btn primary wide">Lancer l’audit</button>
    </form>`, { back: 'home', title: 'Audit' });
  form('af', async d => {
    await api('/api/audit/start', { text: d.text, full: !!d.full, since_year: d.full ? +d.since_year : null });
    S.auditNew = false; S.auditPick = null; S.lastHtml = null; vAudit();
  }, 'Lecture…');
}

// ------------------------------------------------------------------ forms, sheets, clicks
function form(id, fn, busyTxt) {
  const f = document.getElementById(id);
  if (!f) return;
  f.onsubmit = async e => {
    e.preventDefault();
    const err = f.querySelector('.err') || document.getElementById('err');
    const btn = f.querySelector('button:not([type=button])');
    const label = btn.innerHTML;
    if (err) err.textContent = '';
    btn.disabled = true; if (busyTxt) btn.innerHTML = `<span class="spin"></span> ${busyTxt}`;
    try { await fn(Object.fromEntries(new FormData(f))); }
    catch (x) { if (err) err.textContent = x.message; else toast(x.message, true); }
    finally { if (document.body.contains(btn)) { btn.disabled = false; btn.innerHTML = label; } }
  };
}

function sheet(html, after) {
  const s = document.createElement('div');
  s.className = 'sheet';
  s.innerHTML = `<div class="box" role="dialog" aria-modal="true">${html}</div>`;
  s.addEventListener('click', e => { if (e.target === s || e.target.closest('[data-close]')) s.remove(); });
  document.body.appendChild(s);
  const box = s.querySelector('.box');
  if (after) after(box);
  const first = box.querySelector('input, button'); if (first) first.focus();
}

document.addEventListener('click', e => {
  const c = e.target.closest('[data-copy]');
  if (c) { copy(c.dataset.copy); return; }
  const g = e.target.closest('[data-go]');
  if (g && !g.disabled) {
    const v = g.dataset.go;
    if (v === 'create') S.create = {};
    if (v === 'send' && S.view !== 'recap') S.form = S.form || {};
    go(v, g.dataset.arg);
  }
});

// ------------------------------------------------------------------ data
async function refresh(force) {
  try {
    S.status = await api('/api/status');
    if (S.status.setup) {
      S.w = await api('/api/wallet');
      const j = await api('/api/job'); S.job = j.job;
      if (S.view === 'safe' && S.w.mode === 'hot') S.safe = await api('/api/vault124');
    }
  } catch (e) { if (force) toast(e.message, true); }
}

function render() {
  if (!S.status) { app.innerHTML = '<p class="small" style="padding:40px 0"><span class="spin"></span> Connexion…</p>'; return; }
  if (!S.status.setup) {
    if (S.view === 'create') return vCreate();
    if (S.view === 'restore') return vRestore();
    if (S.view === 'watchsetup') return vWatchSetup();
    return vWelcome();
  }
  if (['welcome', 'create', 'restore', 'watchsetup'].includes(S.view)) S.view = 'home';
  if (S.status.offline) {
    switch (S.view) {
      case 'sign': return vSign();
      case 'signing': return vSigning();
      case 'settings': return vSignerSettings();
      default: S.view = 'home'; return vSignerHome();
    }
  }
  switch (S.view) {
    case 'audit': return vAudit();
    case 'requests': return vRequests();
    case 'receive': return vReceive();
    case 'send': return vSend();
    case 'recap': return vRecap();
    case 'signing': return vSigning();
    case 'vaults': return vVaults();
    case 'vault': return vVault();
    case 'safe': return vSafe();
    case 'settings': return vSettings();
    default: S.view = 'home'; return vHome();
  }
}

// views that change by themselves are drawn again; forms are left alone while someone types
const LIVE = new Set(['home', 'vaults', 'receive', 'signing', 'welcome', 'audit', 'safe']);
async function tick() {
  const typing = document.activeElement && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
  const signing = S.view === 'signing' && S.job && S.job.state === 'running';
  await refresh();
  if (LIVE.has(S.view) && !typing && !document.querySelector('.sheet')) {
    if (S.view === 'welcome' && S.status && S.status.setup) S.view = 'home';
    render();
  }
  setTimeout(tick, signing ? 900 : 3500);
}

if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('sw.js').catch(() => {});

(async () => {
  const h = location.hash.replace('#', '');
  await refresh(true);
  S.view = h && !['signing', 'recap', 'vault'].includes(h) ? h : (S.status && S.status.setup ? 'home' : 'welcome');
  if (S.job && S.job.state === 'running') S.view = 'signing';
  history.replaceState({ view: S.view }, '', '#' + S.view);
  render();
  if (S.status && S.status.setup && !S.fees) api('/api/fees').then(f => { S.fees = f; }).catch(() => {});
  setTimeout(tick, 3500);
})();
