"""Tests des repositories contre la base locale.
Responsable : Youssef · Tâche 5
Prérequis : python -m src.database.init_db --reset --seed
"""
import oracledb
import pytest

from config.settings import settings
from src.database.assureur_repository import get_or_create_assureur
from src.database.produit_repository import get_or_create_produit


@pytest.fixture
def conn():
    c = oracledb.connect(
        user=settings.oracle_user,
        password=settings.oracle_password,
        dsn=settings.oracle_dsn,
    )
    yield c          # le test s'exécute ici
    c.rollback()     # puis on annule tout ce qu'il a écrit
    c.close()


# ---------- assureur_repository ----------

def test_assureur_existant_renvoie_le_meme_id(conn):
    # 'Sanlam Maroc' est déjà dans seed_samples.sql
    id1 = get_or_create_assureur(conn, "Sanlam Maroc")
    id2 = get_or_create_assureur(conn, "  SANLAM   maroc ")
    assert id1 == id2


def test_nouvel_assureur_est_cree(conn):
    id_new = get_or_create_assureur(conn, "Assureur Test ETICS")
    cur = conn.cursor()
    cur.execute("SELECT nom_assureur FROM ASSUREUR WHERE id_assureur = :id", id=id_new)
    assert cur.fetchone()[0] == "Assureur Test ETICS"


def test_nom_vide_refuse(conn):
    with pytest.raises(ValueError):
        get_or_create_assureur(conn, "   ")
        

# ---------- produit_repository ----------

def test_produit_existant_renvoie_celui_du_seed(conn):
    id_sanlam = get_or_create_assureur(conn, "Sanlam Maroc")
    id1 = get_or_create_produit(conn, id_sanlam, "Assur’Auto")
    id2 = get_or_create_produit(conn, id_sanlam, "  ASSUR’AUTO ")

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM PRODUIT WHERE id_assureur = :id", id=id_sanlam)
    assert id1 == id2
    assert cur.fetchone()[0] == 1          # aucun doublon créé


def test_meme_nom_autre_assureur_cree_un_autre_produit(conn):
    id_sanlam = get_or_create_assureur(conn, "Sanlam Maroc")
    id_autre = get_or_create_assureur(conn, "Assureur Test ETICS")

    p_sanlam = get_or_create_produit(conn, id_sanlam, "Assur’Auto")
    p_autre = get_or_create_produit(conn, id_autre, "Assur’Auto", famille="Auto")

    assert p_sanlam != p_autre
    cur = conn.cursor()
    cur.execute("SELECT famille FROM PRODUIT WHERE id_produit = :id", id=p_autre)
    assert cur.fetchone()[0] == "auto"     # famille mise en minuscules


def test_produit_assureur_inconnu_refuse(conn):
    with pytest.raises(oracledb.IntegrityError):   # ORA-02291
        get_or_create_produit(conn, 999999, "Produit fantôme")      
        
        
from src.database.document_repository import (
    create_version, find_cg, find_version_by_hash, get_cg_of_cp, get_version, link_versions,
)

HASH_CG_SEED = "f83221fa674b72d1c30d1ac782a11ffab804f5337e180286254d62f5e51b0a93"
HASH_CP_SEED = "6328816f28a0e745741ccd9d805da65bc9bb522a6c78824de8b001d3dc6a93ec"


def _produit_sanlam(conn) -> int:
    return get_or_create_produit(conn, get_or_create_assureur(conn, "Sanlam Maroc"), "Assur'Auto")


# ---------- document_repository ----------

def test_hash_connu_et_inconnu(conn):
    v = find_version_by_hash(conn, HASH_CG_SEED.upper())     # majuscules acceptées
    assert v["type_document"] == "CG"
    assert find_version_by_hash(conn, "0" * 64) is None


def test_get_version_existant_et_inconnu(conn):
    v = find_version_by_hash(conn, HASH_CG_SEED)
    assert get_version(conn, v["id_version"]) == v
    assert get_version(conn, 999999) is None


