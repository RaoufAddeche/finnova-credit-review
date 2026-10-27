"""Deux API métier locales et fictives. Aucun accès bancaire réel ni service LLM."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

ROOT=Path(__file__).resolve().parents[1]
DB=json.loads((ROOT/'data/cases.json').read_text(encoding='utf-8'))

class Loan(BaseModel):
    amount_eur: float=Field(description='Montant demandé, euros')
    term_months: int=Field(description='Durée du nouveau crédit, mois')
    monthly_instalment_eur: float=Field(description='Mensualité fournie par le moteur de crédit fictif, euros')
class Applicant(BaseModel):
    id: str
    role: Literal['primary','co_applicant']
    name: str
    declared_net_monthly_income_eur: float
    declared_employer: str
    primary_iban: str
class Employment(BaseModel):
    applicant_id: str
    employer_name: str
    known_salary_payers: list[str]
    employment_type: str
    declared_start_date: str
    information_source: str
    last_updated_at: str
class Budget(BaseModel):
    calculated_at: str=Field(description='Date du calcul historique, qui peut précéder les pièces récentes')
    income_eur: float
    housing_eur: float
    household_essential_eur: float
    existing_credit_instalments_eur: float
    new_credit_instalment_eur: float
    remaining_living_eur: float
    threshold_eur: float
    meets_budget_rule: bool
    source: str
class Commitment(BaseModel):
    id: str
    applicant_id: str
    type: str
    monthly_instalment_eur: float
    status: str
    started_at: str
class CommitmentsSnapshot(BaseModel):
    as_of: str=Field(description='Date de dernière synchronisation des engagements')
    items: list[Commitment]
class CaseNote(BaseModel):
    created_at: str
    author: str
    text: str
class DocumentEntry(BaseModel):
    id: str
    filename: str=Field(description='PDF présent dans le répertoire documents/ fourni aux candidats')
    type: str
    applicant_id: str
class CaseContext(BaseModel):
    case_id: str
    status: str
    created_at: str
    purpose: str
    loan: Loan
    applicants: list[Applicant]
    employments: list[Employment]
    budget: Budget
    commitments: CommitmentsSnapshot
    notes: list[CaseNote]
    documents: list[DocumentEntry]
class IncomeSignals(BaseModel):
    matches_declared_employer: bool
    credited_to_primary_account: bool
    salary_like_label: bool
class IncomeAssignment(BaseModel):
    assignment_id: str
    applicant_id: str
    month: str=Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$',description='Mois de rattachement YYYY-MM, sans date de transaction')
    amount_eur: float
    currency: str
    payment_reference: str
    payment_label: str
    payer_name: str
    credited_account_iban: str
    income_type_candidate: str=Field(description='Catégorie candidate fournie en amont ; ne garantit pas un salaire récurrent')
    confidence: float=Field(ge=0,le=1,description='Probabilité/score d’attribution au candidat salaire; ne préjuge pas du montant ni de la récurrence')
    signals: IncomeSignals

app=FastAPI(
    title='FinNova | API de revue de crédit fictive',
    version='3.0.0',
    description=(
        'Environnement local entièrement fictif. **Deux ressources seulement** : '
        '(1) contexte d’une demande de crédit et (2) attributions de revenus déjà calculées. '
        'Le budget est une photographie historique. Les attributions contiennent déjà le montant, '
        'le payeur, le libellé et le mois de rattachement : aucune API de transactions brutes n’est nécessaire. '
        '**Confidence = qualité de l’attribution, et non montant, récurrence ou authenticité.** '
        'Les PDF image originaux sont fournis séparément dans `documents/`.'
    ),
    openapi_tags=[
        {'name':'01 · Contexte','description':'Crédit, demandeurs, employeurs déclarés, budget, engagements, notes et manifeste documentaire.'},
        {'name':'02 · Income assignments','description':'Versements potentiellement salariaux déjà attribués à un demandeur et à un mois (sans jour d’opération).'}
    ]
)

def _case(case_id: str):
    c=DB['cases'].get(case_id)
    if c is None: raise HTTPException(status_code=404,detail='Dossier inexistant')
    return c

@app.get('/api/v1/cases/{case_id}',tags=['01 · Contexte'],response_model=CaseContext,summary='Crédit, demandeurs et contexte budgétaire',description='Récupérer les informations métier déjà disponibles pour ce dossier. Les dates de calcul du budget et de synchronisation des engagements peuvent différer.',responses={200:{'content':{'application/json':{'example':{k:v for k,v in DB['cases']['CR-101'].items() if k!='income_assignments'}}}}})
def get_case(case_id: str):
    c=_case(case_id)
    return {k:v for k,v in c.items() if k!='income_assignments'}

@app.get('/api/v1/cases/{case_id}/income-assignments',tags=['02 · Income assignments'],response_model=list[IncomeAssignment],summary='Versements déjà assignés comme revenus potentiels',description='Une ligne = un versement candidat, rattaché au mois YYYY-MM et au demandeur. Plusieurs versements pour une même personne et un même mois sont possibles. Les bonus ponctuels peuvent avoir un score élevé.',responses={200:{'content':{'application/json':{'example':DB['cases']['CR-101']['income_assignments'][:2]}}}})
def get_assignments(case_id: str,applicant_id: str | None = Query(default=None,description='Filtre facultatif par demandeur'),from_month: str | None = Query(default=None,pattern=r'^\d{4}-(0[1-9]|1[0-2])$'),to_month: str | None = Query(default=None,pattern=r'^\d{4}-(0[1-9]|1[0-2])$')):
    c=_case(case_id)
    if applicant_id is not None and applicant_id not in {a['id'] for a in c['applicants']}:
        raise HTTPException(status_code=404,detail='Demandeur inexistant pour ce dossier')
    if from_month and to_month and from_month>to_month:
        raise HTTPException(status_code=422,detail='La borne initiale ne peut pas dépasser la borne finale')
    return [r for r in c['income_assignments'] if (applicant_id is None or r['applicant_id']==applicant_id) and (not from_month or r['month']>=from_month) and (not to_month or r['month']<=to_month)]
