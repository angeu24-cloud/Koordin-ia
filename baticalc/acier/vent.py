"""Vent selon l'Eurocode 1 (NF EN 1991-1-4), sans annexe nationale ivoirienne : la vitesse de référence
vb est une donnée du projet (défaut 28 m/s, valeur usuelle en Côte d'Ivoire à confirmer).

Pression dynamique de pointe qp(z) (4.8), terrain plat (co = 1), coefficients de pression
simplifiés pour les bâtiments fermés à toiture à deux versants (7.2.2 et 7.2.5, zones courantes)
et coefficients nets des toitures isolées à deux versants (préaux, 7.3).
"""
from __future__ import annotations

import math

RHO_AIR = 1.25   # kg/m³

# z0 (m), zmin (m) par catégorie de terrain (tableau 4.1)
TERRAINS = {"0": (0.003, 1.0), "I": (0.01, 1.0), "II": (0.05, 2.0), "IIIa": (0.2, 5.0),
            "III": (0.3, 5.0), "IIIb": (0.5, 9.0), "IV": (1.0, 10.0)}


def qp(z: float, vb: float = 28.0, terrain: str = "II") -> dict:
    """Pression dynamique de pointe à la hauteur z (kN/m²) et grandeurs intermédiaires."""
    z0, zmin = TERRAINS[terrain]
    ze = max(z, zmin)
    kr = 0.19 * (z0 / 0.05) ** 0.07
    cr = kr * math.log(ze / z0)
    Iv = 1 / math.log(ze / z0)
    qb = 0.5 * RHO_AIR * vb ** 2 / 1000
    ce = (1 + 7 * Iv) * cr ** 2
    return dict(vb=vb, terrain=terrain, z=ze, kr=round(kr, 4), cr=round(cr, 4), Iv=round(Iv, 4),
                qb=round(qb, 4), ce=round(ce, 3), qp=round(qb * ce, 3))


def cpe_toiture_2_versants(pente_deg: float) -> tuple[float, float, float]:
    """cpe,10 moyens des versants pour un vent perpendiculaire au faîtage (zones G-H au vent, I-J sous le vent).

    Renvoie (versant au vent en dépression, versant au vent en pression, versant sous le vent) : moyennes
    pondérées prudentes des zones F, G, H et I, J du tableau 7.4a, pour le calcul des portiques (les pannes
    de rive prennent des coefficients locaux plus forts), interpolées entre 5°, 15° et 30°.
    """
    a = max(5.0, min(pente_deg, 30.0))
    table = {5: (-0.8, 0.0, -0.6), 15: (-0.6, 0.2, -0.5), 30: (-0.4, 0.5, -0.4)}
    keys = sorted(table)
    for k0, k1 in zip(keys, keys[1:]):
        if a <= k1:
            t = (a - k0) / (k1 - k0)
            return tuple(round(table[k0][i] + t * (table[k1][i] - table[k0][i]), 2) for i in range(3))
    return table[30]


def cpe_murs(h: float, d: float) -> tuple[float, float]:
    """Zones D (au vent) et E (sous le vent) du tableau 7.1 selon h/d."""
    r = h / d
    if r <= 0.25:
        return 0.7, -0.3
    if r <= 1:
        t = (r - 0.25) / 0.75
        return round(0.7 + 0.1 * t, 2), round(-0.3 - 0.2 * t, 2)
    return 0.8, -0.5


def cp_net_preau(pente_deg: float) -> tuple[float, float]:
    """Toiture isolée à deux versants, φ = 0 (aucun obstacle sous la toiture) : (pression, dépression) globales.

    Valeurs globales simplifiées et prudentes inspirées du tableau 7.7 (≈ +0,5 / −0,8 vers 10°), à confirmer
    pour un préau partiellement obstrué (stockage sous toiture : φ > 0, dépression plus forte).
    """
    a = max(0.0, min(pente_deg, 30.0))
    down = 0.4 + 0.01 * a           # 0,45 à 5° ; 0,55 à 15°
    up = -0.7 - 0.01 * a            # -0,75 à 5° ; -0,85 à 15°
    return round(down, 2), round(up, 2)
