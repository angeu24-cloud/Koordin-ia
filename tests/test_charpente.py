"""Charpente métallique : profilés, Eurocode 3, portique, cas de référence (préau de Grand-Lahou), commande."""
import json
import math
import subprocess
import sys

import pytest

from baticalc.acier import ec3
from baticalc.acier.portique import Hangar, Portique, _loads, calculer
from baticalc.acier.profils import gamme, profil
from baticalc.acier.vent import qp


@pytest.mark.parametrize("nom, A, Iy, Wply, Iz, It", [
    ("IPE 140", 16.4, 541.2, 88.34, 44.92, 2.45), ("IPE 300", 53.8, 8356, 628.4, 603.8, 20.1),
    ("IPE 500", 115.5, 48200, 2194, 2142, 89.3), ("HEA 140", 31.4, 1033, 173.5, 389.3, 8.13),
    ("HEA 200", 53.8, 3692, 429.5, 1336, 20.98), ("HEA 300", 112.5, 18260, 1383, 6310, 85.17)])
def test_profils_catalogue(nom, A, Iy, Wply, Iz, It):
    p = profil(nom)
    assert p.A * 1e4 == pytest.approx(A, rel=0.01)
    assert p.Iy * 1e8 == pytest.approx(Iy, rel=0.01)
    assert p.Wply * 1e6 == pytest.approx(Wply, rel=0.01)
    assert p.Iz * 1e8 == pytest.approx(Iz, rel=0.01)
    assert p.It * 1e8 == pytest.approx(It, rel=0.05)
    assert profil(nom.replace(" ", "").lower()) is p


def test_ec3_courbes_et_section():
    assert ec3._chi(1.0, 0.34) == pytest.approx(0.597, abs=0.001)        # courbe b, λ = 1
    assert ec3._chi(1.0, 0.21) == pytest.approx(0.666, abs=0.001)        # courbe a
    a = ec3.Acier("S235")
    p = profil("IPE 300")
    s = ec3.section(p, a, 0.0, 100.0, 0.0)
    assert s["Mply"] == pytest.approx(628.4e-6 * 235e3, rel=0.01)
    assert ec3.classe(p, a) == 1
    # déversement : Mcr d'un IPE 300 sur 6 m, C1 = 1, calculé à la main avec les valeurs du catalogue :
    # π²EIz/L² · √(Iw/Iz + L²GIt/(π²EIz)) = 347,6 × √(0,02085 + 0,04684) = 90,4 kN·m
    assert ec3.Mcr(p, 6.0, C1=1.0) == pytest.approx(90.4, rel=0.02)
    b = ec3.barre(profil("HEA 200"), a, 300.0, 40.0, 20.0, 5.0, 5.0, 5.0)
    assert 0 < b["chi_z"] < b["chi_y"] < 1 and b["ratio"] == max(b["ratio_section"], b["ratio_661"], b["ratio_662"])


def test_vent_qp():
    v = qp(10.0, 28.0, "II")
    assert v["qb"] == pytest.approx(0.49, abs=1e-3)
    assert v["ce"] == pytest.approx(2.35, abs=0.03)                     # figure 4.2 de l'EC1, z = 10 m, terrain II
    assert qp(10.0, 28.0, "IV")["qp"] < v["qp"] < qp(10.0, 28.0, "0")["qp"]


def test_portique_kleinlogel():
    """Portique rectangulaire encastré, charge uniforme sur la traverse : MB = qL²/(6(k+2)), MA = MB/2."""
    h = Hangar(portee=8, hauteur=4, longueur=10, pente=0)
    pot, trav = profil("HEA 200"), profil("IPE 300")
    P = Portique(h, pot, trav)
    U, R, f = P.solve(_loads(h, P, {"vert": (10.0, 10.0)}))
    k = trav.Iy / pot.Iy * h.hauteur / h.portee
    MB = abs(f[P.groups["poteau_g"][-1]][5])
    assert MB == pytest.approx(10 * 64 / (6 * (k + 2)), rel=0.01)
    assert abs(R[2]) == pytest.approx(10 * 64 / (12 * (k + 2)), rel=0.01)
    assert R[1] == pytest.approx(40.0, rel=1e-6)


