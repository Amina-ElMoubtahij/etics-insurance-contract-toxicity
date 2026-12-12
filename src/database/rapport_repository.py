"""RAPPORT + SELECTIONNER : création et lecture.
Responsable : Youssef · Tâche 5
"""
import oracledb

from src.database.connection import fetch_all

NIVEAUX = {"FAIBLE", "MODERE", "ELEVE"}
STATUTS = {"APPLICABLE", "POTENTIELLEMENT_APPLICABLE"}
MOTIF_MAX = 300


def _verifier_versions(cur, id_version_cp: int, id_version_cg: int) -> None:
    cur.execute(
        "SELECT v.id_version, d.type_document FROM DOCUMENT_VERSION v "
        "JOIN DOCUMENT d ON d.id_document = v.id_document "
        "WHERE v.id_version IN (:cp, :cg)",
        cp=id_version_cp, cg=id_version_cg,
    )
    types = dict(cur.fetchall())
    if types.get(id_version_cp) != "CP":
        raise ValueError(f"la version {id_version_cp} n'est pas un CP")
    if types.get(id_version_cg) != "CG":
        raise ValueError(f"la version {id_version_cg} n'est pas une CG")


def create_rapport(conn, id_version_cp: int, id_version_cg: int, niveau_risque: str,
                   synthese: str | None, limites: str | None,
                   selections: list[tuple[int, str, str | None]]) -> int:
    niveau_risque = niveau_risque.strip().upper()
    if niveau_risque not in NIVEAUX:
        raise ValueError(f"niveau_risque inconnu : {niveau_risque}")

    ids = [id_clause for id_clause, _, _ in selections]
    if len(ids) != len(set(ids)):
        raise ValueError("une clause est sélectionnée deux fois")
    for id_clause, statut, motif in selections:
        if statut not in STATUTS:
            raise ValueError(f"clause {id_clause} : statut inconnu {statut}")
        if motif and len(motif) > MOTIF_MAX:
            raise ValueError(f"clause {id_clause} : motif > {MOTIF_MAX} caractères")

    cur = conn.cursor()
    _verifier_versions(cur, id_version_cp, id_version_cg)

    cur.execute(
        "SELECT c.id_clause FROM CLAUSE c JOIN SECTION s ON s.id_section = c.id_section "
        "WHERE s.id_version = :cg",
        cg=id_version_cg,
    )
    clauses_cg = {row[0] for row in cur.fetchall()}
    hors_cg = set(ids) - clauses_cg
    if hors_cg:
        raise ValueError(f"clauses qui n'appartiennent pas à cette CG : {sorted(hors_cg)}")

    cur.setinputsizes(synthese=oracledb.DB_TYPE_CLOB, limites=oracledb.DB_TYPE_CLOB)
    id_var = cur.var(oracledb.NUMBER)
    cur.execute(
        "INSERT INTO RAPPORT (niveau_risque, synthese, limites, id_version_cp, id_version_cg) "
        "VALUES (:niveau, :synthese, :limites, :cp, :cg) RETURNING id_rapport INTO :id",
        niveau=niveau_risque, synthese=synthese, limites=limites,
        cp=id_version_cp, cg=id_version_cg, id=id_var,
    )
    id_rapport = int(id_var.getvalue()[0])

    if selections:
        conn.cursor().executemany(
            "INSERT INTO SELECTIONNER (id_rapport, id_clause, statut, motif) VALUES (:1, :2, :3, :4)",
            [(id_rapport, id_clause, statut, motif) for id_clause, statut, motif in selections],
        )
    return id_rapport


def get_dernier_rapport(conn, id_version_cp: int) -> dict | None:
    cur = conn.cursor()
    cur.execute(
        "SELECT id_rapport, date_rapport, niveau_risque, synthese, limites, "
        "       id_version_cp, id_version_cg "
        "FROM RAPPORT WHERE id_version_cp = :cp "
        "ORDER BY date_rapport DESC, id_rapport DESC FETCH FIRST 1 ROWS ONLY",
        cp=id_version_cp,
    )
    rows = fetch_all(cur)
    if not rows:
        return None
    rapport = rows[0]

    cur.execute(
        "SELECT se.id_clause, se.statut, se.motif, "
        "       c.reference, c.texte, c.theme, s.titre AS titre_section, s.page_debut, "
        "       sc.score_recalcule AS score, sc.sujet_sensible "
        "FROM SELECTIONNER se "
        "JOIN CLAUSE c ON c.id_clause = se.id_clause "
        "JOIN SECTION s ON s.id_section = c.id_section "
        "LEFT JOIN V_SCORE_CLAUSE sc ON sc.id_clause = se.id_clause "
        "WHERE se.id_rapport = :r "
        "ORDER BY sc.score_recalcule DESC NULLS LAST, s.page_debut, c.ordre",
        r=rapport["id_rapport"],
    )
    rapport["clauses"] = fetch_all(cur)
    return rapport


