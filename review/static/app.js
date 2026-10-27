// FinNova agent workstation. No framework: one state object, render functions, hash routing.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const eur = v => new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 0 }).format(v) + ' €';
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const when = iso => new Date(iso).toLocaleString('fr-FR', { dateStyle: 'medium', timeStyle: 'short' });

const STATUS = { confirmed: ['Verdict stable', 'neutral'], conditional: ['Conditionnel', 'warn'], unresolved: ['Non résolu', 'bad'] };
const KINDS = [['contradiction', 'Contradictions'], ['hypothesis', 'Hypothèses non confirmées'], ['fact', 'Constats établis']];
const SEV = { critical: ['●', 'Critique', 'bad'], warning: ['▲', 'Attention', 'warn'], info: ['ℹ', 'Info', 'neutral'] };
const TREAT = { recurring: ['Récurrent', 'ok'], one_off: ['Ponctuel', 'warn'], excluded: ['Écarté', 'bad'] };
const RELIA = { consistent: ['✓ Cohérente', 'ok'], inconsistent: ['✕ Incohérente', 'bad'], unreadable: ['? Non lue', 'warn'] };
const ACTION = { verify: 'Vérifier', request_document: 'Pièce', correct: 'Corriger', escalate: 'Escalader', continue: 'Suite' };
const DOC_TYPES = { payslip: 'Bulletin de paie', bank_statement: 'Relevé bancaire', employer_certificate: 'Attestation employeur', housing_notice: 'Avis de loyer' };
const FIELDS = {
  issuer: 'Émetteur', holder_name: 'Titulaire', period_start: 'Début de période', period_end: 'Fin de période',
  issued_at: 'Émis le', effective_from: 'Applicable depuis', iban: 'IBAN', recurring_net_eur: 'Net récurrent / habituel',
  one_off_bonus_eur: 'Prime ponctuelle', net_paid_eur: 'Net versé', rent_eur: 'Loyer', previous_rent_eur: 'Ancien loyer',
};
// Which extracted fields a finding is about, so the viewer can point at them.
const FLAG_RULES = [
  [/IBAN/, ['iban']],
  [/Dates/, ['period_start', 'period_end', 'issued_at', 'effective_from', 'other_lines', 'other_fields']],
  [/Attestation/, ['recurring_net_eur', 'effective_from']],
  [/Crédit non répertorié/, ['other_lines']],
  [/Bulletin/, ['recurring_net_eur']],
  [/Nom différent/, ['holder_name']],
  [/Loyer/, ['rent_eur', 'previous_rent_eur', 'effective_from']],
];
const SUGGESTIONS = [
  'Pourquoi ce statut ?',
  'Quelles pièces dois-je demander, et pourquoi ?',
  "D'où vient l'écart de revenu ?",
  'Résume le dossier pour un comité en 5 lignes.',
];

const state = {
  me: null, queue: [], view: null,
  // view = { kind: 'case' | 'sandbox', caseId, review, work, tab, kind_filter, doc, uploads }
  chats: {},   // key -> [{role, content, meta}]
  assistantOpen: false,
};

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const body = res.headers.get('content-type')?.includes('json') ? await res.json() : await res.text();
  if (!res.ok) throw new Error(typeof body?.detail === 'string' ? body.detail : JSON.stringify(body?.detail ?? body));
  return body;
}
const postJSON = (path, data, method = 'POST') =>
  api(path, { method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(data) });

function toast(text) {
  const el = $('#toast');
  el.textContent = text; el.classList.add('show');
  clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove('show'), 2600);
}

// --- Theme ------------------------------------------------------------------
function applyTheme(theme) {
  if (theme === 'auto') document.documentElement.removeAttribute('data-theme');
  else document.documentElement.setAttribute('data-theme', theme);
  $('#theme').textContent = { auto: '◐ Auto', light: '☀ Clair', dark: '☾ Sombre' }[theme];
}
function initTheme() {
  let theme = 'auto';
  try { theme = localStorage.getItem('theme') || 'auto'; } catch { /* private mode */ }
  applyTheme(theme);
  $('#theme').onclick = () => {
    theme = { auto: 'light', light: 'dark', dark: 'auto' }[theme];
    try { localStorage.setItem('theme', theme); } catch { /* ignore */ }
    applyTheme(theme);
  };
}

// --- Sidebar -----------------------------------------------------------------
function renderSidebar() {
  const current = state.view?.kind === 'case' ? state.view.caseId : null;
  $('#queue').innerHTML = state.queue.map(q => {
    const [label, tone] = STATUS[q.budget_status];
    const decided = q.decision ? `<span class="pill info">Décidé</span>` : '';
    const added = q.added_by ? `<span class="pill neutral" title="Ajouté le ${when(q.added_at)}">＋ ${esc(q.added_by)}</span>` : '';
    return `<a href="#/case/${q.case_id}" ${q.case_id === current ? 'aria-current="page"' : ''}>
      <span class="q-id">${q.case_id}</span>
      <span class="dot" style="background:var(--${q.meets_rule ? 'ok' : 'bad'})" title="${q.meets_rule ? 'Critère respecté' : 'Critère non respecté'}"></span>
      <span class="q-names">${q.applicants.map(esc).join(' & ')}</span>
      <span class="q-tags"><span class="pill ${tone}">${label}</span>${q.critical ? `<span class="pill bad">${q.critical} critique${q.critical > 1 ? 's' : ''}</span>` : ''}${decided}${added}</span>
    </a>`;
  }).join('');
  $('#side-sandbox').toggleAttribute('aria-current', state.view?.kind?.startsWith('sandbox'));
  if (state.me) {
    $('#who').textContent = state.me.user;
    $('#avatar').textContent = state.me.user.slice(0, 2);
    $('#ver').textContent = `Règles ${state.me.rules_version}`;
  }
}

// --- Routing -----------------------------------------------------------------
async function route() {
  const [, page, id, tab] = location.hash.split('/');
  if (page === 'case' && id) await openCase(id, tab || 'synthese');
  else if (page === 'tester' && id === 'resultat') showSimResult();
  else if (page === 'tester') await sandbox();
  else showQueue();
  renderSidebar();
}

function setTab(tab) {
  if (state.view.kind === 'case') location.hash = `#/case/${state.view.caseId}/${tab}`;
  else { state.view.tab = tab; renderCase(); }
}

// --- Queue dashboard -----------------------------------------------------------
function showQueue() {
  state.view = null;
  const open = state.queue.filter(q => !q.decision).length;
  $('#main').innerHTML = `
    <h1 class="page-title">File de revue</h1>
    <p class="page-sub">${state.queue.length} dossiers en revue complémentaire · ${open} sans décision · règles ${state.me?.rules_version ?? ''}</p>
    <div class="queue-cards">${state.queue.map(q => {
      const [label, tone] = STATUS[q.budget_status];
      return `<a class="card qcard" href="#/case/${q.case_id}">
        <div class="qcard-top"><span class="id">${q.case_id}</span><span class="pill ${tone}">${label}</span></div>
        <div class="names">${q.applicants.map(esc).join(' & ')}</div>
        <div class="qcard-stats">
          <div class="stat"><div class="label">RAV revu</div><div class="value" style="color:var(--${q.meets_rule ? 'ok' : 'bad'})">${eur(q.remaining_living_eur)}</div></div>
          <div class="stat"><div class="label">Seuil</div><div class="value">${eur(q.threshold_eur)}</div></div>
          <div class="stat"><div class="label">Critiques</div><div class="value">${q.critical}</div></div>
        </div>
        <div class="chips">
          <span class="pill ${q.meets_rule ? 'ok' : 'bad'}">${q.meets_rule ? '✓ Critère respecté' : '✕ Critère non respecté'}</span>
          <span class="pill neutral">${q.open_actions} action${q.open_actions > 1 ? 's' : ''} ouverte${q.open_actions > 1 ? 's' : ''}</span>
          ${q.decision ? `<span class="pill info">${esc(state.me.decisions[q.decision.decision])}${q.stale_decision ? ' · revue modifiée depuis' : ''}</span>` : ''}
          ${q.added_by ? `<span class="pill neutral">Ajouté par ${esc(q.added_by)}</span>` : ''}
        </div>
      </a>`;
    }).join('')}</div>
    <div class="principles">
      <div class="card principle"><b>L'IA transcrit</b><span class="meta">Le modèle lit les PDF dans un schéma strict. Il ne voit ni le budget ni les seuils.</span></div>
      <div class="card principle"><b>Les règles vérifient</b><span class="meta">Rapprochement, contrôles et scénarios en Python testé. Chaque point cite ses sources.</span></div>
      <div class="card principle"><b>L'agent décide</b><span class="meta">Décision motivée, horodatée et rattachée à la version exacte de la revue.</span></div>
    </div>`;
  setAssistant(false);
}

