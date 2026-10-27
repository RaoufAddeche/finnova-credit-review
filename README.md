# FinNova · Credit Case Review Assistant

Cas pratique **AI Automation Engineer** : assister un agent quand un dossier de
crédit nécessite une revue complémentaire. On rassemble l'API, les justificatifs
et les règles métier, puis on restitue ce qui est établi, ce qui se contredit et
ce qui reste à confirmer. **La décision reste à l'agent.**

> Données, personnes et règles entièrement fictives (fournies dans `case/`).

---

## Le problème

Les deux dossiers sont marqués `meets_budget_rule: true` par l'API.
Une fois revus, **aucun des deux ne l'est de façon sûre** :

| | Budget historique | Budget revu | Seuil | Statut |
|---|---:|---:|---:|---|
| **CR-101** | 1 030 € ✓ | **580 € ✕** | 1 000 € | Verdict stable : non respecté dans tous les scénarios |
| **CR-202** | 2 110 € ✓ | **1 860 € ✓** | 1 450 € | **Conditionnel** : 1 430 € ✕ si le crédit auto de 430 € est confirmé |

Pourquoi l'écart :

- **Le budget est une photographie.** Il est antérieur au nouveau loyer de CR-101
  (600 € → 720 € au 01/10) et aux engagements de CR-202 (synchronisés au 31/08).
- **`confidence` n'est pas un montant.** Les primes ponctuelles ont les meilleurs
  scores (0,99), et pourtant elles ne sont pas un revenu mensuel. Un virement
  familial est classé `salary` en amont.
- **Les documents se contredisent.** L'attestation employeur de CR-202 annonce
  2 450 €, alors que le bulletin et trois mois de versements donnent 1 950 €.
  L'IBAN imprimé échoue au contrôle mod-97. Le relevé est daté du « 31/09 » et
  contient un mouvement du 12/10.

## La solution

```
 API Dossier ─┐                                        ┌─► Budget : scénarios
 API Income  ─┼─► Collecte ─► Rapprochement revenus ─┐ │
 PDF ─► Extraction IA (transcription seule) ─────────┼─┼─► Points d'attention
 PDF ─► Empreinte technique (sans IA) ───────────────┘ │   (constat / contradiction / hypothèse)
                                                        └─► Actions proposées ─► Agent
```

**La frontière de l'IA est la décision de conception centrale.** Le modèle a
*un seul* rôle : transcrire ce qui est imprimé sur un PDF dans un schéma strict
(`review/extraction/base.py`). Il ne voit ni le budget, ni les seuils, ni les
autres pièces, et on ne lui demande jamais si un document est authentique.

Tout le reste est du Python déterministe et testé, donc reproductible et
auditable. Ce sont trois propriétés qu'un LLM n'offre pas, et qu'une décision
de crédit exige.

Détails qui comptent :

- **Les dates restent telles qu'imprimées.** Un modèle à qui l'on demande une date
  ISO « corrigerait » le 31/09 et effacerait justement l'indice recherché. La
  validation appartient au code.
- **Une pièce incohérente n'alimente jamais le budget revu.** Ses chiffres
  n'apparaissent que dans un scénario explicite « Si confirmé : … ».
- **Revenu retenu = mois récurrent le plus bas.** Les versements fractionnés
  (PART1 + SOLDE) sont additionnés, les primes isolées et les payeurs inconnus
  écartés, chaque fois avec la raison.
- **Vocabulaire encadré.** Un indice n'est jamais présenté comme une fraude
  (un test le vérifie). Les signaux techniques des PDF (producteur, codec,
  horodatage) sont restitués comme des signaux, pas comme des preuves.

## Lancer

```bash
make install
make api      # terminal 1 — API FinNova fournie, :8000
make app      # terminal 2 — console agent, http://127.0.0.1:8001
make review   # ou en CLI : out/CR-101.json, out/CR-202.agent.json
make test
```

Extraction : `EXTRACTION_PROVIDER=mock` (défaut, hors ligne, transcriptions
saisies à la main), `claude` ou `openai` (lecture des PDF par le modèle), via `.env`.

## Structure

| Fichier | Rôle |
|---|---|
| `review/client.py` | Les deux ressources de l'API FinNova, rien d'autre |
| `review/extraction/` | Frontière IA : schéma, prompt, providers mock / Claude / OpenAI |
| `review/forensics.py` | Empreinte technique des PDF, sans IA |
| `review/income.py` | Revenus retenus, ponctuels et écartés, avec la raison |
| `review/checks.py` | Un contrôle = une fonction pure ; un ajout = une ligne dans `CHECKS` |
| `review/budget.py` | Règle du reste à vivre et grille des seuils |
| `review/pipeline.py` | Orchestration, scénarios, actions, synthèse |
| `review/app.py` + `static/` | Console agent |

## Limites et suite

- **Extraction** : mesurer la précision du provider IA contre les transcriptions
  de référence (`fixtures/extractions.json` sert déjà de jeu d'évaluation), et
  envoyer en revue humaine tout champ illisible.
- **Sources externes** : centrale des crédits, vérification d'IBAN et contact
  employeur sont aujourd'hui proposés comme actions, pas automatisés.
- **Traçabilité** : historiser chaque revue (entrées, version des règles, sorties)
  pour l'audit.
- **Synthèse en langage naturel** : un LLM pourrait reformuler les constats pour
  l'agent, à partir des seuls `Finding` et avec citation obligatoire des sources.
