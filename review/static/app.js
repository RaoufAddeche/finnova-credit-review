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
    return `<a href="#/case/${q.case_id}" ${q.case_id === current ? 'aria-current="page"' : ''}>
      <span class="q-id">${q.case_id}</span>
      <span class="dot" style="background:var(--${q.meets_rule ? 'ok' : 'bad'})" title="${q.meets_rule ? 'Critère respecté' : 'Critère non respecté'}"></span>
      <span class="q-names">${q.applicants.map(esc).join(' & ')}</span>
      <span class="q-tags"><span class="pill ${tone}">${label}</span>${q.critical ? `<span class="pill bad">${q.critical} critique${q.critical > 1 ? 's' : ''}</span>` : ''}${decided}</span>
    </a>`;
  }).join('');
  $('#side-sandbox').toggleAttribute('aria-current', state.view?.kind === 'sandbox');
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
  else if (page === 'tester') sandbox();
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
        ${sim ? '' : `<a class="btn" href="/note/${r.case_id}" target="_blank" rel="noopener">⎙ Note de revue</a>`}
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
  const src = v.kind === 'sandbox' ? (v.uploads?.[doc.filename] ?? `/documents/${encodeURIComponent(doc.filename)}`) : `/documents/${encodeURIComponent(doc.filename)}`;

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
  const labels = { decision: 'Décision', action_done: 'Action faite', action_reopened: 'Action rouverte', question: "Question à l'assistant", note_exported: 'Note exportée', review_viewed: 'Revue consultée' };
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

// --- Sandbox -------------------------------------------------------------------------
const SAMPLE = { id: 'CR-303', files: ['CR-303_bulletin_08.pdf', 'CR-303_bulletin_09.pdf', 'CR-303_releve_bancaire.pdf'] };
let attached = [];

function sandbox() {
  state.view = { kind: 'sandbox-form' };
  setAssistant(false);
  $('#main').innerHTML = `
    <div class="crumbs"><a href="#/">File de revue</a> / Tester un dossier</div>
    <h1 class="page-title">Tester un dossier</h1>
    <p class="page-sub">Collez un dossier au format des deux API FinNova et joignez ses PDF. Une pièce non jointe reprend le PDF fourni du même nom :
      modifier seulement le JSON suffit pour un « et si ». Les PDF inconnus sont lus par ${esc(state.me?.assistant ?? 'le modèle')}.</p>
    <section class="card" style="margin-top:18px">
      <div class="sandbox-bar" style="margin-top:0">
        <label>Partir de <select id="tpl">
          <option value="sample">${SAMPLE.id} · nouveau dossier d'exemple</option>
          ${state.queue.map(q => `<option value="${q.case_id}">${q.case_id} · ${q.applicants.map(esc).join(' & ')}</option>`).join('')}
        </select></label>
        <a id="dl" class="meta" href="#">Télécharger les fichiers de l'exemple</a>
      </div>
      <div class="sandbox-grid">
        <label>Dossier <code>GET /cases/{id}</code><textarea id="case-json" spellcheck="false"></textarea></label>
        <label>Attributions <code>GET /cases/{id}/income-assignments</code><textarea id="rows-json" spellcheck="false"></textarea></label>
      </div>
      <div class="dropzone" id="drop" style="margin-top:14px">
        <label class="btn file">＋ Joindre des PDF<input id="pdfs" type="file" accept="application/pdf" multiple></label>
        <span class="muted" style="font-size:13px">ou glissez-les ici</span>
        <div id="attached" class="chips"></div>
        <button id="run" class="btn primary" style="margin-left:auto">Analyser le dossier</button>
      </div>
      <p id="sandbox-error" class="error" role="alert" style="margin-top:10px"></p>
    </section>`;

  const tpl = $('#tpl');
  const showAttached = () => {
    $('#attached').innerHTML = attached.map((f, i) => `<span class="chip">${esc(f.name)}<button class="x" data-i="${i}" aria-label="Retirer ${esc(f.name)}">×</button></span>`).join('');
    $$('#attached .x').forEach(b => b.onclick = () => { attached.splice(+b.dataset.i, 1); showAttached(); });
  };
  const addFiles = files => {
    for (const f of files) if (f.type === 'application/pdf' || f.name.endsWith('.pdf')) { attached = attached.filter(a => a.name !== f.name); attached.push(f); }
    showAttached();
  };
  const loadTemplate = async () => {
    attached = [];
    const sample = tpl.value === 'sample', base = `/samples/${SAMPLE.id}/`;
    $('#dl').style.display = sample ? '' : 'none';
    const [caseData, rows] = sample
      ? await Promise.all([api(base + 'case.json'), api(base + 'income_assignments.json')])
      : await api(`/api/cases/${tpl.value}/raw`).then(d => [d.case, d.income_assignments]);
    $('#case-json').value = JSON.stringify(caseData, null, 2);
    $('#rows-json').value = JSON.stringify(rows, null, 2);
    if (sample) attached = await Promise.all(SAMPLE.files.map(async name => new File([await (await fetch(base + name)).blob()], name, { type: 'application/pdf' })));
    showAttached();
  };
  tpl.onchange = loadTemplate;
  $('#dl').onclick = e => {
    e.preventDefault();
    ['case.json', 'income_assignments.json', ...SAMPLE.files].forEach(name => {
      const a = document.createElement('a'); a.href = `/samples/${SAMPLE.id}/${name}`; a.download = name; a.click();
    });
  };
  $('#pdfs').onchange = e => { addFiles(e.target.files); e.target.value = ''; };
  const drop = $('#drop');
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); addFiles(e.dataTransfer.files); };

  $('#run').onclick = async () => {
    const btn = $('#run'), err = $('#sandbox-error');
    err.textContent = '';
    let caseData;
    try { caseData = JSON.parse($('#case-json').value); JSON.parse($('#rows-json').value); }
    catch (e) { err.textContent = 'JSON invalide : ' + e.message; return; }
    const form = new FormData();
    form.append('case', $('#case-json').value);
    form.append('income_assignments', $('#rows-json').value);
    attached.forEach(f => form.append('files', f));
    btn.disabled = true; btn.textContent = 'Lecture des pièces…';
    try {
      const review = await api('/api/reviews', { method: 'POST', body: form });
      state.view = {
        kind: 'sandbox', review, tab: 'synthese', loan: caseData.loan,
        doc: review.documents.find(d => d.reliability !== 'consistent')?.document_id ?? review.documents[0]?.document_id,
        uploads: Object.fromEntries(attached.map(f => [f.name, URL.createObjectURL(f)])),
      };
      renderCase(); renderSidebar(); scrollTo({ top: 0, behavior: 'smooth' });
    } catch (e) {
      err.textContent = e.message; btn.disabled = false; btn.textContent = 'Analyser le dossier';
    }
  };
  loadTemplate();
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