// --- Case --------------------------------------------------------------------
async function openCase(caseId, tab) {
  if (state.view?.kind !== 'case' || state.view.caseId !== caseId) {
    $('#main').innerHTML = `<div class="loading"><div class="skeleton" style="width:40%;margin:0 auto 12px"></div><div class="skeleton" style="width:60%;margin:0 auto"></div></div>`;
    const [review, work] = await Promise.all([api(`/api/reviews/${caseId}`), api(`/api/cases/${caseId}/workspace`)]);
    state.view = { kind: 'case', caseId, review, work, tab, doc: review.documents.find(d => d.reliability !== 'consistent')?.document_id ?? review.documents[0]?.document_id };
  }
  state.view.tab = tab;
  renderCase();
}

async function refreshWork() {
  const v = state.view;
  [v.work, state.queue] = await Promise.all([api(`/api/cases/${v.caseId}/workspace`), api('/api/queue')]);
  renderSidebar();
}

function renderCase() {
  const v = state.view, r = v.review, reviewed = r.scenarios[0];
  const sim = v.kind === 'sandbox';
  const [statusLabel, statusTone] = STATUS[r.budget_status];
  const queueRow = state.queue.find(q => q.case_id === r.case_id);
  const flagged = r.documents.filter(d => d.reliability !== 'consistent').length;
  const loan = v.loan;
  const tabs = [['synthese', 'Synthèse'], ['revenus', 'Revenus'], ['pieces', 'Pièces', flagged], ['journal', 'Journal']]
    .filter(([key]) => !(sim && key === 'journal'));

  $('#main').innerHTML = `
    <div class="crumbs"><a href="#/">File de revue</a> / ${sim ? '<a href="#/tester">Tester un dossier</a> / ' : ''}${esc(r.case_id)}</div>
    <div class="case-head">
      <div>
        <h1 class="case-title">${r.incomes.map(i => esc(i.name)).join(' & ')} ${sim ? '<span class="sim-tag">SIMULATION</span>' : ''}</h1>
        <div class="case-facts">
          <span><b>${esc(r.case_id)}</b></span>
          ${loan ? `<span>Crédit <b>${eur(loan.amount_eur)}</b> sur <b>${loan.term_months} mois</b></span><span>Mensualité <b>${eur(loan.monthly_instalment_eur)}</b></span>` : ''}
          <span>${r.documents.length} pièces · extraction ${esc(r.extraction_provider)}</span>
        </div>
      </div>
      <div class="head-actions">
        ${sim ? `<a class="btn" href="#/tester">← Modifier le dossier</a>
                 <button class="btn" id="add-to-queue">＋ Ajouter à la file de revue</button>`
               : `<a class="btn" href="/note/${r.case_id}" target="_blank" rel="noopener">⎙ Note de revue</a>`}
        ${!sim && queueRow?.added_by ? '<button class="btn" id="remove-case">Retirer de la file</button>' : ''}
        <button class="btn primary" id="open-assistant" ${state.me?.assistant ? '' : 'disabled title="Assistant indisponible : aucune clé de modèle configurée"'}>✦ Assistant</button>
      </div>
    </div>
    <section class="card verdict">
      <div>
        <p class="summary">${esc(r.summary)}</p>
        <div class="chips" style="margin-top:10px">
          <span class="pill ${reviewed.meets_rule ? 'ok' : 'bad'}">${reviewed.meets_rule ? '✓ Critère respecté' : '✕ Critère non respecté'} (budget revu)</span>
          <span class="pill ${statusTone}">${statusLabel}</span>
          ${queueRow?.decision ? `<span class="pill info">Décision : ${esc(state.me.decisions[queueRow.decision.decision])}</span>` : ''}
        </div>
      </div>
      <div class="kpis">
        <div class="kpi"><div class="label">RAV historique</div><div class="value strike">${eur(r.historical.remaining_living_eur)}</div></div>
        <div class="kpi"><div class="label">RAV revu</div><div class="value ${reviewed.meets_rule ? 'ok' : 'bad'}">${eur(reviewed.remaining_living_eur)}</div></div>
        <div class="kpi"><div class="label">Seuil</div><div class="value">${eur(reviewed.threshold_eur)}</div></div>
      </div>
    </section>
    ${queueRow?.stale_decision ? `<div class="banner">La revue a changé depuis la dernière décision (nouvelles données ou nouvelles règles) : à réexaminer.</div>` : ''}
    <nav class="tabs" aria-label="Sections du dossier">${tabs.map(([key, label, badge]) =>
      `<a href="#" data-tab="${key}" ${v.tab === key ? 'aria-current="page"' : ''}>${label}${badge ? ` <span class="badge">${badge}</span>` : ''}</a>`).join('')}</nav>
    <div id="tab"></div>`;

  $$('.tabs a').forEach(a => a.onclick = e => { e.preventDefault(); setTab(a.dataset.tab); });
  $('#open-assistant').onclick = () => setAssistant(true);
  $('#add-to-queue')?.addEventListener('click', addToQueue);
  $('#remove-case')?.addEventListener('click', removeCase);
  ({ synthese: tabSynthese, revenus: tabRevenus, pieces: tabPieces, journal: tabJournal }[v.tab] || tabSynthese)($('#tab'));
  if (state.assistantOpen) renderAssistant();
}

// --- Tab: synthesis ------------------------------------------------------------
function tabSynthese(root) {
  const v = state.view, r = v.review, sim = v.kind === 'sandbox';
  v.kind_filter ??= KINDS.find(([k]) => r.findings.some(f => f.kind === k && f.severity !== 'info'))?.[0] ?? 'fact';
  const states = sim ? (v.localActions ??= {}) : v.work.actions;
  r.actions.forEach(a => a._key ??= keyOf(a.text));
  const doneCount = r.actions.filter(a => states[a._key]?.done).length;

  root.innerHTML = `
    <div class="grid two">
      <section class="card" id="scenarios">
        <h2 class="section">Reste à vivre par scénario</h2>
        ${chart([r.historical, ...r.scenarios])}
      </section>
      <section class="card">
        <h2 class="section">Actions proposées <span class="count">${doneCount}/${r.actions.length}</span></h2>
        <div class="progress"><span style="width:${r.actions.length ? doneCount / r.actions.length * 100 : 0}%"></span></div>
        <ul class="actions">${r.actions.map(a => {
          const s = states[a._key];
          return `<li class="${s?.done ? 'done' : ''}"><input type="checkbox" data-text="${esc(a.text)}" ${s?.done ? 'checked' : ''} aria-label="Fait">
            <span class="atype">${ACTION[a.type]}</span>
            <span><span class="text">${esc(a.text)}</span>${s?.done && s.actor ? `<span class="by">fait par ${esc(s.actor)} · ${when(s.updated_at)}</span>` : ''}</span></li>`;
        }).join('')}</ul>
      </section>
    </div>
    <section class="card grid">
      <div>
        <h2 class="section">Points d'attention</h2>
        <div class="kinds">${KINDS.map(([k, label]) =>
          `<button data-kind="${k}" aria-pressed="${k === v.kind_filter}">${label} (${r.findings.filter(f => f.kind === k).length})</button>`).join('')}</div>
        <div id="findings"></div>
      </div>
    </section>
    ${sim ? '' : decisionPanel()}`;

  const showFindings = () => {
    $('#findings', root).innerHTML = r.findings.filter(f => f.kind === v.kind_filter).map(findingCard).join('') || '<p class="meta">Aucun élément.</p>';
    wireSources(root);
  };
  $$('.kinds button', root).forEach(b => b.onclick = () => {
    v.kind_filter = b.dataset.kind;
    $$('.kinds button', root).forEach(x => x.setAttribute('aria-pressed', x === b));
    showFindings();
  });
  showFindings();
  wireTooltips([r.historical, ...r.scenarios], root);

  $$('.actions input', root).forEach(box => box.onchange = async () => {
    const text = box.dataset.text, key = keyOf(text);
    if (sim) { states[key] = { done: box.checked }; return tabSynthese(root); }
    try {
      await postJSON(`/api/cases/${v.caseId}/actions`, { text, done: box.checked }, 'PUT');
      await refreshWork(); tabSynthese(root);
    } catch (e) { box.checked = !box.checked; toast(e.message); }
  });
  if (!sim) wireDecision(root);
}

