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

## Choix du modèle : mesuré, pas supposé

`python -m review.evaluate <modèles…>` fait lire les 8 PDF à chaque modèle et
compare chaque champ aux transcriptions de référence (`fixtures/extractions.json`).
Un champ inventé compte comme une erreur.

| Modèle | Champs justes | Documents parfaits | Latence moyenne |
|---|---:|---:|---:|
| **gpt-5.5** (retenu) | **100 %** | **8/8** | **3,4 s** |
| gpt-5.4-mini | 98,3 % | 7/8 | 6,0 s |
| gpt-5.4-nano | 98,3 % | 7/8 | 3,4 s |
| gpt-4.1-mini | 94,9 % | 5/8 | 2,9 s |

gpt-5.4-nano a lu l'IBAN du relevé `…5350747035` : c'est l'erreur à ne pas
faire, sur le champ qui porte l'indice principal du dossier. Le volume est
d'environ 1 800 tokens par document : c'est la précision qui tranche, pas le coût.
La première mesure a aussi révélé une ambiguïté du schéma (salaire du relevé lu
comme salaire de bulletin), corrigée dans les descriptions de champs.

## Tester un nouveau dossier

Onglet **« + Tester un dossier »** (ou `POST /api/reviews`) : le JSON des deux API
et les PDF. Une pièce non jointe reprend le PDF fourni du même nom, donc modifier
le JSON suffit pour un « et si ». `samples/CR-303` est un dossier inédit et sain :
l'outil doit le laisser passer sans faux positif, et c'est ce qu'il fait.
Les PDF inconnus sont lus par GPT-5.5 (mode `hybrid`), en parallèle et avec un cache.

## Processus de développement

```
feature/*  ──PR + CI──►  develop  ──PR de release + CI──►  main  ──CD──►  VPS  ──►  test de fumée
```

