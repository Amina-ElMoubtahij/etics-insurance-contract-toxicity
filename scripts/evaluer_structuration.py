
import csv
import json
import re
import unicodedata
import sys
from pathlib import Path

RACINE_PROJET = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE_PROJET))

from src.ingestion.ingest import ingest_pdf
from src.structuration.schemas import StructureExtracted
from src.structuration.validator import validate_structure


# ============================================================
# Configuration
# ============================================================

RACINE = Path(__file__).resolve().parents[1]
DOSSIER_PDF = RACINE / "data" / "raw" / "pdf"
DOSSIER_CHECKPOINTS = RACINE / "data" / "staging" / "structure_checkpoints"
DOSSIER_SORTIE = RACINE / "data" / "staging"

DOCUMENTS = [
    {
        "nom": "1516108H_CG_sante_responsable_salarie_hospitalier.pdf",
        "type": "NOTICE",
        "checkpoint": "3f85b9928274df2b93d6",
        "chunks": 8,
    },
    {
        "nom": "972115D.pdf",
        "type": "CG",
        "checkpoint": "93a5f9a09dec0bc79e8d",
        "chunks": 20,
    },
    {
        "nom": "CG-AUTO-REFERENCE-180209-E-06-2023.pdf",
        "type": "CG",
        "checkpoint": "132baa54631f28cda0ca",
        "chunks": 16,
    },
    {
        "nom": "CG-sante-decembre-2025.pdf",
        "type": "CG",
        "checkpoint": "46a0d9a6c09ec4fba56d",
        "chunks": 13,
    },
    {
        "nom": "CG_SANLAM_AUTO.pdf",
        "type": "CG",
        "checkpoint": "8eafac6380a15ffb67ac",
        "chunks": 11,
    },
    {
        "nom": "Conditions.generales.EpargneVie.pdf",
        "type": "CG",
        "checkpoint": "551edfa78e8ab919e36d",
        "chunks": 5,
    },
    {
        "nom": "conditionsGeneralesMRHJMaif.pdf",
        "type": "CG",
        "checkpoint": "c93d20129691952b14e4",
        "chunks": 14,
    },
    {
        "nom": "pdf-mon-auto-cg.pdf",
        "type": "CG",
        "checkpoint": "a07038cd066ef5347d18",
        "chunks": 25,
    },
]


# ============================================================
# Normalisation
# ============================================================