function keyOf(text) {
  // The server's action key; a sandbox result has no stored actions and keys by text.
  return state.view.work?.keys?.[text] ?? text;
}

function decisionPanel() {
  const v = state.view, decisions = v.work.decisions;
  const options = Object.entries(state.me.decisions);
  return `<section class="card grid" id="decision">
    <div>
      <h2 class="section">Décision de l'agent</h2>
      <p class="meta" style="margin-top:-6px">L'outil ne décide pas. La décision est enregistrée avec son motif, son auteur, la version des règles et l'empreinte de la revue.</p>
      <form id="decision-form">
        <div class="decision-options">${options.map(([key, label], i) =>
          `<label><input type="radio" name="decision" value="${key}" ${i === 0 ? 'checked' : ''}><span>${esc(label)}</span></label>`).join('')}</div>
        <label class="meta" style="display:block;margin-top:12px">Motif (obligatoire)
          <textarea name="reason" required minlength="10" placeholder="Ex. : relevé incohérent, contrôle documentaire demandé avant toute suite."></textarea></label>
        <div class="decision-foot"><span class="muted" style="font-size:12.5px">Signé : ${esc(state.me.user)} · règles ${state.me.rules_version}</span>
          <button class="btn primary" type="submit">Enregistrer la décision</button></div>
      </form>
      ${decisions.length ? `<ul class="history">${decisions.map(d => `<li><b>${esc(state.me.decisions[d.decision])}</b> — ${esc(d.actor)}, ${when(d.created_at)}<br>
        <span class="meta">${esc(d.reason)}</span><br><span class="muted" style="font-size:12px">règles ${esc(d.rules_version)} · empreinte ${esc(d.review_digest)}</span></li>`).join('')}</ul>` : ''}
    </div>
  </section>`;
}

function wireDecision(root) {
  const form = $('#decision-form', root);
  form.onsubmit = async e => {
    e.preventDefault();
    const data = new FormData(form), btn = $('button[type=submit]', form);
    btn.disabled = true;
    try {
      await postJSON(`/api/cases/${state.view.caseId}/decision`, { decision: data.get('decision'), reason: data.get('reason') });
      await refreshWork();
      toast('Décision enregistrée');
      renderCase();
    } catch (err) { toast(err.message); btn.disabled = false; }
  };
}

function findingCard(f) {
  const [icon, label, tone] = SEV[f.severity];
  return `<article class="finding ${f.severity}">
    <h3><span class="pill ${tone}">${icon} ${label}</span>${esc(f.title)}</h3>
    <p>${esc(f.detail)}</p>
    ${f.uncertainty ? `<p class="uncertain">Reste à confirmer : ${esc(f.uncertainty)}</p>` : ''}
    ${f.action ? `<p class="todo">→ ${esc(f.action.text)}</p>` : ''}
    <div class="chips">${f.sources.map(s => sourceChip(s)).join('')}</div>
  </article>`;
}

function sourceChip(source) {
  const id = source.split(' ')[0];
  return resolveSource(id) ? `<button class="chip" data-src="${esc(id)}" title="Voir la source">${esc(source)}</button>` : `<span class="chip">${esc(source)}</span>`;
}

function resolveSource(id) {
  const r = state.view.review;
  if (r.documents.some(d => d.document_id === id)) return { tab: 'pieces', doc: id };
  if (r.incomes.some(i => i.lines.some(l => l.assignment_id === id))) return { tab: 'revenus', row: id };
  if ([r.historical, ...r.scenarios].some(s => s.key === id)) return { tab: 'synthese', anchor: 'scenarios' };
  return null;
}

function gotoSource(id) {
  const target = resolveSource(id);
  if (!target) return;
  if (target.doc) state.view.doc = target.doc;
  state.view.pendingRow = target.row;
  if (state.view.tab === target.tab) renderCase(); else setTab(target.tab);
  if (target.anchor) setTimeout(() => $('#' + target.anchor)?.scrollIntoView({ behavior: 'smooth' }), 50);
}

function wireSources(root) {
  $$('[data-src]', root).forEach(b => b.onclick = () => gotoSource(b.dataset.src));
}

function chart(scenarios) {
  // Headroom on the right for the value label.
  const max = Math.max(...scenarios.map(s => s.remaining_living_eur), scenarios[0].threshold_eur) * 1.55;
  const min = Math.min(0, ...scenarios.map(s => s.remaining_living_eur));
  const pct = v => ((v - min) / (max - min)) * 100;
  return `<div class="chart">${scenarios.map((s, i) => `
    <div class="row">
      <div class="name">${esc(s.label)}</div>
      <div class="track">
        <div class="bar ${i === 0 ? '' : s.meets_rule ? 'pass' : 'fail'}" style="width:${pct(s.remaining_living_eur)}%"></div>
        <span class="bar-label" style="left:calc(${pct(s.remaining_living_eur)}% + 6px)">${eur(s.remaining_living_eur)}${i === 0 ? '' : s.meets_rule ? ' ✓ respecté' : ' ✕ non respecté'}</span>
        <div class="threshold" style="left:${pct(s.threshold_eur)}%">${i === 0 ? `<span class="threshold-tag">seuil ${eur(s.threshold_eur)}</span>` : ''}</div>
        <div class="hit" data-i="${i}"></div>
      </div>
    </div>`).join('')}</div>`;
}

function wireTooltips(scenarios, root) {
  const tip = $('#tip');
  $$('.hit', root).forEach(el => {
    el.onmousemove = e => {
      const s = scenarios[+el.dataset.i];
      tip.innerHTML = `<strong>${esc(s.label)}</strong><table>
        <tr><td>Revenus</td><td>${eur(s.income_eur)}</td></tr>
        <tr><td>− Logement</td><td>${eur(s.housing_eur)}</td></tr>
        <tr><td>− Dépenses essentielles</td><td>${eur(s.household_essential_eur)}</td></tr>
        <tr><td>− Crédits existants</td><td>${eur(s.existing_credit_instalments_eur)}</td></tr>
        <tr><td>− Nouveau crédit</td><td>${eur(s.new_credit_instalment_eur)}</td></tr>
        <tr><td><strong>= RAV</strong></td><td><strong>${eur(s.remaining_living_eur)}</strong></td></tr></table>
        <div class="assume">${s.assumptions.map(esc).join('<br>')}</div>`;
      tip.style.display = 'block';
      tip.style.left = Math.min(e.clientX + 14, innerWidth - 350) + 'px';
      tip.style.top = (e.clientY + 14) + 'px';
    };
    el.onmouseleave = () => tip.style.display = 'none';
  });
}