def test_nouvelle_version_reutilise_le_document(conn):
    p = _produit_sanlam(conn)
    v1 = create_version(conn, p, "cg", "a" * 64, reference="Assur'Auto", numero_version="2027")
    doc_seed = find_version_by_hash(conn, HASH_CG_SEED)["id_document"]
    doc_v1 = find_version_by_hash(conn, "a" * 64)["id_document"]
    assert v1 > 0
    assert doc_v1 == doc_seed          # même DOCUMENT, nouvelle VERSION


def test_meme_hash_refuse(conn):
    with pytest.raises(oracledb.IntegrityError):              # uq_version_hash
        create_version(conn, _produit_sanlam(conn), "CG", HASH_CG_SEED)


def test_type_et_hash_invalides(conn):
    with pytest.raises(ValueError):
        create_version(conn, _produit_sanlam(conn), "FACTURE", "b" * 64)
    with pytest.raises(ValueError):
        create_version(conn, _produit_sanlam(conn), "CP", "pas-un-hash")


def test_find_cg(conn):
    p = _produit_sanlam(conn)
    assert len(find_cg(conn, p)) == 1
    assert len(find_cg(conn, p, reference="ASSUR’AUTO")) == 1
    assert find_cg(conn, p, reference="Autre CG") == []


def test_cg_du_cp_seed(conn):
    cp = find_version_by_hash(conn, HASH_CP_SEED)["id_version"]
    cg = find_version_by_hash(conn, HASH_CG_SEED)["id_version"]
    assert get_cg_of_cp(conn, cp) == cg


def test_relier_un_nouveau_cp(conn):
    p = _produit_sanlam(conn)
    cp = create_version(conn, p, "CP", "c" * 64, reference="TEST-CP-1")
    cg = find_cg(conn, p)[0]["id_version"]
    assert get_cg_of_cp(conn, cp) is None
    link_versions(conn, cp, cg)
    assert get_cg_of_cp(conn, cp) == cg
    with pytest.raises(ValueError):
        link_versions(conn, cp, cg, "COPIE_DE")     
        
 
from src.database.clause_repository import insert_clause, list_clauses, list_clauses_sans_analyse
from src.database.garantie_repository import insert_garantie, list_garanties
from src.database.section_repository import insert_section, list_sections


def _cg_seed(conn) -> int:
    return find_version_by_hash(conn, HASH_CG_SEED)["id_version"]


def _cp_seed(conn) -> int:
    return find_version_by_hash(conn, HASH_CP_SEED)["id_version"]


# ---------- section_repository ----------

def test_sections_seed_dans_l_ordre_de_l_arbre(conn):
    sections = list_sections(conn, _cg_seed(conn))
    assert len(sections) == 17
    assert sections[0]["titre"] == "TITRE I · Garantie de base"
    assert sections[1]["id_section_parent"] == sections[0]["id_section"]   # l'enfant suit son parent


def test_section_parent_autre_version_refusee(conn):
    autre_cg = create_version(conn, _produit_sanlam(conn), "CG", "d" * 64)
    parent_seed = list_sections(conn, _cg_seed(conn))[0]["id_section"]
    with pytest.raises(ValueError):
        insert_section(conn, autre_cg, "Chapitre test", 2, 1, id_section_parent=parent_seed)


def test_insertion_arbre_de_sections(conn):
    v = create_version(conn, _produit_sanlam(conn), "CG", "e" * 64)
    titre = insert_section(conn, v, "TITRE TEST", 1, 1, 1, 3)
    insert_section(conn, v, "Article B", 2, 2, 2, 2, titre)
    insert_section(conn, v, "Article A", 2, 1, 1, 1, titre)
    titres = [s["titre"] for s in list_sections(conn, v)]
    assert titres == ["TITRE TEST", "Article A", "Article B"]               # trié par ordre entre sœurs


# ---------- clause_repository ----------