def normaliser(texte):
    texte = unicodedata.normalize("NFKD", texte.lower())
    texte = "".join(
        c for c in texte
        if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", " ", texte).strip()


# ============================================================
# Lecture du PDF avec marqueurs de pages
# ============================================================

def lire_pdf(chemin):
    res = ingest_pdf(chemin)
    texte = res["texte"]
    pages = re.findall(r"\[\[PAGE\s+(\d+)\]\]", texte)
    return texte, len(pages)


# ============================================================
# Parcours récursif des sections et clauses
# ============================================================

def parcourir_sections(sections):
    for section in sections:
        yield section

        enfants = getattr(section, "sous_sections", []) or []
        yield from parcourir_sections(enfants)


def extraire_clauses(sections):
    clauses = []

    for section in parcourir_sections(sections):
        for clause in getattr(section, "clauses", []) or []:
            texte = getattr(clause, "texte", "")
            if texte and texte.strip():
                clauses.append(texte.strip())

    return clauses


# ============================================================
# Couverture des pages
# ============================================================

def calculer_couverture_pages(sections, nombre_pages):
    pages_couvertes = set()

    for section in parcourir_sections(sections):
        debut = getattr(section, "page_debut", None)
        fin = getattr(section, "page_fin", None)

        if (
            isinstance(debut, int)
            and isinstance(fin, int)
            and 1 <= debut <= fin <= nombre_pages
        ):
            pages_couvertes.update(range(debut, fin + 1))

    pages_manquantes = sorted(
        set(range(1, nombre_pages + 1)) - pages_couvertes
    )

    taux = (
        len(pages_couvertes) / nombre_pages * 100
        if nombre_pages else None
    )

    return len(pages_couvertes), pages_manquantes, taux


# ============================================================
# Chargement des checkpoints
# ============================================================

def charger_checkpoints(document):
    dossier = DOSSIER_CHECKPOINTS / document["checkpoint"]

    sections = []
    fichiers_valides = 0

    for numero in range(1, document["chunks"] + 1):
        chemin = dossier / f"chunk_{numero:04d}.json"

        if not chemin.is_file():
            print(f"  Checkpoint manquant : {chemin.name}")
            continue

        try:
            contenu = chemin.read_text(encoding="utf-8")
            structure = StructureExtracted.model_validate_json(contenu)

            sections.extend(structure.sections)
            fichiers_valides += 1

        except Exception as erreur:
            print(
                f"  Checkpoint invalide : {chemin.name} "
                f"({type(erreur).__name__})"
            )

    return sections, fichiers_valides


# ============================================================
# Evaluation d'un document
# ============================================================

def evaluer_document(document):
    nom = document["nom"]
    chemin_pdf = DOSSIER_PDF / nom

    print(f"\nEvaluation : {nom}")

    if not chemin_pdf.is_file():
        print("  PDF introuvable.")
        return {
            "document": nom,
            "type": document["type"],
            "pages": 0,
            "pages_couvertes": 0,
            "pages_manquantes": "",
            "taux_couverture_pct": None,
            "chunks_attendus": document["chunks"],
            "chunks_valides": 0,
            "sections": 0,
            "clauses": 0,
            "clauses_evaluables": 0,
            "clauses_retrouvees": 0,
            "taux_correspondance_pct": None,
            "erreurs_validation": None,
            "statut": "PDF introuvable",
        }

    texte, nombre_pages = lire_pdf(chemin_pdf)

    sections, chunks_valides = charger_checkpoints(document)

    sections_toutes = list(parcourir_sections(sections))
    clauses = extraire_clauses(sections)

    # Couverture des pages
    pages_couvertes, pages_manquantes, taux_couverture = (
        calculer_couverture_pages(sections, nombre_pages)
    )

    # Correspondance exacte des clauses
    source_normalisee = normaliser(texte)

    clauses_evaluables = [
        clause for clause in clauses
        if len(normaliser(clause)) >= 30
    ]

    clauses_retrouvees = sum(
        1
        for clause in clauses_evaluables
        if normaliser(clause) in source_normalisee
    )

    if clauses_evaluables:
        taux = (
            clauses_retrouvees / len(clauses_evaluables)
        ) * 100
    else:
        taux = None

    # Validation structurelle
    erreurs = validate_structure(sections, texte)

    if chunks_valides < document["chunks"]:
        statut = "Checkpoints incomplets"
    elif erreurs:
        statut = "A_REVOIR"
    else:
        statut = "VALIDE"

    resultat = {
        "document": nom,
        "type": document["type"],
        "pages": nombre_pages,
        "pages_couvertes": pages_couvertes,
        "pages_manquantes": ",".join(map(str, pages_manquantes)),
        "taux_couverture_pct": (
            round(taux_couverture, 2)
            if taux_couverture is not None else None
        ),
        "chunks_attendus": document["chunks"],
        "chunks_valides": chunks_valides,
        "sections": len(sections_toutes),
        "clauses": len(clauses),
        "clauses_evaluables": len(clauses_evaluables),
        "clauses_retrouvees": clauses_retrouvees,
        "taux_correspondance_pct": (
            round(taux, 2) if taux is not None else None
        ),
        "erreurs_validation": len(erreurs),
        "statut": statut,
    }

    # Affichage des résultats
    print(f"  Pages : {nombre_pages}")

    if taux_couverture is not None:
        print(
            f"  Couverture des pages : "
            f"{pages_couvertes}/{nombre_pages} "
            f"({taux_couverture:.2f}%)"
        )
    else:
        print("  Couverture des pages : N/A")

    print(f"  Pages manquantes : {pages_manquantes}")
    print(f"  Checkpoints : {chunks_valides}/{document['chunks']}")
    print(f"  Sections : {len(sections_toutes)}")
    print(f"  Clauses : {len(clauses)}")

    print(
        f"  Correspondance exacte : "
        f"{clauses_retrouvees}/{len(clauses_evaluables)}"
    )

    print(f"  Erreurs Validator : {len(erreurs)}")
    print(f"  Statut : {statut}")

    if erreurs:
        print("  Exemples de problèmes :")
        for probleme in erreurs[:5]:
            print("   -", probleme)

    return resultat


# ============================================================
# Programme principal
# ============================================================

def main():
    DOSSIER_SORTIE.mkdir(parents=True, exist_ok=True)

    resultats = []

    print("=" * 65)
    print("EVALUATION DE LA STRUCTURATION DOCUMENTAIRE")
    print("=" * 65)

    for document in DOCUMENTS:
        resultat = evaluer_document(document)
        resultats.append(resultat)

    # CSV
    chemin_csv = DOSSIER_SORTIE / "evaluation_structuration.csv"

    with chemin_csv.open(
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as fichier:
        writer = csv.DictWriter(
            fichier,
            fieldnames=list(resultats[0].keys())
        )
        writer.writeheader()
        writer.writerows(resultats)

    # JSON
    chemin_json = DOSSIER_SORTIE / "evaluation_structuration.json"

    rapport = {
        "nombre_documents": len(resultats),

        "nombre_documents_complets": sum(
            r["chunks_valides"] == r["chunks_attendus"]
            for r in resultats
        ),

        "nombre_documents_incomplets": sum(
            r["chunks_valides"] != r["chunks_attendus"]
            for r in resultats
        ),

        "total_pages": sum(r["pages"] for r in resultats),

        "total_pages_couvertes": sum(
            r.get("pages_couvertes", 0) for r in resultats
        ),

        "total_sections": sum(r["sections"] for r in resultats),
        "total_clauses": sum(r["clauses"] for r in resultats),

        "total_clauses_evaluables": sum(
            r["clauses_evaluables"] for r in resultats
        ),

        "total_clauses_retrouvees": sum(
            r["clauses_retrouvees"] for r in resultats
        ),

        "total_erreurs_validation": sum(
            r["erreurs_validation"] or 0 for r in resultats
        ),

        "documents": resultats,

        "limites": [
            "Le corpus contient 10 PDF au total, dont 8 CG/NOTICE évalués ici.",
            "Le corpus demandé de 15 documents n'est pas disponible.",
            "La couverture des pages est calculée à partir des intervalles des sections extraites.",
            "Une page non couverte ne signifie pas nécessairement une erreur d'extraction.",
            "La correspondance exacte est un indicateur lexical, pas une mesure complète de qualité sémantique.",
            "Le Gold Standard des clauses est vide : la précision réelle des champs CP ne peut pas être calculée.",
            "Les résultats de classification et d'extraction CP sont évalués séparément."
        ],
    }

    with chemin_json.open("w", encoding="utf-8") as fichier:
        json.dump(
            rapport,
            fichier,
            ensure_ascii=False,
            indent=4
        )

    # Bilan général
    print("\n" + "=" * 65)
    print("BILAN GENERAL")
    print("=" * 65)

    print("Documents :", rapport["nombre_documents"])
    print("Documents complets :", rapport["nombre_documents_complets"])
    print("Pages :", rapport["total_pages"])
    print("Pages couvertes :", rapport["total_pages_couvertes"])
    print("Sections :", rapport["total_sections"])
    print("Clauses :", rapport["total_clauses"])
    print("Clauses retrouvées :", rapport["total_clauses_retrouvees"])
    print("Erreurs Validator :", rapport["total_erreurs_validation"])

    print("\nFichiers générés :")
    print(chemin_csv)
    print(chemin_json)


if __name__ == "__main__":
    main()