// --- Tab: income ---------------------------------------------------------------
function tabRevenus(root) {
  const r = state.view.review;
  root.innerHTML = `<div class="grid">${r.incomes.map(inc => `
    <section class="card">
      <div class="applicant-head">
        <h3>${esc(inc.name)}</h3>
        <span class="meta">Déclaré ${eur(inc.declared_eur)} · retenu <b style="color:var(--ink)">${inc.retained_eur == null ? '—' : eur(inc.retained_eur)}</b></span>
      </div>
      <div class="months">${Object.entries(inc.monthly_recurring).map(([m, v]) => `<div class="month">${m}<b>${eur(v)}</b></div>`).join('')}</div>
      <div class="scroll"><table class="data">
        <thead><tr><th>Mois</th><th>Libellé · payeur</th><th style="text-align:right">Montant</th><th style="text-align:right">Score</th><th>Traitement</th></tr></thead>
        <tbody>${inc.lines.map(l => {
          const [t, tone] = TREAT[l.treatment];
          return `<tr class="${l.treatment}" id="row-${esc(l.assignment_id)}">
            <td>${l.month}</td><td>${esc(l.label)}<div class="reason">${esc(l.payer)} · ${esc(l.assignment_id)}</div></td>
            <td class="num">${eur(l.amount_eur)}</td><td class="num">${l.confidence.toFixed(2)}</td>
            <td><span class="pill ${tone}">${t}</span><div class="reason">${esc(l.reason)}</div></td></tr>`;
        }).join('')}</tbody>
      </table></div>
    </section>`).join('')}
    <p class="meta">Méthode : versements récurrents additionnés par mois, primes et payeurs inconnus écartés, revenu retenu = mois récurrent le plus bas. Le score d'attribution ne dit rien de la récurrence.</p>
  </div>`;
  const row = state.view.pendingRow && $(`#row-${CSS.escape(state.view.pendingRow)}`, root);
  if (row) { row.classList.add('flash'); row.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  state.view.pendingRow = null;
}

// --- Tab: documents side by side -------------------------------------------------
function tabPieces(root) {
  const v = state.view, r = v.review;
  const doc = r.documents.find(d => d.document_id === v.doc) ?? r.documents[0];
  if (!doc) { root.innerHTML = '<p class="meta" style="margin-top:16px">Aucune pièce.</p>'; return; }
  const related = r.findings.filter(f => f.sources.some(s => s.startsWith(doc.document_id + ' ') || s === doc.document_id));
  const flags = new Set(related.flatMap(f => FLAG_RULES.filter(([re]) => re.test(f.title)).flatMap(([, fields]) => fields)));
  const x = doc.extracted;
  const rows = Object.entries(FIELDS).filter(([k]) => x[k] != null)
    .map(([k, label]) => `<tr class="${flags.has(k) ? 'flagged' : ''}"><td>${label}</td><td>${esc(typeof x[k] === 'number' ? eur(x[k]) : x[k])}</td></tr>`);
  (x.other_lines || []).forEach(l => rows.push(`<tr class="${flags.has('other_lines') ? 'flagged' : ''}"><td>Mouvement</td><td>${esc(l.label)} : ${eur(l.amount_eur)}</td></tr>`));
  (x.other_fields || []).forEach(f => rows.push(`<tr class="${flags.has('other_fields') && /\d{2}\/\d{2}/.test(f.value) ? 'flagged' : ''}"><td>${esc(f.label)}</td><td>${esc(f.value)}</td></tr>`));
  const src = v.kind === 'sandbox'
    ? (v.uploads?.[doc.filename] ?? `/documents/${encodeURIComponent(doc.filename)}`)
    : `/api/cases/${encodeURIComponent(v.caseId)}/documents/${encodeURIComponent(doc.filename)}`;

  root.innerHTML = `<div class="docs-layout">
    <div class="doc-list">${r.documents.map(d => {
      const [label, tone] = RELIA[d.reliability];
      return `<button class="doc-item" data-doc="${esc(d.document_id)}" aria-pressed="${d.document_id === doc.document_id}">
        <span class="fn">${esc(d.filename)}</span><span class="pill ${tone}">${label}</span>
        <span class="dt">${esc(d.document_id)} · ${DOC_TYPES[d.doc_type] ?? esc(d.doc_type)}</span></button>`;
    }).join('')}</div>
    <div class="viewer">
      <div>
        <iframe class="pdf" src="${src}" title="${esc(doc.filename)}"></iframe>
        <a class="meta" href="${src}" target="_blank" rel="noopener">Ouvrir le PDF dans un nouvel onglet ↗</a>
      </div>
      <div>
        <section class="card">
          <h2 class="section">Champs lus sur la pièce</h2>
          <table class="data fields"><tbody>${rows.join('') || '<tr><td colspan=2>Aucun champ extrait</td></tr>'}</tbody></table>
          <p class="meta" style="margin:10px 0 0">Transcription telle qu'imprimée, dates comprises. En rouge : les champs visés par un point d'attention.</p>
        </section>
        <section class="card" style="margin-top:16px">
          <h2 class="section">Ce que la revue en dit <span class="count">${related.length}</span></h2>
          ${related.map(findingCard).join('') || '<p class="meta">Aucun point d\'attention sur cette pièce.</p>'}
        </section>
      </div>
    </div>
  </div>`;
  $$('.doc-item', root).forEach(b => b.onclick = () => { v.doc = b.dataset.doc; tabPieces(root); });
  wireSources(root);
}

// --- Tab: journal ------------------------------------------------------------------
function tabJournal(root) {
  const labels = { decision: 'Décision', action_done: 'Action faite', action_reopened: 'Action rouverte', question: "Question à l'assistant", note_exported: 'Note exportée', review_viewed: 'Revue consultée', case_added: 'Dossier ajouté à la file', case_removed: 'Dossier retiré de la file' };
  const audit = state.view.work.audit;
  root.innerHTML = `<section class="card grid"><div>
    <h2 class="section">Journal d'audit <span class="count">${audit.length}</span></h2>
    ${audit.length ? `<ul class="timeline">${audit.map(a => `<li class="${a.event === 'decision' ? 'decision' : ''}">
      <div class="when">${when(a.at)} · ${esc(a.actor)}</div>
      <div class="what"><b>${labels[a.event] ?? esc(a.event)}</b> — ${esc(a.detail)}</div></li>`).join('')}</ul>`
      : '<p class="meta">Aucune action enregistrée pour ce dossier.</p>'}
    <p class="meta">Chaque entrée est horodatée et attribuée à l'utilisateur authentifié. La revue elle-même n'est pas stockée : elle est recalculée à partir des sources, et chaque décision garde l'empreinte de la revue sur laquelle elle a été prise.</p>
  </div></section>`;
}

// --- Assistant -----------------------------------------------------------------------
function setAssistant(open) {
  state.assistantOpen = open && !!state.view;
  $('#shell').classList.toggle('with-assistant', state.assistantOpen);
  if (state.assistantOpen) renderAssistant();
}

function chatKey() { return state.view.kind === 'case' ? state.view.caseId : 'sandbox:' + state.view.review.case_id; }

function renderAssistant() {
  const key = chatKey(), messages = state.chats[key] ??= [];
  $('#assistant').innerHTML = `
    <div class="as-head"><span class="brand-mark" style="width:28px;height:28px;font-size:13px">✦</span>
      <div><b>Assistant</b><div class="muted" style="font-size:12px">${esc(state.view.review.case_id)} · ${esc(state.me.assistant ?? '')}</div></div>
      <button class="close" aria-label="Fermer l'assistant">×</button></div>
    <div class="as-body" id="as-body">
      <div class="as-intro">Je réponds uniquement sur ce dossier, à partir de sa revue, en citant mes sources. Je ne décide pas, je ne conclus jamais à une fraude et je refuse les questions hors sujet. Chaque source citée est vérifiée automatiquement.</div>
      ${messages.map(messageHTML).join('')}
      ${messages.length ? '' : `<div class="suggestions">${SUGGESTIONS.map(s => `<button>${esc(s)}</button>`).join('')}</div>`}
    </div>
    <form class="as-form" id="as-form"><textarea name="q" placeholder="Posez une question sur ce dossier…" aria-label="Question" required maxlength="1000"></textarea>
      <button class="btn primary" type="submit" aria-label="Envoyer">↑</button></form>`;
  $('.as-head .close').onclick = () => setAssistant(false);
  $$('.suggestions button').forEach(b => b.onclick = () => askAssistant(b.textContent));
  $$('#as-body [data-src]').forEach(b => b.onclick = () => gotoSource(b.dataset.src));
  const form = $('#as-form');
  form.onsubmit = e => { e.preventDefault(); askAssistant(form.q.value); };
  form.q.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } };
  const body = $('#as-body'); body.scrollTop = body.scrollHeight;
}

