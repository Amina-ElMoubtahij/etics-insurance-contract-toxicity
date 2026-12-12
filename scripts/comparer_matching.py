"""Comparaison chiffrée mots-clés vs sémantique vs hybride sur 3 CP.

Responsable : Amina · Tâche 7 (en binôme avec Driss)

Usage :
    python scripts/comparer_matching.py            # fallback cosinus lexical local (sans GPU/Chroma)
    python scripts/comparer_matching.py --chroma   # utilise ChromaDB + intfloat/multilingual-e5-small
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

RACINE_PROJET = Path(__file__).resolve().parents[1]
if str(RACINE_PROJET) not in sys.path:
    sys.path.insert(0, str(RACINE_PROJET))

from src.report.matching import comparer_methodes_matching


def _clauses_sanlam_garanties() -> list[dict]:
    """Sous-ensemble réaliste des clauses de garanties issues de la CG Sanlam Assur'Auto."""
    return [
        {
            "id_clause": 1,
            "titre_section": "I. Responsabilité Civile (R1)",
            "reference": "SAN-AUTO 1 (R1)",
            "theme": "garanties",
            "texte": (
                "La Compagnie couvre la responsabilité civile susceptible d’être engagée "
                "en raison des dommages corporels ou matériels causés à des tiers par le véhicule Assuré."
            ),
        },
        {
            "id_clause": 2,
            "titre_section": "II. Protection Juridique (R2)",
            "reference": "SAN-AUTO 2.3 (R2)",
            "theme": "garanties",
            "texte": (
                "La Compagnie dirige les opérations de défense et recours. L’Assuré doit "
                "fournir les documents servant à fixer le montant des demandes."
            ),
        },
        {
            "id_clause": 3,
            "titre_section": "5. Risque R7 : Dommages collision",
            "reference": "SAN-AUTO 5.1 (R7)",
            "theme": "garanties",
            "texte": (
                "La Compagnie garantit les dommages accidentels subis par le véhicule Assuré "
                "lorsque ces dommages résultent d’une collision avec un véhicule terrestre à moteur."
            ),
        },
        {
            "id_clause": 4,
            "titre_section": "6. Risque R8 : Incendie du véhicule assuré",
            "reference": "SAN-AUTO 6.1 (R8)",
            "theme": "garanties",
            "texte": (
                "La Compagnie garantit les dommages causés au véhicule assuré par incendie, "
                "explosion, chute de la foudre ou embrasement."
            ),
        },
        {
            "id_clause": 5,
            "titre_section": "7. Risque R9 : Vol du véhicule assuré",
            "reference": "SAN-AUTO 7.1 (R9)",
            "theme": "garanties",
            "texte": (
                "De la disparition ou de la détérioration du véhicule Assuré à la suite "
                "d’un vol ou d’une tentative de vol."
            ),
        },
        {
            "id_clause": 6,
            "titre_section": "9. Risque R11 : Bris de glaces",
            "reference": "SAN-AUTO 9.1 (R11)",
            "theme": "garanties",
            "texte": (
                "La Compagnie garantit les dommages subis par : Le pare-brise ; La lunette arrière ; "
                "Les glaces latérales ; Les glaces des portières ; Le toit fixe, ouvrant ou translucide."
            ),
        },
        {
            "id_clause": 7,
            "titre_section": "10. Risque R12 : Inondation",
            "reference": "SAN-AUTO 10.1 (R12)",
            "theme": "garanties",
            "texte": (
                "Garantit les dommages matériels subis par le véhicule assuré suite à la montée "
                "des eaux, crue torrentielle ou submersion par intempéries."
            ),
        },
        {
            "id_clause": 8,
            "titre_section": "11. Obligations de l’assuré en cas de sinistre",
            "reference": "SAN-AUTO TIV-11-a",
            "theme": "obligations",
            "texte": "Déclarer tout sinistre dans les cinq (5) jours de sa survenance.",
        },
    ]


