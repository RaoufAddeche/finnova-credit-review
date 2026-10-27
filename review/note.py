"""The review note: one printable page per case, for the file or a committee.

Rendered server-side as plain HTML with print styles, so the browser's
"Save as PDF" gives the document — no PDF engine to install or maintain.
It carries the rules version and the review digest, like the decisions.
"""

from html import escape

from review.checks import euros
from review.models import Review
from review.store import DECISIONS, RULES_VERSION, action_key, digest

KIND_LABELS = {"contradiction": "Contradictions", "hypothesis": "Hypothèses non confirmées", "fact": "Constats établis"}
SEVERITY = {"critical": "Critique", "warning": "Attention", "info": "Info"}
STATUS = {"confirmed": "Verdict stable", "conditional": "Conditionnel", "unresolved": "Non résolu"}
RELIABILITY = {"consistent": "Cohérente", "inconsistent": "Incohérente", "unreadable": "Non lue"}


def render(review: Review, decisions: list[dict], action_states: dict, actor: str, generated_at: str) -> str:
    e = escape
    reviewed = review.scenarios[0]
    names = " & ".join(i.name for i in review.incomes)

    scenario_rows = "".join(
        f"<tr><td>{e(s.label)}</td><td class=num>{euros(s.income_eur)}</td><td class=num>{euros(s.housing_eur)}</td>"
        f"<td class=num>{euros(s.existing_credit_instalments_eur)}</td><td class=num><b>{euros(s.remaining_living_eur)}</b></td>"
        f"<td>{'Respecté' if s.meets_rule else 'Non respecté'}</td></tr>"
        for s in [review.historical, *review.scenarios]
    )
    findings = ""
    for kind, label in KIND_LABELS.items():
        items = [f for f in review.findings if f.kind == kind]
        if not items:
            continue
        findings += (
            f"<h3>{label}</h3><ol>"
            + "".join(
                f"<li><b>[{SEVERITY[f.severity]}] {e(f.title)}</b><br>{e(f.detail)}"
                + (f"<br><i>Reste à confirmer : {e(f.uncertainty)}</i>" if f.uncertainty else "")
                + f"<br><span class=src>Sources : {e(', '.join(f.sources))}</span></li>"
                for f in items
            )
            + "</ol>"
        )
    incomes = "".join(
        f"<tr><td>{e(i.name)}</td><td class=num>{euros(i.declared_eur)}</td>"
        f"<td class=num><b>{euros(i.retained_eur) if i.retained_eur is not None else '—'}</b></td>"
        f"<td>{e('; '.join(f'{line.label} {euros(line.amount_eur)} : {line.reason}' for line in i.lines if line.treatment != 'recurring')) or '—'}</td></tr>"
        for i in review.incomes
    )
    documents = "".join(
        f"<tr><td>{e(d.document_id)}</td><td>{e(d.filename)}</td><td>{RELIABILITY[d.reliability]}</td></tr>"
        for d in review.documents
    )
    actions = "".join(
        f"<li>{'☑' if action_states.get(action_key(a.text), {}).get('done') else '☐'} {e(a.text)}</li>"
        for a in review.actions
    )
    if decisions:
        last = decisions[0]
        decision = (
            f"<p><b>{e(DECISIONS[last['decision']])}</b> — {e(last['actor'])}, {e(last['created_at'])}</p>"
            f"<p>Motif : {e(last['reason'])}</p>"
            f"<p class=src>Règles {e(last['rules_version'])} · empreinte {e(last['review_digest'])}"
            + (
                " · <b>la revue a changé depuis cette décision</b>"
                if last["review_digest"] != digest(review.model_dump_json())
                else ""
            )
            + "</p>"
        )
    else:
        decision = "<p>Aucune décision enregistrée à ce jour.</p>"

    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<title>Note de revue {e(review.case_id)}</title>
<style>
  @page {{ size: A4; margin: 16mm 14mm; }}
  body {{ font: 10.5pt/1.45 "IBM Plex Sans", "Segoe UI", Arial, sans-serif; color: #131725; max-width: 780px; margin: 24px auto; padding: 0 16px; }}
  header {{ border-bottom: 2px solid #2743A6; padding-bottom: 10px; margin-bottom: 14px; }}
  .brand {{ color: #2743A6; font-weight: 700; letter-spacing: .04em; font-size: 9pt; }}
  h1 {{ font-size: 18pt; margin: 4px 0; }} h2 {{ font-size: 12pt; margin: 18px 0 6px; color: #2743A6; }}
  h3 {{ font-size: 10.5pt; margin: 10px 0 4px; }}
  .meta, .src {{ color: #565D77; font-size: 9pt; }}
  .summary {{ background: #F3F5FB; border-left: 3px solid #2743A6; padding: 8px 12px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 9.5pt; }}
  th, td {{ text-align: left; padding: 4px 6px; border-bottom: 1px solid #D7DCEC; vertical-align: top; }}
  th {{ font-size: 8.5pt; text-transform: uppercase; color: #565D77; }}
  .num {{ text-align: right; white-space: nowrap; }}
  ol, ul {{ padding-left: 18px; }} li {{ margin-bottom: 6px; break-inside: avoid; }}
  footer {{ margin-top: 20px; border-top: 1px solid #D7DCEC; padding-top: 6px; }}
  .toolbar {{ text-align: right; margin-bottom: 8px; }}
  .toolbar button {{ font: inherit; padding: 6px 14px; border-radius: 6px; border: 0; background: #2743A6; color: #fff; cursor: pointer; }}
  @media print {{ .toolbar {{ display: none; }} body {{ margin: 0; max-width: none; }} }}
</style></head>
<body>
<div class="toolbar"><button onclick="print()">Enregistrer en PDF / imprimer</button></div>
<header>
  <div class="brand">FINNOVA · NOTE DE REVUE DE DOSSIER</div>
  <h1>{e(review.case_id)} — {e(names)}</h1>
  <div class="meta">Généré le {e(generated_at)} par {e(actor)} · règles {RULES_VERSION} · empreinte {digest(review.model_dump_json())} · extraction {e(review.extraction_provider)}</div>
</header>
<p class="summary">{e(review.summary)}</p>
<p><b>Statut du budget :</b> {STATUS[review.budget_status]} · reste à vivre revu {euros(reviewed.remaining_living_eur)} pour un seuil de {euros(reviewed.threshold_eur)}.</p>
<h2>Budget par scénario</h2>
<table><tr><th>Scénario</th><th class=num>Revenus</th><th class=num>Logement</th><th class=num>Crédits</th><th class=num>RAV</th><th>Critère</th></tr>{scenario_rows}</table>
<h2>Points d'attention</h2>{findings}
<h2>Revenus</h2>
<table><tr><th>Demandeur</th><th class=num>Déclaré</th><th class=num>Retenu</th><th>Écarté ou ponctuel</th></tr>{incomes}</table>
<h2>Pièces</h2>
<table><tr><th>ID</th><th>Fichier</th><th>Fiabilité</th></tr>{documents}</table>
<h2>Actions</h2><ul>{actions}</ul>
<h2>Décision de l'agent</h2>{decision}
<footer class="src">Assistant de revue : aucune décision automatique. Un indice documentaire n'est jamais une preuve. Données fictives.</footer>
</body></html>"""