- **`main`** = production. On n'y pousse jamais directement : on y arrive par une PR de release depuis `develop`.
- **`develop`** = intégration, branche par défaut. Chaque fonctionnalité y arrive par une PR depuis `feature/*`.
- **CI** (`.github/workflows/ci.yml`), à chaque push et chaque PR :
  - `lint` : `ruff check` et `ruff format --check` ;
  - `test` : `pytest` avec couverture, **seuil bloquant à 85 %** (91 % aujourd'hui), entièrement hors ligne ;
  - `docker` : construit l'image, démarre les deux services et vérifie une vraie revue de CR-202.
- **CD**, quand `main` bouge et seulement si les trois jobs passent :
  - le pipeline se connecte au VPS avec une clé SSH **limitée à une seule commande forcée** (`scripts/deploy.sh`), sans shell ni redirection ;
  - le script récupère `main`, reconstruit, vérifie la santé de l'application et **revient automatiquement à la version précédente** si elle ne répond pas ;
  - un test de fumée passe ensuite par Caddy : HTTPS, 401 sans identifiants, revue correcte avec.
- Les décisions et le journal d'audit sont dans un volume : ils survivent aux déploiements.

## Ajouter un dossier à la file

Depuis le résultat d'un test, **« Ajouter à la file de revue »** enregistre le dossier (JSON et PDF) côté serveur
(`POST /api/cases`). Il apparaît dans la file pour tous les agents, avec son auteur, et se traite comme
les autres : décision, actions, assistant, note. Une référence déjà prise est refusée (409).
**« Retirer de la file »** (`DELETE /api/cases/{id}`) ne concerne que les dossiers ajoutés ; le journal d'audit
est conservé, comme il se doit.

## Lancer

```bash
make install
make api      # terminal 1 — API FinNova fournie, :8000
make app      # terminal 2 — console agent, http://127.0.0.1:8001
make review   # ou en CLI : out/CR-101.json, out/CR-202.agent.json
make test
make lint     # ruff check + format --check
```

Extraction via `.env` : `mock` (défaut, hors ligne), `openai` / `claude` (lecture
des PDF par le modèle), ou `hybrid` (références pour les pièces fournies, modèle pour
les PDF téléversés : le mode de la démo en ligne).

Démo en ligne : voir [DEPLOY.md](DEPLOY.md).

## Serveur MCP (lecture seule)

`review/mcp_server.py` expose la revue à n'importe quel agent IA (Claude Desktop, un IDE…) via le
Model Context Protocol. Il est **en lecture seule par conception** : un agent IA peut consulter une
revue, jamais enregistrer une décision, qui reste à l'agent humain. Chaque outil porte l'indication
MCP `readOnlyHint`, et un test vérifie qu'aucun outil d'écriture n'est exposé.

| Outil | Ce qu'il renvoie |
|---|---|
| `list_cases()` | Dossiers, emprunteurs, prêt, statut budgétaire, reste à vivre revu, seuil, points critiques |
| `review_case(case_id)` | Format agent complet, plus les constats classés par nature |
| `get_findings(case_id, kind?, min_severity?)` | Constats filtrés (`fact` / `contradiction` / `hypothesis`, gravité minimale) |
| `get_budget_scenarios(case_id)` | Budget historique et scénarios, avec leurs hypothèses |
| `get_income_reconciliation(case_id)` | Par emprunteur : déclaré, retenu, récurrent par mois, versements et traitement |

Configuration Claude Desktop (l'API FinNova doit tourner, `make api`) :

```json
{"mcpServers": {"finnova-review": {
  "command": "/home/addeche/Documents/wsl_perso/finnova-review/.venv/bin/python",
  "args": ["-m", "review.mcp_server"],
  "cwd": "/home/addeche/Documents/wsl_perso/finnova-review",
  "env": {"FINNOVA_API_URL": "http://127.0.0.1:8000"}
}}}
```

L'extraction utilise le mode `mock` (hors ligne) sauf si `EXTRACTION_PROVIDER` est défini.

## Structure

| Fichier | Rôle |
|---|---|
| `review/client.py` | Les deux ressources de l'API FinNova, rien d'autre |
| `review/extraction/` | Frontière IA : schéma, prompt, providers mock / Claude / OpenAI / hybride |
| `review/evaluate.py` | Banc d'évaluation de l'extraction, modèle par modèle |
| `review/forensics.py` | Empreinte technique des PDF, sans IA |
| `review/income.py` | Revenus retenus, ponctuels et écartés, avec la raison |
| `review/checks.py` | Un contrôle = une fonction pure ; un ajout = une ligne dans `CHECKS` |
| `review/budget.py` | Règle du reste à vivre et grille des seuils |
| `review/pipeline.py` | Orchestration, scénarios, actions, synthèse |
| `review/app.py` + `static/` | Console agent |
| `review/mcp_server.py` | Serveur MCP en lecture seule : la revue consultable par un agent IA, sans décision possible |

## Ce qui n'a pas marché du premier coup

| Problème | Comment je l'ai vu | Ce que j'en ai tiré |
|---|---|---|
| J'ai d'abord lu l'IBAN de l'attestation comme celui de la cliente de CR-101 (`…7034`). C'était `…7035`, un chiffre plus loin. | En zoomant sur le PDF pour saisir les transcriptions de référence | On ne compare pas des IBAN à l'œil : le code vérifie la clé mod-97, et c'est ce contrôle qui montre que le numéro ne peut pas exister. |
| Les quatre modèles rangeaient le salaire vu sur le relevé dans `recurring_net_eur`. | Le banc d'évaluation : la même erreur chez tous les modèles | Une erreur commune à tous les modèles vient souvent du schéma. J'ai précisé les descriptions de champs, et GPT-5.5 est passé à 100 %. |
| Le producteur du relevé s'affichait `ReportLab … \(opensource\` | En relisant le rapport | Les chaînes PDF échappent leurs parenthèses : l'expression régulière a été corrigée. |
| La même anomalie d'IBAN produisait deux alertes (une par pièce) | Dans la console, en me mettant à la place de l'agent | Le bruit coûte de l'attention : une alerte par IBAN, qui liste les pièces concernées. |
| L'endpoint d'envoi de PDF plantait au démarrage | Les tests : `python-multipart` manquait | La dépendance a été ajoutée et l'endpoint est testé. |
| Le premier test en production renvoyait une erreur 422 | Les logs du conteneur | L'erreur venait de ma commande `curl` (`@` envoie un fichier, `<` un texte), pas de l'application. Il faut lire la réponse avant de corriger le code. |

## Limites et suite

- **Extraction** : élargir le jeu d'évaluation (8 pièces aujourd'hui) avec de
  vrais scans dégradés avant toute conclusion sur la précision en production.
- **Sources externes** : centrale des crédits, vérification d'IBAN et contact
  employeur sont aujourd'hui proposés comme actions, pas automatisés.
- **Traçabilité** : historiser chaque revue (entrées, version des règles, sorties)
  pour l'audit.
- **Synthèse en langage naturel** : un LLM pourrait reformuler les constats pour
  l'agent, à partir des seuls `Finding` et avec citation obligatoire des sources.