def _trois_cp_test() -> list[dict]:
    """Trois CP réalistes avec formulations exactes et paraphrases métier."""
    return [
        {
            "nom": "CP1 · Formule Essentielle (RC + Recours)",
            "garanties": [
                {"libelle": "Responsabilité Civile (Obligatoire)", "type_garantie": "GARANTIE"},
                {"libelle": "Assistance juridique et recours après accident", "type_garantie": "GARANTIE"},
            ],
            "attendues_garanties": {1, 2},
        },
        {
            "nom": "CP2 · Formule Intermédiaire (+ Vol, Feu, Pare-brise)",
            "garanties": [
                {"libelle": "Responsabilité Civile (Obligatoire)", "type_garantie": "GARANTIE"},
                {"libelle": "Embrasement et explosion du véhicule", "type_garantie": "GARANTIE"},
                {"libelle": "Soustraction frauduleuse du véhicule", "type_garantie": "GARANTIE"},
                {"libelle": "Dommages au pare-brise et lunette arrière", "type_garantie": "OPTION"},
            ],
            "attendues_garanties": {1, 4, 5, 6},
        },
        {
            "nom": "CP3 · Formule Tous Risques (+ Collision + Crue)",
            "garanties": [
                {"libelle": "Responsabilité Civile (Obligatoire)", "type_garantie": "GARANTIE"},
                {"libelle": "Choc avec un autre véhicule terrestre", "type_garantie": "GARANTIE"},
                {"libelle": "Submersion et montée des eaux", "type_garantie": "OPTION"},
                {"libelle": "Bris de glaces", "type_garantie": "GARANTIE"},
            ],
            "attendues_garanties": {1, 3, 6, 7},
        },
    ]


def _ngrams_cosinus(a: str, b: str) -> float:
    """Similarité cosinus sur mots + 3-grammes (fallback déterministe sans sentence-transformers)."""
    def _features(text: str) -> Counter[str]:
        norm = unicodedata.normalize("NFKD", text.casefold())
        clean = "".join(c for c in norm if not unicodedata.combining(c))
        tokens = re.findall(r"[a-z0-9]+", clean)
        feats: Counter[str] = Counter()
        for tok in tokens:
            if len(tok) >= 3:
                feats[f"w:{tok}"] += 2
                for i in range(max(1, len(tok) - 2)):
                    feats[f"g:{tok[i:i+3]}"] += 1
        return feats

    va, vb = _features(a), _features(b)
    if not va or not vb:
        return 0.0
    dot = sum(va[k] * vb[k] for k in va.keys() & vb.keys())
    na = math.sqrt(sum(v * v for v in va.values()))
    nb = math.sqrt(sum(v * v for v in vb.values()))
    return dot / (na * nb) if na and nb else 0.0


def _local_search_fn(clauses: list[dict], id_version_cg: int):
    def _search(query: str, top_k: int = 5, id_version: int | None = None, collection=None) -> list[dict]:
        scored = []
        for c in clauses:
            doc = f"{c.get('titre_section', '')} {c.get('texte', '')}"
            sim = _ngrams_cosinus(query, doc)
            scored.append(
                {
                    "id": f"{id_version_cg}:{c['id_clause']}",
                    "texte": c["texte"],
                    "metadata": {"id_clause": c["id_clause"], "id_version": id_version_cg},
                    "distance": max(0.0, 1.0 - sim),
                }
            )
        scored.sort(key=lambda r: r["distance"])
        return scored[:top_k]

    return _search


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chroma", action="store_true", help="Utiliser ChromaDB réel au lieu du fallback local")
    parser.add_argument("--version", type=int, default=1, help="ID de version CG dans ChromaDB")
    args = parser.parse_args()

    clauses = _clauses_sanlam_garanties()
    cp_cases = _trois_cp_test()

    if args.chroma:
        from src.rag.indexer import search_clauses
        search_fn = search_clauses
        seuil_app, seuil_pot = 0.78, 0.62
        backend = f"ChromaDB réel (version={args.version})"
    else:
        search_fn = _local_search_fn(clauses, args.version)
        seuil_app, seuil_pot = 0.38, 0.25
        backend = "Cosinus local mots+trigrammes (sans GPU)"

    bilan = comparer_methodes_matching(
        cp_cases,
        clauses,
        id_version_cg=args.version,
        search_fn=search_fn,
        seuil_applicable=seuil_app,
        seuil_potentiel=seuil_pot,
    )

    print(f"=== Comparaison rapprochement garanties <-> clauses ({backend}) ===")
    print(f"{'Méthode':<10} | {'Précision':>9} | {'Rappel':>8} | {'F1':>8} | {'Applicable':>10} | {'Potentiel':>9}")
    print("-" * 68)
    for nom, stats in bilan["methodes"].items():
        print(
            f"{nom:<10} | {stats['precision_moyenne']:>9.4f} | "
            f"{stats['rappel_moyen']:>8.4f} | {stats['f1_moyen']:>8.4f} | "
            f"{stats['total_applicable']:>10d} | {stats['total_potentiel']:>9d}"
        )
    print(f"\nMeilleure méthode retenue : {bilan['meilleure_methode']}")


if __name__ == "__main__":
    main()