function messageHTML(m) {
  if (m.role === 'user') return `<div class="msg user">${esc(m.content)}</div>`;
  if (m.pending) return `<div class="msg bot"><span class="typing"><span></span><span></span><span></span></span></div>`;
  if (m.error) return `<div class="msg bot"><div class="warnings">${esc(m.error)}</div></div>`;
  if (m.meta?.off_topic) return `<div class="msg bot">${esc(m.content)}<div class="model">Hors périmètre : question refusée par le garde-fou</div></div>`;
  const valid = Object.fromEntries((m.meta?.citations ?? []).map(c => [c.id, c.valid]));
  const text = esc(m.content).replace(/\[([^\]\n]{1,200})\]/g, (all, inside) => inside.split(/[,;]/).map(part => {
    const id = part.replace(/\(.*?\)/g, '').trim();
    if (!(id in valid)) return `[${part.trim()}]`;
    return valid[id] && resolveSource(id)
      ? `<button class="cite" data-src="${id}" title="Voir la source">${id}</button>`
      : `<span class="cite ${valid[id] ? '' : 'invalid'}" title="${valid[id] ? '' : 'Source introuvable dans la revue'}">${id}</span>`;
  }).join(' '));
  return `<div class="msg bot">${text}
    ${m.meta?.warnings?.length ? `<div class="warnings">⚠ ${m.meta.warnings.map(esc).join('<br>⚠ ')}</div>` : ''}
    <div class="model">${esc(m.meta?.model ?? '')} · ${m.meta?.citations?.length ?? 0} source(s) vérifiée(s)</div></div>`;
}

async function askAssistant(question) {
  question = question.trim();
  if (!question) return;
  const key = chatKey(), messages = state.chats[key] ??= [];
  const history = messages.filter(m => !m.pending && !m.error).map(m => ({ role: m.role, content: m.content }));
  messages.push({ role: 'user', content: question }, { role: 'assistant', pending: true });
  renderAssistant();
  const payload = state.view.kind === 'case'
    ? { case_id: state.view.caseId, question, history }
    : { review: state.view.review, question, history };
  try {
    const answer = await postJSON('/api/ask', payload);
    messages[messages.length - 1] = { role: 'assistant', content: answer.answer, meta: answer };
    if (state.view.kind === 'case') refreshWork();
  } catch (e) {
    messages[messages.length - 1] = { role: 'assistant', error: e.message };
  }
  if (chatKey() === key) renderAssistant();
}

// --- Sandbox: a guided form over the two FinNova payloads -------------------------------
// The form edits state.draft.case and state.draft.rows, which keep the exact shape of the two
// API resources; the JSON mode shows the same objects. Derived fields (budget snapshot,
// attribution signals) are computed on submit, so the agent only types what a human knows.

const SAMPLE = { id: 'CR-303', files: ['CR-303_bulletin_08.pdf', 'CR-303_bulletin_09.pdf', 'CR-303_releve_bancaire.pdf'] };
const COMMITMENT_TYPES = { consumer_credit: 'Crédit à la consommation', credit_card: 'Carte de crédit', car_loan: 'Crédit auto', mortgage: 'Crédit hypothécaire' };
const today = () => new Date().toISOString().slice(0, 10);
const num = v => Number(String(v).replace(',', '.')) || 0;

const WHAT_IFS = [
  ['Loyer + 150 €', d => { d.case.budget.housing_eur = num(d.case.budget.housing_eur) + 150; }],
  ['Mensualité − 20 %', d => { d.case.loan.monthly_instalment_eur = Math.round(num(d.case.loan.monthly_instalment_eur) * 0.8); }],
  ['Durée 72 mois', d => { d.case.loan.term_months = 72; }],
  ['Nouveau crédit de 250 €/mois', d => {
    d.case.commitments.items.push({ id: `COM-${d.case.commitments.items.length + 1}`, applicant_id: d.case.applicants[0].id, type: 'car_loan', monthly_instalment_eur: 250, status: 'active', started_at: today() });
  }],
  ['Retirer les primes', d => { d.rows = d.rows.filter(r => !/PRIME|BONUS|EXCEPTIONNEL/i.test(r.payment_label)); }],
];

function ibanValid(iban) {
  const s = (iban || '').replace(/\s/g, '').toUpperCase();
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]{8,30}$/.test(s)) return false;
  const digits = (s.slice(4) + s.slice(0, 4)).replace(/[A-Z]/g, c => String(c.charCodeAt(0) - 55));
  return BigInt(digits) % 97n === 1n;
}

function guessType(name) {
  const n = name.toLowerCase();
  if (/bulletin|paie|salaire|payslip/.test(n)) return 'payslip';
  if (/releve|relevé|extrait|statement|banque/.test(n)) return 'bank_statement';
  if (/attestation|employeur|certificat/.test(n)) return 'employer_certificate';
  if (/loyer|bail|logement|rent/.test(n)) return 'housing_notice';
  return 'payslip';
}

function guessApplicant(name, applicants) {
  const n = name.toLowerCase();
  return (applicants.find(a => a.name && a.name.toLowerCase().split(/\s+/).some(part => part.length > 2 && n.includes(part))) ?? applicants[0]).id;
}

function blankCase() {
  return {
    case_id: 'SIM-001', status: 'manual_review', created_at: today(), purpose: '',
    loan: { amount_eur: 10000, term_months: 36, monthly_instalment_eur: 300 },
    applicants: [{ id: 'AP-1', role: 'primary', name: '', declared_net_monthly_income_eur: 0, declared_employer: '', primary_iban: '' }],
    employments: [{ applicant_id: 'AP-1', employer_name: '', known_salary_payers: [], employment_type: 'permanent', declared_start_date: '', information_source: 'sandbox', last_updated_at: today() }],
    budget: { calculated_at: today(), income_eur: 0, housing_eur: 700, household_essential_eur: 450, existing_credit_instalments_eur: 0, new_credit_instalment_eur: 300, remaining_living_eur: 0, threshold_eur: 1000, meets_budget_rule: false, source: 'sandbox' },
    commitments: { as_of: today(), items: [] }, notes: [], documents: [],
  };
}

async function loadTemplate(name) {
  const draft = { template: name, files: {}, mode: state.draft?.mode ?? 'form' };
  if (name === 'sample') {
    const base = `/samples/${SAMPLE.id}/`;
    [draft.case, draft.rows] = await Promise.all([api(base + 'case.json'), api(base + 'income_assignments.json')]);
    for (const f of SAMPLE.files) draft.files[f] = new File([await (await fetch(base + f)).blob()], f, { type: 'application/pdf' });
  } else if (name === 'blank') {
    draft.case = blankCase(); draft.rows = [];
  } else {
    const raw = await api(`/api/cases/${name}/raw`);
    draft.case = raw.case; draft.rows = raw.income_assignments;
    draft.case.case_id = `${name}-SIM`;
  }
  state.draft = draft;
}

async function sandbox() {
  state.view = { kind: 'sandbox-form' };
  setAssistant(false);
  if (!state.draft) {
    $('#main').innerHTML = '<div class="loading">Préparation du dossier d\'exemple…</div>';
    await loadTemplate('sample');
  }
  renderSandbox();
}

function setPath(obj, path, value) {
  const keys = path.split('.');
  const last = keys.pop();
  const target = keys.reduce((o, k) => o[k], obj);
  target[last] = value;
}

function field(label, path, value, { type = 'text', step, hint, attrs = '' } = {}) {
  return `<label class="field"><span>${label}</span>
    <input type="${type}" data-path="${path}" value="${esc(value ?? '')}" ${step ? `step="${step}"` : ''} ${attrs}>
    ${hint ? `<small>${hint}</small>` : ''}</label>`;
}