def get_rapport_by_id(conn, id_rapport: int) -> dict | None:
    """Lit un rapport complet par son identifiant, avec métadonnées CG et évaluations T01–T06."""
    cur = conn.cursor()
    cur.execute(
        "SELECT r.id_rapport, r.date_rapport, r.niveau_risque, r.synthese, r.limites, "
        "       r.id_version_cp, r.id_version_cg, "
        "       a.nom_assureur AS assureur, p.nom_produit AS produit, "
        "       d_cg.reference AS reference_cg, v_cg.numero_version AS version_cg "
        "FROM RAPPORT r "
        "JOIN DOCUMENT_VERSION v_cg ON v_cg.id_version = r.id_version_cg "
        "JOIN DOCUMENT d_cg ON d_cg.id_document = v_cg.id_document "
        "JOIN PRODUIT p ON p.id_produit = d_cg.id_produit "
        "JOIN ASSUREUR a ON a.id_assureur = p.id_assureur "
        "WHERE r.id_rapport = :r",
        r=id_rapport,
    )
    rows = fetch_all(cur)
    if not rows:
        return None
    rapport = rows[0]

    cur.execute(
        "SELECT se.id_clause, se.statut, se.motif, "
        "       c.reference, c.texte, c.theme, s.titre AS titre_section, "
        "       s.page_debut, s.page_fin, "
        "       sc.score_recalcule AS score, sc.sujet_sensible "
        "FROM SELECTIONNER se "
        "JOIN CLAUSE c ON c.id_clause = se.id_clause "
        "JOIN SECTION s ON s.id_section = c.id_section "
        "LEFT JOIN V_SCORE_CLAUSE sc ON sc.id_clause = se.id_clause "
        "WHERE se.id_rapport = :r "
        "ORDER BY sc.score_recalcule DESC NULLS LAST, s.page_debut NULLS LAST, c.ordre",
        r=id_rapport,
    )
    clauses = fetch_all(cur)

    cur.execute(
        "SELECT da.id_clause, cr.code, e.resultat, e.justification "
        "FROM SELECTIONNER se "
        "JOIN V_DERNIERE_ANALYSE da ON da.id_clause = se.id_clause "
        "JOIN EVALUER e ON e.id_analyse = da.id_analyse "
        "JOIN CRITERE cr ON cr.id_critere = e.id_critere "
        "WHERE se.id_rapport = :r "
        "ORDER BY da.id_clause, cr.code",
        r=id_rapport,
    )
    evals_by_clause: dict[int, list[dict]] = {}
    for row in fetch_all(cur):
        evals_by_clause.setdefault(row["id_clause"], []).append(
            {
                "code": row["code"],
                "resultat": row["resultat"],
                "justification": row["justification"],
            }
        )

    for clause in clauses:
        clause["evaluations"] = evals_by_clause.get(clause["id_clause"], [])

    rapport["clauses"] = clauses
    return rapport


def list_rapports(conn, limit: int = 50) -> list[dict]:
    """Retourne l'historique des rapports enregistrés dans Oracle, du plus récent au plus ancien."""
    lim = max(1, min(int(limit), 200))
    cur = conn.cursor()
    cur.execute(
        "SELECT r.id_rapport, "
        "       r.id_version_cp AS cp_id, "
        "       r.id_version_cg AS cg_id, "
        "       a.nom_assureur AS assureur, "
        "       p.nom_produit AS produit, "
        "       d_cg.reference AS reference_cg, "
        "       v_cg.numero_version AS version_cg, "
        "       r.niveau_risque AS niveau_risque_global, "
        "       r.date_rapport AS date_generation, "
        "       NVL(SUM(CASE WHEN sc.score_recalcule >= 2 OR sc.sujet_sensible = 1 THEN 1 ELSE 0 END), 0) AS nb_clauses_prioritaires, "
        "       COUNT(se.id_clause) AS nb_clauses_totales "
        "FROM RAPPORT r "
        "JOIN DOCUMENT_VERSION v_cg ON v_cg.id_version = r.id_version_cg "
        "JOIN DOCUMENT d_cg ON d_cg.id_document = v_cg.id_document "
        "JOIN PRODUIT p ON p.id_produit = d_cg.id_produit "
        "JOIN ASSUREUR a ON a.id_assureur = p.id_assureur "
        "LEFT JOIN SELECTIONNER se ON se.id_rapport = r.id_rapport "
        "LEFT JOIN V_SCORE_CLAUSE sc ON sc.id_clause = se.id_clause "
        "GROUP BY r.id_rapport, r.id_version_cp, r.id_version_cg, "
        "         a.nom_assureur, p.nom_produit, d_cg.reference, v_cg.numero_version, "
        "         r.niveau_risque, r.date_rapport "
        "ORDER BY r.date_rapport DESC, r.id_rapport DESC "
        "FETCH FIRST :lim ROWS ONLY",
        lim=lim,
    )
    return fetch_all(cur)