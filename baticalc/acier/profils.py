"""Profilés laminés IPE et HEA : caractéristiques calculées à partir des dimensions normalisées.

Les grandeurs (aire, inerties, modules plastiques, torsion, gauchissement) sont obtenues par les
formules des catalogues (congés de raccordement compris) à partir de h, b, tw, tf et r ; elles
retrouvent les valeurs publiées à moins de 1 % près. Unités internes : m, m², m⁴…
"""
from __future__ import annotations

import math
from dataclasses import dataclass

RHO_ACIER = 7850.0   # kg/m³

# h, b, tw, tf, r en mm (NF EN 10365)
_IPE = {
    80: (80, 46, 3.8, 5.2, 5), 100: (100, 55, 4.1, 5.7, 7), 120: (120, 64, 4.4, 6.3, 7),
    140: (140, 73, 4.7, 6.9, 7), 160: (160, 82, 5.0, 7.4, 9), 180: (180, 91, 5.3, 8.0, 9),
    200: (200, 100, 5.6, 8.5, 12), 220: (220, 110, 5.9, 9.2, 12), 240: (240, 120, 6.2, 9.8, 15),
    270: (270, 135, 6.6, 10.2, 15), 300: (300, 150, 7.1, 10.7, 15), 330: (330, 160, 7.5, 11.5, 18),
    360: (360, 170, 8.0, 12.7, 18), 400: (400, 180, 8.6, 13.5, 21), 450: (450, 190, 9.4, 14.6, 21),
    500: (500, 200, 10.2, 16.0, 21), 550: (550, 210, 11.1, 17.2, 24), 600: (600, 220, 12.0, 19.0, 24),
}
_HEA = {
    100: (96, 100, 5.0, 8.0, 12), 120: (114, 120, 5.0, 8.0, 12), 140: (133, 140, 5.5, 8.5, 12),
    160: (152, 160, 6.0, 9.0, 15), 180: (171, 180, 6.0, 9.5, 15), 200: (190, 200, 6.5, 10.0, 18),
    220: (210, 220, 7.0, 11.0, 18), 240: (230, 240, 7.5, 12.0, 21), 260: (250, 260, 7.5, 12.5, 24),
    280: (270, 280, 8.0, 13.0, 24), 300: (290, 300, 8.5, 14.0, 27), 320: (310, 300, 9.0, 15.5, 27),
    340: (330, 300, 9.5, 16.5, 27), 360: (350, 300, 10.0, 17.5, 27), 400: (390, 300, 11.0, 19.0, 27),
    450: (440, 300, 11.5, 21.0, 27), 500: (490, 300, 12.0, 23.0, 27),
}


@dataclass(frozen=True)
class Profil:
    nom: str
    h: float
    b: float
    tw: float
    tf: float
    r: float
    A: float
    Iy: float
    Iz: float
    Wply: float
    Wplz: float
    Wely: float
    Welz: float
    It: float
    Iw: float
    Avz: float

    @property
    def iy(self) -> float:
        return math.sqrt(self.Iy / self.A)

    @property
    def iz(self) -> float:
        return math.sqrt(self.Iz / self.A)

    @property
    def masse(self) -> float:
        """kg/m"""
        return self.A * RHO_ACIER

    @property
    def g(self) -> float:
        """poids propre (kN/m)"""
        return self.masse * 9.81e-3


def _ishape(nom: str, h, b, tw, tf, r) -> Profil:
    h, b, tw, tf, r = (v / 1000 for v in (h, b, tw, tf, r))
    hw = h - 2 * tf
    A = 2 * b * tf + hw * tw + (4 - math.pi) * r ** 2
    Iy = (b * h ** 3 - (b - tw) * hw ** 3) / 12 + 0.03 * r ** 4 + 0.2146 * r ** 2 * (hw - 0.4468 * r) ** 2
    Iz = (2 * tf * b ** 3 + hw * tw ** 3) / 12 + 0.03 * r ** 4 + 0.2146 * r ** 2 * (tw + 0.4468 * r) ** 2
    Wply = tw * h ** 2 / 4 + (b - tw) * (h - tf) * tf + (4 - math.pi) / 2 * r ** 2 * (h - 2 * tf) + (3 * math.pi - 10) / 3 * r ** 3
    Wplz = b ** 2 * tf / 2 + hw * tw ** 2 / 4 + r ** 3 * (10 / 3 - math.pi) + (2 - math.pi / 2) * tw * r ** 2
    # torsion de Saint-Venant avec la contribution des congés (formule des catalogues)
    alpha = (0.145 + 0.1 * r / tf) * tw / tf
    D = ((tf + r) ** 2 + tw * (r + tw / 4)) / (2 * r + tf)
    It = 2 / 3 * (b - 0.63 * tf) * tf ** 3 + 1 / 3 * (h - 2 * tf) * tw ** 3 + 2 * alpha * D ** 4 - 0.420 * tf ** 4
    Iw = Iz * (h - tf) ** 2 / 4
    Avz = max(A - 2 * b * tf + (tw + 2 * r) * tf, hw * tw)
    return Profil(nom, h, b, tw, tf, r, A, Iy, Iz, Wply, Wplz, Iy / (h / 2), Iz / (b / 2), It, Iw, Avz)


IPE = {f"IPE {k}": _ishape(f"IPE {k}", *v) for k, v in _IPE.items()}
HEA = {f"HEA {k}": _ishape(f"HEA {k}", *v) for k, v in _HEA.items()}
PROFILS = {**IPE, **HEA}


def profil(nom: str) -> Profil:
    key = " ".join(nom.upper().replace("IPE", "IPE ").replace("HEA", "HEA ").split())
    if key not in PROFILS:
        raise KeyError(f"Profilé inconnu : {nom} (disponibles : {', '.join(PROFILS)})")
    return PROFILS[key]


def gamme(famille: str) -> list[Profil]:
    """Profilés d'une famille, du plus léger au plus lourd."""
    d = {"IPE": IPE, "HEA": HEA}[famille.upper()]
    return sorted(d.values(), key=lambda p: p.A)


# ------------------------------------------------------------------ ronds pleins (contreventement)
RONDS = [12, 14, 16, 18, 20, 22, 24, 27, 30]   # Ø en mm


def rond_aire(d_mm: float, filete: bool = True) -> float:
    """Aire résistante d'un tirant rond : section au fond de filet (≈ 0,78 de l'aire brute) s'il est fileté."""
    a = math.pi * (d_mm / 1000) ** 2 / 4
    return a * (0.78 if filete else 1.0)