function applicantOptions(selected) {
  return state.draft.case.applicants.map(a => `<option value="${a.id}" ${a.id === selected ? 'selected' : ''}>${esc(a.name || a.id)}</option>`).join('');
}

function renderSandbox() {
  const d = state.draft, c = d.case;
  const starts = [
    ['sample', `${SAMPLE.id} · dossier sain`, 'Nouveau dossier jamais vu par l\'outil, PDF compris. Doit passer sans faux positif.'],
    ...state.queue.map(q => [q.case_id, `${q.case_id} · ${q.applicants.join(' & ')}`, 'Copie modifiable du dossier, avec ses PDF d\'origine.']),
    ['blank', 'Dossier vierge', 'Saisissez vos propres données et déposez vos PDF.'],
  ];
  const docsAttached = c.documents.filter(doc => d.files[doc.filename]).length;

  $('#main').innerHTML = `
    <div class="crumbs"><a href="#/">File de revue</a> / Tester un dossier</div>
    <div class="case-head">
      <div>
        <h1 class="page-title">Tester un dossier</h1>
        <p class="page-sub">Modifiez un dossier ou créez le vôtre, déposez des PDF, puis lancez la revue. Le résultat est une simulation, que vous pouvez ensuite ajouter à la file de revue.</p>
      </div>
      <div class="segmented" role="group" aria-label="Mode d'édition">
        <button data-mode="form" aria-pressed="${d.mode === 'form'}">Formulaire</button>
        <button data-mode="json" aria-pressed="${d.mode === 'json'}">JSON</button>
      </div>
    </div>

    <h2 class="section" style="margin-top:20px">1 · Point de départ</h2>
    <div class="start-cards">${starts.map(([key, title, text]) => `
      <button class="card start" data-template="${key}" aria-pressed="${d.template === key}"><b>${esc(title)}</b><span>${esc(text)}</span></button>`).join('')}
    </div>

    <h2 class="section" style="margin-top:22px">2 · Et si… <span class="muted" style="text-transform:none;letter-spacing:0;font-weight:400">un clic modifie le dossier</span></h2>
    <div class="suggestions">${WHAT_IFS.map(([label], i) => `<button data-whatif="${i}">${label}</button>`).join('')}</div>

    <h2 class="section" style="margin-top:22px">3 · Le dossier</h2>
    <div id="editor"></div>

    <div class="runbar card">
      <span class="meta"><b>${esc(c.case_id)}</b> · ${c.applicants.length} demandeur${c.applicants.length > 1 ? 's' : ''} · ${d.rows.length} versement${d.rows.length > 1 ? 's' : ''} · ${c.documents.length} pièce${c.documents.length > 1 ? 's' : ''} dont ${docsAttached} jointe${docsAttached > 1 ? 's' : ''}</span>
      <p id="sandbox-error" class="error" role="alert"></p>
      <button id="run" class="btn primary">Lancer la revue →</button>
    </div>`;

  $$('[data-template]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { await loadTemplate(b.dataset.template); } catch (e) { toast(e.message); }
    renderSandbox();
  });
  $$('[data-whatif]').forEach(b => b.onclick = () => {
    if (!syncJson()) return;
    const [label, apply] = WHAT_IFS[+b.dataset.whatif];
    apply(state.draft); renderSandbox(); toast(`Appliqué : ${label}`);
  });
  $$('.segmented button').forEach(b => b.onclick = () => {
    if (!syncJson()) return;
    state.draft.mode = b.dataset.mode; renderSandbox();
  });
  $('#run').onclick = runSandbox;
  d.mode === 'json' ? renderJsonEditor($('#editor')) : renderForm($('#editor'));
}

// In JSON mode the textareas are the source of truth until we leave them.
function syncJson() {
  if (state.draft.mode !== 'json') return true;
  try {
    state.draft.case = JSON.parse($('#case-json').value);
    state.draft.rows = JSON.parse($('#rows-json').value);
    return true;
  } catch (e) {
    $('#sandbox-error').textContent = 'JSON invalide : ' + e.message;
    return false;
  }
}

function renderJsonEditor(root) {
  root.innerHTML = `<div class="sandbox-grid">
    <label>Dossier <code>GET /cases/{id}</code><textarea id="case-json" spellcheck="false">${esc(JSON.stringify(state.draft.case, null, 2))}</textarea></label>
    <label>Attributions <code>GET /cases/{id}/income-assignments</code><textarea id="rows-json" spellcheck="false">${esc(JSON.stringify(state.draft.rows, null, 2))}</textarea></label>
  </div>${documentsCard()}`;
  wireDocuments(root);
}

