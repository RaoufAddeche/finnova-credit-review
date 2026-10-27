# FinNova - environnement fictif

## Exécution locale

Prérequis : Python 3.10 ou ultérieur.

```bash
pip install -r requirements.txt
uvicorn api.server:app --reload
```

Swagger interactif : **http://127.0.0.1:8000/docs**  
Spécification OpenAPI : **http://127.0.0.1:8000/openapi.json**

### Deux ressources métier

1. `GET /api/v1/cases/{case_id}` : crédit, demandeurs et employeurs déclarés, photographie budgétaire, engagements connus (avec leur date), notes internes et liste de justificatifs.
2. `GET /api/v1/cases/{case_id}/income-assignments` : attributions de revenu déjà calculées ; **une ligne = un versement candidat**, avec `month` au format `YYYY-MM`, `amount_eur`, `payment_label`, `payer_name`, `credited_account_iban`, `confidence` et les signaux d'attribution. Plusieurs lignes peuvent exister pour le même demandeur et le même mois.

Dossiers : `CR-101` et `CR-202`. Les PDF image sont dans le répertoire `documents/`, avec les noms indiqués dans le manifeste documentaire de l'API de contexte. **Aucun service OCR et aucune extraction structurée des documents ne sont fournis.**

Les données et les règles sont intégralement fictives. Le code du serveur n'est pas un corrigé : il ne réalise ni analyse ni décision.