def test_preau_grand_lahou():
    """Jalon de la phase 1 : le préau 6 × 10 m de Grand-Lahou (note manuelle P-08) est retrouvé.

    Note manuelle : poteaux HEA 140, traverses IPE 140, pannes IPE 120, moment au genou ELU 1,35G+1,5Q = 10,34 kN·m.
    """
    r = calculer(Hangar(portee=6, hauteur=3.30, longueur=10, pente=20, entraxe=5, type="preau", debord=0.75))
    assert r.ok
    assert r.portique["poteau"]["profil"] == "HEA 140"
    assert r.portique["traverse"]["profil"] == "IPE 140"
    assert r.pannes["profil"] == "IPE 120"
    M = r.portique["combinaisons"]["ELU 1,35G+1,5Q"]["poteau_g"]["M"]
    assert M == pytest.approx(10.34, rel=0.05)
    assert r.contreventement["systeme"] == "encastrement" and r.contreventement["ok"]
    assert r.metre["n_portiques"] == 3 and 15 < r.metre["ratio_kg_m2"] < 35
    json.dumps(r.__dict__)                                              # sortie JSON sans types numpy


def test_hangar_ferme_20m():
    r = calculer(Hangar(portee=20, hauteur=6, longueur=40, pente=10, entraxe=5, debord=0.5))
    assert r.ok
    assert r.portique["alpha_cr"] >= 10
    assert r.contreventement["systeme"] == "croix"
    assert r.contreventement["poutre_au_vent"]["ratio"] <= 1 and r.contreventement["palees"]["ratio"] <= 1
    assert 25 < r.metre["ratio_kg_m2"] < 45
    assert r.metre["n_portiques"] == 9
    # le vent en dépression donne un soulèvement des pieds
    assert r.pieds["N_soulevement_kN"] > 0 and r.pieds["ok"]


def test_pieds_articules_et_profils_imposes():
    c = calculer(Hangar(portee=12, hauteur=5, longueur=30, pente=15, entraxe=6, pieds="articules"))
    assert c.ok and c.pieds["tiges"].startswith("2 tiges")
    assert all(abs(rr["gauche"]["M"]) < 1e-6 for rr in c.reactions.values())
    e = calculer(Hangar(portee=12, hauteur=5, longueur=30, pente=15, entraxe=6))
    assert e.metre["total_kg"] < c.metre["total_kg"]                    # l'encastrement allège le portique
    lourd = gamme("HEA")[-1].nom
    f = calculer(Hangar(portee=12, hauteur=5, longueur=30, pente=15, entraxe=6, poteau=lourd, traverse="IPE 600"))
    assert f.portique["poteau"]["profil"] == lourd and f.portique["traverse"]["profil"] == "IPE 600"


def test_donnees_invalides():
    with pytest.raises(ValueError):
        Hangar(portee=10, hauteur=5, longueur=20, type="silo")
    with pytest.raises(ValueError):
        Hangar(portee=0, hauteur=5, longueur=20)


def test_commande_charpente(tmp_path):
    out = tmp_path / "ch"
    p = subprocess.run([sys.executable, "-m", "baticalc.cli", "charpente", "--portee", "15", "--hauteur", "5",
                        "--longueur", "30", "--pente", "12", "--debord", "0.6", "--projet", "Essai", "-o", str(out)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "Poteaux" in p.stdout and "kg d'acier" in p.stdout
    data = json.loads((out / "charpente.json").read_text(encoding="utf-8"))
    assert data["ok"] and data["metre"]["total_kg"] > 0
    html = (out / "note_charpente.html").read_text(encoding="utf-8")
    assert "NOTE DE CALCUL" in html and "αcr" in html and "NON vérifié" not in html
    for f in ("plans/01_portique_type.dxf", "plans/02_toiture_nomenclature.dxf", "plans/plans_charpente.pdf"):
        assert (out / f).stat().st_size > 2000
    assert math.isfinite(data["portique"]["alpha_cr"])