def test_clauses_seed_avec_page(conn):
    clauses = list_clauses(conn, _cg_seed(conn))
    assert len(clauses) == 22
    assert all(isinstance(c["texte"], str) for c in clauses)                 # CLOB lu comme str
    assert all(c["page_debut"] is not None for c in clauses)


def test_clauses_sans_analyse(conn):
    cg = _cg_seed(conn)
    refs = {c["reference"] for c in list_clauses_sans_analyse(conn, cg, "seed", "v0")}
    assert refs == {"SAN-AUTO 6.3 (R8)", "SAN-AUTO 9.3 (R11)", "SAN-AUTO TIV-9"}
    assert len(list_clauses_sans_analyse(conn, cg, "autre-modele", "v1")) == 22


def test_clause_longue_et_theme_invalide(conn):
    section = list_sections(conn, _cg_seed(conn))[0]["id_section"]
    long_texte = "Clause de test très longue. " * 2000                         # environ 56 000 caractères
    id_c = insert_clause(conn, section, long_texte, "Exclusions", 99, "TEST-LONG")
    relue = [c for c in list_clauses(conn, _cg_seed(conn)) if c["id_clause"] == id_c][0]
    assert relue["texte"] == long_texte.strip()
    assert relue["theme"] == "exclusions"
    with pytest.raises(ValueError):
        insert_clause(conn, section, "texte", "toxicite", 1)


# ---------- garantie_repository ----------

def test_garanties_du_cp_seed(conn):
    garanties = list_garanties(conn, _cp_seed(conn))
    assert len(garanties) == 8
    assert [g["type_garantie"] for g in garanties].count("OPTION") == 1


def test_garantie_type_invalide(conn):
    with pytest.raises(ValueError):
        insert_garantie(conn, _cp_seed(conn), "Bris de glace", "BONUS")
        
from src.database.analysis_repository import CODES, get_derniere_analyse, save_analyse
from src.database.rapport_repository import create_rapport, get_dernier_rapport, get_rapport_by_id


def _clause(conn, reference: str) -> int:
    cur = conn.cursor()
    cur.execute("SELECT id_clause FROM CLAUSE WHERE reference = :r", r=reference)
    return cur.fetchone()[0]


def _evals(**oui) -> dict:
    """_evals(T02="justif") -> T02 = OUI, les 5 autres = NON"""
    return {code: ("OUI", oui[code]) if code in oui else ("NON", None) for code in CODES}


# ---------- analysis_repository ----------

def test_save_analyse_calcule_le_score(conn):
    c = _clause(conn, "SAN-AUTO 6.3 (R8)")                     # sans analyse dans le seed
    assert get_derniere_analyse(conn, c) is None

    id_a = save_analyse(conn, c, "test-modele", "v1",
                        _evals(T02="Exclusion large.", T04="Pénalise les vulnérables."))
    a = get_derniere_analyse(conn, c)
    assert a["id_analyse"] == id_a and a["score"] == 2
    assert len(a["evaluations"]) == 6
    assert a["evaluations"]["T02"]["resultat"] == "OUI"

    cur = conn.cursor()
    cur.execute("SELECT score_enregistre, score_recalcule, sujet_sensible "
                "FROM V_SCORE_CLAUSE WHERE id_clause = :c", c=c)
    assert cur.fetchone() == (2, 2, 1)                         # cohérent + T04 = sensible


def test_nouvelle_analyse_ne_remplace_pas_l_ancienne(conn):
    c = _clause(conn, "SAN-AUTO TIV-11-a")
    assert get_derniere_analyse(conn, c)["score"] == 3         # analyse du seed

    save_analyse(conn, c, "test-modele", "v1", _evals())       # 0 OUI
    nouvelle = get_derniere_analyse(conn, c)
    assert nouvelle["score"] == 0 and nouvelle["modele"] == "test-modele"

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM ANALYSE_TOXICITE WHERE id_clause = :c", c=c)
    assert cur.fetchone()[0] == 2                              # l'ancienne est toujours là
    assert len(list_clauses_sans_analyse(conn, _cg_seed(conn), "test-modele", "v1")) == 21