function renderForm(root) {
  const c = state.draft.case;
  root.innerHTML = `<div class="form-grid">
    <section class="card form-section">
      <h3>Crédit demandé</h3>
      <div class="fields">
        ${field('Référence', 'case_id', c.case_id)}
        ${field('Objet', 'purpose', c.purpose, { attrs: 'placeholder="Ex. : véhicule, travaux…"' })}
        ${field('Montant (€)', 'loan.amount_eur', c.loan.amount_eur, { type: 'number', step: 100 })}
        ${field('Durée (mois)', 'loan.term_months', c.loan.term_months, { type: 'number', step: 1 })}
        ${field('Mensualité (€)', 'loan.monthly_instalment_eur', c.loan.monthly_instalment_eur, { type: 'number', step: 10 })}
      </div>
    </section>
    <section class="card form-section">
      <h3>Budget du ménage</h3>
      <div class="fields">
        ${field('Logement (€/mois)', 'budget.housing_eur', c.budget.housing_eur, { type: 'number', step: 10, hint: 'Loyer ou crédit immobilier, compté une fois par ménage.' })}
        ${field('Dépenses essentielles (€/mois)', 'budget.household_essential_eur', c.budget.household_essential_eur, { type: 'number', step: 10 })}
      </div>
      <h3 style="margin-top:16px">Crédits en cours</h3>
      <div id="commitments">${c.commitments.items.map((it, i) => `
        <div class="line-row">
          <select data-commit="${i}" data-key="applicant_id" aria-label="Demandeur">${applicantOptions(it.applicant_id)}</select>
          <select data-commit="${i}" data-key="type" aria-label="Type">${Object.entries(COMMITMENT_TYPES).map(([k, v]) => `<option value="${k}" ${k === it.type ? 'selected' : ''}>${v}</option>`).join('')}</select>
          <input type="number" step="10" data-commit="${i}" data-key="monthly_instalment_eur" value="${it.monthly_instalment_eur}" aria-label="Mensualité">
          <button class="icon-del" data-del-commit="${i}" aria-label="Supprimer">×</button>
        </div>`).join('') || '<p class="meta">Aucun crédit en cours.</p>'}</div>
      <button class="btn small" id="add-commit">＋ Ajouter un crédit</button>
    </section>
  </div>

  <section class="card form-section" style="margin-top:16px">
    <h3>Demandeurs</h3>
    <div class="applicants">${c.applicants.map((a, i) => {
      const iban = a.primary_iban, ok = ibanValid(iban);
      return `<div class="applicant-card">
        <div class="applicant-top"><b>${i === 0 ? 'Demandeur principal' : 'Co-demandeur'}</b>${i > 0 ? `<button class="icon-del" data-del-applicant="${i}" aria-label="Retirer le co-demandeur">×</button>` : ''}</div>
        <div class="fields">
          ${field('Nom', `applicants.${i}.name`, a.name)}
          ${field('Revenu net déclaré (€/mois)', `applicants.${i}.declared_net_monthly_income_eur`, a.declared_net_monthly_income_eur, { type: 'number', step: 10 })}
          ${field('Employeur', `applicants.${i}.declared_employer`, a.declared_employer, { attrs: `data-employer="${i}"` })}
          ${field('IBAN principal', `applicants.${i}.primary_iban`, iban, {
            hint: iban ? (ok ? '<span style="color:var(--ok)">✓ Clé de contrôle valide</span>' : '<span style="color:var(--bad)">✕ Clé de contrôle invalide</span>') : 'Ex. : BE46 0631 2345 6789',
            attrs: `data-iban="${i}"` })}
        </div></div>`;
    }).join('')}</div>
    ${c.applicants.length < 2 ? '<button class="btn small" id="add-applicant">＋ Ajouter un co-demandeur</button>' : ''}
  </section>

  <section class="card form-section" style="margin-top:16px">
    <h3>Versements reçus <span class="muted" style="font-weight:400;font-size:13px">ce que la banque voit arriver sur les comptes</span></h3>
    <div class="scroll"><table class="data rows-table">
      <thead><tr><th>Demandeur</th><th>Mois</th><th>Montant (€)</th><th>Libellé</th><th>Payeur</th><th></th></tr></thead>
      <tbody>${state.draft.rows.map((r, i) => `<tr>
        <td><select data-row="${i}" data-key="applicant_id" aria-label="Demandeur">${applicantOptions(r.applicant_id)}</select></td>
        <td><input type="month" data-row="${i}" data-key="month" value="${esc(r.month)}" aria-label="Mois"></td>
        <td><input type="number" step="10" data-row="${i}" data-key="amount_eur" value="${r.amount_eur}" aria-label="Montant"></td>
        <td><input type="text" data-row="${i}" data-key="payment_label" value="${esc(r.payment_label)}" aria-label="Libellé"></td>
        <td><input type="text" data-row="${i}" data-key="payer_name" value="${esc(r.payer_name)}" aria-label="Payeur"></td>
        <td><button class="icon-del" data-del-row="${i}" aria-label="Supprimer">×</button></td></tr>`).join('')
        || '<tr><td colspan="6" class="meta">Aucun versement : ajoutez au moins un salaire par demandeur.</td></tr>'}</tbody>
    </table></div>
    <div class="chips" style="margin-top:10px">${c.applicants.map((a, i) => `
      <button class="btn small" data-add-salary="${i}">＋ Salaire de ${esc(a.name || a.id)}</button>
      <button class="btn small" data-add-bonus="${i}">＋ Prime</button>`).join('')}
      <button class="btn small" data-add-other>＋ Virement privé</button>
    </div>
    <p class="meta" style="margin:8px 0 0">Le score et les signaux d'attribution sont calculés à l'envoi : payeur connu de l'employeur, compte principal, libellé de salaire.</p>
  </section>
  ${documentsCard()}`;

  // Plain fields: write through to the draft without re-rendering (keeps focus).
  $$('[data-path]', root).forEach(input => input.oninput = () => {
    setPath(state.draft.case, input.dataset.path, input.type === 'number' ? num(input.value) : input.value);
    if (input.dataset.employer) {
      const i = +input.dataset.employer, a = c.applicants[i];
      const emp = c.employments.find(e => e.applicant_id === a.id);
      if (emp) { emp.employer_name = input.value; emp.known_salary_payers = [input.value, ...emp.known_salary_payers.slice(1).filter(p => p !== input.value)]; }
    }
    if (input.dataset.iban) {
      const ok = ibanValid(input.value);
      input.nextElementSibling.innerHTML = input.value ? (ok ? '<span style="color:var(--ok)">✓ Clé de contrôle valide</span>' : '<span style="color:var(--bad)">✕ Clé de contrôle invalide</span>') : '';
    }
  });
  $$('[data-commit]', root).forEach(el => el.oninput = () => {
    c.commitments.items[+el.dataset.commit][el.dataset.key] = el.type === 'number' ? num(el.value) : el.value;
  });
  $$('[data-row]', root).forEach(el => el.oninput = () => {
    state.draft.rows[+el.dataset.row][el.dataset.key] = el.type === 'number' ? num(el.value) : el.value;
  });
  const rerender = () => renderSandbox();
  $$('[data-del-commit]', root).forEach(b => b.onclick = () => { c.commitments.items.splice(+b.dataset.delCommit, 1); rerender(); });
  $$('[data-del-row]', root).forEach(b => b.onclick = () => { state.draft.rows.splice(+b.dataset.delRow, 1); rerender(); });
  $$('[data-del-applicant]', root).forEach(b => b.onclick = () => {
    const gone = c.applicants.splice(+b.dataset.delApplicant, 1)[0];
    c.employments = c.employments.filter(e => e.applicant_id !== gone.id);
    state.draft.rows = state.draft.rows.filter(r => r.applicant_id !== gone.id);
    c.commitments.items = c.commitments.items.filter(it => it.applicant_id !== gone.id);
    c.documents.forEach(doc => { if (doc.applicant_id === gone.id) doc.applicant_id = c.applicants[0].id; });
    rerender();
  });
  $('#add-commit', root).onclick = () => {
    c.commitments.items.push({ id: `COM-${Date.now() % 100000}`, applicant_id: c.applicants[0].id, type: 'consumer_credit', monthly_instalment_eur: 100, status: 'active', started_at: today() });
    rerender();
  };
  $('#add-applicant', root)?.addEventListener('click', () => {
    const id = `AP-${Date.now() % 100000}`;
    c.applicants.push({ id, role: 'co_applicant', name: '', declared_net_monthly_income_eur: 0, declared_employer: '', primary_iban: '' });
    c.employments.push({ applicant_id: id, employer_name: '', known_salary_payers: [], employment_type: 'permanent', declared_start_date: '', information_source: 'sandbox', last_updated_at: today() });
    rerender();
  });
  const nextMonth = applicantId => {
    const months = state.draft.rows.filter(r => r.applicant_id === applicantId).map(r => r.month).sort();
    if (!months.length) { const d = new Date(); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); }
    const [y, m] = months.at(-1).split('-').map(Number);
    return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, '0')}`;
  };
  const addRow = (a, kind) => {
    const month = kind === 'bonus' ? (state.draft.rows.filter(r => r.applicant_id === a.id).map(r => r.month).sort().at(-1) ?? nextMonth(a.id)) : nextMonth(a.id);
    const employer = a.declared_employer || 'Employeur';
    state.draft.rows.push({
      applicant_id: a.id, month,
      amount_eur: kind === 'salary' ? (a.declared_net_monthly_income_eur || 2000) : kind === 'bonus' ? 300 : 500,
      payment_label: kind === 'salary' ? `${employer.toUpperCase()} SALAIRE ${month.slice(5)}` : kind === 'bonus' ? `${employer.toUpperCase()} PRIME` : 'VIREMENT FAMILLE',
      payer_name: kind === 'other' ? 'Private Transfer' : employer,
    });
    rerender();
  };
  $$('[data-add-salary]', root).forEach(b => b.onclick = () => addRow(c.applicants[+b.dataset.addSalary], 'salary'));
  $$('[data-add-bonus]', root).forEach(b => b.onclick = () => addRow(c.applicants[+b.dataset.addBonus], 'bonus'));
  $('[data-add-other]', root).onclick = () => addRow(c.applicants.at(-1), 'other');
  wireDocuments(root);
}

function documentsCard() {
  const d = state.draft, c = d.case;
  const bundled = d.template !== 'blank' && d.template !== 'sample';
  return `<section class="card form-section" style="margin-top:16px">
    <h3>Pièces justificatives</h3>
    <div class="dropzone big" id="drop">
      <div><b>Déposez vos PDF ici</b><br><span class="meta">Type et demandeur sont devinés d'après le nom du fichier, vous pouvez les corriger.
        Les PDF inconnus sont lus par ${esc(state.me?.assistant ?? 'le modèle')} en quelques secondes.</span></div>
      <label class="btn file">Choisir des fichiers<input id="pdfs" type="file" accept="application/pdf" multiple></label>
    </div>
    <div class="doc-rows">${c.documents.map((doc, i) => {
      const file = d.files[doc.filename];
      const status = file ? ['PDF joint', 'ok'] : bundled ? ["PDF d'origine", 'neutral'] : ['PDF manquant', 'warn'];
      return `<div class="line-row doc-row">
        <span class="fn" title="${esc(doc.filename)}">${esc(doc.filename)}</span>
        <select data-doc="${i}" data-key="type" aria-label="Type">${Object.entries(DOC_TYPES).map(([k, v]) => `<option value="${k}" ${k === doc.type ? 'selected' : ''}>${v}</option>`).join('')}</select>
        <select data-doc="${i}" data-key="applicant_id" aria-label="Demandeur">${applicantOptions(doc.applicant_id)}</select>
        <span class="pill ${status[1]}">${status[0]}</span>
        <button class="icon-del" data-del-doc="${i}" aria-label="Retirer">×</button>
      </div>`;
    }).join('') || '<p class="meta">Aucune pièce. Sans pièce, la revue porte sur les seuls flux et le budget.</p>'}</div>
  </section>`;
}

function wireDocuments(root) {
  const d = state.draft, c = d.case;
  const add = files => {
    if (!syncJson()) return;
    for (const f of files) {
      if (!(f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf'))) { toast(`${f.name} n'est pas un PDF`); continue; }
      d.files[f.name] = f;
      if (!c.documents.some(doc => doc.filename === f.name)) {
        c.documents.push({ id: `DOC-${c.documents.length + 1}`, filename: f.name, type: guessType(f.name), applicant_id: guessApplicant(f.name, c.applicants) });
      }
    }
    renderSandbox();
  };
  $('#pdfs', root).onchange = e => { add(e.target.files); e.target.value = ''; };
  const drop = $('#drop', root);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); add(e.dataTransfer.files); };
  $$('[data-doc]', root).forEach(el => el.onchange = () => { c.documents[+el.dataset.doc][el.dataset.key] = el.value; });
  $$('[data-del-doc]', root).forEach(b => b.onclick = () => {
    if (!syncJson()) return;
    const [doc] = c.documents.splice(+b.dataset.delDoc, 1);
    delete d.files[doc.filename];
    renderSandbox();
  });
}

