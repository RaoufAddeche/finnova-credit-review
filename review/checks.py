"""Cross-checks between the API data and the documents.

Each check is a small pure function: ``(ReviewContext) -> list[Finding]``.
Adding one is a one-line change to ``CHECKS``. A check that flags a document
also records it in ``ctx.flagged`` — figures from a flagged document are never
used in the reviewed budget, only in an explicit "if confirmed" scenario.

Wording discipline (rule from 02_Regles_Metier.pdf): a check describes what
it observed and what would settle it. It never concludes to fraud.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from review.extraction import DocumentExtraction
from review.forensics import PdfFingerprint, outlier_signals
from review.models import Action, ApplicantIncome, Finding

CREDIT_LINE = re.compile(r"financement|cr[ée]dit|pr[êe]t|leasing|mensualit", re.IGNORECASE)
DOC_TYPES = {
    "payslip": "le bulletin",
    "bank_statement": "le relevé",
    "employer_certificate": "l'attestation",
    "housing_notice": "l'avis de loyer",
}
DATE = re.compile(r"\b(\d{2})/(\d{2})(?:/(\d{4}))?\b")


@dataclass
class Doc:
    entry: dict  # the manifest entry from the case API
    data: DocumentExtraction | None
    print_: PdfFingerprint

    @property
    def ref(self) -> str:
        return f"{self.entry['id']} ({self.entry['filename']})"


@dataclass
class Adjustment:
    """A figure seen only in a flagged document: shown as a scenario, never applied silently."""

    label: str
    source: str
    income_delta: float = 0.0
    credits_delta: float = 0.0


@dataclass
class ReviewContext:
    case: dict
    incomes: dict[str, ApplicantIncome]
    docs: list[Doc]
    iban_owners: dict[str, str]  # IBAN -> "CR-101 / AP-101" for every applicant in the portfolio
    flagged: set[str] = field(default_factory=set)
    adjustments: list[Adjustment] = field(default_factory=list)

    def applicant(self, applicant_id: str) -> dict:
        return next(a for a in self.case["applicants"] if a["id"] == applicant_id)


# --- Helpers -------------------------------------------------------------


def iban_is_valid(iban: str) -> bool:
    """ISO 13616 mod-97 check: a mistyped or invented account number fails it."""
    iban = iban.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{8,30}", iban):
        return False
    digits = "".join(str(int(c, 36)) for c in iban[4:] + iban[:4])
    return int(digits) % 97 == 1


def parse_date(raw: str) -> date | None:
    """Parse DD/MM/YYYY. Returns None for impossible dates such as 31/09."""
    d, m, y = (int(x) for x in raw.split("/"))
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def euros(value: float) -> str:
    return f"{value:,.0f} €".replace(",", " ")


# --- Income checks -------------------------------------------------------


def check_declared_income(ctx: ReviewContext) -> list[Finding]:
    findings = []
    for inc in ctx.incomes.values():
        if inc.retained_eur is None:
            findings.append(
                Finding(
                    kind="contradiction",
                    severity="critical",
                    title=f"Aucun revenu récurrent rattaché à {inc.name}",
                    detail="Aucune attribution de revenu exploitable.",
                    sources=["GET /income-assignments"],
                    uncertainty="Revenu non vérifiable par les flux.",
                    action=Action(
                        type="request_document", text=f"Demander les trois derniers bulletins et relevés de {inc.name}"
                    ),
                )
            )
            continue
        gap = inc.declared_eur - inc.retained_eur
        if abs(gap) < 1:
            findings.append(
                Finding(
                    kind="fact",
                    severity="info",
                    title=f"Revenu de {inc.name} confirmé à {euros(inc.retained_eur)}",
                    detail="Le revenu déclaré correspond aux versements récurrents observés.",
                    sources=["GET /cases", "GET /income-assignments"],
                )
            )
            continue
        one_offs = [line for line in inc.lines if line.treatment == "one_off" and abs(line.amount_eur - gap) < 1]
        if one_offs:
            bonus = one_offs[0]
            findings.append(
                Finding(
                    kind="fact",
                    severity="warning",
                    title=f"Le revenu déclaré de {inc.name} inclut une prime ponctuelle",
                    detail=(
                        f"Déclaré {euros(inc.declared_eur)} = récurrent {euros(inc.retained_eur)} "
                        f"+ {bonus.label} {euros(bonus.amount_eur)} ({bonus.month}). "
                        f"Revenu retenu : {euros(inc.retained_eur)}. Le score {bonus.confidence:.2f} "
                        "mesure l'attribution, pas la récurrence."
                    ),
                    sources=["GET /cases", bonus.assignment_id],
                )
            )
        else:
            findings.append(
                Finding(
                    kind="contradiction",
                    severity="warning",
                    title=f"Écart de {euros(gap)} sur le revenu de {inc.name}",
                    detail=f"Déclaré {euros(inc.declared_eur)}, versements récurrents {euros(inc.retained_eur)}.",
                    sources=["GET /cases", "GET /income-assignments"],
                    uncertainty="Origine de l'écart non expliquée.",
                    action=Action(type="verify", text=f"Faire expliquer l'écart de revenu par {inc.name}"),
                )
            )
    return findings


def check_split_and_aliases(ctx: ReviewContext) -> list[Finding]:
    findings = []
    for inc in ctx.incomes.values():
        split = [
            m
            for m in inc.monthly_recurring
            if sum(1 for line in inc.lines if line.month == m and line.treatment == "recurring") > 1
        ]
        if split:
            findings.append(
                Finding(
                    kind="fact",
                    severity="info",
                    title=f"Salaire de {inc.name} versé en plusieurs fois",
                    detail=f"Mois {', '.join(split)} : versements additionnés avant comparaison.",
                    sources=[
                        line.assignment_id
                        for line in inc.lines
                        if line.month in split and line.treatment == "recurring"
                    ],
                )
            )
        aliases = {
            line.payer for line in inc.lines if line.treatment == "recurring" and line.reason.startswith("Alias")
        }
        if aliases:
            findings.append(
                Finding(
                    kind="fact",
                    severity="info",
                    title=f"Salaire de {inc.name} versé par un alias connu",
                    detail=f"{', '.join(aliases)} figure dans known_salary_payers : versements retenus malgré un score plus bas.",
                    sources=["GET /cases (employments)"],
                )
            )
        for line in inc.lines:
            if line.treatment == "excluded":
                findings.append(
                    Finding(
                        kind="fact",
                        severity="warning",
                        title=f"Versement de {euros(line.amount_eur)} écarté ({inc.name})",
                        detail=f"« {line.label} » de {line.payer}, {line.month} : {line.reason}. "
                        "Classé « salary » en amont mais sans aucun signal employeur.",
                        sources=[line.assignment_id],
                    )
                )
    return findings


def check_payslips(ctx: ReviewContext) -> list[Finding]:
    findings = []
    for doc in ctx.docs:
        if doc.entry["type"] != "payslip" or doc.data is None:
            continue
        inc = ctx.incomes[doc.entry["applicant_id"]]
        month = _doc_month(doc.data)
        paid = inc.monthly_recurring.get(month)
        if paid is not None and abs(paid - (doc.data.recurring_net_eur or 0)) >= 1:
            ctx.flagged.add(doc.entry["id"])
            findings.append(
                Finding(
                    kind="contradiction",
                    severity="warning",
                    title=f"Bulletin {month} de {inc.name} différent des versements",
                    detail=f"Bulletin {euros(doc.data.recurring_net_eur or 0)}, versements {euros(paid)}.",
                    sources=[doc.ref, "GET /income-assignments"],
                    uncertainty="Lequel des deux est juste.",
                    action=Action(
                        type="verify", text=f"Rapprocher le bulletin {month} de {inc.name} et le relevé de compte"
                    ),
                )
            )
    return findings


def _doc_month(data: DocumentExtraction) -> str | None:
    if not data.period_start:
        return None
    _, m, y = data.period_start.split("/")
    return f"{y}-{m}"


# --- Document checks -----------------------------------------------------


def check_identity_and_account(ctx: ReviewContext) -> list[Finding]:
    findings, foreign = [], {}
    for doc in ctx.docs:
        if doc.data is None:
            continue
        applicant = ctx.applicant(doc.entry["applicant_id"])
        if doc.data.holder_name and doc.data.holder_name.lower() != applicant["name"].lower():
            ctx.flagged.add(doc.entry["id"])
            findings.append(
                Finding(
                    kind="contradiction",
                    severity="critical",
                    title=f"Nom différent sur {doc.entry['filename']}",
                    detail=f"Document au nom de {doc.data.holder_name}, pièce rattachée à {applicant['name']}.",
                    sources=[doc.ref],
                    action=Action(type="verify", text=f"Vérifier le rattachement de {doc.entry['id']}"),
                )
            )
        iban = (doc.data.iban or "").replace(" ", "")
        if iban and iban != applicant["primary_iban"]:
            ctx.flagged.add(doc.entry["id"])
            foreign.setdefault((iban, applicant["id"]), []).append(doc)

    # One finding per foreign IBAN, however many documents print it.
    for (iban, applicant_id), docs in foreign.items():
        applicant = ctx.applicant(applicant_id)
        problems = [f"ne correspond pas au compte principal de {applicant['name']} ({applicant['primary_iban']})"]
        if not iban_is_valid(iban):
            problems.append("sa clé de contrôle mod-97 est invalide : ce numéro ne peut pas exister")
        near = [
            owner
            for known, owner in ctx.iban_owners.items()
            if len(known) == len(iban) and sum(a != b for a, b in zip(known, iban, strict=True)) == 1
        ]
        if near:
            problems.append(f"il ne diffère que d'un chiffre de l'IBAN de {', '.join(near)}")
        names = " et ".join(d.entry["filename"] for d in docs)
        findings.append(
            Finding(
                kind="contradiction",
                severity="critical",
                title=f"IBAN incohérent sur {names}",
                detail=f"L'IBAN {iban} " + " ; ".join(problems) + ".",
                sources=[*(d.ref for d in docs), "GET /cases (applicants)"],
                uncertainty="Erreur de saisie, compte secondaire ou pièce non authentique : non tranché.",
                action=Action(
                    type="request_document", text=f"Demander un RIB et un relevé du compte réel de {applicant['name']}"
                ),
            )
        )
    return findings


def check_dates(ctx: ReviewContext) -> list[Finding]:
    findings = []
    for doc in ctx.docs:
        if doc.data is None:
            continue
        d = doc.data
        printed = [v for v in (d.period_start, d.period_end, d.issued_at, d.effective_from) if v]
        printed += [f.value for f in d.other_fields if DATE.fullmatch(f.value)]
        impossible = sorted({raw for raw in printed if parse_date(raw) is None})
        problems = [f"date impossible {raw}" for raw in impossible]

        # Movements dated after the period the statement claims to cover.
        end = parse_date(d.period_end) if d.period_end else None
        year = d.period_start.split("/")[2] if d.period_start else None
        if year and d.period_end:
            # An impossible end date (31/09) is read as the last real day of that month.
            end = end or parse_date("30/" + "/".join(d.period_end.split("/")[1:]))
            for line in d.other_lines:
                for dd, mm, yy in DATE.findall(line.label):
                    when = parse_date(f"{dd}/{mm}/{yy or year}")
                    if when and end and when > end:
                        problems.append(f"mouvement « {line.label} » postérieur à la fin de période")
        if problems:
            ctx.flagged.add(doc.entry["id"])
            findings.append(
                Finding(
                    kind="contradiction",
                    severity="critical",
                    title=f"Dates incohérentes sur {doc.entry['filename']}",
                    detail=_sentence(" ; ".join(problems)),
                    sources=[doc.ref],
                    uncertainty="Un relevé bancaire émis par la banque ne présente normalement pas ces erreurs.",
                    action=Action(
                        type="request_document",
                        text=f"Obtenir {DOC_TYPES.get(doc.entry['type'], 'la pièce')} directement auprès de l'émetteur",
                    ),
                )
            )
    return findings


def check_employer_certificate(ctx: ReviewContext) -> list[Finding]:
    findings = []
    for doc in ctx.docs:
        if doc.entry["type"] != "employer_certificate" or doc.data is None or doc.data.recurring_net_eur is None:
            continue
        inc = ctx.incomes[doc.entry["applicant_id"]]
        stated = doc.data.recurring_net_eur
        if inc.retained_eur is None or abs(stated - inc.retained_eur) < 1:
            continue
        ctx.flagged.add(doc.entry["id"])
        gap = stated - inc.retained_eur
        months = [m for m in inc.monthly_recurring if not d_before(m, doc.data.effective_from)]
        detail = (
            f"L'attestation indique {euros(stated)} depuis le {doc.data.effective_from}, "
            f"mais les versements de {', '.join(months)} sont de {euros(inc.retained_eur)}"
        )
        payslip = next(
            (
                p
                for p in ctx.docs
                if p.entry["type"] == "payslip" and p.entry["applicant_id"] == doc.entry["applicant_id"] and p.data
            ),
            None,
        )
        if payslip:
            detail += f", comme le bulletin {payslip.entry['id']}"
        detail += "."
        excluded = [line for line in inc.lines if line.treatment == "excluded" and abs(line.amount_eur - gap) < 1]
        if excluded:
            detail += f" L'écart ({euros(gap)}) est égal au versement écarté « {excluded[0].label} »."
        findings.append(
            Finding(
                kind="contradiction",
                severity="critical",
                title=f"Attestation employeur contredite par les flux et le bulletin ({inc.name})",
                detail=detail,
                sources=[doc.ref, *(line.assignment_id for line in inc.lines if line.treatment == "recurring")],
                uncertainty="Une augmentation non encore versée reste possible, mais elle n'est pas étayée.",
                action=Action(
                    type="verify", text="Contacter directement le service RH de l'employeur pour confirmer le salaire"
                ),
            )
        )
        ctx.adjustments.append(
            Adjustment(
                label=f"Revenu de l'attestation retenu ({euros(stated)} pour {inc.name})",
                source=doc.ref,
                income_delta=gap,
            )
        )
    return findings


def d_before(month: str, raw: str | None) -> bool:
    if not raw:
        return False
    start = parse_date(raw)
    return bool(start) and month < f"{start.year}-{start.month:02d}"


def check_housing(ctx: ReviewContext) -> list[Finding]:
    findings = []
    budget = ctx.case["budget"]
    for doc in ctx.docs:
        if doc.entry["type"] != "housing_notice" or doc.data is None or doc.data.rent_eur is None:
            continue
        if abs(doc.data.rent_eur - budget["housing_eur"]) < 1:
            continue
        findings.append(
            Finding(
                kind="fact",
                severity="warning",
                title=f"Loyer passé de {euros(budget['housing_eur'])} à {euros(doc.data.rent_eur)}",
                detail=(
                    f"Applicable depuis le {doc.data.effective_from} ; le budget du {budget['calculated_at']} "
                    "ne l'intègre pas. Le nouveau loyer est utilisé dans le budget revu."
                ),
                sources=[doc.ref, "GET /cases (budget, notes)"],
                action=Action(type="correct", text=f"Mettre à jour le loyer du dossier à {euros(doc.data.rent_eur)}"),
            )
        )
    return findings


def check_undeclared_commitments(ctx: ReviewContext) -> list[Finding]:
    findings = []
    known = {c["monthly_instalment_eur"] for c in ctx.case["commitments"]["items"] if c["status"] == "active"}
    for doc in ctx.docs:
        if doc.entry["type"] != "bank_statement" or doc.data is None:
            continue
        debits = [line for line in doc.data.other_lines if line.amount_eur < 0 and CREDIT_LINE.search(line.label)]
        if not debits:
            continue
        amount = abs(debits[0].amount_eur)
        if amount in known:
            continue
        flagged = doc.entry["id"] in ctx.flagged
        findings.append(
            Finding(
                kind="hypothesis",
                severity="critical",
                title=f"Crédit non répertorié de {euros(amount)}/mois possible",
                detail=(
                    f"Le relevé montre {len(debits)} prélèvement(s) « {debits[0].label.rsplit(' ', 1)[0]} » de {euros(amount)}, "
                    f"absent(s) des engagements synchronisés au {ctx.case['commitments']['as_of']}."
                    + (" La pièce qui le révèle est elle-même incohérente." if flagged else "")
                ),
                sources=[doc.ref, "GET /cases (commitments)"],
                uncertainty="Existence et montant du crédit à confirmer par une source indépendante.",
                action=Action(type="verify", text="Interroger la centrale des crédits pour un financement auto actif"),
            )
        )
        ctx.adjustments.append(
            Adjustment(
                label=f"Crédit auto de {euros(amount)} confirmé",
                source=doc.ref,
                credits_delta=amount,
            )
        )
    return findings


def check_freshness(ctx: ReviewContext) -> list[Finding]:
    budget, commitments = ctx.case["budget"], ctx.case["commitments"]
    findings = []
    if commitments["as_of"] < budget["calculated_at"]:
        findings.append(
            Finding(
                kind="fact",
                severity="warning",
                title="Engagements antérieurs au calcul du budget",
                detail=f"Engagements synchronisés au {commitments['as_of']}, budget calculé au {budget['calculated_at']}.",
                sources=["GET /cases (commitments, budget)"],
                uncertainty="Un engagement souscrit depuis n'apparaîtrait pas.",
                action=Action(type="verify", text="Resynchroniser les engagements avant décision"),
            )
        )
    for note in ctx.case["notes"]:
        if note["created_at"] > budget["calculated_at"]:
            findings.append(
                Finding(
                    kind="fact",
                    severity="info",
                    title=f"Note postérieure au budget ({note['created_at']})",
                    detail=f"{note['author']} : « {note['text']} »",
                    sources=["GET /cases (notes)"],
                )
            )
    return findings


def check_technical_signals(ctx: ReviewContext) -> list[Finding]:
    findings = []
    for doc in ctx.docs:
        peers = [d.print_ for d in ctx.docs if d is not doc]
        signals = outlier_signals(doc.print_, peers)
        if len(signals) >= 2:
            findings.append(
                Finding(
                    kind="hypothesis",
                    severity="warning",
                    title=f"Signaux techniques atypiques sur {doc.entry['filename']}",
                    detail="; ".join(signals) + ". Indice à apprécier, pas une preuve.",
                    sources=[doc.ref],
                    uncertainty="Une banque peut produire ses PDF avec un autre outil que l'employeur.",
                    action=Action(
                        type="escalate", text="Transmettre les pièces signalées à l'équipe de contrôle documentaire"
                    ),
                )
            )
    return findings


# Order matters only for the report: income first, then documents, then context.
CHECKS = [
    check_declared_income,
    check_split_and_aliases,
    check_payslips,
    check_identity_and_account,
    check_dates,
    check_employer_certificate,
    check_housing,
    check_undeclared_commitments,
    check_freshness,
    check_technical_signals,
]