def test_analyse_invalide_n_ecrit_rien(conn):
    c = _clause(conn, "SAN-AUTO 6.3 (R8)")
    mauvaises = [
        {**_evals(), "T07": ("NON", None)},                    # critère inventé
        {k: v for k, v in _evals().items() if k != "T06"},     # critère manquant
        _evals(T03=""),                                        # OUI sans justification
        {**_evals(), "T01": ("PEUT-ETRE", None)},              # résultat invalide
    ]
    for evaluations in mauvaises:
        with pytest.raises(ValueError):
            save_analyse(conn, c, "test-modele", "v1", evaluations)

    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM ANALYSE_TOXICITE WHERE id_clause = :c", c=c)
    assert cur.fetchone()[0] == 0                              # rien n'a été écrit


# ---------- rapport_repository ----------

def test_rapport_complet(conn):
    cp, cg = _cp_seed(conn), _cg_seed(conn)
    c1 = _clause(conn, "SAN-AUTO TIV-11-a")                    # score 3
    c2 = _clause(conn, "SAN-AUTO 6.3 (R8)")                    # pas d'analyse
    id_r = create_rapport(conn, cp, cg, "modere", "Synthèse de test.",
                          "Ce rapport n'est pas un avis juridique.",
                          [(c2, "POTENTIELLEMENT_APPLICABLE", "Incendie : à vérifier"),
                           (c1, "APPLICABLE", "Obligation générale")])
    r = get_dernier_rapport(conn, cp)
    assert r["id_rapport"] == id_r and r["niveau_risque"] == "MODERE"
    assert [x["id_clause"] for x in r["clauses"]] == [c1, c2]  # la plus toxique d'abord
    assert r["clauses"][0]["score"] == 3
    assert r["clauses"][1]["score"] is None                    # LEFT JOIN : gardée sans analyse


def test_dernier_rapport_et_cp_sans_rapport(conn):
    cp, cg = _cp_seed(conn), _cg_seed(conn)
    create_rapport(conn, cp, cg, "FAIBLE", None, None, [])
    id_2 = create_rapport(conn, cp, cg, "ELEVE", None, None, [])
    assert get_dernier_rapport(conn, cp)["id_rapport"] == id_2

    nouveau_cp = create_version(conn, _produit_sanlam(conn), "CP", "9" * 64)
    assert get_dernier_rapport(conn, nouveau_cp) is None
    assert get_rapport_by_id(conn, 999999) is None

    by_id = get_rapport_by_id(conn, id_2)
    assert by_id is not None
    assert by_id["id_rapport"] == id_2
    assert by_id["assureur"] == "Sanlam Maroc"
    assert by_id["produit"] == "Assur’Auto"


def test_rapport_invalide(conn):
    cp, cg = _cp_seed(conn), _cg_seed(conn)
    c1 = _clause(conn, "SAN-AUTO TIV-11-a")

    autre_cg = create_version(conn, _produit_sanlam(conn), "CG", "f" * 64)
    s = insert_section(conn, autre_cg, "Titre", 1, 1)
    clause_ailleurs = insert_clause(conn, s, "Clause d'une autre CG.", "autre", 1)

    cas = [
        (cg, cp, "FAIBLE", [(c1, "APPLICABLE", None)]),                         # CP et CG inversés
        (cp, cg, "FAIBLE", [(clause_ailleurs, "APPLICABLE", None)]),            # clause hors CG
        (cp, cg, "FAIBLE", [(c1, "APPLICABLE", None), (c1, "APPLICABLE", None)]),  # doublon
        (cp, cg, "FAIBLE", [(c1, "EXCLUE", None)]),                             # statut inconnu
        (cp, cg, "CRITIQUE", []),                                               # niveau inconnu
    ]
    for v_cp, v_cg, niveau, selections in cas:
        with pytest.raises(ValueError):
            create_rapport(conn, v_cp, v_cg, niveau, None, None, selections)                  