// Fill what the API would have computed, from what the agent typed.
function normalise(draft) {
  const c = structuredClone(draft.case);
  const rows = structuredClone(draft.rows);
  const sum = xs => xs.reduce((a, b) => a + num(b), 0);
  c.applicants.forEach((a, i) => { a.role = i === 0 ? 'primary' : 'co_applicant'; a.primary_iban = (a.primary_iban || '').replace(/\s/g, '').toUpperCase(); });
  const income = sum(c.applicants.map(a => a.declared_net_monthly_income_eur));
  const credits = sum(c.commitments.items.filter(it => it.status !== 'closed').map(it => it.monthly_instalment_eur));
  const [maxAmount, maxTerm, low, high] = c.applicants.length > 1 ? [25000, 60, 1450, 1650] : [15000, 48, 1000, 1150];
  const threshold = num(c.loan.amount_eur) <= maxAmount && num(c.loan.term_months) <= maxTerm ? low : high;
  const remaining = income - num(c.budget.housing_eur) - num(c.budget.household_essential_eur) - credits - num(c.loan.monthly_instalment_eur);
  Object.assign(c.budget, {
    income_eur: income, existing_credit_instalments_eur: credits, new_credit_instalment_eur: num(c.loan.monthly_instalment_eur),
    remaining_living_eur: remaining, threshold_eur: threshold, meets_budget_rule: remaining >= threshold,
  });
  rows.forEach((r, i) => {
    const a = c.applicants.find(x => x.id === r.applicant_id) ?? c.applicants[0];
    const emp = c.employments.find(e => e.applicant_id === a.id);
    const payers = [...(emp?.known_salary_payers ?? []), a.declared_employer].filter(Boolean).map(p => p.toLowerCase());
    const matches = payers.includes((r.payer_name || '').toLowerCase());
    const salaryLike = /SALAIRE|PAIE|PAYROLL|PRIME|BONUS/i.test(r.payment_label || '');
    Object.assign(r, {
      assignment_id: r.assignment_id || `AS-SIM-${i + 1}`, payment_reference: r.payment_reference || `TX-SIM-${i + 1}`,
      currency: 'EUR', applicant_id: a.id, credited_account_iban: r.credited_account_iban || a.primary_iban,
      income_type_candidate: 'salary', amount_eur: num(r.amount_eur),
      confidence: r.confidence ?? (matches ? 0.95 : salaryLike ? 0.5 : 0.25),
      signals: r.signals ?? { matches_declared_employer: matches, credited_to_primary_account: true, salary_like_label: salaryLike },
    });
  });
  return { c, rows };
}

function validate(c, rows) {
  const problems = [];
  if (!c.case_id?.trim()) problems.push('la référence du dossier');
  c.applicants.forEach((a, i) => {
    const who = i === 0 ? 'demandeur principal' : 'co-demandeur';
    if (!a.name?.trim()) problems.push(`le nom du ${who}`);
    if (!a.primary_iban) problems.push(`l'IBAN du ${who}`);
  });
  if (num(c.loan.amount_eur) <= 0 || num(c.loan.term_months) <= 0) problems.push('le montant et la durée du crédit');
  rows.forEach((r, i) => { if (!/^\d{4}-\d{2}$/.test(r.month || '')) problems.push(`le mois du versement n°${i + 1}`); });
  return problems;
}

async function runSandbox() {
  if (!syncJson()) return;
  const err = $('#sandbox-error'), btn = $('#run');
  const { c, rows } = normalise(state.draft);
  const problems = validate(c, rows);
  if (problems.length) { err.textContent = 'À compléter : ' + problems.join(', ') + '.'; return; }
  err.textContent = '';
  const form = new FormData();
  form.append('case', JSON.stringify(c));
  form.append('income_assignments', JSON.stringify(rows));
  const files = c.documents.map(doc => state.draft.files[doc.filename]).filter(Boolean);
  files.forEach(f => form.append('files', f));
  btn.disabled = true;
  btn.textContent = files.length ? `Lecture de ${files.length} pièce${files.length > 1 ? 's' : ''}…` : 'Revue en cours…';
  try {
    const review = await api('/api/reviews', { method: 'POST', body: form });
    state.lastSim = {
      kind: 'sandbox', review, tab: 'synthese', loan: c.loan,
      doc: review.documents.find(x => x.reliability !== 'consistent')?.document_id ?? review.documents[0]?.document_id,
      uploads: Object.fromEntries(files.map(f => [f.name, URL.createObjectURL(f)])),
      payload: { c, rows, files },
    };
    location.hash = '#/tester/resultat';
  } catch (e) {
    err.textContent = e.message; btn.disabled = false; btn.textContent = 'Lancer la revue →';
  }
}

async function addToQueue() {
  const { c, rows, files } = state.lastSim.payload, btn = $('#add-to-queue');
  const form = new FormData();
  form.append('case', JSON.stringify(c));
  form.append('income_assignments', JSON.stringify(rows));
  files.forEach(f => form.append('files', f));
  btn.disabled = true; btn.textContent = 'Ajout…';
  try {
    await api('/api/cases', { method: 'POST', body: form });
    state.queue = await api('/api/queue');
    state.lastSim = null; state.draft = null;
    toast(`${c.case_id} ajouté à la file de revue`);
    location.hash = `#/case/${encodeURIComponent(c.case_id)}`;
  } catch (e) {
    toast(e.message); btn.disabled = false; btn.textContent = '＋ Ajouter à la file de revue';
  }
}

async function removeCase() {
  const id = state.view.caseId;
  if (!confirm(`Retirer ${id} de la file ? Ses décisions et son journal restent conservés.`)) return;
  try {
    await api(`/api/cases/${encodeURIComponent(id)}`, { method: 'DELETE' });
    state.queue = await api('/api/queue');
    toast(`${id} retiré de la file`);
    location.hash = '#/';
  } catch (e) { toast(e.message); }
}

function showSimResult() {
  if (!state.lastSim) return sandbox();
  state.view = state.lastSim;
  renderCase();
  scrollTo({ top: 0 });
}

// --- Boot ------------------------------------------------------------------------------
(async () => {
  initTheme();
  try {
    [state.me, state.queue] = await Promise.all([api('/api/me'), api('/api/queue')]);
  } catch (e) {
    $('#main').innerHTML = `<div class="loading">Impossible de joindre l'API : ${esc(e.message)}</div>`;
    return;
  }
  addEventListener('hashchange', route);
  route();
})();
